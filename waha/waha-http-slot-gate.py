#!/usr/bin/env python3
"""Wake the W2 (HTTP WAHA) tick only when http_slots.W2 is due. Silent otherwise."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HORARIO = Path("/Users/viniciushugenthobler/.hermes/profiles/waha/w4b/horario.json")
TZ = ZoneInfo("America/Sao_Paulo")
WINDOW_MIN = 20
STALE_LOCK_MIN = 25
HTTP_KEYS = frozenset({"W1", "W2"})


def silent() -> None:
    print(json.dumps({"wakeAgent": False}))


def main() -> None:
    now = datetime.now(TZ)
    if now.hour < 8 or now.hour > 22 or (now.hour == 22 and now.minute >= 30):
        silent()
        return
    if not HORARIO.is_file():
        silent()
        return
    try:
        data = json.loads(HORARIO.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        silent()
        return
    if data.get("date") != now.date().isoformat():
        silent()
        return
    slots = {k: v for k, v in (data.get("http_slots") or {}).items() if k in HTTP_KEYS}
    done = set(data.get("done") or [])
    running = data.get("running")
    if running:
        started = data.get("running_at")
        if started:
            try:
                t0 = datetime.fromisoformat(started)
                if t0.tzinfo is None:
                    t0 = t0.replace(tzinfo=TZ)
                age = (now - t0).total_seconds() / 60.0
                if age < STALE_LOCK_MIN:
                    silent()
                    return
            except ValueError:
                silent()
                return
        else:
            silent()
            return
    due = []
    for num, hhmm in slots.items():
        if num in done:
            continue
        try:
            hour, minute = [int(x) for x in str(hhmm).split(":", 1)]
        except ValueError:
            continue
        slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        delta = (now - slot).total_seconds() / 60.0
        if 0 <= delta < WINDOW_MIN:
            due.append((delta, num, hhmm))
    if not due:
        silent()
        return
    due.sort()
    _age, num, hhmm = due[0]
    data["running"] = num
    data["running_at"] = now.isoformat(timespec="seconds")
    tmp = HORARIO.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, HORARIO)
    print(
        json.dumps(
            {
                "wakeAgent": True,
                "context": {
                    "numero": num,
                    "slot": hhmm,
                    "date": data["date"],
                    "metodo": "waha",
                    "horario_path": str(HORARIO),
                    "plano": f"/Users/viniciushugenthobler/.hermes/profiles/waha/w4b/{num}/plano-{data['date']}.json",
                },
            }
        )
    )


if __name__ == "__main__":
    main()
