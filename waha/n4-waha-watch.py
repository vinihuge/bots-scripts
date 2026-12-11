#!/usr/bin/env python3
"""Vigilância só-leitura N4 …5863 na VPS. Stdout vazio = cron no_agent não entrega.

Alerta só se: status != WORKING, reachoutTimelock ativo, messageCapping != NONE,
ou evento account.warning novo. Zero send/restart/QR. Sem token, PIN, E.164.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
LAST4 = "5863"
SESSION = "5551981895863"
SSH_HOST = "deploy@100.120.150.41"
SSH_KEY = Path.home() / ".ssh/papozz_mini"
STATE = Path.home() / ".hermes/profiles/waha/w4b/n4-watch-state.json"
LOG_SINCE = "3m"
MENTION = "<@U0CJLLXKMG8>"


def silent() -> None:
    return


def now_brt() -> datetime:
    return datetime.now(TZ)


def load_state() -> dict:
    if not STATE.is_file():
        return {"posted": {}, "warnings": []}
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"posted": {}, "warnings": []}
    if not isinstance(data, dict):
        return {"posted": {}, "warnings": []}
    data.setdefault("posted", {})
    data.setdefault("warnings", [])
    return data


def save_state(data: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, STATE)
    os.chmod(STATE, 0o600)


def ssh(remote: str, timeout: int = 25) -> subprocess.CompletedProcess[str]:
    cmd = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=12",
        "-i",
        str(SSH_KEY),
        SSH_HOST,
        remote,
    ]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def get_session() -> dict:
    remote = (
        "docker exec -i waha sh -c "
        "'curl -sS --max-time 15 -H \"X-Api-Key: $WAHA_API_KEY\" "
        f"\"http://127.0.0.1:3000/api/sessions/{SESSION}\"'"
    )
    p = ssh(remote)
    if p.returncode != 0:
        raise RuntimeError("ssh_get")
    raw = p.stdout or ""
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("json_get") from exc
    if not isinstance(obj, dict):
        raise RuntimeError("shape_get")
    return obj


def parse_me(obj: dict) -> dict:
    me = obj.get("me") if isinstance(obj.get("me"), dict) else {}
    status = str(obj.get("status") or "")
    tl = me.get("reachoutTimelock")
    active = False
    if isinstance(tl, dict):
        active = bool(tl.get("isActive"))
    elif tl not in (None, "", False, 0):
        active = True
    cap = me.get("messageCapping")
    capping = "NONE"
    if isinstance(cap, dict):
        capping = str(cap.get("cappingStatus") or "NONE")
    mid = str(me.get("id") or "")
    m = re.search(r"(\d{4})@", mid)
    last4 = m.group(1) if m else LAST4
    return {
        "status": status,
        "timelock": active,
        "capping": capping,
        "last4": last4,
        "pushName": me.get("pushName"),
    }


def warning_logs() -> list[dict]:
    remote = (
        f"docker logs waha --since {LOG_SINCE} --timestamps 2>&1 "
        f"| grep -F '{SESSION}' || true"
    )
    try:
        p = ssh(remote, timeout=30)
    except subprocess.TimeoutExpired:
        return []
    if p.returncode not in (0, 1):
        return []
    out = []
    for ln in (p.stdout or "").splitlines():
        m = re.match(r"^(\S+)\s+(\{.*)$", ln)
        if not m:
            continue
        try:
            obj = json.loads(m.group(2))
        except json.JSONDecodeError:
            if '"event":"account.warning"' in ln or "account.warning" in ln:
                eid = re.search(r'"event\.id"\s*:\s*"([^"]+)"', ln)
                out.append({"id": eid.group(1) if eid else m.group(1), "ts": m.group(1)})
            continue
        if obj.get("session") not in (SESSION, None) and obj.get("session") != SESSION:
            # keep if session field missing but line already filtered by grep
            if obj.get("session") and obj.get("session") != SESSION:
                continue
        ev = obj.get("event")
        ev_s = ev if isinstance(ev, str) else ""
        if ev_s != "account.warning":
            continue
        eid = str(obj.get("event.id") or obj.get("id") or m.group(1))
        out.append({"id": eid, "ts": m.group(1), "time": obj.get("time")})
    return out


def fmt_hora(ts_raw: str | None = None) -> str:
    if ts_raw:
        try:
            t = datetime.fromisoformat(ts_raw.replace("Z", "+00:00")).astimezone(TZ)
            return t.strftime("%H:%M")
        except ValueError:
            pass
    return now_brt().strftime("%H:%M")


def emit(lines: list[str]) -> None:
    text = "\n".join(lines).strip()
    if text:
        sys.stdout.write(text + "\n")


def main() -> int:
    state = load_state()
    posted = state.get("posted") if isinstance(state.get("posted"), dict) else {}
    seen = set(state.get("warnings") or [])
    alerts: list[str] = []
    new_warn_ids: list[str] = []
    snapshot = {"status": "?", "timelock": False, "capping": "?"}

    try:
        obj = get_session()
        snap = parse_me(obj)
        snapshot = snap
        if snap["last4"] != LAST4:
            alerts.append(
                f"{MENTION} N4 …{LAST4} {fmt_hora()} BRT — GET last4 inesperado …{snap['last4']} (só leitura, sem restart)"
            )
        if snap["status"] != "WORKING":
            key = f"status:{snap['status']}"
            if posted.get("status") != key:
                alerts.append(
                    f"{MENTION} N4 …{LAST4} {fmt_hora()} BRT — session.status={snap['status']}"
                )
                posted["status"] = key
        else:
            posted.pop("status", None)
        if snap["timelock"]:
            if posted.get("timelock") != "1":
                alerts.append(
                    f"{MENTION} N4 …{LAST4} {fmt_hora()} BRT — reachoutTimelock ativo"
                )
                posted["timelock"] = "1"
        else:
            posted.pop("timelock", None)
        cap = snap["capping"] or "NONE"
        if cap.upper() != "NONE":
            key = f"cap:{cap}"
            if posted.get("capping") != key:
                alerts.append(
                    f"{MENTION} N4 …{LAST4} {fmt_hora()} BRT — messageCapping={cap}"
                )
                posted["capping"] = key
        else:
            posted.pop("capping", None)
        posted.pop("probe", None)
    except (RuntimeError, subprocess.TimeoutExpired, OSError):
        if posted.get("probe") != "fail":
            alerts.append(
                f"{MENTION} N4 …{LAST4} {fmt_hora()} BRT — Erro: GET da sessão falhou (só leitura)"
            )
            posted["probe"] = "fail"

    try:
        for w in warning_logs():
            eid = str(w.get("id") or "")
            if not eid or eid in seen:
                continue
            new_warn_ids.append(eid)
            alerts.append(
                f"{MENTION} N4 …{LAST4} {fmt_hora(w.get('ts'))} BRT — account.warning"
            )
    except (subprocess.TimeoutExpired, OSError):
        pass

    if new_warn_ids:
        seen.update(new_warn_ids)
        # keep last 80 ids
        state["warnings"] = list(seen)[-80:]
    state["posted"] = posted
    state["last_ok"] = {
        "at": now_brt().isoformat(timespec="seconds"),
        "status": snapshot.get("status"),
        "timelock": snapshot.get("timelock"),
        "capping": snapshot.get("capping"),
    }
    save_state(state)
    emit(alerts)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        # nunca dump de traceback (chave/proxy no GET)
        raise SystemExit(0)
