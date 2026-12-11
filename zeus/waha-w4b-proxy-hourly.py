#!/usr/bin/env python3
"""Vigia horário: WAHA HTTP e W4B Android só no proxy.

Stdout vazio = cron no_agent não entrega. Sem token, IP, chave nem serial no Slack.
Falha = DM do Vinícius + post em #infra-esteira-x1 marcando ele e o Matheus.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
HOME = Path.home()
ZEUS = HOME / ".hermes/profiles/zeus"
WAHA_KEY = HOME / "waha/.api-key"
NUMEROS = HOME / ".hermes/profiles/waha/w4b/numeros.json"
WAHA_URL = "http://127.0.0.1:3000/api/sessions?all=true"
SOCKS_PORT = 1080
CONNECT_PORT = 3128
DM = "D0C8VSJ7Y2Z"
CHANNEL = "C0CHS3T79C2"
VINI = "U0ABDHX9FAQ"
MATHEUS = "U0CJLLXKMG8"
EXIT_SERIAL = "RQGL407S0VM"
LABEL = {
    "RXCYA03MSAE": "A17 1",
    "RQGL407S0VM": "A17 2",
    "RQ8R307BLDR": "M21s",
}
ADB_TIMEOUT = 8


def run(cmd: list[str], timeout: int = ADB_TIMEOUT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.5)
        try:
            s.connect(("127.0.0.1", port))
            return True
        except OSError:
            return False


def adb_shell(serial: str, args: list[str]) -> str:
    r = run(["adb", "-s", serial, "shell", *args])
    return (r.stdout or "").strip()


def devices() -> set[str]:
    r = run(["adb", "devices"])
    out: set[str] = set()
    for line in (r.stdout or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            out.add(parts[0])
    return out


def phone_inventory() -> dict[str, str]:
    data = json.loads(NUMEROS.read_text())
    found: dict[str, str] = {}
    for rec in data.get("numbers", {}).values():
        serial = rec.get("device") or ""
        if not serial:
            continue
        found[serial] = LABEL.get(serial, serial[:6])
    return found


def wifi_on(serial: str) -> bool | None:
    raw = adb_shell(serial, ["settings", "get", "global", "wifi_on"])
    if raw not in {"0", "1"}:
        return None
    return raw == "1"


def gnirehtet_running(serial: str) -> bool:
    r = run(["pgrep", "-lf", "gnirehtet"])
    blob = (r.stdout or "") + (r.stderr or "")
    return serial in blob and "run" in blob


def tun_ok(serial: str) -> bool:
    raw = adb_shell(serial, ["ip", "-o", "link"])
    for line in raw.splitlines():
        name = ""
        if ":" in line:
            parts = line.split(":", 2)
            if len(parts) >= 2:
                name = parts[1].split("@", 1)[0].strip()
        if name.startswith("tun") and "UP" in line:
            return True
    return False


def check_phone(serial: str, label: str, online: set[str]) -> list[str]:
    fails: list[str] = []
    if serial not in online:
        return [f"{label}: offline, não dá para confirmar proxy"]
    wifi = wifi_on(serial)
    if wifi is True:
        fails.append(f"{label}: Wi-Fi ligado (proibido)")
    elif wifi is None:
        fails.append(f"{label}: não leu wifi_on")
    if serial == EXIT_SERIAL:
        return fails
    if not tun_ok(serial):
        fails.append(f"{label}: sem tun gnirehtet")
        if not gnirehtet_running(serial):
            fails.append(f"{label}: gnirehtet não está neste aparelho")
    return fails


def waha_sessions() -> tuple[list[str], list[str]]:
    if not WAHA_KEY.is_file():
        return ["WAHA: falta chave da API no Mini"], []
    key = WAHA_KEY.read_text().strip()
    if not key:
        return ["WAHA: chave da API vazia"], []
    req = urllib.request.Request(
        WAHA_URL,
        headers={"X-Api-Key": key, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            payload = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return [f"WAHA: HTTP {exc.code} ao listar sessões"], []
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return ["WAHA: API inacessível"], []
    if not isinstance(payload, list):
        return ["WAHA: resposta de sessões inválida"], []
    fails: list[str] = []
    names: list[str] = []
    for sess in payload:
        if not isinstance(sess, dict):
            continue
        name = str(sess.get("name") or sess.get("session") or "?").strip() or "?"
        names.append(name)
        cfg = sess.get("config") if isinstance(sess.get("config"), dict) else {}
        proxy = cfg.get("proxy") if isinstance(cfg.get("proxy"), dict) else {}
        server = str(proxy.get("server") or "").strip()
        if not server:
            status = str(sess.get("status") or "").strip()
            tag = f"{name} ({status})" if status else name
            fails.append(f"WAHA: sessão {tag} sem proxy")
    return fails, names


def slack_token() -> str:
    env = os.environ.get("SLACK_BOT_TOKEN", "").strip()
    if env:
        return env
    r = run(
        [
            "bash",
            "-lc",
            'set -a; . "$HOME/.hermes/profiles/zeus/.env"; set +a; printf %s "$SLACK_BOT_TOKEN"',
        ],
        timeout=10,
    )
    return (r.stdout or "").strip()


def slack_post(token: str, channel: str, text: str) -> None:
    data = urllib.parse.urlencode(
        {"channel": channel, "text": text, "unfurl_links": "false"}
    ).encode()
    req = urllib.request.Request(
        "https://slack.com/api/chat.postMessage",
        data=data,
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.loads(resp.read().decode())
    if not body.get("ok"):
        raise RuntimeError(body.get("error") or "chat.postMessage")


def compose(fails: list[str]) -> tuple[str, str]:
    bullets = "\n".join(f"• {item}" for item in fails)
    dm = (
        "Alerta de segurança: conexão WAHA ou W4B sem proxy.\n"
        f"{bullets}\n"
        "Medida obrigatória. Confere agora."
    )
    canal = (
        f"<@{VINI}> <@{MATHEUS}>\n"
        "Alerta de segurança: uma ou mais conexões WAHA/W4B não estão no proxy.\n"
        f"{bullets}"
    )
    return dm, canal


def main() -> int:
    fails: list[str] = []
    if not listening(SOCKS_PORT):
        fails.append("Mini: SOCKS 1080 fora")
    if not listening(CONNECT_PORT):
        fails.append("Mini: CONNECT 3128 fora")
    waha_fails, _ = waha_sessions()
    fails.extend(waha_fails)
    phones = phone_inventory()
    online = devices()
    for serial, label in sorted(phones.items(), key=lambda kv: kv[1]):
        fails.extend(check_phone(serial, label, online))
    if not fails:
        return 0
    if os.environ.get("PROXY_VIGIA_SKIP_SLACK") == "1":
        if os.environ.get("PROXY_VIGIA_VERBOSE") == "1":
            print("\n".join(fails), file=sys.stderr)
        return 2
    token = slack_token()
    if not token:
        print("Erro: Slack sem token no profile zeus.", file=sys.stderr)
        return 1
    dm, canal = compose(fails)
    try:
        slack_post(token, DM, dm)
        slack_post(token, CHANNEL, canal)
    except Exception as exc:
        print(f"Erro: Slack {exc}", file=sys.stderr)
        return 1
    stamp = datetime.now(TZ).isoformat(timespec="seconds")
    state = ZEUS / "waha-w4b-proxy-hourly.json"
    state.write_text(
        json.dumps({"last_fail_at": stamp, "count": len(fails)}, ensure_ascii=False)
        + "\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
