#!/usr/bin/env python3
"""Gate Zeus pending-followup: skip LLM 00:00–06:59 America/Sao_Paulo."""
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

home = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes"))
STATE = home / "cron/output/pending-followup-day_slot.txt"
now = datetime.now(ZoneInfo("America/Sao_Paulo"))

if now.hour < 7:
    print(STATE.read_text(encoding="utf-8").rstrip("\n") if STATE.exists() else "night")
else:
    slot = f"day-{now.strftime('%Y-%m-%d')}-{(now.hour * 60 + now.minute) // 90}"
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(slot, encoding="utf-8")
    print(slot)
