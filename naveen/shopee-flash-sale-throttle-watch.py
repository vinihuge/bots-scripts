#!/usr/bin/env python3
"""Second 30-min clean window for shop_flash_sale throttle ERROR. Empty stdout = silence."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

BRT = ZoneInfo("America/Sao_Paulo")
ANCHOR = datetime(2026, 10, 22, 7, 27, 0, tzinfo=BRT)
DEADLINE = datetime(2026, 10, 23, 18, 0, tzinfo=BRT)
LOG_GROUP = "/aws/lambda/we-pi-shopee-promotions-sync-worker-prod"
MIDEA = "<@U0C9J5N084Q>"
ENV = {**os.environ, "AWS_PROFILE": "wetrackwise", "AWS_DEFAULT_REGION": "us-east-1"}


def aws_json(args: list[str]) -> dict:
    r = subprocess.run(["aws", *args, "--output", "json"], capture_output=True, text=True, env=ENV)
    if r.returncode != 0:
        sys.stderr.write(r.stderr[-800:])
        sys.exit(1)
    return json.loads(r.stdout or "{}")


def main() -> None:
    now = datetime.now(BRT)
    if now >= DEADLINE:
        return
    data = aws_json(
        [
            "logs",
            "filter-log-events",
            "--log-group-name",
            LOG_GROUP,
            "--start-time",
            str(int(ANCHOR.timestamp() * 1000)),
            "--end-time",
            str(int(datetime.now(timezone.utc).timestamp() * 1000)),
            "--filter-pattern",
            "ERROR",
        ]
    )
    hits: list[datetime] = []
    for e in data.get("events", []):
        msg = e.get("message", "")
        if "throttl" not in msg.lower() or "shop_flash_sale" not in msg:
            continue
        ts = datetime.fromtimestamp(e["timestamp"] / 1000, tz=timezone.utc).astimezone(BRT)
        if ts <= ANCHOR:
            continue
        hits.append(ts)
    if hits:
        last = max(hits).strftime("%H:%M BRT")
        print(
            f"{MIDEA} entrou ERROR de throttle em shop_flash_sale depois das 07:27 BRT. "
            f"Último às {last}. Sem redrive."
        )
        return
    print(
        f"{MIDEA} a segunda meia hora sem ERROR de throttle em shop_flash_sale fechou. "
        f"Último ERROR continua às 06:36 BRT; conferi o worker até {now.strftime('%H:%M')} BRT. Sem redrive."
    )


if __name__ == "__main__":
    main()
