#!/usr/bin/env python3
"""Watch promotions worker: notify on new ERROR after last report. Empty stdout = silence."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BRT = ZoneInfo("America/Sao_Paulo")
DEADLINE = datetime(2026, 10, 21, 18, 0, tzinfo=BRT)
# After this reply: last ERROR seen was 08:34:25 BRT (same request as 08:29 500).
ANCHOR = datetime(2026, 10, 21, 8, 34, 26, tzinfo=BRT)
STATE = Path(
    "/Users/viniciushugenthobler/.hermes/profiles/naveen/cache/scratch/shopee-bundle-deal-500.state"
)
DLQ_URL = "https://sqs.us-east-1.amazonaws.com/736792731469/we-pi-shopee-promotions-sync-dlq-prod"
LOG_GROUP = "/aws/lambda/we-pi-shopee-promotions-sync-worker-prod"
MIDEA = "<@U0C9J5N084Q>"
ENV = {**os.environ, "AWS_PROFILE": "wetrackwise", "AWS_DEFAULT_REGION": "us-east-1"}


def aws_json(args: list[str]) -> dict:
    r = subprocess.run(["aws", *args, "--output", "json"], capture_output=True, text=True, env=ENV)
    if r.returncode != 0:
        sys.stderr.write(r.stderr[-800:])
        sys.exit(1)
    return json.loads(r.stdout or "{}")


def errors_after(anchor: datetime) -> list[datetime]:
    data = aws_json(
        [
            "logs",
            "filter-log-events",
            "--log-group-name",
            LOG_GROUP,
            "--start-time",
            str(int(anchor.timestamp() * 1000)),
            "--end-time",
            str(int(datetime.now(timezone.utc).timestamp() * 1000)),
            "--filter-pattern",
            "ERROR",
        ]
    )
    hits = []
    for e in data.get("events", []):
        ts = datetime.fromtimestamp(e["timestamp"] / 1000, tz=timezone.utc).astimezone(BRT)
        if ts <= anchor:
            continue
        hits.append(ts)
    return hits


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


def main() -> None:
    now_brt = datetime.now(BRT)
    if now_brt >= DEADLINE:
        return
    if (sys.argv[1] if len(sys.argv) > 1 else "watch") == "deadline":
        return

    hits = errors_after(ANCHOR)
    state = read_state()
    if not hits:
        return
    if state == "error-notified":
        return
    last = max(hits).strftime("%H:%M BRT")
    write_state("error-notified")
    depth = dlq_visible()
    print(
        f"{MIDEA} entrou ERROR novo no worker de promoções depois das 08:34 BRT. "
        f"Último às {last}. A fila morta tem {depth} mensagem(ns). Continuo só lendo."
    )


if __name__ == "__main__":
    main()
