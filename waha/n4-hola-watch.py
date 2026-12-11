#!/usr/bin/env python3
"""N4 …5863: vigia inbound só-leitura até state.until. Stdout só inbound ou «0 inbound». Zero send/restart."""
from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
LAST4 = "5863"
SESSION = "5551981895863"
SSH_HOST = "deploy@100.120.150.41"
SSH_KEY = Path.home() / ".ssh/papozz_mini"
STATE = Path.home() / ".hermes/profiles/waha/w4b/n4-hola-watch-state.json"
MENTION = "<@U0CJLLXKMG8>"
WINDOW = timedelta(minutes=30)


def silent() -> None:
    return


def now_brt() -> datetime:
    return datetime.now(TZ)


def fmt_hora(dt: datetime | None = None) -> str:
    return (dt or now_brt()).strftime("%H:%M")


def load_state() -> dict:
    if not STATE.is_file():
        return {}
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_state(data: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, STATE)
    os.chmod(STATE, 0o600)


def ssh(remote: str, timeout: int = 28) -> subprocess.CompletedProcess[str]:
    cmd = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=12",
        "-i",
        str(SSH_KEY),
        SSH_HOST,
        remote,
    ]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def curl_api(path: str) -> object | None:
    remote = (
        "docker exec -i waha sh -c "
        "'curl -sS -g --max-time 18 -H \"X-Api-Key: $WAHA_API_KEY\" "
        f"\"http://127.0.0.1:3000{path}\"'"
    )
    try:
        p = ssh(remote)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if p.returncode != 0:
        return None
    raw = (p.stdout or "").strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def parse_json_line(line: str) -> dict | None:
    i = line.find("{")
    if i < 0:
        return None
    try:
        obj = json.loads(line[i:])
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def ts_to_dt(v) -> datetime | None:
    if v is None:
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    if n > 10**12:
        n = n / 1000
    try:
        return datetime.fromtimestamp(n, TZ)
    except (OSError, OverflowError, ValueError):
        return None


def webhook_message_posts(since_utc: str) -> list[dict]:
    remote = f"docker logs waha --since '{since_utc}' --timestamps 2>&1"
    try:
        p = ssh(remote, timeout=40)
    except (subprocess.TimeoutExpired, OSError):
        return []
    out = []
    for line in (p.stdout or "").splitlines():
        if "WebhookSender" not in line and '"plugin"' not in line:
            continue
        j = parse_json_line(line)
        if not j:
            continue
        if str(j.get("session") or j.get("name") or "") != SESSION:
            continue
        if j.get("event") != "message":
            continue
        msg = str(j.get("msg") or "")
        m = re.search(r"status code: (\d+)", msg)
        failed = re.search(r"status code: (\d+)", msg) if "failed" in msg.lower() else None
        code = m.group(1) if m else None
        if "failed" in msg.lower() and failed:
            code = failed.group(1)
        out.append(
            {
                "id": str(j.get("id") or ""),
                "time": ts_to_dt(j.get("time")),
                "msg": msg,
                "code": code,
                "failed": "failed" in msg.lower(),
            }
        )
    return out


def inbound_in_window(start: datetime) -> list[dict] | None:
    chats = curl_api(
        f"/api/{SESSION}/chats?limit=20&sortBy=conversationTimestamp&sortOrder=desc"
    )
    if not isinstance(chats, list):
        return None
    start_ts = int(start.timestamp())
    found = []
    for chat in chats:
        if not isinstance(chat, dict):
            continue
        cid = str(chat.get("id") or "")
        if not cid.endswith("@c.us"):
            continue
        conv = chat.get("conversationTimestamp")
        try:
            conv_i = int(conv)
        except (TypeError, ValueError):
            continue
        if conv_i > 10**12:
            conv_i = int(conv_i / 1000)
        if conv_i < start_ts - 5:
            continue
        enc = urllib.parse.quote(cid, safe="")
        msgs = curl_api(f"/api/{SESSION}/chats/{enc}/messages?limit=8")
        if not isinstance(msgs, list):
            continue
        last4 = cid.split("@")[0][-4:]
        for m in msgs:
            if not isinstance(m, dict):
                continue
            if m.get("fromMe") is not False:
                continue
            dt = ts_to_dt(m.get("timestamp"))
            if dt is None or dt < start - timedelta(seconds=5):
                continue
            found.append({"last4": last4, "time": dt, "source": m.get("source")})
    found.sort(key=lambda x: x["time"] or start)
    return found


def best_hook_status(hooks: list[dict]) -> str:
    if not hooks:
        return "sem POST"
    # prefer a completed status code over «Sending POST»
    with_code = [h for h in hooks if h.get("code")]
    if not with_code:
        return "POST enviado, sem código"
    # last by time
    with_code.sort(key=lambda h: h["time"] or now_brt())
    last = with_code[-1]
    fails = [h for h in with_code if h.get("failed")]
    oks = [h for h in with_code if not h.get("failed")]
    if oks:
        last_ok = oks[-1]
        return last_ok["code"]
    return last["code"]


def main() -> int:
    st = load_state()
    if st.get("posted"):
        silent()
        return 0
    start_s = st.get("start")
    if not start_s:
        silent()
        return 0
    start = datetime.fromisoformat(start_s)
    if start.tzinfo is None:
        start = start.replace(tzinfo=TZ)
    now = now_brt()
    since_utc = start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    inbound = inbound_in_window(start)
    hooks = webhook_message_posts(since_utc)

    if inbound:
        hit = inbound[0]
        status = best_hook_status(hooks)
        hora = hit["time"].strftime("%H:%M:%S") if hit["time"] else fmt_hora(now)
        print(
            f"{MENTION} N4 …{LAST4} inbound {hora} BRT · webhook Papozz {status} · remetente …{hit['last4']}"
        )
        st["posted"] = True
        st["kind"] = "inbound"
        st["posted_at"] = now.isoformat()
        save_state(st)
        return 0

    until_s = st.get("until")
    until = datetime.fromisoformat(until_s) if until_s else start + WINDOW
    if until.tzinfo is None:
        until = until.replace(tzinfo=TZ)
    if now >= until:
        if inbound is None:
            print(f"{MENTION} Erro: N4 GET chats falhou, sem 0 inbound {fmt_hora(now)} BRT")
            st["posted"] = True
            st["kind"] = "error"
            st["posted_at"] = now.isoformat()
            save_state(st)
            return 0
        print(f"{MENTION} 0 inbound {fmt_hora(now)} BRT")
        st["posted"] = True
        st["kind"] = "zero"
        st["posted_at"] = now.isoformat()
        save_state(st)
        return 0

    silent()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        silent()
        raise SystemExit(0)
