#!/usr/bin/env python3
"""Vigília PR #5314: LookupError e WARNING de ack sem conexão. Stdout vazio = silêncio. Sem redrive."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BRT = ZoneInfo("America/Sao_Paulo")
ANCHOR = datetime(2026, 11, 28, 3, 44, 36, tzinfo=timezone.utc)
DEADLINE = datetime(2026, 12, 1, 18, 0, tzinfo=BRT)
LOG_GROUP = "/aws/lambda/we-pi-tiktokshop-webhook-orders-processor-prod"
DLQ_NAME = "we-pi-tiktokshop-webhook-orders-dlq-prod"
STATE = Path(
    "/Users/viniciushugenthobler/.hermes/profiles/naveen/cache/scratch/pr5314-lookuperror-watch.state"
)
MIDEA = "<@U0C9J5N084Q>"
ENV = {**os.environ, "AWS_PROFILE": "wetrackwise", "AWS_DEFAULT_REGION": "us-east-1"}
TERMINAL = {"error-notified", "ack-notified", "deadline-notified"}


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
    urls = aws_json(["sqs", "list-queues", "--queue-name-prefix", DLQ_NAME])
    url = None
    for u in urls.get("QueueUrls") or []:
        if u.rstrip("/").endswith("/" + DLQ_NAME):
            url = u
            break
    if not url:
        return "?", "?"
    data = aws_json(
        [
            "sqs",
            "get-queue-attributes",
            "--queue-url",
            url,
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


def is_warning_line(msg: str) -> bool:
    head = msg[:24]
    return head.startswith("[WARNING]") or "\tWARNING\t" in head or msg.startswith("[WARNING]\t")


def ack_warnings(now: datetime) -> list[datetime]:
    hits: list[datetime] = []
    for e in filter_events('"no active connection"', ANCHOR, now):
        msg = e.get("message") or ""
        if "no active connection" not in msg.lower():
            continue
        if not is_warning_line(msg) and "[WARNING]" not in msg:
            continue
        ts = datetime.fromtimestamp(e["timestamp"] / 1000, tz=timezone.utc)
        if ts <= ANCHOR:
            continue
        hits.append(ts)
    return hits


def lookup_errors(now: datetime) -> list[datetime]:
    hits: list[datetime] = []
    for e in filter_events('"LookupError"', ANCHOR, now):
        msg = e.get("message") or ""
        if "LookupError" not in msg:
            continue
        if not is_error_line(msg) and "[ERROR]" not in msg:
            continue
        ts = datetime.fromtimestamp(e["timestamp"] / 1000, tz=timezone.utc)
        if ts <= ANCHOR:
            continue
        hits.append(ts)
    return hits


def first_any_log(now: datetime) -> datetime | None:
    events = filter_events(None, ANCHOR, now)
    times: list[datetime] = []
    for e in events:
        ts = datetime.fromtimestamp(e["timestamp"] / 1000, tz=timezone.utc)
        if ts > ANCHOR:
            times.append(ts)
    return min(times) if times else None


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

    vis, notvis = dlq_counts()
    errors = lookup_errors(now)
    if errors:
        last = max(errors).astimezone(BRT).strftime("%H:%M BRT")
        write_state("error-notified")
        print(
            f"{MIDEA} entrou ERROR `LookupError` no processador de pedidos do webhook "
            f"depois das 00:44 BRT (LastModified do squash `492af84f`). Último às {last}. "
            f"Fila morta visível {vis}, não visível {notvis}. Sem redrive."
        )
        return

    acks = ack_warnings(now)
    if acks:
        last = max(acks).astimezone(BRT).strftime("%H:%M BRT")
        write_state("ack-notified")
        print(
            f"{MIDEA} WARNING com `no active connection` no processador depois das 00:44 BRT "
            f"(último às {last}). Fila morta visível {vis}, não visível {notvis}. Sem redrive."
        )
        return

    if state != "dlq-notified" and (vis not in ("0", "?") or notvis not in ("0", "?")):
        write_state("dlq-notified")
        print(
            f"{MIDEA} a fila morta do webhook subiu: visível {vis}, não visível {notvis}. Sem redrive."
        )
        return

    first = first_any_log(now)
    if state not in {"window-notified", "dlq-notified"} and first is not None and now >= first + timedelta(minutes=30):
        write_state("window-notified")
        first_brt = first.astimezone(BRT).strftime("%H:%M BRT")
        print(
            f"{MIDEA} janela limpa de ERROR `LookupError`: houve log depois das 00:44 BRT "
            f"(primeiro às {first_brt}) e 30 min sem esse ERROR. "
            f"Fila morta visível {vis}, não visível {notvis}. Sem redrive."
        )
        return

    if now_brt >= DEADLINE:
        write_state("deadline-notified")
        print(
            f"{MIDEA} prazo 01/12 18h BRT: sem WARNING `no active connection` no processador "
            f"depois das 00:44 BRT. Fila morta visível {vis}, não visível {notvis}. Sem redrive."
        )


if __name__ == "__main__":
    main()
