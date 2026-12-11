#!/usr/bin/env python3
"""Fila WAHA pessoal → Financeiro / aviso 1:1 / fallback Alfred.

Uma bolha = uma linha. Sem agrupar. Stdout vazio no tick saudável.
Não imprime token, JID, corpo nem valor.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
HOME = Path(__file__).resolve().parents[1]
STATE_DIR = HOME / "state"
DB = Path(os.environ.get("WAHA_FILA_DB", STATE_DIR / "waha-fila.sqlite"))
ALLOW = Path(os.environ.get("WAHA_FILA_ALLOWLIST", STATE_DIR / "waha-fila-allowlist.json"))
SIDECAR_DIR = STATE_DIR / "waha-fila-sidecars"
MEDIA_DIR = STATE_DIR / "waha-fila-media"
LOCK = STATE_DIR / "waha-fila.lock"
API_KEY_FILE = Path(
    os.environ.get("WAHA_PESSOAL_KEY", "/Users/viniciushugenthobler/waha-pessoal/.api-key")
)
BASE = os.environ.get("WAHA_PESSOAL_BASE", "http://127.0.0.1:3020").rstrip("/")
ENV_FILE = HOME / ".env"
NO_DISPATCH = os.environ.get("WAHA_FILA_NO_DISPATCH", "") == "1"
ZEUS_COOLDOWN_SEC = 30 * 60
MSG_LIMIT = 30
HERMES = os.environ.get("HERMES_BIN", "hermes")
FIN_ENV = Path.home() / ".hermes/profiles/financeiro/.env"
JA_INCLUIDO = "Item já incluído do sistema"
CHECKMARK = "✅"


def _now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip().strip("'").strip('"')
    return env


def load_allowlist() -> dict:
    data = json.loads(ALLOW.read_text(encoding="utf-8"))
    nomes = [n.strip() for n in (data.get("financeiro_nomes") or []) if str(n).strip()]
    patrao = [n.strip() for n in (data.get("patrao_nomes_1a1") or []) if str(n).strip()]
    if not nomes:
        raise SystemExit("allowlist financeiro_nomes vazia")
    return {"financeiro_nomes": nomes, "patrao_nomes_1a1": patrao}


def api_key() -> str:
    return API_KEY_FILE.read_text(encoding="utf-8").strip()


def waha_get(session: str, path: str, timeout: int = 20) -> tuple[int, object]:
    url = f"{BASE}{path}"
    req = urllib.request.Request(url, headers={"X-Api-Key": api_key()})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode())
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            body = json.loads(raw.decode())
        except Exception:
            body = {"error": "http"}
        return exc.code, body
    except Exception:
        return 0, {"error": "down"}


def waha_post(path: str, payload: dict, timeout: int = 30) -> tuple[int, object]:
    url = f"{BASE}{path}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"X-Api-Key": api_key(), "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if not raw:
                return resp.status, {}
            try:
                return resp.status, json.loads(raw.decode())
            except Exception:
                return resp.status, {}
    except urllib.error.HTTPError as exc:
        return exc.code, {}
    except Exception:
        return 0, {}


def waha_put(path: str, payload: dict, timeout: int = 20) -> tuple[int, object]:
    url = f"{BASE}{path}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        method="PUT",
        headers={"X-Api-Key": api_key(), "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if not raw:
                return resp.status, {}
            try:
                return resp.status, json.loads(raw.decode())
            except Exception:
                return resp.status, {}
    except urllib.error.HTTPError as exc:
        return exc.code, {}
    except Exception:
        return 0, {}


def waha_bytes(path: str, timeout: int = 60) -> tuple[int, str, bytes]:
    url = path if path.startswith("http") else f"{BASE}{path}"
    req = urllib.request.Request(url, headers={"X-Api-Key": api_key()})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, str(resp.headers.get("content-type") or ""), resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, "", b""
    except Exception:
        return 0, "", b""


def media_api_path(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        return ""
    if raw.startswith("/api/files/"):
        return raw
    parsed = urllib.parse.urlparse(raw)
    host_ok = parsed.hostname in {"127.0.0.1", "localhost"}
    port_ok = parsed.port in {3020, None}
    if host_ok and port_ok and parsed.path.startswith("/api/files/"):
        return parsed.path + (("?" + parsed.query) if parsed.query else "")
    return ""


def media_ext(mimetype: str, filename: str) -> str:
    name = (filename or "").rsplit("/", 1)[-1]
    if "." in name:
        suf = name.rsplit(".", 1)[-1].lower()
        if suf.isalnum() and 1 <= len(suf) <= 8:
            return suf
    mapping = {
        "application/pdf": "pdf",
        "image/jpeg": "jpg",
        "image/jpg": "jpg",
        "image/png": "png",
        "image/webp": "webp",
        "audio/ogg": "ogg",
        "audio/mpeg": "mp3",
        "audio/mp4": "m4a",
        "video/mp4": "mp4",
        "application/zip": "zip",
    }
    return mapping.get((mimetype or "").split(";")[0].strip(), "bin")


def save_media_bytes(pk: int, blob: bytes, mimetype: str, filename: str) -> Path | None:
    if not blob:
        return None
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(MEDIA_DIR, 0o700)
    path = MEDIA_DIR / f"{pk}.{media_ext(mimetype, filename)}"
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(blob)
    tmp.replace(path)
    os.chmod(path, 0o600)
    return path


def download_media(media: dict | None, pk: int) -> dict:
    out: dict = {
        "media_path": None,
        "media_sha256": None,
        "media_bytes": 0,
        "media_mimetype": None,
        "media_filename": None,
    }
    if not isinstance(media, dict):
        return out
    mime = str(media.get("mimetype") or "")
    filename = str(media.get("filename") or "")
    out["media_mimetype"] = mime or None
    out["media_filename"] = filename or None
    path = media_api_path(str(media.get("url") or ""))
    if not path:
        return out
    status, ctype, blob = waha_bytes(path)
    if status != 200 or not blob:
        return out
    saved = save_media_bytes(pk, blob, mime or ctype, filename)
    if not saved:
        return out
    out["media_path"] = str(saved)
    out["media_sha256"] = hashlib.sha256(blob).hexdigest()
    out["media_bytes"] = len(blob)
    if not out["media_mimetype"] and ctype:
        out["media_mimetype"] = ctype.split(";")[0].strip()
    return out


def working_session() -> str | None:
    code, body = waha_get("", "/api/sessions?all=true")
    if code != 200 or not isinstance(body, list):
        return None
    for item in body:
        if isinstance(item, dict) and item.get("status") == "WORKING" and item.get("name"):
            return str(item["name"])
    return None


def is_group_id(chat_id: str) -> bool:
    return str(chat_id).endswith("@g.us")


def classify(
    *,
    from_me: bool,
    is_group: bool,
    chat_name: str,
    patrao_in_group: bool | None,
    financeiro_nomes: list[str],
    patrao_1a1: bool,
) -> str:
    if from_me:
        return "drop"
    name = (chat_name or "").strip()
    if not is_group:
        return "fallback" if patrao_1a1 else "dm_aviso"
    if name in financeiro_nomes:
        if patrao_in_group is False:
            return "drop"
        return "financeiro"
    if patrao_in_group is False:
        return "drop"
    return "perguntar"


def connect() -> sqlite3.Connection:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    SIDECAR_DIR.mkdir(parents=True, exist_ok=True)
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(MEDIA_DIR, 0o700)
    con = sqlite3.connect(DB)
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS messages (
            pk INTEGER PRIMARY KEY,
            waha_id TEXT UNIQUE NOT NULL,
            chat_id TEXT NOT NULL,
            chat_name TEXT,
            is_group INTEGER NOT NULL,
            from_me INTEGER NOT NULL,
            participant TEXT,
            ts INTEGER NOT NULL,
            dest TEXT NOT NULL,
            status TEXT NOT NULL,
            has_media INTEGER NOT NULL DEFAULT 0,
            ingested_at TEXT NOT NULL
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS watermarks (
            chat_id TEXT PRIMARY KEY,
            last_ts INTEGER NOT NULL,
            last_waha_id TEXT
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS meta (
            k TEXT PRIMARY KEY,
            v TEXT NOT NULL
        )
        """
    )
    cols = {row[1] for row in con.execute("PRAGMA table_info(messages)").fetchall()}
    if "reacted" not in cols:
        con.execute("ALTER TABLE messages ADD COLUMN reacted INTEGER NOT NULL DEFAULT 0")
    con.commit()
    return con


def meta_get(con: sqlite3.Connection, key: str) -> str:
    row = con.execute("SELECT v FROM meta WHERE k = ?", (key,)).fetchone()
    return row[0] if row else ""


def meta_set(con: sqlite3.Connection, key: str, value: str) -> None:
    con.execute(
        "INSERT INTO meta(k, v) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
        (key, value),
    )


def write_sidecar(pk: int, payload: dict) -> None:
    path = SIDECAR_DIR / f"{pk}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    os.chmod(path, 0o600)


def acquire_lock() -> int | None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def hermes_oneshot(profile: str, query_file: Path, max_turns: int = 16) -> int:
    cmd = [
        HERMES,
        "-p",
        profile,
        "chat",
        "--oneshot",
        "-Q",
        "--source",
        "cli",
        "--max-turns",
        str(max_turns),
        "--query-file",
        str(query_file),
    ]
    env = os.environ.copy()
    env.pop("HERMES_HOME", None)
    try:
        proc = subprocess.run(
            cmd,
            env=env,
            cwd=str(HOME),
            timeout=240,
            capture_output=True,
            text=True,
        )
        return proc.returncode
    except subprocess.TimeoutExpired:
        return 124


def slack_dm(text: str) -> bool:
    env = load_env(ENV_FILE)
    token = os.environ.get("SLACK_BOT_TOKEN", "") or env.get("SLACK_BOT_TOKEN", "")
    channel = os.environ.get("SLACK_HOME_CHANNEL", "") or env.get("SLACK_HOME_CHANNEL", "")
    if not token or not channel:
        return False
    data = urllib.parse.urlencode(
        {"channel": channel, "text": text, "unfurl_links": "false"}
    ).encode()
    req = urllib.request.Request(
        "https://slack.com/api/chat.postMessage",
        data=data,
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode())
        return bool(body.get("ok"))
    except Exception:
        return False


def ping_zeus(con: sqlite3.Connection, kind: str, detail: str) -> None:
    last = meta_get(con, f"ping_{kind}")
    now = datetime.now(timezone.utc).timestamp()
    if last:
        try:
            if now - float(last) < ZEUS_COOLDOWN_SEC:
                return
        except ValueError:
            pass
    qdir = HOME / "cache" / "scratch"
    qdir.mkdir(parents=True, exist_ok=True)
    qfile = qdir / f"waha-fila-zeus-{kind}.md"
    qfile.write_text(
        "Evento da fila WAHA pessoal. Não operes. Não posts. "
        f"Tipo: {kind}. {detail} Alfred trata o fallback se houver. "
        "Responde só: ciente.\n",
        encoding="utf-8",
    )
    if NO_DISPATCH:
        meta_set(con, f"ping_{kind}", str(now))
        con.commit()
        return
    code = hermes_oneshot("zeus", qfile, max_turns=2)
    if code == 0:
        meta_set(con, f"ping_{kind}", str(now))
        con.commit()


def self_test() -> int:
    fin = ["Marketplace FINANCEIRO", "Saídas da empresa"]
    assert (
        classify(
            from_me=True,
            is_group=True,
            chat_name="Marketplace FINANCEIRO",
            patrao_in_group=True,
            financeiro_nomes=fin,
            patrao_1a1=False,
        )
        == "drop"
    )
    assert (
        classify(
            from_me=False,
            is_group=True,
            chat_name="Marketplace FINANCEIRO",
            patrao_in_group=True,
            financeiro_nomes=fin,
            patrao_1a1=False,
        )
        == "financeiro"
    )
    assert (
        classify(
            from_me=False,
            is_group=True,
            chat_name="Marketplace FINANCEIRO",
            patrao_in_group=False,
            financeiro_nomes=fin,
            patrao_1a1=False,
        )
        == "drop"
    )
    assert (
        classify(
            from_me=False,
            is_group=False,
            chat_name="João",
            patrao_in_group=None,
            financeiro_nomes=fin,
            patrao_1a1=False,
        )
        == "dm_aviso"
    )
    assert (
        classify(
            from_me=False,
            is_group=False,
            chat_name="Vinicius",
            patrao_in_group=None,
            financeiro_nomes=fin,
            patrao_1a1=True,
        )
        == "fallback"
    )
    assert (
        classify(
            from_me=False,
            is_group=True,
            chat_name="Licitações",
            patrao_in_group=True,
            financeiro_nomes=fin,
            patrao_1a1=False,
        )
        == "perguntar"
    )
    assert (
        classify(
            from_me=False,
            is_group=True,
            chat_name="Licitações",
            patrao_in_group=False,
            financeiro_nomes=fin,
            patrao_1a1=False,
        )
        == "drop"
    )
    assert media_api_path("") == ""
    assert media_api_path("/api/files/x.pdf") == "/api/files/x.pdf"
    assert media_api_path("http://127.0.0.1:3020/api/files/x.pdf") == "/api/files/x.pdf"
    assert media_api_path("http://evil.example/api/files/x.pdf") == ""
    assert media_ext("application/pdf", "") == "pdf"
    assert media_ext("image/jpeg", "a.JPG") == "jpg"
    print("self-test ok")
    return 0


def chats_overview(session: str) -> list[dict]:
    seen: dict[str, dict] = {}
    code, body = waha_get(session, f"/api/{session}/chats/overview")
    if code == 200 and isinstance(body, list):
        for chat in body:
            if isinstance(chat, dict) and chat.get("id"):
                seen[str(chat["id"])] = chat
    code, body = waha_get(session, f"/api/{session}/groups")
    if code == 200 and isinstance(body, list):
        for group in body:
            if not isinstance(group, dict):
                continue
            jid = str(group.get("JID") or group.get("id") or "")
            if not jid:
                continue
            name = str(group.get("Name") or group.get("name") or "")
            if jid not in seen:
                seen[jid] = {"id": jid, "name": name}
            elif name and not seen[jid].get("name"):
                seen[jid]["name"] = name
    return list(seen.values())


def group_has_patrao(session: str, chat_id: str, patrao_keys: set[str]) -> bool | None:
    if not patrao_keys:
        return None
    enc = urllib.parse.quote(chat_id, safe="")
    code, body = waha_get(session, f"/api/{session}/groups/{enc}")
    if code != 200 or not isinstance(body, dict):
        return None
    parts = body.get("Participants") or []
    for p in parts:
        if not isinstance(p, dict):
            continue
        for field in ("PhoneNumber", "JID", "LID", "DisplayName"):
            val = str(p.get(field) or "").strip()
            if val and val in patrao_keys:
                return True
            if field == "PhoneNumber" and val:
                digits = "".join(ch for ch in val if ch.isdigit())
                if digits and digits in patrao_keys:
                    return True
    return False


def fetch_messages(session: str, chat_id: str) -> list[dict]:
    enc = urllib.parse.quote(chat_id, safe="")
    code, body = waha_get(
        session,
        f"/api/{session}/chats/{enc}/messages?limit={MSG_LIMIT}&downloadMedia=true",
        timeout=60,
    )
    if code != 200 or not isinstance(body, list):
        return []
    return [m for m in body if isinstance(m, dict)]


def fetch_one(session: str, chat_id: str, waha_id: str) -> dict | None:
    enc = urllib.parse.quote(chat_id, safe="")
    encm = urllib.parse.quote(waha_id, safe="")
    code, body = waha_get(
        session,
        f"/api/{session}/chats/{enc}/messages/{encm}?downloadMedia=true",
        timeout=60,
    )
    if code == 200 and isinstance(body, dict) and body.get("id"):
        return body
    for item in fetch_messages(session, chat_id):
        if str(item.get("id") or "") == waha_id:
            return item
    return None


def resolve_patrao_keys(chats: list[dict], names: list[str]) -> set[str]:
    keys: set[str] = set()
    wanted = {n.casefold() for n in names}
    for c in chats:
        name = str(c.get("name") or "").strip()
        cid = str(c.get("id") or "")
        if name.casefold() in wanted and cid and not is_group_id(cid):
            keys.add(cid)
            keys.add(name)
            digits = "".join(ch for ch in cid.split("@", 1)[0] if ch.isdigit())
            if digits:
                keys.add(digits)
    return keys


def ingest(con: sqlite3.Connection, session: str, allow: dict) -> dict[str, int]:
    chats = chats_overview(session)
    patrao_keys = resolve_patrao_keys(chats, allow["patrao_nomes_1a1"])
    stats = {"chats": 0, "new": 0, "baseline": 0, "financeiro": 0, "dm": 0, "fallback": 0, "perguntar": 0, "skip": 0}
    group_patrao_cache: dict[str, bool | None] = {}
    mapped = set(allow["financeiro_nomes"])
    for chat in chats:
        chat_id = str(chat["id"])
        chat_name = str(chat.get("name") or "")
        grouped = is_group_id(chat_id)
        if grouped and chat_name not in mapped:
            stats["skip"] += 1
            continue
        stats["chats"] += 1
        wm = con.execute(
            "SELECT last_ts FROM watermarks WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        msgs = fetch_messages(session, chat_id)
        max_ts = 0
        max_id = ""
        for m in msgs:
            try:
                ts = int(m.get("timestamp") or 0)
            except (TypeError, ValueError):
                ts = 0
            wid = str(m.get("id") or "")
            if ts > max_ts:
                max_ts = ts
                max_id = wid
        if wm is None:
            if not msgs:
                con.execute(
                    "INSERT INTO watermarks(chat_id, last_ts, last_waha_id) VALUES (?, 0, '')",
                    (chat_id,),
                )
                stats["baseline"] += 1
                continue
            if max_ts:
                con.execute(
                    "INSERT INTO watermarks(chat_id, last_ts, last_waha_id) VALUES (?, ?, ?)",
                    (chat_id, max_ts, max_id),
                )
                stats["baseline"] += 1
            continue
        last_ts = int(wm[0])
        if grouped and chat_id not in group_patrao_cache:
            group_patrao_cache[chat_id] = group_has_patrao(session, chat_id, patrao_keys)
        ordered = sorted(msgs, key=lambda m: int(m.get("timestamp") or 0))
        new_max = last_ts
        new_id = ""
        for m in ordered:
            try:
                ts = int(m.get("timestamp") or 0)
            except (TypeError, ValueError):
                continue
            wid = str(m.get("id") or "")
            if not wid or ts <= last_ts:
                continue
            from_me = bool(m.get("fromMe"))
            patrao_1a1 = (not grouped) and (
                str(chat_name).casefold() in {n.casefold() for n in allow["patrao_nomes_1a1"]}
            )
            dest = classify(
                from_me=from_me,
                is_group=grouped,
                chat_name=chat_name,
                patrao_in_group=group_patrao_cache.get(chat_id) if grouped else None,
                financeiro_nomes=allow["financeiro_nomes"],
                patrao_1a1=patrao_1a1,
            )
            status = "drop" if dest == "drop" else "novo"
            has_media = bool(m.get("hasMedia"))
            cur = con.execute(
                """
                INSERT OR IGNORE INTO messages
                (waha_id, chat_id, chat_name, is_group, from_me, participant, ts, dest, status, has_media, ingested_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wid,
                    chat_id,
                    chat_name,
                    1 if grouped else 0,
                    1 if from_me else 0,
                    str(m.get("participant") or ""),
                    ts,
                    dest,
                    status,
                    1 if has_media else 0,
                    _now_iso(),
                ),
            )
            if cur.rowcount:
                stats["new"] += 1
                pk = con.execute("SELECT pk FROM messages WHERE waha_id = ?", (wid,)).fetchone()[0]
                if dest != "drop":
                    body = m.get("body") if isinstance(m.get("body"), str) else ""
                    payload = {
                        "pk": pk,
                        "waha_id": wid,
                        "chat_id": chat_id,
                        "chat_name": chat_name,
                        "is_group": grouped,
                        "from_me": from_me,
                        "timestamp": ts,
                        "timestamp_iso": datetime.fromtimestamp(ts, TZ).isoformat(
                            timespec="seconds"
                        )
                        if ts
                        else "",
                        "body": body,
                        "has_media": has_media,
                        "dest": dest,
                        "media_path": None,
                        "media_sha256": None,
                        "media_bytes": 0,
                    }
                    if has_media:
                        payload.update(download_media(m.get("media"), pk))
                    write_sidecar(pk, payload)
                if dest == "financeiro":
                    stats["financeiro"] += 1
                elif dest == "dm_aviso":
                    stats["dm"] += 1
                elif dest == "fallback":
                    stats["fallback"] += 1
                elif dest == "perguntar":
                    stats["perguntar"] += 1
            if ts > new_max:
                new_max = ts
                new_id = wid
        if new_max > last_ts:
            con.execute(
                "UPDATE watermarks SET last_ts = ?, last_waha_id = ? WHERE chat_id = ?",
                (new_max, new_id, chat_id),
            )
    con.commit()
    return stats


def pending(con: sqlite3.Connection, dest: str) -> list[int]:
    rows = con.execute(
        "SELECT pk FROM messages WHERE dest = ? AND status = 'novo' ORDER BY pk",
        (dest,),
    ).fetchall()
    return [int(r[0]) for r in rows]


def sidecar_payload(pk: int) -> dict:
    path = SIDECAR_DIR / f"{pk}.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def sidecar_media_ok(pk: int) -> bool:
    data = sidecar_payload(pk)
    media_path = data.get("media_path")
    if not media_path:
        return False
    p = Path(str(media_path))
    return p.is_file() and p.stat().st_size > 0


def retry_missing_media(con: sqlite3.Connection, session: str) -> None:
    rows = con.execute(
        """
        SELECT pk, waha_id, chat_id FROM messages
        WHERE has_media = 1 AND dest != 'drop'
          AND status IN ('novo', 'midia_pendente')
        ORDER BY pk
        """
    ).fetchall()
    for pk, waha_id, chat_id in rows:
        if sidecar_media_ok(int(pk)):
            continue
        msg = fetch_one(session, str(chat_id), str(waha_id))
        if not msg:
            continue
        extra = download_media(msg.get("media"), int(pk))
        if not extra.get("media_path"):
            continue
        payload = sidecar_payload(int(pk))
        payload.update(extra)
        payload["has_media"] = True
        write_sidecar(int(pk), payload)
        if str(con.execute("SELECT status FROM messages WHERE pk = ?", (pk,)).fetchone()[0]) == "midia_pendente":
            con.execute("UPDATE messages SET status = 'novo' WHERE pk = ?", (pk,))
    con.commit()


def verificar_hash_aplicado(sha: str) -> str:
    digest = (sha or "").strip().lower()
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        return "erro"
    env = load_env(FIN_ENV)
    base = (env.get("FINANCE_TENANT_API_URL") or "").rstrip("/")
    key = env.get("FINANCE_TENANT_API_KEY") or ""
    if not base or not key:
        return "erro"
    payload = json.dumps({"sha256": digest}).encode()
    req = urllib.request.Request(
        f"{base}/comprovantes/verificar-hash",
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json", "X-Finance-Tenant-Key": key},
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode())
    except Exception:
        return "erro"
    if not isinstance(data, dict):
        return "erro"
    if data.get("duplicado_aplicado") is True:
        return "duplicado"
    if data.get("duplicado_aplicado") is False:
        return "novo"
    return "erro"


def reply_ids(waha_id: str) -> list[str]:
    wid = (waha_id or "").strip()
    if not wid:
        return []
    out = [wid]
    parts = wid.split("_")
    if len(parts) >= 3 and parts[2] and parts[2] not in out:
        out.append(parts[2])
    return out


def send_ja_incluido(session: str, chat_id: str, waha_id: str) -> bool:
    for reply_to in reply_ids(waha_id):
        code, _ = waha_post(
            "/api/sendText",
            {
                "session": session,
                "chatId": chat_id,
                "text": JA_INCLUIDO,
                "reply_to": reply_to,
                "linkPreview": False,
            },
        )
        if 200 <= int(code) < 300:
            return True
    return False


def put_checkmark(session: str, waha_id: str, chat_id: str = "") -> bool:
    for message_id in reply_ids(waha_id):
        payloads = [{"session": session, "messageId": message_id, "reaction": CHECKMARK}]
        if chat_id:
            payloads.append(
                {
                    "session": session,
                    "messageId": message_id,
                    "chatId": chat_id,
                    "reaction": CHECKMARK,
                }
            )
        for payload in payloads:
            code, _ = waha_put("/api/reaction", payload)
            if 200 <= int(code) < 300:
                return True
    return False


def retry_reactions(con: sqlite3.Connection, session: str) -> None:
    rows = con.execute(
        """
        SELECT pk, waha_id, chat_id FROM messages
        WHERE reacted = 0 AND from_me = 0 AND dest IN ('financeiro', 'fallback', 'perguntar')
        ORDER BY pk
        """
    ).fetchall()
    for pk, waha_id, chat_id in rows:
        if put_checkmark(session, str(waha_id or ""), str(chat_id or "")):
            con.execute("UPDATE messages SET reacted = 1 WHERE pk = ?", (pk,))
            con.commit()


def handle_hash_duplicados(con: sqlite3.Connection, session: str) -> None:
    rows = con.execute(
        """
        SELECT pk FROM messages
        WHERE dest = 'financeiro' AND status = 'novo' AND has_media = 1
        ORDER BY pk
        """
    ).fetchall()
    for (pk,) in rows:
        data = sidecar_payload(int(pk))
        sha = str(data.get("media_sha256") or "")
        if not sha:
            continue
        verdict = verificar_hash_aplicado(sha)
        if verdict != "duplicado":
            continue
        chat_id = str(data.get("chat_id") or "")
        waha_id = str(data.get("waha_id") or "")
        if not send_ja_incluido(session, chat_id, waha_id):
            ping_zeus(con, "reply_dup_falhou", "PDF duplicado sem reply no grupo.")
            continue
        con.execute("UPDATE messages SET status = 'duplicado' WHERE pk = ?", (pk,))
        con.commit()


def pending_dispatch(con: sqlite3.Connection, dest: str) -> list[int]:
    ready: list[int] = []
    for pk in pending(con, dest):
        has_media = con.execute(
            "SELECT has_media FROM messages WHERE pk = ?", (pk,)
        ).fetchone()
        if has_media and int(has_media[0]) == 1 and not sidecar_media_ok(pk):
            continue
        ready.append(pk)
    return ready


def mark(con: sqlite3.Connection, pks: list[int], status: str) -> None:
    con.executemany(
        "UPDATE messages SET status = ? WHERE pk = ?",
        [(status, pk) for pk in pks],
    )
    con.commit()


def dispatch_financeiro(con: sqlite3.Connection, pks: list[int]) -> None:
    if not pks or NO_DISPATCH:
        return
    qdir = HOME / "cache" / "scratch"
    qdir.mkdir(parents=True, exist_ok=True)
    qfile = qdir / "waha-fila-financeiro.md"
    listed = ",".join(str(p) for p in pks)
    qfile.write_text(
        "Pedido via Zeus/Alfred. Fonte: fila WAHA pessoal do Alfred, não o WhatsApp Desktop.\n"
        "Não pagues. Não envies WhatsApp. Sem valor, CNPJ ou token no Slack.\n"
        f"Sqlite: {DB}\n"
        f"Sidecars: {SIDECAR_DIR}/<pk>.json\n"
        f"PKs (uma mensagem cada, sem agrupar na descoberta): {listed}\n"
        "Carrega financeiro, financeiro-operacao e whatsapp-financeiro. "
        "Aplica a decisão canônica por mensagem. Rajada só na interpretação, como já fazes.\n"
        "Se has_media: usa sidecar.media_path como media.local_path — arquivo no disco, SHA no sidecar. "
        "Não uses Desktop MCP. Sem media_path: ACK midia_pendente e para.\n"
        f"ACK: {sys.executable} {Path(__file__).resolve()} --ack <pk> processado\n"
        "Mídia ausente: deixa midia_pendente, não descarta.\n",
        encoding="utf-8",
    )
    code = hermes_oneshot("financeiro", qfile, max_turns=20)
    mark(con, pks, "encaminhado" if code == 0 else "erro")


def dispatch_perguntar(con: sqlite3.Connection, pks: list[int]) -> None:
    if not pks:
        return
    grouped: dict[str, list[int]] = {}
    for pk in pks:
        data = sidecar_payload(int(pk))
        name = str(data.get("chat_name") or "").strip() or "grupo sem nome"
        grouped.setdefault(name, []).append(int(pk))
    now = datetime.now(timezone.utc).timestamp()
    for name, bunch in grouped.items():
        key = "ask_" + hashlib.sha256(name.encode()).hexdigest()[:16]
        last = meta_get(con, key)
        if last:
            try:
                if now - float(last) < 24 * 3600:
                    mark(con, bunch, "perguntado")
                    continue
            except ValueError:
                pass
        if NO_DISPATCH:
            mark(con, bunch, "perguntado")
            continue
        text = (
            f"Grupo «{name}» não está na lista do Financeiro. "
            "Não encaminhei a ninguém. Como procedo?"
        )
        ok = slack_dm(text)
        mark(con, bunch, "perguntado" if ok else "erro")
        if ok:
            meta_set(con, key, str(now))
            con.commit()
        else:
            ping_zeus(con, "perguntar_falhou", "aviso de grupo sem mapa não saiu na DM.")


def dispatch_fallback(con: sqlite3.Connection, pks: list[int]) -> None:
    if not pks:
        return
    ping_zeus(con, "fallback", f"pks={len(pks)} o Alfred trata com modelo.")
    if NO_DISPATCH:
        return
    qdir = HOME / "cache" / "scratch"
    qdir.mkdir(parents=True, exist_ok=True)
    qfile = qdir / "waha-fila-alfred.md"
    listed = ",".join(str(p) for p in pks)
    qfile.write_text(
        "1:1 do Patrão no número do Alfred. Não é grupo. Não despaches o Financeiro.\n"
        "Não respondas 1:1 no WhatsApp. Sem gastar. Sem token no chat.\n"
        f"Sqlite: {DB}\n"
        f"Sidecars: {SIDECAR_DIR}/<pk>.json\n"
        f"PKs: {listed}\n"
        "Lê o sidecar. Não encaminhes ao Financeiro, ao PCP nem a outro bot. "
        "Se for pessoal, resolve tu. "
        f"ACK: {sys.executable} {Path(__file__).resolve()} --ack <pk> processado\n",
        encoding="utf-8",
    )
    code = hermes_oneshot("alfred", qfile, max_turns=12)
    mark(con, pks, "fallback_aberto" if code == 0 else "erro")


def dispatch_dm(con: sqlite3.Connection, pks: list[int]) -> None:
    if not pks:
        return
    lines = []
    for pk in pks:
        path = SIDECAR_DIR / f"{pk}.json"
        who = "alguém"
        snippet = ""
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            who = (data.get("chat_name") or who).strip() or who
            snippet = (data.get("body") or "").replace("\n", " ").strip()
            if len(snippet) > 80:
                snippet = snippet[:77] + "..."
        bit = f"{who}"
        if snippet:
            bit += f": {snippet}"
        lines.append(bit)
    text = (
        "1:1 no número do Alfred. Não respondi no WhatsApp. "
        + " | ".join(lines)
    )
    if NO_DISPATCH:
        return
    ok = slack_dm(text)
    mark(con, pks, "avisado" if ok else "erro")
    if not ok:
        ping_zeus(con, "dm_falhou", "aviso 1:1 não saiu na DM do Alfred.")


def tick() -> str:
    fd = acquire_lock()
    if fd is None:
        return ""
    try:
        allow = load_allowlist()
        session = working_session()
        con = connect()
        if not session:
            ping_zeus(con, "waha_down", "sessão WAHA pessoal fora de WORKING.")
            return ""
        ingest(con, session, allow)
        retry_missing_media(con, session)
        retry_reactions(con, session)
        handle_hash_duplicados(con, session)
        dm = pending(con, "dm_aviso")
        ask = pending(con, "perguntar")
        fb = pending_dispatch(con, "fallback")
        dispatch_dm(con, dm)
        dispatch_perguntar(con, ask)
        dispatch_fallback(con, fb)
        return ""
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def ack(pk: int, status: str) -> int:
    allowed = {"processado", "lido", "midia_pendente", "lancado", "drop", "erro", "duplicado", "perguntado"}
    if status not in allowed:
        print("ack status invalido", file=sys.stderr)
        return 2
    con = connect()
    cur = con.execute("UPDATE messages SET status = ? WHERE pk = ?", (status, pk))
    con.commit()
    if cur.rowcount != 1:
        print("ack pk ausente", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str]) -> int:
    if "--self-test" in argv:
        return self_test()
    if "--ack" in argv:
        i = argv.index("--ack")
        if i + 2 >= len(argv):
            print("uso: --ack PK status", file=sys.stderr)
            return 2
        return ack(int(argv[i + 1]), argv[i + 2])
    if "--reply-ja-incluido" in argv:
        i = argv.index("--reply-ja-incluido")
        if i + 1 >= len(argv):
            print("uso: --reply-ja-incluido PK", file=sys.stderr)
            return 2
        pk = int(argv[i + 1])
        session = working_session()
        if not session:
            print("session down", file=sys.stderr)
            return 1
        data = sidecar_payload(pk)
        chat_id = str(data.get("chat_id") or "")
        waha_id = str(data.get("waha_id") or "")
        if not send_ja_incluido(session, chat_id, waha_id):
            print("reply falhou", file=sys.stderr)
            return 1
        return ack(pk, "duplicado")
    if "--tick" in argv or len(argv) == 1:
        print(tick(), end="")
        return 0
    print("uso: --tick | --self-test | --ack PK status", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
