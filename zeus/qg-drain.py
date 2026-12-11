#!/usr/bin/env python3
"""Keep the 3 Mini runners busy. Empty stdout = silent tick."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT / "qg-drain-sequence.json").read_text())
STATE_PATH = Path.home() / ".hermes/profiles/zeus/cache/qg-drain-state.json"
REPO = CFG["repo"]
HEAVY = set(CFG["heavy"])
SIDECAR = set(CFG["sidecar"])
SEQUENCE = list(CFG["sequence"])
CANCELLED_FIRST = set(CFG.get("cancelled_first") or [])
HUMAN_AUTHORS = {"leobrizolladev"}
DEPLOY_MARKERS = ("deploy", "preview", "pi-", "control-plane", "production")


def lane_of(title: str) -> str:
    t = (title or "").lower()
    if "blog" in t or t.startswith("docs"):
        return "docs"
    if t.startswith("ci") or "quality-gate" in t or "artifact" in t:
        return "ci"
    if "finance" in t or "retido" in t or "pós-venda" in t or "pos-venda" in t:
        return "finance"
    if "audit" in t:
        return "audits"
    if "(ai)" in t or "copiloto" in t:
        return "ai"
    if "shopee" in t:
        return "shopee"
    if "amazon" in t:
        return "amazon"
    if "security" in t or "tokendecrypt" in t or "/communications" in t:
        return "security"
    if "layers" in t:
        return "layers"
    if "temu" in t:
        return "temu"
    if "mercado" in t:
        return "meli"
    if "report" in t or "relatório" in t or "relatorio" in t:
        return "report"
    return "other"
TARGET_RUNNERS = 3
LOOKAHEAD_MIN = 10
AVG_QG_MIN = 35
MAX_LIVE_QG = 3


def gh_api(path: str):
    r = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"gh api {path}: {r.stderr[-300:]}")
    return json.loads(r.stdout) if r.stdout.strip() else {}


def gh_ok(args: list[str]) -> tuple[int, str]:
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def is_deploy(name: str) -> bool:
    n = (name or "").lower()
    return any(m in n for m in DEPLOY_MARKERS)


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text())
        except json.JSONDecodeError:
            return {}
    return {}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2) + "\n")


def list_runs(status: str) -> list[dict]:
    out = []
    for page in range(1, 4):
        data = gh_api(
            f"repos/{REPO}/actions/runs?status={status}&per_page=100&page={page}"
        )
        batch = data.get("workflow_runs") or []
        out.extend(batch)
        if len(batch) < 100 or len(out) >= data.get("total_count", 0):
            break
    return out


def pr_nums(run: dict) -> list[int]:
    return [p.get("number") for p in (run.get("pull_requests") or []) if p.get("number")]


def cancel_run(run_id: int) -> bool:
    code, _ = gh_ok(["run", "cancel", str(run_id), "-R", REPO])
    return code == 0


def rerun_run(run_id: int) -> bool:
    code, _ = gh_ok(["run", "rerun", str(run_id), "-R", REPO])
    return code == 0


def pull(n: int) -> dict | None:
    r = subprocess.run(
        ["gh", "api", f"repos/{REPO}/pulls/{n}"],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return None
    return json.loads(r.stdout)


def latest_workflow_run(workflow_file: str, sha: str) -> dict | None:
    data = gh_api(
        f"repos/{REPO}/actions/workflows/{workflow_file}/runs?head_sha={sha}&per_page=5"
    )
    runs = data.get("workflow_runs") or []
    return runs[0] if runs else None


def conclusion_ok(run: dict | None) -> bool:
    if not run:
        return False
    return (run.get("conclusion") or "").lower() in {"success", "neutral", "skipped"}


def still_live(run: dict) -> bool:
    return run.get("status") in {
        "queued",
        "in_progress",
        "waiting",
        "pending",
        "requested",
    }


def needs_rerun(run: dict | None) -> bool:
    if not run or still_live(run):
        return False
    conc = (run.get("conclusion") or "").lower()
    # Vermelho/dirty espera push novo (SHA novo). Só cancelled volta à fila.
    return conc == "cancelled"


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def remaining_minutes(run: dict) -> float:
    started = parse_dt(run.get("run_started_at") or run.get("created_at"))
    if not started:
        return AVG_QG_MIN
    elapsed = (datetime.now(timezone.utc) - started).total_seconds() / 60
    left = AVG_QG_MIN - elapsed
    return max(LOOKAHEAD_MIN, left) if run.get("status") == "in_progress" else AVG_QG_MIN


def inspect_pr(n: int) -> dict | None:
    p = pull(n)
    if not p or p.get("state") != "open" or p.get("draft"):
        return None
    sha = (p.get("head") or {}).get("sha")
    qg = latest_workflow_run("quality-gate.yml", sha) if sha else None
    gl = latest_workflow_run("gitleaks.yml", sha) if sha else None
    return {
        "n": n,
        "sha": sha,
        "qg": qg,
        "gl": gl,
        "title": (p.get("title") or "")[:60],
        "draft": bool(p.get("draft")),
        "author": ((p.get("user") or {}).get("login") or ""),
        "mergeable_state": (p.get("mergeable_state") or ""),
        "done": conclusion_ok(qg) and conclusion_ok(gl),
    }


CLOSE_KW = re.compile(r"(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)")
PAREN_ISSUE = re.compile(r"\(#(\d+)\)")


def neutralize_autoclose(pr_num: int) -> None:
    p = pull(pr_num) or {}
    title = p.get("title") or ""
    body = p.get("body") or ""
    new_title = PAREN_ISSUE.sub(r"(issue \1)", CLOSE_KW.sub(r"refs #\1", title))
    new_body = CLOSE_KW.sub(r"refs #\1", body)
    payload = {}
    if new_title != title:
        payload["title"] = new_title
    if new_body != body:
        payload["body"] = new_body
    if not payload:
        return
    subprocess.run(
        ["gh", "api", "-X", "PATCH", f"repos/{REPO}/pulls/{pr_num}", "--input", "-"],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
    )


def try_merge(info: dict) -> str | None:
    # Sem VEREDITO: APROVO do Joaquim no HEAD não mergeia. Pulso não fecha issue.
    return None
    if info.get("draft") or info["author"] in HUMAN_AUTHORS:
        return None
    state = (info.get("mergeable_state") or "").lower()
    if state in {"dirty", "unknown"}:
        p = pull(info["n"])
        state = ((p or {}).get("mergeable_state") or "").lower()
        if state == "dirty":
            return None
    neutralize_autoclose(info["n"])
    args = [
        "pr",
        "merge",
        str(info["n"]),
        "-R",
        REPO,
        "--squash",
        "--delete-branch",
        "--admin",
    ]
    code, _ = gh_ok(args)
    if code != 0:
        return None
    p = pull(info["n"])
    if not (p and p.get("merged")):
        return None
    return f"mergeei PR {info['n']}"


def mark_ready(n: int) -> bool:
    code, _ = gh_ok(["pr", "ready", str(n), "-R", REPO])
    return code == 0


def runner_snapshot() -> tuple[int, int]:
    data = gh_api("orgs/WetrackWise/actions/runners")
    online = 0
    idle = 0
    for r in data.get("runners") or []:
        if r.get("status") != "online":
            continue
        online += 1
        if not r.get("busy"):
            idle += 1
    return online, idle


def fmt_eta(minutes: float) -> str:
    minutes = int(max(LOOKAHEAD_MIN, round(minutes)))
    hours, mins = divmod(minutes, 60)
    if hours:
        return f"{hours}h{mins:02d}min"
    return f"{mins}min"


def main() -> int:
    state = load_state()
    if state.get("done"):
        return 0

    queued = list_runs("queued")
    inp = list_runs("in_progress")
    heavy_live = [
        r
        for r in inp + queued
        if r.get("name") in HEAVY and not is_deploy(r.get("name") or "")
    ]
    occupying = [r for r in heavy_live if r.get("status") == "in_progress"]
    waiting = [r for r in heavy_live if r.get("status") == "queued"]
    live_prs = []
    for r in occupying + waiting:
        live_prs.extend(pr_nums(r))
    live_prs = list(dict.fromkeys(live_prs))

    online, idle = runner_snapshot()
    slots = online or TARGET_RUNNERS

    known_done = set(state.get("done_prs") or [])
    actions = []
    merged = []
    readied = []
    pending: list[dict] = []
    remaining = 0
    for n in SEQUENCE:
        if n in known_done:
            continue
        if n in live_prs:
            remaining += 1
            continue
        info = inspect_pr(n)
        if info is None:
            known_done.add(n)
            continue
        if info["done"]:
            msg = try_merge(info)
            if msg:
                merged.append(msg)
                known_done.add(n)
                continue
            remaining += 1
            continue
        remaining += 1
        merge_state = (info.get("mergeable_state") or "").lower()
        qg_conc = ((info.get("qg") or {}).get("conclusion") or "").lower()
        if merge_state == "dirty" or qg_conc == "failure":
            continue
        if len(pending) < 6:
            pending.append(info)

    cancelled_left = [
        n for n in (CFG.get("cancelled_first") or []) if n not in known_done
    ]
    if not cancelled_left:
        for n in SEQUENCE:
            if n in known_done or n in live_prs:
                continue
            p = pull(n)
            if not p or p.get("state") != "open":
                known_done.add(n)
                continue
            if p.get("draft"):
                if mark_ready(n):
                    readied.append(n)
                break

    if not pending and not occupying and not cancelled_left:
        save_state({**state, "done": True, "done_prs": sorted(known_done)})
        print(
            "Fila drenada: quality-gate e gitleaks da sequência estão verdes ou já mergeados."
        )
        return 0

    waves = max(1, (remaining + max(1, min(slots, MAX_LIVE_QG)) - 1) // max(1, min(slots, MAX_LIVE_QG)))
    occupying_left = sum(remaining_minutes(r) for r in occupying) / max(1, len(occupying) or 1)
    if occupying:
        queue_eta = occupying_left + max(0, remaining - len(occupying)) / max(1, min(slots, MAX_LIVE_QG)) * AVG_QG_MIN
    else:
        queue_eta = remaining / max(1, min(slots, MAX_LIVE_QG)) * AVG_QG_MIN
    queue_eta = max(LOOKAHEAD_MIN + 1, queue_eta)

    occupying_prs: set[int] = set()
    for r in occupying:
        occupying_prs.update(pr_nums(r))
    allowed: set[int] = set(occupying_prs)
    for n in live_prs:
        if n in occupying_prs:
            allowed.add(n)
            continue
        if n in SEQUENCE:
            allowed.add(n)
    used_lanes: set[str] = set()
    for info in pending:
        if info["n"] in allowed:
            used_lanes.add(lane_of(info.get("title") or ""))
    for info in pending:
        if len(allowed) >= MAX_LIVE_QG:
            break
        ln = lane_of(info.get("title") or "")
        alts = [p for p in pending if p["n"] not in allowed and lane_of(p.get("title") or "") not in used_lanes]
        if ln in used_lanes and alts:
            continue
        allowed.add(info["n"])
        used_lanes.add(ln)
    if idle or occupying_left < LOOKAHEAD_MIN or not waiting:
        for info in pending:
            if len(allowed) >= MAX_LIVE_QG:
                break
            allowed.add(info["n"])

    actions = []
    for r in waiting:
        nums = pr_nums(r)
        if set(nums) & occupying_prs:
            continue
        if nums and set(nums) <= allowed:
            continue
        if cancel_run(r["id"]):
            actions.append(f"cancelei quality-gate fora de ordem {r['id']} PR {nums or '?'}")

    sidecar_queued = [
        r for r in queued if r.get("name") in SIDECAR
    ]
    for r in sidecar_queued:
        nums = pr_nums(r)
        if set(nums) & occupying_prs:
            continue
        if nums and set(nums) <= allowed:
            continue
        if cancel_run(r["id"]):
            actions.append(f"cancelei {r.get('name')} {r['id']} PR {nums or '?'}")

    last = state.get("last_rerun") or {}
    live_qg_count = len({r["id"] for r in occupying + waiting})
    need_start = idle > 0 or live_qg_count < min(slots, MAX_LIVE_QG) or (
        occupying and occupying_left < LOOKAHEAD_MIN and live_qg_count < MAX_LIVE_QG
    )

    started = []
    if need_start:
        for info in pending:
            if info["n"] not in allowed and len(allowed) >= MAX_LIVE_QG:
                continue
            qg, gl = info["qg"], info["gl"]
            if qg and still_live(qg):
                allowed.add(info["n"])
                continue
            target = None
            kind = None
            if not conclusion_ok(qg) and needs_rerun(qg):
                target, kind = qg, "quality-gate"
            elif conclusion_ok(qg) and not conclusion_ok(gl) and needs_rerun(gl):
                target, kind = gl, "gitleaks"
            if not target:
                continue
            if last.get("id") == target["id"] and last.get("n") == info["n"]:
                continue
            if rerun_run(target["id"]):
                started.append(f"PR {info['n']} {kind} {target['id']}")
                last = {"id": target["id"], "n": info["n"], "kind": kind}
                allowed.add(info["n"])
                live_qg_count += 1
                if idle <= 0 and live_qg_count >= min(slots, MAX_LIVE_QG):
                    if occupying_left >= LOOKAHEAD_MIN:
                        break
                if live_qg_count >= MAX_LIVE_QG and occupying_left >= LOOKAHEAD_MIN:
                    break

    save_state(
        {
            "occupying": [pr_nums(r) for r in occupying],
            "allowed": sorted(allowed),
            "remaining": remaining,
            "eta_min": int(queue_eta),
            "last_rerun": last,
            "idle": idle,
            "done_prs": sorted(known_done),
        }
    )

    if not actions and not started and not merged and not readied:
        return 0

    bits = [
        f"Previsão da fila {fmt_eta(queue_eta)} com {slots} runners e {remaining} PRs ainda sem gate verde."
    ]
    if idle:
        bits.append(f"{idle} runner ocioso — disparo na hora.")
    if started:
        bits.append("Re-run: " + "; ".join(started) + ".")
    if merged:
        bits.append(" ".join(merged) + ".")
    if readied:
        bits.append("Ready: " + ", ".join(f"#{n}" for n in readied) + ".")
    if actions:
        bits.append("; ".join(actions) + ".")
    print(" ".join(bits))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        raise SystemExit(1)
