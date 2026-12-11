#!/usr/bin/env python3
"""Vigia de linha no #bots-privado. Sem LLM.

Lê ack-watch.jsonl. Se o autor não escreveu no fio 15 min depois do pedido,
dispara o profile. Segundo furo imprime uma linha (o cron entrega). Vazio = silêncio.
Não imprime token.
"""
import json
import os
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

HOME = Path(os.environ.get("HERMES_HOME") or Path(__file__).resolve().parents[1])
WATCH = HOME / "ack-watch.jsonl"
CHANNEL = "C0CA0S7B2P2"
WAIT_S = 15 * 60
IDS = {
    "midea": "U0C9J5N084Q",
    "ian": "U0C8S0M9X09",
    "naveen": "U0C8M50E954",
}


def load_token():
    for line in (HOME / ".env").read_text().splitlines():
        if line.startswith("SLACK_BOT_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(0)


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


def replied(token, thread_ts, name, asked_at=0, need=None):
    uid = IDS[name]
    payload = slack(
        token,
        "conversations.replies",
        {"channel": CHANNEL, "ts": thread_ts, "limit": "200"},
    )
    cutoff = float(asked_at or 0)
    for msg in payload.get("messages") or []:
        if msg.get("user") != uid or msg.get("ts") == thread_ts:
            continue
        try:
            if float(msg.get("ts") or 0) <= cutoff:
                continue
        except (TypeError, ValueError):
            continue
        if need and need not in (msg.get("text") or ""):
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


def inflight(item, name):
    pid = (item.get("pids") or {}).get(name)
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except OSError:
        return False
    return True


def dispatch(item, name):
    if chat_alive(name):
        return None
    permalink = item.get("permalink") or ""
    thread_ts = item["thread_ts"]
    custom = (item.get("prompt") or "").strip()
    prompt = custom or (
        "Confirma no fio. Não implementa. Não posta em outro canal.\n\n"
        f"Fio: {permalink}\n"
        f"Canal {CHANNEL}, thread_ts {thread_ts}.\n\n"
        "Posta UMA linha nesse thread, como tu:\n"
        f"hermes send --to slack:{CHANNEL}:{thread_ts} --json\n"
        "Texto: Peguei.\n\n"
        "Não uses [SILENT]. Não menciones ninguém. Stdout só: o ts. Sem token.\n"
    )
    log_dir = HOME / "cron" / "output" / "ack-watch"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = open(log_dir / f"{thread_ts}-{name}.log", "ab")
    proc = subprocess.Popen(
        ["env", "-u", "HERMES_HOME", "hermes", "-p", name, "chat", "-q", prompt],
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    log.close()
    return proc.pid


def load_items():
    if not WATCH.exists():
        return []
    items = []
    for line in WATCH.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        items.append(json.loads(line))
    return items


def save_items(items):
    text = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items)
    tmp = WATCH.with_suffix(".jsonl.tmp")
    tmp.write_text(text)
    tmp.replace(WATCH)


def main():
    items = load_items()
    if not items:
        return
    token = load_token()
    now = time.time()
    alerts = []
    kept = []
    for item in items:
        if item.get("channel") != CHANNEL:
            kept.append(item)
            continue
        who = [n for n in item.get("who") or [] if n in IDS]
        thread_ts = str(item.get("thread_ts") or "")
        if not thread_ts or not who:
            continue
        still = []
        for name in who:
            try:
                got = replied(
                    token,
                    thread_ts,
                    name,
                    item.get("asked_at") or 0,
                    item.get("need"),
                )
            except Exception:
                still.append(name)
                continue
            if not got:
                still.append(name)
        if not still:
            continue
        item["who"] = still
        asked = float(item.get("asked_at") or 0)
        if now - asked < WAIT_S:
            kept.append(item)
            continue
        tries = item.setdefault("tries", {})
        pids = item.setdefault("pids", {})
        escalated = item.setdefault("escalated", [])
        pending_alert = []
        for name in still:
            if name in escalated:
                continue
            if inflight(item, name) or chat_alive(name):
                continue
            n = int(tries.get(name) or 0)
            if n >= 1:
                escalated.append(name)
                pending_alert.append(name)
                continue
            pid = dispatch(item, name)
            if not pid:
                continue
            pids[name] = pid
            tries[name] = n + 1
        if pending_alert:
            names = ", ".join(pending_alert)
            link = item.get("permalink") or thread_ts
            alerts.append(f"{names} — {link}")
        kept.append(item)
    save_items(kept)
    if alerts:
        print("*Você faz:* olhar o `#bots-privado`. Pedi uma linha e o segundo aviso também não trouxe.")
        for line in alerts:
            print(line)


if __name__ == "__main__":
    main()
