#!/usr/bin/env python3
"""Launch #2772 option A on Cursor KEY_3 once that key has no ACTIVE run.

no_agent cron. Never prints the API key. Empty stdout while waiting.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PROFILE = Path("/Users/viniciushugenthobler/.hermes/profiles/midea")
STATE_PATH = PROFILE / "cache/scratch/queue-2772-A.json"
LOCK_PATH = PROFILE / "cache/scratch/queue-2772-A.lock"
PROMPT_PATH = PROFILE / "scripts/queue-2772-a-prompt.txt"
ENV_PATH = PROFILE / ".env"
BLOCKER = "bc-fe7efd16-c002-4fda-b643-2e31b101a583"
BUSY_AGENT = {"ACTIVE"}
BUSY_RUN = {"RUNNING", "CREATING", "PENDING", "QUEUED"}
JOB_NAME = "queue-2772-A"


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {}
    try:
        return json.loads(STATE_PATH.read_text())
    except json.JSONDecodeError:
        return {}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n")
    tmp.replace(STATE_PATH)


def key3() -> str:
    for line in ENV_PATH.read_text().splitlines():
        if line.startswith("CURSOR_API_KEY_3="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("KEY_3 missing")


def scrub(text: str) -> str:
    out = []
    for token in text.split():
        if token.startswith("crsr_") or "Basic " in token or "Bearer " in token:
            out.append("[redacted]")
        else:
            out.append(token)
    return " ".join(out)[:1500]


def api(key: str, method: str, url: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "Basic " + base64.b64encode(key.encode() + b":").decode())
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        err = exc.read().decode(errors="replace")
        return exc.code, {"error": scrub(err)}


def list_agents(key: str) -> list[dict]:
    agents = []
    cursor = None
    for _ in range(10):
        url = "https://api.cursor.com/v1/agents?limit=100"
        if cursor:
            url += "&cursor=" + urllib.parse.quote(str(cursor), safe="")
        status, payload = api(key, "GET", url)
        if status != 200:
            if agents:
                break
            raise RuntimeError(f"list agents {status} {scrub(json.dumps(payload))}")
        agents.extend(payload.get("items") or [])
        cursor = payload.get("nextCursor")
        if not cursor:
            break
    return agents


def run_status(key: str, agent: dict) -> str:
    rid = agent.get("latestRunId")
    if not rid:
        return ""
    status, payload = api(key, "GET", f"https://api.cursor.com/v1/agents/{agent['id']}/runs/{rid}")
    if status != 200:
        return "UNKNOWN"
    return str(payload.get("status") or "")


def key_busy(key: str) -> tuple[bool, str]:
    agents = list_agents(key)
    ids = {a.get("id") for a in agents}
    if BLOCKER not in ids:
        status, payload = api(key, "GET", f"https://api.cursor.com/v1/agents/{BLOCKER}")
        if status == 200 and isinstance(payload, dict):
            agents.append(payload)
    for agent in agents:
        if agent.get("status") in BUSY_AGENT:
            return True, f"{agent.get('id')} {agent.get('status')} {agent.get('name')}"
        if agent.get("status") not in {"IDLE", "ARCHIVED", "FINISHED", "ERROR", "FAILED", "EXPIRED"}:
            if run_status(key, agent) in BUSY_RUN:
                return True, f"{agent.get('id')} run {agent.get('latestRunId')}"
    return False, ""


def acquire_lock() -> bool:
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            age = datetime.now().timestamp() - LOCK_PATH.stat().st_mtime
        except FileNotFoundError:
            return acquire_lock()
        if age < 600:
            return False
        LOCK_PATH.unlink(missing_ok=True)
        return acquire_lock()
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    return True


def release_lock() -> None:
    LOCK_PATH.unlink(missing_ok=True)


def launch(key: str) -> dict:
    prompt = PROMPT_PATH.read_text()
    models = [
        {
            "id": "claude-sonnet-5-5",
            "params": [
                {"id": "context", "value": "300k"},
                {"id": "reasoning_effort", "value": "high"},
            ],
        },
        {
            "id": "grok-4.7",
            "params": [
                {"id": "context", "value": "500k"},
                {"id": "reasoning_effort", "value": "high"},
                {"id": "fast", "value": "true"},
            ],
        },
    ]
    last = {}
    for model in models:
        body = {
            "prompt": {"text": prompt},
            "name": "2772 A timeout 1 conta sem AlertSignal",
            "repos": [{"url": "https://github.com/WetrackWise/wetrackwise", "startingRef": "main"}],
            "autoCreatePR": True,
            "env": {"type": "cloud"},
            "model": model,
        }
        status, payload = api(key, "POST", "https://api.cursor.com/v1/agents", body)
        last = {"http": status, "model": model["id"], "payload_keys": list(payload)[:12]}
        if status in (200, 201):
            agent = payload.get("agent") or payload
            run = payload.get("run") or {}
            return {
                "status": "launched",
                "launched_at": now(),
                "model_id": model["id"],
                "agent_id": agent.get("id"),
                "agent_url": agent.get("url"),
                "run_id": run.get("id") or agent.get("latestRunId"),
                "http": status,
            }
        err = json.dumps(payload).lower()
        if model["id"].startswith("claude") and status == 400 and any(
            tok in err for tok in ("model", "reasoning", "param")
        ):
            continue
        break
    return {"status": "launch_failed", "failed_at": now(), "detail": last}


def gh_comment(body: str) -> str:
    proc = subprocess.run(
        ["gh", "issue", "comment", "2772", "--repo", "WetrackWise/wetrackwise", "--body", body],
        check=False,
        capture_output=True,
        text=True,
        timeout=40,
    )
    return scrub((proc.stdout or "") + (proc.stderr or ""))[:400]


def relay(text: str) -> str:
    proc = subprocess.run(
        [
            "hermes", "chat", "--oneshot", "-Q", "--max-turns", "8",
            "--query-file", "-",
        ],
        input=text,
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
        env={**os.environ, "HERMES_HOME": "/Users/viniciushugenthobler/.hermes"},
    )
    return scrub((proc.stdout or "")[-500:] + (proc.stderr or "")[-300:])


def pause_self() -> None:
    jobs = json.loads((PROFILE / "cron/jobs.json").read_text())
    for job in jobs.get("jobs") or []:
        if job.get("name") == JOB_NAME:
            subprocess.run(
                ["hermes", "cron", "pause", job["id"]],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
                env={**os.environ, "HERMES_HOME": str(PROFILE)},
            )
            return


def find_pr() -> str:
    proc = subprocess.run(
        [
            "gh", "pr", "list", "--repo", "WetrackWise/wetrackwise",
            "--state", "open", "--limit", "20",
            "--json", "number,url,title,body,headRefName",
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=40,
    )
    if proc.returncode != 0:
        return ""
    try:
        items = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        return ""
    for pr in items:
        blob = f"{pr.get('title','')} {pr.get('body','')} {pr.get('headRefName','')}"
        if "2772" in blob or "AlertSignal" in blob or "timeout 1 conta" in blob.lower():
            return pr.get("url") or ""
    return ""


def main() -> None:
    dry = os.environ.get("QUEUE_2772_DRY") == "1"
    state = load_state()
    if state.get("pr_relayed"):
        if not dry:
            pause_self()
        return

    if not acquire_lock():
        return
    try:
        key = key3()
        if not state.get("agent_url"):
            busy, why = key_busy(key)
            if dry:
                print(f"DRY busy={busy} why={why}")
                return
            if busy:
                state.setdefault("waiting_since", now())
                state["status"] = "waiting"
                state["blocker"] = why
                state["checked_at"] = now()
                save_state(state)
                return
            launched = launch(key)
            if launched.get("status") != "launched" or not launched.get("agent_url"):
                state.update(launched)
                state["attempts"] = int(state.get("attempts") or 0) + 1
                save_state(state)
                if state["attempts"] >= 3 and not state.get("failure_relayed"):
                    relay(
                        "Relay Midea, só status. Não lance Cursor. Não poste no #critical-alerts. "
                        f"#2772 opção A falhou ao lançar na KEY_3 após o run {BLOCKER}. "
                        f"detalhe={launched.get('detail')}. Próxima ação: Midea olha o erro da API e relança na KEY_3, sem KEY_1/KEY_2."
                    )
                    state["failure_relayed"] = now()
                    save_state(state)
                print(f"launch_failed attempts={state['attempts']}")
                return
            state.update(launched)
            save_state(state)
            state["issue_comment"] = gh_comment(
                "Sessão Cursor da opção A na KEY_3 (Cinara): "
                f"{launched['agent_url']}\n"
                f"Modelo: {launched['model_id']}. autoCreatePR. Sem merge antes das duas reviews."
            )
            save_state(state)
            state["url_relay"] = relay(
                "Relay Midea, só status. Não lance outro Cursor. Não poste no #critical-alerts. "
                "Fala com o Vinícius.\n"
                "Começou: #2772 opção A.\n"
                f"Delegado: KEY_3 Cinara, sessão {launched['agent_url']} "
                f"model={launched['model_id']} run={launched.get('run_id')}.\n"
                "Próxima ação: esperar o PR, review do Cursor no PR + review do Midea, "
                "merge admin só se as duas ok e CI verde, depois QA em C0C98PWPFB2 "
                "(alarme não dispara com 3 timeouts da mesma conta; #2769 400 em massa ainda dispara; marcar Support)."
            )
            save_state(state)
            print(f"launched {launched['agent_url']}")
            return

        if dry:
            print(f"DRY already {state.get('agent_url')}")
            return
        pr = find_pr()
        if not pr:
            state["pr_checked_at"] = now()
            save_state(state)
            return
        state["pr_url"] = pr
        state["pr_comment"] = gh_comment(f"PR da opção A: {pr}. Sem merge antes das duas reviews.")
        state["pr_relay"] = relay(
            "Relay Midea, só status. Não lance Cursor. Não poste no #critical-alerts. Fala com o Vinícius.\n"
            f"#2772 opção A PR: {pr}\n"
            f"Agent: {state.get('agent_url')}\n"
            "Próxima ação: review do Cursor no PR + review do Midea. Sem merge antes das duas e do CI verde."
        )
        state["pr_relayed"] = now()
        save_state(state)
        pause_self()
        print(f"pr {pr}")
    finally:
        release_lock()


if __name__ == "__main__":
    main()
