#!/usr/bin/env python3
"""Gate do retorno horário da classificação do quality-gate.

Antes das 7h (America/Sao_Paulo) imprime night, estável, e o cron pula o LLM.
Das 7 às 23 imprime day-YYYY-MM-DD-HH. Hora nova acorda.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

now = datetime.now(ZoneInfo("America/Sao_Paulo"))
if now.hour < 7:
    print("night")
else:
    print(f"day-{now.strftime('%Y-%m-%d-%H')}")
