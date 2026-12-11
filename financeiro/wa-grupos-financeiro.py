#!/usr/bin/env python3
"""Read-only WhatsApp discovery; local-only, explicit processing acknowledgements.

First run establishes a per-group baseline at the current max Z_PK (no backfill).
Output contains slot:Z_PK:status, never message text or media paths. Pending
IDs are rechecked in discover() every invocation; stdout stays stable until a
slot:pk:status line changes, so hash-based cron monitors do not wake on a
retry nonce.
"""
import argparse
import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

JIDS = ('120363409594938470@g.us', '120363425288431531@g.us', '120363409515914734@g.us')
DEFAULT_DB = Path.home() / 'Library/Group Containers/group.net.whatsapp.WhatsApp.shared/ChatStorage.sqlite'
DEFAULT_MEDIA = DEFAULT_DB.parent / 'Message'
DEFAULT_STATE = Path(__file__).resolve().parents[1] / 'state/wa-grupos-financeiro.sqlite'


def source(path):
    # URI mode=ro prevents accidental writes to ChatStorage, including via SQL.
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)


def health_line(db_path):
    """Stable health fingerprint. No timestamps — cron hash must stay still while the same outage lasts."""
    try:
        running = subprocess.run(
            ['/usr/bin/pgrep', '-x', 'WhatsApp'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode == 0
    except OSError:
        running = False
    if not running:
        return 'health:app_down'
    if not db_path.exists():
        return 'health:db_unreachable'
    chat_wal = db_path.with_name('ChatStorage.sqlite-wal')
    lkv_wal = db_path.with_name('LocalKeyValue.sqlite-wal')
    try:
        chat_mtime = chat_wal.stat().st_mtime if chat_wal.exists() else db_path.stat().st_mtime
        lkv_mtime = lkv_wal.stat().st_mtime if lkv_wal.exists() else chat_mtime
    except OSError:
        return 'health:db_unreachable'
    # LocalKeyValue still moving while ChatStorage froze: session up, sync dead.
    if lkv_mtime >= chat_mtime + 600:
        return 'health:sync_stale'
    return None


def ready(media_root, item, local_path, kind):
    if item is None:
        # Known media types may arrive before their ZMEDIAITEM row is linked.
        return kind not in (1, 3, 4, 8)
    if not local_path:
        return False
    try:
        root = media_root.resolve()
        file = (root / local_path).resolve()
        file.relative_to(root)
        return file.is_file() and file.stat().st_size > 0
    except (OSError, ValueError):
        return False


def advance(db, slot):
    """Watermark = last completed row before the first outstanding row."""
    watermark = db.execute('SELECT watermark FROM groups WHERE slot=?', (slot,)).fetchone()[0]
    for pk, status in db.execute('SELECT pk,status FROM messages WHERE slot=? AND pk>? ORDER BY pk', (slot, watermark)):
        if status not in ('processado', 'lancado'):
            break
        watermark = pk
    db.execute('UPDATE groups SET watermark=? WHERE slot=?', (watermark, slot))


def discover(db, chat, media_root):
    for slot, jid in enumerate(JIDS, 1):
        row = db.execute('SELECT scan_cursor FROM groups WHERE slot=?', (slot,)).fetchone()
        if row is None:
            baseline = chat.execute('SELECT COALESCE(MAX(m.Z_PK),0) FROM ZWAMESSAGE m JOIN ZWACHATSESSION s ON s.Z_PK=m.ZCHATSESSION WHERE s.ZCONTACTJID=?', (jid,)).fetchone()[0]
            db.execute('INSERT INTO groups(slot,watermark,scan_cursor) VALUES (?,?,?)', (slot, baseline, baseline))
            continue
        cursor = row[0]
        # Deliberately no ZTEXT predicate: images without captions are included.
        records = chat.execute('''SELECT m.Z_PK,m.ZMEDIAITEM,i.ZMEDIALOCALPATH,m.ZMESSAGETYPE
            FROM ZWAMESSAGE m JOIN ZWACHATSESSION s ON s.Z_PK=m.ZCHATSESSION
            LEFT JOIN ZWAMEDIAITEM i ON i.Z_PK=m.ZMEDIAITEM
            WHERE s.ZCONTACTJID=? AND m.Z_PK>? ORDER BY m.Z_PK''', (jid, cursor)).fetchall()
        for pk, item, path, kind in records:
            status = 'lido' if ready(media_root, item, path, kind) else 'midia_pendente'
            db.execute('INSERT INTO messages(slot,pk,status) VALUES (?,?,?)', (slot, pk, status))
            cursor = pk
        db.execute('UPDATE groups SET scan_cursor=? WHERE slot=?', (cursor, slot))
    # Recheck only pending IDs every invocation, regardless of scan cursor.
    for slot, pk in db.execute("SELECT slot,pk FROM messages WHERE status='midia_pendente'").fetchall():
        jid = JIDS[slot - 1]
        record = chat.execute('''SELECT m.ZMEDIAITEM,i.ZMEDIALOCALPATH,m.ZMESSAGETYPE FROM ZWAMESSAGE m
            JOIN ZWACHATSESSION s ON s.Z_PK=m.ZCHATSESSION
            LEFT JOIN ZWAMEDIAITEM i ON i.Z_PK=m.ZMEDIAITEM
            WHERE s.ZCONTACTJID=? AND m.Z_PK=?''', (jid, pk)).fetchone()
        if record and ready(media_root, *record):
            db.execute("UPDATE messages SET status='lido' WHERE slot=? AND pk=? AND status='midia_pendente'", (slot, pk))
    for slot in range(1, 4):
        advance(db, slot)


def acknowledge(db, pk, status, reference):
    if not reference or not reference.strip() or len(reference) > 256:
        raise ValueError('a nonempty verified reference is required')
    rows = db.execute('SELECT slot,status FROM messages WHERE pk=?', (pk,)).fetchall()
    if len(rows) != 1:
        raise ValueError('unknown or ambiguous message ID')
    slot, old = rows[0]
    required = 'lido' if status == 'processado' else 'processado'
    if old != required:
        raise ValueError('invalid acknowledgement transition')
    # Local audit only: store a digest, not the reference or any financial payload.
    digest = hashlib.sha256(reference.encode()).hexdigest()
    db.execute('UPDATE messages SET status=?, ack_digest=?, ack_at=? WHERE slot=? AND pk=? AND status=?',
               (status, digest, int(time.time()), slot, pk, old))
    advance(db, slot)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=DEFAULT_DB)
    parser.add_argument('--state', type=Path, default=DEFAULT_STATE)
    parser.add_argument('--media-root', type=Path, default=DEFAULT_MEDIA)
    parser.add_argument('--ack', type=int)
    parser.add_argument('--status', choices=('processado', 'lancado'))
    parser.add_argument('--verified-reference')
    args = parser.parse_args()
    if args.ack is None and (args.status or args.verified_reference):
        parser.error('--status and --verified-reference require --ack')
    if args.ack is not None and (args.ack <= 0 or not args.status):
        parser.error('--ack requires positive Z_PK and --status')
    args.state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    old_mask = os.umask(0o077)
    try:
        with sqlite3.connect(args.state, timeout=15) as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS groups(slot INTEGER PRIMARY KEY, watermark INTEGER NOT NULL, scan_cursor INTEGER NOT NULL)')
            db.execute('''CREATE TABLE IF NOT EXISTS messages(
                slot INTEGER NOT NULL, pk INTEGER NOT NULL, status TEXT NOT NULL,
                ack_digest TEXT, ack_at INTEGER, PRIMARY KEY(slot,pk))''')
            if args.ack is not None:
                acknowledge(db, args.ack, args.status, args.verified_reference)
            else:
                with source(args.db) as chat:
                    discover(db, chat, args.media_root)
            pending = db.execute("SELECT slot,pk,status FROM messages WHERE status IN ('lido','midia_pendente') ORDER BY slot,pk").fetchall()
        if args.ack is None:
            health = health_line(args.db)
            if health:
                print(health)
            if pending:
                for slot, pk, status in pending:
                    print(f'{slot}:{pk}:{status}')
            elif not health:
                print('idle')
        else:
            print('acknowledged')
    finally:
        os.umask(old_mask)


if __name__ == '__main__':
    try:
        main()
    except BrokenPipeError:
        sys.exit(0)
    except (sqlite3.Error, OSError, ValueError) as exc:
        # Exit 0 with a stable health line so the cron hash changes and the agent can notify.
        # Never expose SQL, filesystem paths, message text or references in cron logs.
        print('health:db_unreachable')
        print(f'monitor error: {type(exc).__name__}', file=sys.stderr)
        sys.exit(0)
