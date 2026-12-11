#!/usr/bin/env python3
"""Vigília PR #4896: ERROR pending_terminated_time depois do cron AMS 20/11 14:05 BRT. Stdout vazio = silêncio. Sem redrive."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BRT = ZoneInfo("America/Sao_Paulo")
PACKAGE_LM = datetime(2026, 11, 19, 18, 6, 49, tzinfo=timezone.utc)
CYCLE_START = datetime(2026, 11, 20, 14, 5, tzinfo=BRT)
DEADLINE = datetime(2026, 11, 20, 18, 0, tzinfo=BRT)
LOG_GROUP = "/aws/lambda/we-pi-shopee-ams-clickhouse-writer-prod"
DLQ_URL = "https://sqs.us-east-1.amazonaws.com/736792731469/we-pi-shopee-ams-clickhouse-dlq-prod"
STATE = Path(
    "/Users/viniciushugenthobler/.hermes/profiles/naveen/cache/scratch/pr4896-ams-pending-terminated-watch.state"
)
MIDEA = "<@U0C9J5N084Q>"
ENV = {**os.environ, "AWS_PROFILE": "wetrackwise", "AWS_DEFAULT_REGION": "us-east-1"}
TERMINAL = {"error-notified", "cycle-notified", "deadline-notified"}


def aws_json(args: list[str]) -> dict:
    r = subprocess.run(["aws", *args, "--output", "json"], capture_output=True, text=True, env=ENV)
    if r.returncode != 0:
        sys.stderr.write(r.stderr[-800:])
        sys.exit(1)
    return json.loads(r.stdout or "{}")


def filter_events(pattern: str | None, start: datetime, end: datetime) -> list[dict]:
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
        ]
        if pattern:
            args += ["--filter-pattern", pattern]
        if token:
            args += ["--next-token", token]
        data = aws_json(args)
        events.extend(data.get("events") or [])
        token = data.get("nextToken")
        if not token:
            break
    return events


def dlq_counts() -> tuple[str, str]:
    data = aws_json(
        [
            "sqs",
            "get-queue-attributes",
            "--queue-url",
            DLQ_URL,
            "--attribute-names",
            "ApproximateNumberOfMessages",
            "ApproximateNumberOfMessagesNotVisible",
        ]
    )
    attrs = data.get("Attributes") or {}
    return attrs.get("ApproximateNumberOfMessages", "?"), attrs.get(
        "ApproximateNumberOfMessagesNotVisible", "?"
    )


def is_error_line(msg: str) -> bool:
    head = msg[:24]
    return head.startswith("[ERROR]") or "\tERROR\t" in head or msg.startswith("[ERROR]\t")


def pending_terminated_errors(start: datetime, end: datetime) -> list[datetime]:
    hits: list[datetime] = []
    for e in filter_events("pending_terminated_time", start, end):
        msg = e.get("message") or ""
        if "pending_terminated_time" not in msg:
            continue
        if not is_error_line(msg) and "[ERROR]" not in msg:
            continue
        ts = datetime.fromtimestamp(e["timestamp"] / 1000, tz=timezone.utc)
        if ts <= PACKAGE_LM:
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
    if now_brt < CYCLE_START:
        return

    vis, nvis = dlq_counts()
    errors = pending_terminated_errors(CYCLE_START, now)
    any_logs = filter_events(None, CYCLE_START, now)

    if errors:
        last = max(errors).astimezone(BRT).strftime("%H:%M BRT")
        write_state("error-notified")
        print(
            f"{MIDEA} depois do cron AMS das 14:05 BRT de 20/11 o ERROR de `pending_terminated_time` voltou "
            f"(último às {last}). DLQ visíveis {vis}, em voo {nvis}. Sem redrive."
        )
        return

    if any_logs:
        write_state("cycle-notified")
        print(
            f"{MIDEA} depois do cron AMS das 14:05 BRT de 20/11: 0 ERROR de `pending_terminated_time` "
            f"no writer (LastModified 15:06 BRT de 19/11, squash `5a18dd302b`). "
            f"Houve log depois das 14:05. DLQ visíveis {vis}, em voo {nvis}. Sem redrive."
        )
        return

    if now_brt >= DEADLINE:
        write_state("deadline-notified")
        print(
            f"{MIDEA} prazo 20/11 18h BRT: depois das 14:05 BRT o writer ainda não logou "
            f"(0 ERROR de `pending_terminated_time` nesse recorte). "
            f"DLQ visíveis {vis}, em voo {nvis}. Sem redrive."
        )


if __name__ == "__main__":
    main()
