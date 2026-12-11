#!/usr/bin/env python3
"""Midea daily 24h productivity report. No secrets in stdout. Slack mrkdwn."""
from __future__ import annotations

import base64
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

BRT = timezone(timedelta(hours=-3))
REPO = "WetrackWise/wetrackwise"
ENG = "C0C8G63QQPK"
ARTHUR = "U0C7Z3B96GP"
MIDEA = "U0C9J5N084Q"
BRIZOLLA = "U0C8Q4UUCTC"
VIN_DM = "D0C8TEP8H6G"
MIDEA_HOME = Path("/Users/viniciushugenthobler/.hermes/profiles/midea")
HERMES_BIN = "/Users/viniciushugenthobler/.hermes/hermes-agent/.hermes/bin/hermes"
DRY = os.environ.get("MIDEA_REPORT_DRY_RUN") == "1"


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def now_brt() -> datetime:
    return datetime.now(BRT)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M")


def ago(ts: datetime | None, now: datetime) -> str:
    if ts is None:
        return "—"
    sec = int((now - ts).total_seconds())
    if sec < 0:
        return "agora"
    if sec < 90:
        return f"{sec}s"
    if sec < 3600:
        return f"{sec // 60}min"
    if sec < 86400:
        return f"{sec // 3600}h{(sec % 3600) // 60:02d}"
    return f"{sec // 86400}d"


def run(cmd: list[str], timeout: int = 45) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        out = (p.stdout or "") + (("\n" + p.stderr) if p.returncode and p.stderr else "")
        return p.returncode, out
    except Exception as e:
        return 1, f"{type(e).__name__}: {e}"


def slack_api(token: str, method: str, **params) -> dict:
    data = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}).encode()
    req = urllib.request.Request(
        f"https://slack.com/api/{method}",
        data=data,
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode())


def codex_probe() -> dict:
    """Counts only. Never return tokens."""
    info = {"login": "?", "tasks": None, "envs": None, "envs_repo": None, "used_percent": None}
    code, text = run(["codex", "login", "status"], timeout=20)
    info["login"] = "chatgpt" if code == 0 and "ChatGPT" in text else "falhou"
    code, text = run(["codex", "cloud", "list", "--json"], timeout=30)
    if code == 0:
        try:
            data = json.loads(text)
            tasks = data.get("tasks") if isinstance(data, dict) else None
            if isinstance(tasks, list):
                info["tasks"] = len(tasks)
        except Exception:
            pass
    try:
        auth = json.loads(Path.home().joinpath(".codex/auth.json").read_text())
        tokens = auth.get("tokens") or {}
        access = tokens.get("access_token") or ""
        id_token = tokens.get("id_token") or ""
        account_id = None
        tok = id_token or access
        if tok.count(".") >= 2:
            part = tok.split(".")[1]
            part += "=" * (-len(part) % 4)
            claim = json.loads(base64.urlsafe_b64decode(part)).get("https://api.openai.com/auth") or {}
            if isinstance(claim, dict):
                account_id = claim.get("chatgpt_account_id")
        bearer = access or id_token
        if not bearer or not account_id:
            return info
        headers = {
            "Authorization": f"Bearer {bearer}",
            "ChatGPT-Account-Id": account_id,
            "Accept": "application/json",
        }

        def get(url: str):
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode())

        global_envs = get("https://chatgpt.com/backend-api/wham/environments")
        repo_envs = get(
            "https://chatgpt.com/backend-api/wham/environments/by-repo/github/WetrackWise/wetrackwise"
        )
        usage = get("https://chatgpt.com/backend-api/wham/usage")
        if isinstance(global_envs, list):
            info["envs"] = len(global_envs)
        if isinstance(repo_envs, list):
            info["envs_repo"] = len(repo_envs)
        if isinstance(usage, dict):
            info["used_percent"] = (
                (usage.get("rate_limit") or {}).get("primary_window") or {}
            ).get("used_percent")
    except Exception:
        pass
    return info


def cursor_agents(key: str) -> list[dict]:
    req = urllib.request.Request("https://api.cursor.com/v1/agents")
    req.add_header("Authorization", "Basic " + base64.b64encode(key.encode() + b":").decode())
    with urllib.request.urlopen(req, timeout=25) as r:
        data = json.loads(r.read().decode())
    items = data.get("items") or data.get("agents") or []
    return items if isinstance(items, list) else []


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(BRT)
    except Exception:
        return None


def classify(pr: dict) -> str:
    login = ((pr.get("author") or {}).get("login") or "").lower()
    branch = pr.get("headRefName") or ""
    title = pr.get("title") or ""
    if login == "leobrizolladev":
        return "Brizolla"
    if branch.startswith("cursor/") or "cursor/midea-" in branch:
        return "Cursor Cloud"
    if branch.startswith("codex/"):
        return "Codex Cloud"
    if branch.startswith("vh/") or branch.startswith("cursor/"):
        return "Cursor/vh"
    if "Refs #" in title or "Related to" in title:
        return "Cursor/vh"
    return "outros/" + (login or "?")


def bullets(items: list[str], cap: int = 6) -> str:
    if not items:
        return "• nenhum"
    extra = len(items) - cap
    lines = [f"• {x}" for x in items[:cap]]
    if extra > 0:
        lines.append(f"• +{extra} mais")
    return "\n".join(lines)


def main() -> int:
    now = now_brt()
    since = now - timedelta(hours=24)
    since_unix = since.timestamp()
    env = load_env(MIDEA_HOME / ".env")
    token = env.get("SLACK_BOT_TOKEN") or ""
    errors: list[str] = []

    # --- GitHub PRs ---
    search = f"updated:>={since.astimezone(timezone.utc).strftime('%Y-%m-%d')}"
    code, out = run(
        [
            "gh",
            "pr",
            "list",
            "--repo",
            REPO,
            "--state",
            "all",
            "--search",
            search,
            "--limit",
            "80",
            "--json",
            "number,title,author,state,createdAt,updatedAt,mergedAt,url,headRefName",
        ]
    )
    prs = []
    if code == 0:
        try:
            prs = json.loads(out)
        except Exception as e:
            errors.append(f"gh json: {e}")
    else:
        errors.append("gh pr list falhou")

    in_window = []
    for pr in prs:
        created = parse_iso(pr.get("createdAt"))
        updated = parse_iso(pr.get("updatedAt"))
        merged = parse_iso(pr.get("mergedAt"))
        touch = max([t for t in (created, updated, merged) if t], default=None)
        if touch and touch >= since:
            pr["_created"] = created
            pr["_updated"] = updated
            pr["_merged"] = merged
            in_window.append(pr)

    # Legado owner:arthur-codex (bot fora; Midea Codex Cloud)
    code, out = run(
        [
            "gh",
            "issue",
            "list",
            "--repo",
            REPO,
            "--search",
            "is:open label:owner:arthur-codex",
            "--limit",
            "30",
            "--json",
            "number,title,updatedAt",
        ]
    )
    legado_codex_issues = []
    if code == 0:
        try:
            legado_codex_issues = json.loads(out)
        except Exception:
            errors.append("gh issues json")
    else:
        errors.append("gh issues falhou")

    # --- Slack engineering ---
    slack_codex_bot: list[tuple[datetime, str]] = []  # legado; não é executor
    slack_midea: list[tuple[datetime, str]] = []
    slack_midea_arthur = 0  # deve ficar 0
    if token.startswith("xoxb-"):
        try:
            msgs = []
            cursor = None
            while True:
                params = {"channel": ENG, "oldest": str(since_unix), "limit": "200"}
                if cursor:
                    params["cursor"] = cursor
                res = slack_api(token, "conversations.history", **params)
                if not res.get("ok"):
                    errors.append(f"slack history: {res.get('error')}")
                    break
                msgs.extend(res.get("messages") or [])
                cursor = (res.get("response_metadata") or {}).get("next_cursor")
                if not cursor:
                    break
            seen = set()
            to_scan = list(msgs)
            for m in msgs:
                rc = int(m.get("reply_count") or 0)
                if rc > 0 and m.get("ts"):
                    try:
                        th = slack_api(token, "conversations.replies", channel=ENG, ts=m["ts"], limit="80")
                        if th.get("ok"):
                            to_scan.extend(th.get("messages") or [])
                    except Exception:
                        pass
            for m in to_scan:
                ts_s = m.get("ts")
                if not ts_s or ts_s in seen:
                    continue
                seen.add(ts_s)
                ts = datetime.fromtimestamp(float(ts_s), BRT)
                if ts < since:
                    continue
                uid = m.get("user") or ""
                text = (m.get("text") or "").replace("\n", " ")
                if uid == ARTHUR:
                    slack_codex_bot.append((ts, text[:140]))
                if uid == MIDEA:
                    slack_midea.append((ts, text[:140]))
                    if ARTHUR in (m.get("text") or ""):
                        slack_midea_arthur += 1
        except Exception as e:
            errors.append(f"slack: {type(e).__name__}")
    else:
        errors.append("sem SLACK_BOT_TOKEN midea")

    last_arthur = max((t for t, _ in slack_codex_bot), default=None)
    last_midea = max((t for t, _ in slack_midea), default=None)

    # --- Cursor ---
    cursor_rows = []
    for i in (1, 2, 3):
        key = env.get(f"CURSOR_API_KEY_{i}")
        if not key:
            cursor_rows.append((i, "sem key", []))
            continue
        try:
            agents = cursor_agents(key)
            recent = []
            for a in agents:
                upd = parse_iso(a.get("updatedAt") or a.get("updated_at"))
                cre = parse_iso(a.get("createdAt") or a.get("created_at"))
                touch = max([t for t in (upd, cre) if t], default=None)
                st = (a.get("status") or a.get("state") or "").upper()
                name = (a.get("name") or "")
                if cre and cre >= since:
                    recent.append(a)
                elif st == "ACTIVE":
                    recent.append(a)
                elif touch and touch >= since and "Midea" in name:
                    recent.append(a)
            cursor_rows.append((i, "ok", recent))
        except Exception as e:
            cursor_rows.append((i, f"erro {type(e).__name__}", []))

    arthur_nums = set()
    for _, text in slack_codex_bot:
        for part in text.replace("<", " ").replace(">", " ").split():
            if "pull/" in part:
                try:
                    n = int(part.split("pull/")[-1].split("|")[0].strip("/"))
                    arthur_nums.add(n)
                except Exception:
                    pass
    by_tool: dict[str, list[dict]] = defaultdict(list)
    for pr in in_window:
        tool = classify(pr)
        if pr["number"] in arthur_nums and tool != "Brizolla":
            tool = "Codex Cloud"
        pr["_tool"] = tool
        by_tool[tool].append(pr)

    def summarize(tool: str) -> tuple[int, int, int, list[str]]:
        rows = by_tool.get(tool, [])
        opened = [p for p in rows if p.get("_created") and p["_created"] >= since]
        merged = [p for p in rows if p.get("state") == "MERGED" and p.get("_merged") and p["_merged"] >= since]
        open_now = [p for p in rows if p.get("state") == "OPEN"]
        lines = []
        for p in merged[:4]:
            lines.append(f"MERGED #{p['number']} {p['title'][:70]}")
        for p in opened[:4]:
            if p.get("state") != "MERGED":
                lines.append(f"{p['state']} #{p['number']} {p['title'][:70]}")
        return len(opened), len(merged), len(open_now), lines

    tools_order = ["Codex Cloud", "Cursor Cloud", "Cursor/vh", "Brizolla"]
    blocks = []
    blocks.append(f"*Produtividade 24h*  {iso(since)} → {iso(now)} BRT")
    blocks.append("Fonte: GitHub + Slack #engineering + Cursor API. Sem chute de token $.")

    o, m, op, lines = summarize("Codex Cloud")
    codex_counts = (o, m, op)
    probe = codex_probe()
    no_env = probe["envs"] == 0 and probe["envs_repo"] == 0
    legado_txt = ", ".join(f"#{i['number']}" for i in legado_codex_issues[:8]) or "nenhuma"
    if len(legado_codex_issues) > 8:
        legado_txt += f" (+{len(legado_codex_issues) - 8})"
    cota = probe["used_percent"]
    cota_txt = f"{cota}%" if cota is not None else "—"
    if no_env:
        verdict_a = "parado — WHAM environments 0. Login não basta, sem env não exec"
    elif o + m:
        verdict_a = "avançou"
    else:
        verdict_a = "sem PR Codex na janela"
    blocks.append(
        "*Codex Cloud* (Midea dispara neste Mac)\n"
        f"• PRs `codex/*` 24h: abriu {o} · mergeou {m} · open tocados {op}\n"
        f"• Agora: login {probe['login']} · tasks {probe['tasks'] if probe['tasks'] is not None else '—'} · "
        f"envs {probe['envs'] if probe['envs'] is not None else '—'} · "
        f"envs repo {probe['envs_repo'] if probe['envs_repo'] is not None else '—'} · cota {cota_txt}\n"
        f"• Label legado `owner:arthur-codex` ainda open: {len(legado_codex_issues)} ({legado_txt})\n"
        f"{bullets(lines)}\n"
        f"• Veredito: {verdict_a}. Bot Arthur fora, não cobrar Slack"
    )

    # Cursor
    o, m, op, lines = summarize("Cursor Cloud")
    cursor_counts = (o, m, op)
    o2, m2, op2, lines2 = summarize("Cursor/vh")
    vh_counts = (o2, m2, op2)
    active = 0
    idle_recent = 0
    cursor_lines = []
    keys_ok = 0
    for i, status, recent in cursor_rows:
        if status == "sem key":
            cursor_lines.append(f"KEY_{i}: ausente")
            continue
        if status != "ok":
            cursor_lines.append(f"KEY_{i}: {status}")
            continue
        keys_ok += 1
        for a in recent:
            st = (a.get("status") or a.get("state") or "?").upper()
            if st == "ACTIVE":
                active += 1
            else:
                idle_recent += 1
            name = (a.get("name") or a.get("title") or a.get("id") or "")[:60]
            cursor_lines.append(f"{st} {name}")
    verdict_c = "ok" if (m + m2 + o + o2 + active) else "ocioso/sem entrega na janela"
    if active and (m + m2 + o + o2) == 0:
        verdict_c = "sessões ativas ainda sem PR — vigiar cota"
    blocks.append(
        "*Cursor Cloud*\n"
        f"• Keys: {keys_ok}/3 · ACTIVE agora {active} · IDLE tocados 24h {idle_recent}\n"
        f"• PRs `cursor/*`: abriu {o} · mergeou {m} · open {op}\n"
        f"• PRs `vh/*` (Midea/Cursor no GitHub do Vinícius): abriu {o2} · mergeou {m2} · open {op2}\n"
        f"{bullets(cursor_lines + lines + lines2, 8)}\n"
        f"• Veredito: {verdict_c}"
    )

    o, m, op, lines = summarize("Brizolla")
    briz_counts = (o, m, op)
    blocks.append(
        f"*Brizolla*\n"
        f"• PRs 24h: abriu {o} · mergeou {m} · open tocados {op}\n"
        f"{bullets(lines)}\n"
        f"• Veredito: {'avançou' if o + m else 'sem PR na janela'}"
    )

    midea_txt = (
        f"*Midea (coord, não coda)*\n"
        f"• Slack #engineering: {len(slack_midea)} posts | ping Arthur (deve 0): {slack_midea_arthur}\n"
        f"• última msg {iso(last_midea) if last_midea else '—'} ({ago(last_midea, now)})\n"
        f"• Codex Cloud: Midea dispara neste Mac. Arthur fora.\n"
        f"• Veredito: {'ERRO pingou Arthur' if slack_midea_arthur else 'coord ok'}"
    )
    blocks.append(midea_txt)

    others = [t for t in by_tool if t not in tools_order]
    if others:
        bits = []
        for t in others:
            o, m, op, _ = summarize(t)
            bits.append(f"{t}: abriu {o} mergeou {m}")
        blocks.append("*Outros*\n" + bullets(bits))

    # Decisão real só. Ping no Arthur já está no bloco Midea — não é escolha de ferramenta.
    decidir = []
    if no_env:
        decidir.append(
            "Codex parado: criar ambiente no ChatGPT (org WetrackWise, repo wetrackwise). Sem id na lista WHAM eu não exec"
        )
    if any(st == "sem key" for _, st, _ in cursor_rows[1:]):
        decidir.append("CURSOR_API_KEY_2/_3 ausentes — fatias B/C não lançam")
    if decidir:
        blocks.append("*Para decidir*\n" + bullets(decidir, 5))

    co, cm, cop = codex_counts
    cuo, cum, cuop = cursor_counts
    vho, vhm, vhop = vh_counts
    bo, bm, bop = briz_counts
    other_bits = []
    for t in others:
        oo, om, _, _ = summarize(t)
        other_bits.append(f"{t} abriu {oo} mergeou {om}")
    outros_txt = " · ".join(other_bits) if other_bits else "0"
    blocks.append(
        "*Resumo*\n"
        f"• Codex: abriu {co} · mergeou {cm} · open {cop} · tasks {probe['tasks'] if probe['tasks'] is not None else '—'} · envs {probe['envs'] if probe['envs'] is not None else '—'} · cota {cota_txt}\n"
        f"• Cursor: keys {keys_ok}/3 · active {active} · idle 24h {idle_recent} · cursor/* abriu {cuo} mergeou {cum} open {cuop} · vh/* abriu {vho} mergeou {vhm} open {vhop}\n"
        f"• Brizolla: abriu {bo} · mergeou {bm} · open {bop}\n"
        f"• Midea: posts {len(slack_midea)} · ping Arthur {slack_midea_arthur}\n"
        f"• Outros: {outros_txt}\n"
        f"• Legado owner:arthur-codex open: {len(legado_codex_issues)}"
    )

    if errors:
        blocks.append("*Falhas da coleta*\n" + bullets(errors, 6))

    report = "\n\n".join(blocks)
    print(report)

    if DRY:
        print("\n[DRY_RUN] não enviei DM")
        return 0

    envp = os.environ.copy()
    envp["HERMES_HOME"] = str(MIDEA_HOME)
    scratch = Path("/Users/viniciushugenthobler/.hermes/cache/scratch")
    scratch.mkdir(parents=True, exist_ok=True)
    fpath = scratch / f"midea-produtividade-{now.strftime('%Y%m%d')}.md"
    fpath.write_text(report + "\n", encoding="utf-8")
    try:
        p = subprocess.run(
            [HERMES_BIN, "send", "--json", "--to", f"slack:{VIN_DM}", "--file", str(fpath)],
            capture_output=True,
            text=True,
            timeout=40,
            env=envp,
        )
        if p.returncode != 0:
            print(f"\nSEND_FAIL exit={p.returncode}")
            return 1
        # don't dump json (may contain urls only — ok)
        print("\nSEND_OK")
        return 0
    except Exception as e:
        print(f"\nSEND_FAIL {type(e).__name__}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
