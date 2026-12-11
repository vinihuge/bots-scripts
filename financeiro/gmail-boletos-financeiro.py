#!/usr/bin/env python3
"""Gmail discovery for approved boleto senders. Local ACK only.

First run stores a baseline at now (no backfill). Stdout is g:id:status or idle.
Never prints subject, from, body, filenames or payment codes.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROFILE = Path.home() / ".hermes/profiles/financeiro"
TOKEN_PATH = PROFILE / "google_token.json"
DEFAULT_STATE = PROFILE / "state/gmail-boletos.sqlite"
ALLOWED_DOMAINS = ("platinumfomento.com.br", "platinumfidc.com.br")
ALLOWED_EXACT = ("marcia.faturamento@tacosola.com.br",)


def load_token():
    data = json.loads(TOKEN_PATH.read_text())
    expiry = datetime.fromisoformat(str(data["expiry"]).replace("Z", "+00:00"))
    if expiry <= datetime.now(timezone.utc):
        body = urllib.parse.urlencode(
            {
                "client_id": data["client_id"],
                "client_secret": data["client_secret"],
                "refresh_token": data["refresh_token"],
                "grant_type": "refresh_token",
            }
        ).encode()
        req = urllib.request.Request("https://oauth2.googleapis.com/token", data=body, method="POST")
        with urllib.request.urlopen(req, timeout=30) as resp:
            tok = json.loads(resp.read().decode())
        data["token"] = tok["access_token"]
        seconds = int(tok.get("expires_in", 3600))
        data["expiry"] = (
            datetime.now(timezone.utc) + timedelta(seconds=seconds)
        ).isoformat().replace("+00:00", "Z")
        old = os.umask(0o077)
        try:
            TOKEN_PATH.write_text(json.dumps(data, indent=2))
        finally:
            os.umask(old)
    return data["token"]


def gmail(access, path, params=None, method="GET", body=None):
    query = ("?" + urllib.parse.urlencode(params, doseq=True)) if params else ""
    req = urllib.request.Request(
        f"https://gmail.googleapis.com/gmail/v1/users/me/{path}{query}",
        data=body,
        method=method,
        headers={"Authorization": f"Bearer {access}", "Accept": "application/json"},
    )
    if body is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read()
        return json.loads(raw.decode()) if raw else {}


def sender_allowed(from_header: str) -> bool:
    value = (from_header or "").lower()
    if "<" in value and ">" in value:
        value = value[value.rfind("<") + 1 : value.rfind(">")].strip()
    else:
        value = value.strip()
    if value in ALLOWED_EXACT:
        return True
    return any(value.endswith("@" + domain) for domain in ALLOWED_DOMAINS)


def header_map(payload):
    out = {}
    for item in (payload or {}).get("headers") or []:
        name = (item.get("name") or "").lower()
        if name:
            out[name] = item.get("value") or ""
    return out


def list_candidates(access, after_day: str):
    q = (
        "(from:platinumfomento.com.br OR from:platinumfidc.com.br "
        "OR from:marcia.faturamento@tacosola.com.br) "
        f"after:{after_day}"
    )
    page = None
    ids = []
    while True:
        params = {"q": q, "maxResults": 100}
        if page:
            params["pageToken"] = page
        data = gmail(access, "messages", params)
        for item in data.get("messages") or []:
            if item.get("id"):
                ids.append(item["id"])
        page = data.get("nextPageToken")
        if not page:
            break
    return ids


def inspect(access, msgid):
    data = gmail(
        access,
        f"messages/{msgid}",
        {
            "format": "metadata",
            "metadataHeaders": ["From"],
        },
    )
    headers = header_map(data.get("payload") or {})
    internal = int(data.get("internalDate") or 0)
    payload = data.get("payload") or {}
    parts = payload.get("parts") or []
    if not parts and payload.get("filename"):
        parts = [payload]
    stack = list(parts)
    has_pdf = False
    while stack:
        part = stack.pop()
        stack.extend(part.get("parts") or [])
        filename = (part.get("filename") or "").lower()
        mime = (part.get("mimeType") or "").lower()
        if filename.endswith(".pdf") or mime == "application/pdf":
            has_pdf = True
            break
    return {
        "id": msgid,
        "internalDate": internal,
        "allowed": sender_allowed(headers.get("from", "")),
        "has_pdf": has_pdf,
    }


def discover(db, access):
    row = db.execute("SELECT baseline_ms FROM meta WHERE id=1").fetchone()
    now_ms = int(time.time() * 1000)
    if row is None:
        db.execute("INSERT INTO meta(id, baseline_ms) VALUES (1, ?)", (now_ms,))
        return
    baseline = row[0]
    # Gmail after: is the calendar day; keep a one-day overlap and filter by ms.
    overlap = datetime.fromtimestamp(max(baseline - 86400000, 0) / 1000, tz=timezone.utc)
    after_day = overlap.strftime("%Y/%m/%d")
    for msgid in list_candidates(access, after_day):
        exists = db.execute("SELECT 1 FROM messages WHERE id=?", (msgid,)).fetchone()
        if exists:
            continue
        info = inspect(access, msgid)
        if not info["allowed"] or info["internalDate"] <= baseline:
            continue
        status = "lido" if info["has_pdf"] else "anexo_pendente"
        db.execute(
            "INSERT INTO messages(id, status, internal_ms) VALUES (?,?,?)",
            (msgid, status, info["internalDate"]),
        )
    for msgid, status in db.execute(
        "SELECT id, status FROM messages WHERE status='anexo_pendente'"
    ):
        info = inspect(access, msgid)
        if info["has_pdf"]:
            db.execute(
                "UPDATE messages SET status='lido' WHERE id=? AND status='anexo_pendente'",
                (msgid,),
            )


def acknowledge(db, msgid, status, reference):
    if not reference or not reference.strip() or len(reference) > 256:
        raise ValueError("a nonempty verified reference is required")
    row = db.execute("SELECT status FROM messages WHERE id=?", (msgid,)).fetchone()
    if row is None:
        raise ValueError("unknown message ID")
    old = row[0]
    required = "lido" if status == "processado" else "processado"
    if old != required:
        raise ValueError("invalid acknowledgement transition")
    digest = hashlib.sha256(reference.encode()).hexdigest()
    db.execute(
        "UPDATE messages SET status=?, ack_digest=?, ack_at=? WHERE id=? AND status=?",
        (status, digest, int(time.time()), msgid, old),
    )


def download_pdfs(access, msgid, out_dir: Path):
    data = gmail(access, f"messages/{msgid}", {"format": "full"})
    headers = header_map(data.get("payload") or {})
    if not sender_allowed(headers.get("from", "")):
        raise ValueError("sender not allowlisted")
    out_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    saved = 0
    stack = [(data.get("payload") or {})]
    while stack:
        part = stack.pop()
        stack.extend(part.get("parts") or [])
        filename = (part.get("filename") or "").lower()
        mime = (part.get("mimeType") or "").lower()
        body = part.get("body") or {}
        att_id = body.get("attachmentId")
        if not att_id:
            continue
        if not (filename.endswith(".pdf") or mime == "application/pdf"):
            continue
        att = gmail(access, f"messages/{msgid}/attachments/{att_id}")
        raw = base64.urlsafe_b64decode(att.get("data") or "")
        if not raw:
            continue
        dest = out_dir / f"{msgid}-{saved}.pdf"
        dest.write_bytes(raw)
        os.chmod(dest, 0o600)
        saved += 1
        print(dest)
    if saved == 0:
        raise ValueError("no pdf attachment")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--ack")
    parser.add_argument("--status", choices=("processado", "lancado"))
    parser.add_argument("--verified-reference")
    parser.add_argument("--download")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.ack is None and (args.status or args.verified_reference):
        parser.error("--status and --verified-reference require --ack")
    if args.ack is not None and not args.status:
        parser.error("--ack requires --status")
    if args.download and not args.out:
        parser.error("--download requires --out")
    args.state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    access = load_token()
    if args.download:
        download_pdfs(access, args.download, args.out)
        return
    old_mask = os.umask(0o077)
    try:
        with sqlite3.connect(args.state, timeout=15) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS meta(id INTEGER PRIMARY KEY, baseline_ms INTEGER NOT NULL)"
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS messages(
                id TEXT PRIMARY KEY, status TEXT NOT NULL, internal_ms INTEGER,
                ack_digest TEXT, ack_at INTEGER)"""
            )
            if args.ack:
                acknowledge(db, args.ack, args.status, args.verified_reference)
                print("acknowledged")
                return
            discover(db, access)
            pending = db.execute(
                "SELECT id, status FROM messages WHERE status IN ('lido','anexo_pendente') ORDER BY id"
            ).fetchall()
        if pending:
            for msgid, status in pending:
                print(f"g:{msgid}:{status}")
            print(f"retry:{time.time_ns()}")
        else:
            print("idle")
    finally:
        os.umask(old_mask)


if __name__ == "__main__":
    try:
        main()
    except (urllib.error.URLError, sqlite3.Error, OSError, ValueError, json.JSONDecodeError, KeyError) as exc:
        print(f"monitor error: {type(exc).__name__}", file=sys.stderr)
        sys.exit(1)
