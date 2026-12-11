#!/usr/bin/env python3
"""Varredura de @ sem resposta. Sem LLM.

A cada 15 min, o dia inteiro. Lê canais com token que tem histórico.
Menção de um bot, sem resposta dele, mais velha que a folga: dispara o profile.
Não depende do ouvido do Slack. Stdout vazio não entrega. Não imprime token.
"""
import json
import os
import re
import subprocess
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HOME = Path(os.environ.get("HERMES_HOME") or Path(__file__).resolve().parents[1])
STATE = HOME / "mention-sweep.jsonl"
PROFILES = Path("/Users/viniciushugenthobler/.hermes/profiles")
BRT = ZoneInfo("America/Sao_Paulo")
LOOKBACK_S = 8 * 3600
GRACE_S = 10 * 60
RETRY_S = 15 * 60
MENTION = re.compile(r"<@(U[A-Z0-9]+)>")

# Quem a varredura acorda. Naveen não lê histórico: o @ dele entra pelos outros.
BOTS = {
    "midea": "U0C9J5N084Q",
    "ian": "U0C8S0M9X09",
    "naveen": "U0C8M50E954",
    "zeus": "U0C94S2Q6TE",
}
READERS = ("zeus", "midea", "ian")
UID_NAME = {uid: name for name, uid in BOTS.items()}


def load_token(profile):
    path = PROFILES / profile / ".env"
    if not path.exists():
        return None
    for line in path.read_text().splitlines():
        if line.startswith("SLACK_BOT_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def slack(token, method, data):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(
        f"https://slack.com/api/{method}",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode())
    if not payload.get("ok"):
        raise RuntimeError(payload.get("error") or method)
    return payload


def load_items():
    if not STATE.exists():
        return []
    items = []
    for line in STATE.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        items.append(json.loads(line))
    return items


def save_items(items):
    text = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items)
    tmp = STATE.with_suffix(".jsonl.tmp")
    tmp.write_text(text)
    tmp.replace(STATE)


def permalink(channel, msg_ts, thread_ts):
    stamp = str(msg_ts).replace(".", "")
    url = f"https://wetrackwise.slack.com/archives/{channel}/p{stamp}"
    if thread_ts and thread_ts != msg_ts:
        url += f"?thread_ts={thread_ts}&cid={channel}"
    return url


def conversations(token):
    channels = []
    cursor = ""
    while True:
        data = {
            "types": "public_channel,private_channel",
            "exclude_archived": "true",
            "limit": "200",
        }
        if cursor:
            data["cursor"] = cursor
        payload = slack(token, "users.conversations", data)
        channels.extend(payload.get("channels") or [])
        cursor = (payload.get("response_metadata") or {}).get("next_cursor") or ""
        if not cursor:
            break
    return channels


def history(token, channel, oldest):
    messages = []
    cursor = ""
    pages = 0
    while pages < 3:
        data = {"channel": channel, "oldest": f"{oldest:.6f}", "limit": "100"}
        if cursor:
            data["cursor"] = cursor
        payload = slack(token, "conversations.history", data)
        messages.extend(payload.get("messages") or [])
        pages += 1
        if not payload.get("has_more"):
            break
        cursor = (payload.get("response_metadata") or {}).get("next_cursor") or ""
        if not cursor:
            break
    return messages


def replied(token, channel, thread_ts, uid, after):
    payload = slack(
        token,
        "conversations.replies",
        {"channel": channel, "ts": thread_ts, "limit": "200"},
    )
    cutoff = float(after)
    for msg in payload.get("messages") or []:
        if msg.get("user") != uid:
            continue
        try:
            if float(msg.get("ts") or 0) <= cutoff:
                continue
        except (TypeError, ValueError):
            continue
        return True
    return False


def chat_alive(name):
    try:
        out = subprocess.run(
            ["pgrep", "-f", f"hermes -p {name} chat"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return bool(out.stdout.strip())


def inflight(item):
    pid = item.get("pid")
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except OSError:
        return False
    return True


def dispatch(item):
    name = item["who"]
    if chat_alive(name):
        return None
    text = (item.get("text") or "").replace("\n", " ")[:700]
    prompt = (
        "Tu não ouviste esta menção. Responde no fio. Não expliques ouvido, "
        "gateway nem queda. Não peças OK. Não marques outro bot. "
        "Se já respondeste depois dessa mensagem, não respondas de novo. "
        "Stdout só o ts da tua mensagem. Sem token.\n\n"
        f"Fio: {item.get('permalink')}\n"
        f"Canal {item.get('channel_name') or item['channel']}. "
        f"channel {item['channel']}. thread_ts {item['thread_ts']}.\n"
        f"Quem marcou: {item.get('author') or 'alguém'}.\n"
        f"Texto: {text}\n"
    )
    log_dir = HOME / "cron" / "output" / "mention-sweep"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = open(log_dir / f"{item['msg_ts']}-{name}.log", "ab")
    proc = subprocess.Popen(
        ["env", "-u", "HERMES_HOME", "hermes", "-p", name, "chat", "-q", prompt],
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    log.close()
    return proc.pid


def scan(now):
    found = {}
    oldest = now - LOOKBACK_S
    seen_channels = set()
    for reader in READERS:
        token = load_token(reader)
        if not token:
            continue
        try:
            channels = conversations(token)
        except Exception:
            continue
        for ch in channels:
            cid = ch.get("id") or ""
            if not cid or cid in seen_channels:
                continue
            seen_channels.add(cid)
            name = ch.get("name") or cid
            try:
                msgs = history(token, cid, oldest)
            except Exception:
                seen_channels.discard(cid)
                continue
            for msg in msgs:
                if msg.get("subtype") in {
                    "channel_join",
                    "channel_leave",
                    "channel_purpose",
                    "channel_topic",
                    "bot_add",
                    "bot_remove",
                }:
                    continue
                text = msg.get("text") or ""
                uids = set(MENTION.findall(text))
                if not uids:
                    continue
                try:
                    msg_ts = float(msg.get("ts") or 0)
                except (TypeError, ValueError):
                    continue
                if msg_ts <= 0 or now - msg_ts < GRACE_S:
                    continue
                thread_ts = msg.get("thread_ts") or msg.get("ts")
                author = msg.get("user") or ""
                for uid in uids:
                    who = UID_NAME.get(uid)
                    if not who or author == uid:
                        continue
                    key = f"{cid}:{msg.get('ts')}:{who}"
                    found[key] = {
                        "channel": cid,
                        "channel_name": name,
                        "msg_ts": msg.get("ts"),
                        "thread_ts": thread_ts,
                        "who": who,
                        "uid": uid,
                        "author": author,
                        "text": text[:700],
                        "permalink": permalink(cid, msg.get("ts"), thread_ts),
                        "reader": reader,
                    }
    return found


def day_hours(now):
    hour = datetime.fromtimestamp(now, BRT).hour
    return 7 <= hour <= 23


def main():
    now = time.time()
    try:
        found = scan(now)
    except Exception:
        return
    items = load_items()
    by_key = {}
    for item in items:
        key = f"{item.get('channel')}:{item.get('msg_ts')}:{item.get('who')}"
        by_key[key] = item
    alerts = []
    kept = []
    dispatched = set()
    for key, hit in found.items():
        item = by_key.get(key) or {
            "channel": hit["channel"],
            "channel_name": hit["channel_name"],
            "msg_ts": hit["msg_ts"],
            "thread_ts": hit["thread_ts"],
            "who": hit["who"],
            "permalink": hit["permalink"],
            "text": hit["text"],
            "author": hit["author"],
            "first_seen": now,
            "tries": 0,
            "pid": None,
            "last_try": 0,
            "escalated": False,
        }
        item["channel_name"] = hit["channel_name"]
        item["text"] = hit["text"]
        item["permalink"] = hit["permalink"]
        token = load_token(hit["reader"]) or load_token("zeus")
        try:
            got = replied(token, hit["channel"], hit["thread_ts"], hit["uid"], hit["msg_ts"])
        except Exception:
            kept.append(item)
            continue
        if got:
            continue
        if item.get("escalated"):
            kept.append(item)
            continue
        if inflight(item) or chat_alive(item["who"]) or item["who"] in dispatched:
            kept.append(item)
            continue
        tries = int(item.get("tries") or 0)
        last = float(item.get("last_try") or 0)
        if tries >= 1 and now - last < RETRY_S:
            kept.append(item)
            continue
        if tries >= 2:
            if day_hours(now) and not item.get("escalated"):
                item["escalated"] = True
                label = item.get("channel_name") or "canal"
                if not str(label).startswith("#") and not str(label).startswith("C"):
                    label = f"#{label}"
                alerts.append(
                    f"{item['who']} — {label} — {item.get('permalink')}"
                )
            kept.append(item)
            continue
        pid = dispatch(item)
        if pid:
            item["pid"] = pid
            item["tries"] = tries + 1
            item["last_try"] = now
            dispatched.add(item["who"])
        kept.append(item)
    # drop answered / stale rows already skipped; keep only open
    save_items(kept)
    if alerts:
        print("*Você faz:* olhar o fio. Marcaram o bot e o segundo aviso também não trouxe resposta.")
        for line in alerts:
            print(line)


if __name__ == "__main__":
    main()
