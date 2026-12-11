#!/usr/bin/env python3
"""Gate do follow-up horário alertas+PRs: acorda 07–23 BRT, pula a madrugada."""
from datetime import datetime
from zoneinfo import ZoneInfo

now = datetime.now(ZoneInfo("America/Sao_Paulo"))
if now.hour < 7:
    print("night")
else:
    print(f"day-{now.strftime('%Y-%m-%d-%H')}")
