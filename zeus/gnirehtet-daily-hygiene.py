#!/usr/bin/env python3
"""1x/dia: reinicia gnirehtet nos aparelhos-túnel e confere FAS. Sem overlay W4B.

Stdout vazio = ok ou pulou (sessão no ar). Só imprime Erro: em falha.
Não imprime serial, IP nem overlay.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

A17 = "RXCYA03MSAE"
M21 = "RQ8R307BLDR"
A03 = "R9QRB02GKPN"
GNI = "com.genymobile.gnirehtet"
W4B = "com.whatsapp.w4b"
HORARIO = Path("/Users/viniciushugenthobler/.hermes/profiles/waha/w4b/horario.json")
LOG = Path("/Users/viniciushugenthobler/.hermes/logs/zeus-gnirehtet-daily.log")
CURL = "/data/local/tmp/curl"
GNI_ACT = "com.genymobile.gnirehtet/.GnirehtetActivity"
CHECK_HOST = "connectivitycheck.gstatic.com"
CHECK_URL = "https://connectivitycheck.gstatic.com/generate_204"


def env() -> dict[str, str]:
    e = os.environ.copy()
    e.pop("ADB_SERVER_SOCKET", None)
    e.pop("ANDROID_ADB_SERVER_ADDRESS", None)
    e["PATH"] = "/opt/homebrew/bin:" + e.get("PATH", "")
    return e


def log(msg: str) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(msg.rstrip() + "\n")


def run(cmd: list[str], timeout: int = 20) -> tuple[int, str]:
    r = subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, env=env()
    )
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()


def adb(serial: str, *args: str, timeout: int = 20) -> tuple[int, str]:
    return run(["adb", "-s", serial, *args], timeout=timeout)


def online(serial: str) -> bool:
    code, out = run(["adb", "-s", serial, "get-state"], timeout=8)
    return code == 0 and "device" in out


def jano_running() -> bool:
    try:
        d = json.loads(HORARIO.read_text(encoding="utf-8"))
    except OSError:
        return False
    return bool(d.get("running"))


def whitelist(serial: str) -> None:
    for pkg in (GNI, W4B):
        adb(serial, "shell", "cmd", "deviceidle", "whitelist", f"+{pkg}", timeout=12)


def unrestrict(serial: str, user: int) -> None:
    u = str(user)
    for pkg in (GNI, W4B):
        adb(serial, "shell", "cmd", "appops", "set", "--user", u, pkg, "RUN_ANY_IN_BACKGROUND", "allow", timeout=12)
        adb(serial, "shell", "cmd", "appops", "set", "--user", u, pkg, "RUN_IN_BACKGROUND", "allow", timeout=12)
        adb(serial, "shell", "am", "set-inactive", "--user", u, pkg, "false", timeout=12)


def restart_users(serial: str, users: list[int]) -> None:
    for u in users:
        if u != 0:
            adb(serial, "shell", "am", "start-user", str(u), timeout=12)
        adb(serial, "shell", "am", "force-stop", "--user", str(u), GNI, timeout=12)
    for u in users:
        adb(
            serial,
            "shell",
            "am",
            "start",
            "--user",
            str(u),
            "-a",
            f"{GNI}.START",
            "-n",
            GNI_ACT,
            "--esa",
            "dnsServers",
            "8.8.8.8",
            "--esa",
            "routes",
            "0.0.0.0/0",
            timeout=15,
        )


def ipv4(host: str) -> str | None:
    import socket

    try:
        infos = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)
        return infos[0][4][0]
    except OSError:
        return None


def https_204(serial: str, iface: str, ip: str) -> bool:
    # Um único argumento: o `:` do --resolve não pode partir no adb shell.
    cmd = (
        f"{CURL} -sS -o /dev/null -w %{{http_code}} --max-time 8 "
        f"--interface {iface} --resolve {CHECK_HOST}:443:{ip} {CHECK_URL}"
    )
    code, out = adb(serial, "shell", cmd, timeout=15)
    return code == 0 and "204" in out


def check_tuns(serial: str, ifaces: list[str]) -> bool:
    ip = ipv4(CHECK_HOST)
    if not ip:
        log("fail resolve check host")
        return False
    ok = True
    for iface in ifaces:
        if not https_204(serial, iface, ip):
            ok = False
            log(f"fail 204 {iface}")
    return ok


def main() -> int:
    if jano_running():
        log("skip running")
        return 0
    fails: list[str] = []
    if not online(A17):
        fails.append("A17 antigo offline")
    else:
        whitelist(A17)
        for u in (0, 10, 11):
            unrestrict(A17, u)
        restart_users(A17, [0, 10, 11])
        run(["sleep", "8"], timeout=12)
        if not check_tuns(A17, ["tun0", "tun1", "tun2"]):
            fails.append("A17 antigo túnel falhou")
    if not online(M21):
        fails.append("M21s offline")
    else:
        whitelist(M21)
        for u in (0, 10):
            unrestrict(M21, u)
        # M21s: abstract gnirehtet → host 31418 (proxy A17 2). Nunca `gnirehtet start` (31416).
        adb(M21, "reverse", "localabstract:gnirehtet", "tcp:31418", timeout=12)
        restart_users(M21, [0, 10])
        run(["sleep", "8"], timeout=12)
        if not check_tuns(M21, ["tun0", "tun1"]):
            fails.append("M21s túnel falhou")
    if not online(A03):
        fails.append("A03s offline")
    else:
        whitelist(A03)
        for u in (0, 11):
            unrestrict(A03, u)
        # A03s: abstract gnirehtet → host 31420 (proxy A17 2 / TIM). Nunca `gnirehtet start` (31416).
        adb(A03, "reverse", "localabstract:gnirehtet", "tcp:31420", timeout=12)
        restart_users(A03, [0, 11])
        run(["sleep", "8"], timeout=12)
        if not check_tuns(A03, ["tun0", "tun1"]):
            fails.append("A03s túnel falhou")
    if fails:
        print("Erro: " + "; ".join(fails) + ".")
        log("Erro: " + "; ".join(fails))
        return 1
    log("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
