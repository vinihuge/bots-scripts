#!/usr/bin/env python3
"""Second clean window of promotions worker after PR #3488. Empty stdout = silence. No redrive."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BRT = ZoneInfo("America/Sao_Paulo")
DEPLOY = datetime(2026, 10, 23, 22, 32, 12, tzinfo=timezone.utc)
FIRST_CLEAN = datetime(2026, 10, 23, 20, 40, 0, tzinfo=BRT)
DEADLINE = datetime(2026, 10, 26, 18, 0, tzinfo=BRT)
CLEAN_AFTER = timedelta(minutes=30)
LOG_GROUP = "/aws/lambda/we-pi-shopee-promotions-sync-worker-prod"
DLQ_URL = "https://sqs.us-east-1.amazonaws.com/736792731469/we-pi-shopee-promotions-sync-dlq-prod"
STATE = Path(
    "/Users/viniciushugenthobler/.hermes/profiles/naveen/cache/scratch/pr3488-throttle-watch.state"
)
MIDEA = "<@U0C9J5N084Q>"
ENV = {**os.environ, "AWS_PROFILE": "wetrackwise", "AWS_DEFAULT_REGION": "us-east-1"}
TERMINAL = {"second-clean-notified", "error-notified", "deadline-notified"}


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
    while pages < 20:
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
            "--limit",
            "50",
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


def is_target_error(msg: str) -> bool:
    low = msg.lower()
    if "[error]" not in low and not low.startswith("error"):
        if "\tERROR\t" not in msg and " ERROR " not in msg:
            return False
    return ("throttl" in low) or ("promotion" in low)


def dlq_visible() -> str:
    data = aws_json(
        [
            "sqs",
            "get-queue-attributes",
            "--queue-url",
            DLQ_URL,
            "--attribute-names",
            "ApproximateNumberOfMessages",
        ]
    )
    return data.get("Attributes", {}).get("ApproximateNumberOfMessages", "?")


def read_state() -> str:
    try:
        return STATE.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""


def write_state(value: str) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(value, encoding="utf-8")


def target_errors_since(anchor: datetime, now: datetime) -> list[datetime]:
    hits: list[datetime] = []
    for e in filter_events("ERROR", anchor, now):
        msg = e.get("message", "")
        if not is_target_error(msg):
            continue
        ts = datetime.fromtimestamp(e["timestamp"] / 1000, tz=timezone.utc)
        if ts <= anchor.astimezone(timezone.utc):
            continue
        hits.append(ts)
    return hits


def main() -> None:
    now = datetime.now(timezone.utc)
    now_brt = now.astimezone(BRT)
    state = read_state()
    if state in TERMINAL:
        return
    if state == "clean-notified":
        write_state("waiting-second")
        state = "waiting-second"

    errors = target_errors_since(FIRST_CLEAN, now)
    if errors:
        last = max(errors).astimezone(BRT).strftime("%H:%M BRT de %d/%m")
        write_state("error-notified")
        print(
            f"{MIDEA} entrou ERROR de throttle ou promotions no worker depois da primeira "
            f"janela (20:40 BRT). A primeira janela deixa de valer. Último às {last}. "
            f"A fila morta tem {dlq_visible()} mensagem(ns). Sem redrive."
        )
        return

    if now_brt >= DEADLINE:
        write_state("deadline-notified")
        print(
            f"{MIDEA} prazo 26/10 18h BRT: a segunda janela limpa não fechou. "
            f"Zero ERROR de throttle ou promotions depois das 20:40 BRT. "
            f"A fila morta tem {dlq_visible()} mensagem(ns). Sem redrive."
        )
        return

    if now_brt < FIRST_CLEAN + CLEAN_AFTER:
        return

    write_state("second-clean-notified")
    print(
        f"{MIDEA} segunda janela limpa de ERROR de throttle ou promotions no worker "
        f"depois do apply `d3880f58`. Primeira janela 20:40 BRT; conferi até "
        f"{now_brt.strftime('%H:%M')} BRT sem ERROR novo. "
        f"A fila morta tem {dlq_visible()} mensagem(ns). Sem redrive."
    )


if __name__ == "__main__":
    main()
