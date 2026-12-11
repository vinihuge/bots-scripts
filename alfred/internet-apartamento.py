#!/usr/bin/env python3
"""Internet do apartamento. Dia 5 abre o ciclo; todo dia às 9h até confirmar.

Stdout vazio = cron no_agent não entrega. Não imprime token nem texto do Slack.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
HOME = Path(__file__).resolve().parents[1]
STATE = Path(os.environ.get("INTERNET_APTO_STATE", HOME / "internet-apartamento.json"))
ENV = HOME / ".env"
# DM do Alfred. Vazio até o gateway abrir o DM e gravar SLACK_HOME_CHANNEL.
# Não usar o DM do Zeus.
VINI = "U0ABDHX9FAQ"
CHASE_FROM = "2026-11"
MONTHS = (
    "",
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)
CONFIRM = re.compile(
    r"internet\s+paga[oa]?"
    r"|paguei\s+a\s+internet"
    r"|internet\s+do\s+apartamento\s+paga[oa]?"
    r"|confirmo\s+(que\s+)?(a\s+)?internet"
    r"|internet\s+confirmada",
    re.IGNORECASE,
)


def is_confirm(text: str) -> bool:
    if not CONFIRM.search(text):
        return False
    if re.search(
        r"\b(não|nao)\b.{0,40}(paguei|internet\s+paga|confirmo)",
        text,
        re.IGNORECASE,
    ):
        return False
    return True


def now() -> datetime:
    raw = os.environ.get("INTERNET_APTO_NOW", "").strip()
    if not raw:
        return datetime.now(TZ)
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=TZ)
    return parsed.astimezone(TZ)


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


def load_state() -> dict:
    if not STATE.exists():
        return {"chase_from": CHASE_FROM, "paid_cycles": []}
    data = json.loads(STATE.read_text(encoding="utf-8"))
    data.setdefault("chase_from", CHASE_FROM)
    data.setdefault("paid_cycles", [])
    return data


def save_state(data: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(STATE)


def shift_month(cycle: str, delta: int) -> str:
    year, month = map(int, cycle.split("-"))
    month += delta
    while month < 1:
        month += 12
        year -= 1
    while month > 12:
        month -= 12
        year += 1
    return f"{year:04d}-{month:02d}"


def months_through(start: str, end: str) -> list[str]:
    if end < start:
        return []
    out: list[str] = []
    cursor = start
    while cursor <= end:
        out.append(cursor)
        cursor = shift_month(cursor, 1)
    return out


def due_month(moment: datetime) -> str:
    cycle = f"{moment.year:04d}-{moment.month:02d}"
    if moment.day >= 5:
        return cycle
    return shift_month(cycle, -1)


def due_cycles(moment: datetime, state: dict) -> list[str]:
    paid = set(state.get("paid_cycles") or [])
    start = state.get("chase_from") or CHASE_FROM
    return [c for c in months_through(start, due_month(moment)) if c not in paid]


def month_name(cycle: str) -> str:
    year, month = map(int, cycle.split("-"))
    return f"{MONTHS[month]} {year}"


def next_open(moment: datetime, state: dict) -> str:
    paid = set(state.get("paid_cycles") or [])
    cursor = state.get("chase_from") or CHASE_FROM
    for _ in range(36):
        year, month = map(int, cursor.split("-"))
        opening = datetime(year, month, 5, 9, 0, tzinfo=TZ)
        if cursor not in paid and opening > moment:
            return opening.strftime("%Y-%m-%d")
        cursor = shift_month(cursor, 1)
    return ""


def reminder(moment: datetime, cycles: list[str]) -> str:
    names = [month_name(c) for c in cycles]
    if len(cycles) == 1:
        year, month = map(int, cycles[0].split("-"))
        opened = datetime(year, month, 5, tzinfo=TZ).date()
        day_n = (moment.date() - opened).days + 1
        if day_n <= 1:
            return (
                f"Internet do apartamento: hoje é dia 5 ({names[0]}). "
                "Paga e responde *internet paga*. Sem isso, cobro todo dia às 9h."
            )
        return (
            f"Internet do apartamento de {names[0]} ainda sem confirmação "
            f"({day_n}º dia). Responde *internet paga* que eu paro."
        )
    listed = ", ".join(names[:-1]) + " e " + names[-1]
    return (
        f"Internet do apartamento: {listed} sem confirmação. "
        "Responde *internet paga* que eu paro até o próximo dia 5."
    )


def ack(cycles: list[str], nxt: str) -> str:
    names = [month_name(c) for c in cycles]
    if len(names) == 1:
        listed = names[0]
    else:
        listed = ", ".join(names[:-1]) + " e " + names[-1]
    when = ""
    if nxt:
        year, month, day = map(int, nxt.split("-"))
        when = f" Paro até {day}/{month}."
    return f"Muito bem, Padrão. Internet de {listed} confirmada.{when}"


def api(token: str, method: str, params: dict) -> dict:
    data = urllib.parse.urlencode(params).encode()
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


def alfred_dm() -> str:
    env = load_env(ENV)
    return os.environ.get("SLACK_HOME_CHANNEL", "").strip() or env.get("SLACK_HOME_CHANNEL", "")


def confirmed_in_slack(oldest: datetime) -> bool:
    if os.environ.get("INTERNET_APTO_SKIP_SLACK") == "1":
        return False
    token = load_env(ENV).get("SLACK_BOT_TOKEN", "")
    if not token or not alfred_dm():
        return False
    oldest_ts = f"{oldest.timestamp():.6f}"
    cursor = ""
    parents: list[dict] = []
    for _ in range(5):
        params = {"channel": alfred_dm(), "oldest": oldest_ts, "limit": "200"}
        if cursor:
            params["cursor"] = cursor
        body = api(token, "conversations.history", params)
        parents.extend(body.get("messages") or [])
        cursor = (body.get("response_metadata") or {}).get("next_cursor") or ""
        if not cursor:
            break
    texts: list[str] = []
    for msg in parents:
        if msg.get("user") == VINI and msg.get("text"):
            texts.append(msg["text"])
        if not msg.get("reply_count"):
            continue
        ts = msg.get("ts") or ""
        if not ts:
            continue
        try:
            thread = api(
                token,
                "conversations.replies",
                {"channel": alfred_dm(), "ts": ts, "oldest": oldest_ts, "limit": "200"},
            )
        except RuntimeError:
            continue
        for reply in thread.get("messages") or []:
            if reply.get("user") == VINI and reply.get("text"):
                texts.append(reply["text"])
    return any(is_confirm(text) for text in texts)


def mark_paid(state: dict, cycles: list[str]) -> None:
    paid = list(state.get("paid_cycles") or [])
    for cycle in cycles:
        if cycle not in paid:
            paid.append(cycle)
    state["paid_cycles"] = paid
    save_state(state)


def tick() -> str:
    moment = now()
    state = load_state()
    cycles = due_cycles(moment, state)
    if not cycles:
        save_state(state)
        return ""
    year, month = map(int, cycles[0].split("-"))
    oldest = datetime(year, month, 5, tzinfo=TZ)
    try:
        found = confirmed_in_slack(oldest)
    except Exception:
        found = False
    if found:
        mark_paid(state, cycles)
        return ack(cycles, next_open(now(), load_state()))
    save_state(state)
    return reminder(moment, cycles)


def mark_from_cli() -> str:
    moment = now()
    state = load_state()
    cycles = due_cycles(moment, state)
    if not cycles:
        nxt = next_open(moment, state)
        return f"NOT_DUE next={nxt}"
    mark_paid(state, cycles)
    return f"OK cycles={','.join(cycles)} next={next_open(moment, load_state())}"


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "tick"
    if cmd == "paid":
        print(mark_from_cli())
        return 0
    if cmd == "status":
        moment = now()
        state = load_state()
        cycles = due_cycles(moment, state)
        print(
            json.dumps(
                {"due": cycles, "paid": state.get("paid_cycles"), "chase_from": state.get("chase_from")},
                ensure_ascii=False,
            )
        )
        return 0
    text = tick()
    if text:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
