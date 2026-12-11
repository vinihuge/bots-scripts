#!/usr/bin/env python3
"""Snapshot da esteira WTW. Não imprime token, key nem webhook."""
import base64
import json
import os
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

VERDICT = re.compile(
    r"#(\d+)[^#\n]{0,60}?\b(APROVADO|NEGADO|REPROVADO|INCONCLUSIVO)\b",
    re.I,
)

TZ = ZoneInfo("America/Sao_Paulo")
HOME = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes/profiles/zeus"))
OUT = HOME / "esteira"
LEDGER = OUT / "ledger.jsonl"
LATEST = OUT / "latest.json"
MIDEA_ENV = Path.home() / ".hermes/profiles/midea/.env"
REVIEW = "C0C98PWPFB2"
NOW = datetime.now(TZ)


def load_env(path):
    env = {}
    if not path.exists():
        return env
    for line in path.read_text().splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k] = v.strip().strip('"').strip("'")
    return env


def slack(token, method, **params):
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(
        f"https://slack.com/api/{method}",
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode())


def gh_json(args):
    raw = subprocess.check_output(["gh", *args], text=True, timeout=40)
    return json.loads(raw)


def codex_env_state():
    """True só se a lista WHAM do repo devolver um id. Não imprime token."""
    auth_path = Path.home() / ".codex" / "auth.json"
    try:
        auth = json.loads(auth_path.read_text())
        tok = auth["tokens"]
        bearer = tok["access_token"]
        account = tok["account_id"]
    except Exception:
        return False, "no-auth"
    req = urllib.request.Request(
        "https://chatgpt.com/backend-api/wham/environments/by-repo/github/WetrackWise/wetrackwise",
        headers={
            "Authorization": f"Bearer {bearer}",
            "ChatGPT-Account-Id": account,
            "User-Agent": "codex-cli",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read().decode() or "[]")
        if isinstance(data, dict):
            data = data.get("environments") or data.get("items") or []
        return bool(data), "ok" if data else "empty"
    except Exception as e:
        return False, type(e).__name__


def cursor_busy(key):
    req = urllib.request.Request("https://api.cursor.com/v1/agents")
    req.add_header("Authorization", "Basic " + base64.b64encode(key.encode() + b":").decode())
    with urllib.request.urlopen(req, timeout=25) as r:
        data = json.loads(r.read().decode())
    items = data.get("agents") or data.get("items") or []
    if isinstance(items, dict):
        items = items.get("agents") or items.get("items") or []
    busy = []
    for a in items if isinstance(items, list) else []:
        st = (a.get("status") or a.get("state") or "").upper()
        if st in ("RUNNING", "ACTIVE", "CREATING", "PENDING"):
            name = (a.get("name") or a.get("title") or "")[:80]
            busy.append({"id": a.get("id"), "name": name, "status": st})
    return busy


ALFRED = "U0C8UT1QQJ0"
VERDICT_WORD = re.compile(r"\b(APROVADO|NEGADO|REPROVADO|INCONCLUSIVO)\b", re.I)


def verdicts_in_replies(messages):
    """Linha do Alfred. Issues antes do veredito na mesma linha. Não o pedido."""
    found = {}
    for mm in (messages or [])[1:]:
        if mm.get("user") != ALFRED:
            continue
        for line in (mm.get("text") or "").splitlines():
            word = VERDICT_WORD.search(line)
            if not word:
                continue
            verdict = word.group(1).lower()
            for n in re.findall(r"#(\d+)", line[: word.start()]):
                found[n] = verdict
    return found


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    snap = {
        "at": NOW.isoformat(timespec="minutes"),
        "slots": {},
        "open_issues": None,
        "s0_open": None,
        "s1_open": None,
        "merges_24h": [],
        "qa": {},
        "errors": [],
    }

    env = load_env(MIDEA_ENV)
    for i in (1, 2, 3):
        key = env.get(f"CURSOR_API_KEY_{i}")
        label = f"KEY_{i}"
        if not key:
            snap["slots"][label] = {"present": False, "busy": 0, "names": []}
            continue
        try:
            busy = cursor_busy(key)
            snap["slots"][label] = {
                "present": True,
                "busy": len(busy),
                "names": [b["name"] for b in busy],
            }
        except Exception as e:
            snap["slots"][label] = {"present": True, "busy": None, "names": []}
            snap["errors"].append(f"{label}:{type(e).__name__}")

    codex = shutil.which("codex") or ""
    for cand in (
        Path.home() / ".local/bin/codex",
        Path("/opt/homebrew/bin/codex"),
        Path("/usr/local/bin/codex"),
    ):
        if not codex and cand.exists():
            codex = str(cand)
    snap["slots"]["codex"] = {
        "cli": False,
        "bin": bool(codex),
        "env": "not_executor",
        "path": "found" if codex else "missing",
        "executor": False,
    }

    try:
        search = gh_json(["api", "search/issues?q=repo:WetrackWise/wetrackwise+is:issue+is:open&per_page=1"])
        snap["open_issues"] = search.get("total_count")
        since = (NOW - timedelta(hours=24)).date().isoformat()
        opened = gh_json([
            "api",
            f"search/issues?q=repo:WetrackWise/wetrackwise+is:issue+created:>={since}&per_page=1",
        ])
        closed = gh_json([
            "api",
            f"search/issues?q=repo:WetrackWise/wetrackwise+is:issue+is:closed+closed:>={since}&per_page=1",
        ])
        snap["opened_24h"] = opened.get("total_count")
        snap["closed_24h"] = closed.get("total_count")
    except Exception as e:
        snap["errors"].append(f"open:{type(e).__name__}")

    for label in ("S0", "S1"):
        try:
            issues = gh_json([
                "issue", "list", "--repo", "WetrackWise/wetrackwise",
                "--label", label, "--state", "open", "--limit", "30",
                "--json", "number,title",
            ])
            snap[f"{label.lower()}_open"] = len(issues)
            snap[f"{label.lower()}_ids"] = [i["number"] for i in issues[:12]]
        except Exception as e:
            snap["errors"].append(f"{label}:{type(e).__name__}")

    try:
        prs = gh_json([
            "pr", "list", "--repo", "WetrackWise/wetrackwise",
            "--state", "merged", "--limit", "40",
            "--json", "number,mergedAt,title",
        ])
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        merges = []
        for pr in prs:
            raw = pr.get("mergedAt") or ""
            if not raw:
                continue
            at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if at >= cutoff:
                merges.append({"n": pr["number"], "title": (pr.get("title") or "")[:70]})
        snap["merges_24h"] = merges
    except Exception as e:
        snap["errors"].append(f"merges:{type(e).__name__}")

    token = env.get("SLACK_BOT_TOKEN", "")
    qa = {
        "posts_x": 0,
        "posts_check": 0,
        "posts_eyes": 0,
        "pr_negado": 0,
        "pr_aprovado": 0,
        "pr_inconclusivo": 0,
        "grain": "thread",
        "x_sha": [],
    }
    if not token.startswith("xoxb-"):
        snap["errors"].append("qa:no-midea-token")
    else:
        try:
            hist = slack(token, "conversations.history", channel=REVIEW, limit=80)
            if not hist.get("ok"):
                snap["errors"].append("qa:" + str(hist.get("error")))
            else:
                week = NOW.timestamp() - 7 * 86400
                recent = []
                for m in hist.get("messages") or []:
                    ts = float(m.get("ts") or 0)
                    if ts < week:
                        continue
                    subtype = m.get("subtype") or ""
                    if subtype in ("channel_join", "channel_name", "channel_purpose"):
                        continue
                    names = {r.get("name") for r in (m.get("reactions") or [])}
                    if "x" in names:
                        qa["posts_x"] += 1
                        text = m.get("text") or ""
                        sha = ""
                        if "`" in text:
                            parts = text.split("`")
                            sha = parts[1][:12] if len(parts) > 1 else ""
                        qa["x_sha"].append(sha or m.get("ts"))
                    elif "white_check_mark" in names:
                        qa["posts_check"] += 1
                    elif "eyes" in names:
                        qa["posts_eyes"] += 1
                    recent.append(m["ts"])
                issues = {}
                for ts in recent[:30]:
                    rep = slack(token, "conversations.replies", channel=REVIEW, ts=ts, limit=40)
                    if not rep.get("ok"):
                        continue
                    issues.update(verdicts_in_replies(rep.get("messages")))
                for verdict in issues.values():
                    if verdict in ("negado", "reprovado"):
                        qa["pr_negado"] += 1
                    elif verdict == "aprovado":
                        qa["pr_aprovado"] += 1
                    elif verdict == "inconclusivo":
                        qa["pr_inconclusivo"] += 1
                qa["pr_ids_negado"] = [n for n, v in issues.items() if v in ("negado", "reprovado")][:12]
                qa["grain"] = "thread"
        except Exception as e:
            snap["errors"].append(f"qa:{type(e).__name__}")
    decided_pr = qa["pr_negado"] + qa["pr_aprovado"]
    # :x: no post mente. Taxa = NEGADO/(NEGADO+APROVADO) na thread. Inconclusivo fora.
    qa["rate"] = round(qa["pr_negado"] / decided_pr, 3) if decided_pr else None
    qa["rate_source"] = "thread"
    snap["qa"] = qa

    idle = [
        k for k, v in snap["slots"].items()
        if k.startswith("KEY_") and v.get("busy") == 0
    ]
    snap["idle_cursor"] = idle
    snap["hint"] = None
    if idle and ((snap.get("s0_open") or 0) + (snap.get("s1_open") or 0) > 0 or qa.get("pr_negado")):
        snap["hint"] = "fill_idle"
    elif not snap["merges_24h"] and NOW.hour >= 10:
        snap["hint"] = "no_delivery"
    elif not idle:
        snap["hint"] = "slots_full"

    LATEST.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
    with LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps(snap, ensure_ascii=False) + "\n")

    lines = [f"ESTEIRA {snap['at']}"]
    for label in ("KEY_1", "KEY_2", "KEY_3", "codex"):
        s = snap["slots"].get(label) or {}
        if label == "codex":
            lines.append(
                f"slot {label}: cli={s.get('cli')} bin={s.get('bin')} env={s.get('env')}"
            )
        else:
            names = ",".join(s.get("names") or []) or "-"
            lines.append(f"slot {label}: busy={s.get('busy')} {names}")
    lines.append(
        f"open={snap['open_issues']} opened_24h={snap.get('opened_24h')} "
        f"closed_24h={snap.get('closed_24h')} "
        f"s0={snap['s0_open']} s1={snap['s1_open']} "
        f"merges_24h={len(snap['merges_24h'])} "
        + " ".join(f"#{m['n']}" for m in snap["merges_24h"][:8])
    )
    lines.append(
        f"qa_7d grain={qa['grain']} source={qa.get('rate_source')} rate={qa['rate']} "
        f"posts_x={qa['posts_x']} posts_check={qa['posts_check']} posts_eyes={qa['posts_eyes']} "
        f"pr_negado={qa['pr_negado']} pr_aprovado={qa['pr_aprovado']} "
        f"negados={','.join('#'+n for n in qa.get('pr_ids_negado') or []) or '-'} "
        f"x={','.join(qa['x_sha'][:6]) or '-'}"
    )
    lines.append(f"idle={','.join(idle) or '-'} hint={snap['hint']}")
    if snap["errors"]:
        lines.append("errors=" + ",".join(snap["errors"]))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
