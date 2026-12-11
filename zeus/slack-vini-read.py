#!/usr/bin/env python3
"""Pull every Slack message Zeus can see. No reply. No token print.

Stdout stays empty so the no_agent cron stays quiet.
Raw text stays under $HERMES_HOME/slack-vini/ — not the vault.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
HOME = Path(os.environ.get("HERMES_HOME", "/Users/viniciushugenthobler/.hermes/profiles/zeus"))
DIR = HOME / "slack-vini"
STATE = DIR / "state.json"
LOG = DIR / "log.jsonl"
RECENT = DIR / "recent.md"
ENV = HOME / ".env"
MIDEA_ENV = Path.home() / ".hermes/profiles/midea/.env"
SKIP_SUBTYPES = {
    "channel_join",
    "channel_leave",
    "bot_add",
    "bot_remove",
    "channel_purpose",
    "channel_topic",
    "channel_name",
    "message_changed",
    "message_deleted",
}
READ_ONLY_NAMES = {
    "review-feature-in-prod",
    "critical-alerts",
    "feature-releases",
    "all-wetrackwise",
}
SKIP_NAMES = {"bug-report"}
SECRET = re.compile(
    r"(xox[baprs]-[A-Za-z0-9-]+|xapp-[A-Za-z0-9-]+|https://hooks\.slack\.com/\S+)"
)
MAX_THREADS = 40
RECENT_ROWS = 80


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key] = value.strip().strip("'").strip('"')
    return env


def api(token: str, method: str, params: dict | None = None) -> dict:
    data = urllib.parse.urlencode(params or {}).encode()
    req = urllib.request.Request(
        f"https://slack.com/api/{method}",
        data=data,
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.loads(resp.read().decode())
    if not body.get("ok"):
        raise RuntimeError(body.get("error") or method)
    return body


def conversations(token: str) -> list[dict]:
    found: list[dict] = []
    cursor = ""
    for _ in range(8):
        params = {
            "types": "public_channel,private_channel,mpim,im",
            "limit": "200",
            "exclude_archived": "true",
        }
        if cursor:
            params["cursor"] = cursor
        res = api(token, "users.conversations", params)
        found.extend(res.get("channels") or [])
        cursor = (res.get("response_metadata") or {}).get("next_cursor") or ""
        if not cursor:
            break
    return found


def label(ch: dict, names: dict[str, str]) -> str:
    name = ch.get("name")
    if name:
        return "#" + name
    if ch.get("is_im"):
        other = names.get(ch.get("user") or "", "")
        return f"DM {other}".strip()
    return "MPIM"


def history(token: str, channel: str, oldest: str) -> list[dict]:
    params = {"channel": channel, "limit": "50", "inclusive": "false"}
    if oldest:
        params["oldest"] = oldest
    return api(token, "conversations.history", params).get("messages") or []


def replies(token: str, channel: str, thread_ts: str, oldest: str) -> list[dict]:
    params = {
        "channel": channel,
        "ts": thread_ts,
        "limit": "40",
        "inclusive": "false",
    }
    if oldest:
        params["oldest"] = oldest
    return api(token, "conversations.replies", params).get("messages") or []


def redact(text: str) -> str:
    return SECRET.sub("[redacted]", text)


def who(msg: dict, names: dict[str, str]) -> str:
    uid = msg.get("user") or ""
    if uid and uid in names:
        return names[uid]
    profile = msg.get("bot_profile") or {}
    if isinstance(profile, dict) and profile.get("name"):
        return str(profile["name"])
    if msg.get("username"):
        return str(msg["username"])
    return uid or "bot"


def text_of(msg: dict) -> str:
    text = " ".join((msg.get("text") or "").split())
    if not text and msg.get("files"):
        text = "[arquivo]"
    return redact(text)[:500]


def keep(msg: dict) -> bool:
    if msg.get("subtype") in SKIP_SUBTYPES:
        return False
    return bool(text_of(msg))


def load_names(token: str, state: dict) -> dict[str, str]:
    cached = state.get("names") if isinstance(state.get("names"), dict) else {}
    refreshed = float(state.get("names_at") or 0)
    if cached and (datetime.now(TZ).timestamp() - refreshed) < 6 * 3600:
        return {str(k): str(v) for k, v in cached.items()}
    names = dict(cached)
    cursor = ""
    try:
        for _ in range(8):
            params = {"limit": "200"}
            if cursor:
                params["cursor"] = cursor
            res = api(token, "users.list", params)
            for member in res.get("members") or []:
                uid = member.get("id")
                if not uid:
                    continue
                profile = member.get("profile") or {}
                names[uid] = (
                    profile.get("display_name")
                    or profile.get("real_name")
                    or member.get("name")
                    or uid
                )
            cursor = (res.get("response_metadata") or {}).get("next_cursor") or ""
            if not cursor:
                break
        state["names"] = names
        state["names_at"] = datetime.now(TZ).timestamp()
    except RuntimeError:
        return names
    return names


def channel_cursors(state: dict) -> dict[str, str]:
    cursors = state.get("channels")
    if isinstance(cursors, dict):
        return {str(k): str(v) for k, v in cursors.items()}
    # Older state was a flat channel-id → ts map.
    flat = {}
    for key, value in state.items():
        if key in {"names", "names_at", "channels", "threads"}:
            continue
        if isinstance(value, str) and key.startswith(("C", "D", "G")):
            flat[key] = value
    return flat


def row(msg: dict, channel: str, names: dict[str, str]) -> dict | None:
    if not keep(msg):
        return None
    ts = msg.get("ts") or ""
    if not ts:
        return None
    thread_ts = msg.get("thread_ts") or ""
    item = {
        "ts": ts,
        "channel": channel,
        "user": who(msg, names),
        "text": text_of(msg),
    }
    if thread_ts and thread_ts != ts:
        item["thread"] = thread_ts
    return item


def ingest_one(token: str, ch: dict, state: dict, names: dict[str, str], queued: list) -> list[dict]:
    cursors = channel_cursors(state)
    cid = ch.get("id")
    if not cid:
        return []
    oldest = cursors.get(cid, "")
    try:
        msgs = history(token, cid, oldest)
    except RuntimeError:
        return []
    found = []
    newest = oldest
    threads = state.get("threads") if isinstance(state.get("threads"), dict) else {}
    for msg in msgs:
        ts = msg.get("ts") or ""
        if ts > newest:
            newest = ts
        item = row(msg, label(ch, names), names)
        if item:
            found.append(item)
        thread_ts = msg.get("thread_ts") or ts
        if thread_ts and int(msg.get("reply_count") or 0) > 0:
            queued.append((token, cid, thread_ts, str(threads.get(f"{cid}:{thread_ts}", ""))))
    if newest and newest != oldest:
        cursors[cid] = newest
        state["channels"] = cursors
    return found


def flush_threads(queued: list, channels: list[dict], state: dict, names: dict[str, str]) -> list[dict]:
    threads = state.get("threads") if isinstance(state.get("threads"), dict) else {}
    threads = {str(k): str(v) for k, v in threads.items()}
    found = []
    seen: set[tuple[str, str]] = set()
    fetches = 0
    for token, cid, thread_ts, cursor in queued:
        mark = (cid, thread_ts)
        if mark in seen or fetches >= MAX_THREADS:
            continue
        seen.add(mark)
        fetches += 1
        try:
            msgs = replies(token, cid, thread_ts, cursor)
        except RuntimeError:
            continue
        newest = cursor
        ch_name = next((label(ch, names) for ch in channels if ch.get("id") == cid), cid)
        for msg in msgs:
            ts = msg.get("ts") or ""
            if cursor and ts <= cursor:
                continue
            if ts > newest:
                newest = ts
            item = row(msg, ch_name, names)
            if item:
                found.append(item)
        if newest and newest != cursor:
            threads[f"{cid}:{thread_ts}"] = newest
    state["threads"] = threads
    return found


def read_only_channels(zeus_ids: set[str]) -> tuple[str, list[dict]]:
    token = load_env(MIDEA_ENV).get("SLACK_BOT_TOKEN", "")
    if not token.startswith("xoxb-"):
        return "", []
    extra = []
    try:
        for ch in conversations(token):
            name = ch.get("name") or ""
            cid = ch.get("id")
            if name in READ_ONLY_NAMES and cid and cid not in zeus_ids:
                extra.append(ch)
    except RuntimeError:
        return token, []
    return token, extra


def main() -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    state: dict = {}
    if STATE.exists():
        state = json.loads(STATE.read_text(encoding="utf-8"))
    token = load_env(ENV).get("SLACK_BOT_TOKEN", "")
    if not token.startswith("xoxb-"):
        raise SystemExit(1)
    names = load_names(token, state)
    mine = conversations(token)
    zeus_ids = {ch.get("id") for ch in mine if ch.get("id")}
    midea_token, extra = read_only_channels(zeus_ids)
    queued: list = []
    new_rows = []
    if "channels" not in state:
        state["channels"] = channel_cursors(state)
    for ch in mine:
        if (ch.get("name") or "") in SKIP_NAMES:
            continue
        new_rows.extend(ingest_one(token, ch, state, names, queued))
    if midea_token:
        for ch in extra:
            new_rows.extend(ingest_one(midea_token, ch, state, names, queued))
    threads = state.get("threads") if isinstance(state.get("threads"), dict) else {}
    known = sorted(threads.items(), key=lambda kv: kv[1], reverse=True)[:MAX_THREADS]
    for key, cursor in known:
        cid, _, thread_ts = key.partition(":")
        if not cid or not thread_ts:
            continue
        use = midea_token if cid not in zeus_ids and midea_token else token
        queued.append((use, cid, thread_ts, cursor))
    channels = mine + extra
    new_rows.extend(flush_threads(queued, channels, state, names))

    if new_rows:
        seen = set()
        with LOG.open("a", encoding="utf-8") as fh:
            for item in sorted(new_rows, key=lambda r: r["ts"]):
                key = (item["channel"], item["ts"], item["user"])
                if key in seen:
                    continue
                seen.add(key)
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")

    rows = []
    if LOG.exists():
        for line in LOG.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    rows = rows[-RECENT_ROWS:]
    lines = [
        "# Slack que o @zeus alcança — todas as pessoas",
        "",
        "Sem resposta automática. Free-response desligado.",
        "Canal em que o @zeus não está não chega por webhook. QA e alertas entram por leitura, sem postar. Sem #bug-report.",
        "",
    ]
    for item in reversed(rows):
        try:
            when = datetime.fromtimestamp(float(item["ts"]), TZ).strftime("%d/%m %H:%M")
        except (TypeError, ValueError):
            when = "?"
        lines.append(
            f"- {when} {item.get('channel', '?')} · {item.get('user', '?')}: {item.get('text', '')}"
        )
    if len(lines) == 5:
        lines.append("- (ainda sem mensagem nova)")
    RECENT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
