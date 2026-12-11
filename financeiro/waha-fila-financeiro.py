#!/usr/bin/env python3
"""Monitor estável da fila WAHA do Alfred. Sem texto, sem path, sem JID.

Lê ~/.hermes/profiles/alfred/state/waha-fila.sqlite (só dest=financeiro).
Stdout muda só quando entra ou some PK pendente — o cron do Financeiro acorda nisso.
"""
from pathlib import Path
import sqlite3
import sys

DB = Path.home() / ".hermes/profiles/alfred/state/waha-fila.sqlite"
SIDECAR = Path.home() / ".hermes/profiles/alfred/state/waha-fila-sidecars"


def media_ok(pk: int) -> bool:
    path = SIDECAR / f"{pk}.json"
    if not path.exists():
        return False
    try:
        import json

        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return False
    media_path = data.get("media_path") if isinstance(data, dict) else None
    if not media_path:
        return False
    p = Path(str(media_path))
    return p.is_file() and p.stat().st_size > 0


def main() -> int:
    if not DB.exists():
        print("health:db_unreachable")
        return 0
    try:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=10)
        rows = con.execute(
            """
            SELECT pk, status, has_media FROM messages
            WHERE dest = 'financeiro' AND status IN ('novo', 'midia_pendente')
            ORDER BY pk
            """
        ).fetchall()
    except sqlite3.Error:
        print("health:db_unreachable")
        return 0
    if not rows:
        print("idle")
        return 0
    for pk, status, has_media in rows:
        line_status = status
        if int(has_media or 0) == 1 and not media_ok(int(pk)):
            line_status = "midia_pendente"
        print(f"{int(pk)}:{line_status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
