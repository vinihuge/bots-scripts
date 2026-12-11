#!/usr/bin/env python3
"""Vigília PR #4589: zero ERROR shopee_unknown_fee_rule regra 1000091 após LastModified. Stdout vazio = silêncio. Sem redrive."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BRT = ZoneInfo("America/Sao_Paulo")
ANCHOR = datetime(2026, 11, 13, 12, 58, 11, tzinfo=timezone.utc)
DEADLINE = datetime(2026, 11, 13, 18, 0, tzinfo=BRT)
LOG_GROUP = "/aws/lambda/we-pi-shopee-clickhouse-writer-prod"
STATE = Path(
    "/Users/viniciushugenthobler/.hermes/profiles/naveen/cache/scratch/pr4589-unknown-fee-watch.state"
)
MIDEA = "<@U0C9J5N084Q>"
ENV = {**os.environ, "AWS_PROFILE": "wetrackwise", "AWS_DEFAULT_REGION": "us-east-1"}
TERMINAL = {"error-notified", "deadline-notified"}
TARGET_RULE = "1000091"
TARGET_EVENT = "shopee_unknown_fee_rule"


def aws_json(args: list[str]) -> dict:
    r = subprocess.run(["aws", *args, "--output", "json"], capture_output=True, text=True, env=ENV)
    if r.returncode != 0:
        sys.stderr.write(r.stderr[-800:])
        sys.exit(1)
    return json.loads(r.stdout or "{}")


def filter_events(pattern: str, start: datetime, end: datetime) -> list[dict]:
    events: list[dict] = []
    token = None
    pages = 0
    while pages < 30:
        pages += 1
        args = [
            "logs",
            "filter-log-events",
            "--log-group-name",
            LOG_GROUP,
            "--start-time",
            str(int(start.timestamp() * 1000)),
            "--end-time",
            str(int(end.timestamp() * 1000)),
            "--filter-pattern",
            pattern,
        ]
        if token:
            args += ["--next-token", token]
        data = aws_json(args)
        events.extend(data.get("events") or [])
        token = data.get("nextToken")
        if not token:
            break
    return events


def is_error_line(msg: str) -> bool:
    head = msg[:24]
    return head.startswith("[ERROR]") or "\tERROR\t" in head or msg.startswith("[ERROR]\t")


def rule_ids(msg: str) -> list[str]:
    i = msg.find("{")
    if i < 0:
        return []
    try:
        payload = json.loads(msg[i:])
    except Exception:
        return []
    found: list[str] = []
    ur = payload.get("unknown_rules")
    if isinstance(ur, list):
        for item in ur:
            if isinstance(item, dict) and item.get("rule_id") is not None:
                found.append(str(item.get("rule_id")))
    if payload.get("rule_id") is not None:
        found.append(str(payload.get("rule_id")))
    return found


def target_error_times(now: datetime) -> list[datetime]:
    hits: list[datetime] = []
    for e in filter_events(f'"{TARGET_EVENT}"', ANCHOR, now):
        msg = e.get("message", "")
        if not is_error_line(msg):
            continue
        if TARGET_EVENT not in msg:
            continue
        if TARGET_RULE not in rule_ids(msg) and f'"rule_id": {TARGET_RULE}' not in msg and f'"rule_id":{TARGET_RULE}' not in msg:
            continue
        ts = datetime.fromtimestamp(e["timestamp"] / 1000, tz=timezone.utc)
        if ts <= ANCHOR:
            continue
        hits.append(ts)
    return hits


def read_state() -> str:
    try:
        return STATE.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""


def write_state(value: str) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(value, encoding="utf-8")


def main() -> None:
    now = datetime.now(timezone.utc)
    now_brt = now.astimezone(BRT)
    state = read_state()
    if state in TERMINAL:
        return

    errors = target_error_times(now)
    if errors:
        last = max(errors).astimezone(BRT).strftime("%H:%M BRT")
        write_state("error-notified")
        print(
            f"{MIDEA} entrou ERROR `{TARGET_EVENT}` na regra `{TARGET_RULE}` no writer "
            f"depois das 09:58 BRT (LastModified do squash `2dbbd64d`). Último às {last}. "
            f"Sem redrive."
        )
        return

    if now_brt >= DEADLINE:
        write_state("deadline-notified")
        print(
            f"{MIDEA} prazo 13/11 18h BRT: zero ERROR `{TARGET_EVENT}` na regra `{TARGET_RULE}` "
            f"no writer depois das 09:58 BRT (LastModified Successful, squash `2dbbd64d`). "
            f"Sem redrive."
        )


if __name__ == "__main__":
    main()
