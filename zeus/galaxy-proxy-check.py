#!/usr/bin/env python3
"""Galaxy A17: Wi-Fi casa off, WAN = SOCKS do Mini. Sem timestamps."""
from __future__ import annotations

import os
import socket
import subprocess
from pathlib import Path

SERIAL = "RXCYA03MSAE"
CURL_PHONE = "/data/local/tmp/curl"
HOST = "ifconfig.me"


def env_path() -> dict[str, str]:
    e = os.environ.copy()
    e["PATH"] = "/opt/homebrew/bin:" + e.get("PATH", "")
    return e


def run(cmd: list[str], timeout: int = 20) -> str:
    r = subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout, env=env_path()
    )
    return ((r.stdout or "") + (r.stderr or "")).strip()


def adb(*args: str, timeout: int = 20) -> str:
    return run(["adb", "-s", SERIAL, *args], timeout=timeout)


def mini_socks() -> str:
    t = run(
        [
            "curl",
            "-4",
            "--max-time",
            "8",
            "-sS",
            "--socks5-hostname",
            "127.0.0.1:1080",
            f"https://{HOST}",
        ]
    )
    for tok in t.split():
        if tok.count(".") == 3 and tok.replace(".", "").isdigit():
            return tok
    return "fail"


def mini_wifi() -> str:
    t = run(["curl", "-4", "--max-time", "8", "-sS", f"https://{HOST}"])
    for tok in t.split():
        if tok.count(".") == 3 and tok.replace(".", "").isdigit():
            return tok
    return "fail"


def phone_wan() -> str:
    try:
        ip = socket.gethostbyname(HOST)
    except OSError:
        return "dns_fail"
    t = adb(
        "shell",
        CURL_PHONE,
        "-4",
        "--max-time",
        "15",
        "-sS",
        "--resolve",
        f"{HOST}:443:{ip}",
        f"https://{HOST}",
        timeout=25,
    )
    for tok in t.split():
        if tok.count(".") == 3 and tok.replace(".", "").isdigit():
            return tok
    return "fail"


def main() -> None:
    devices = run(["adb", "devices", "-l"], timeout=10)
    device = SERIAL in devices and "\tdevice" in devices.replace(" ", "\t")
    if not device:
        device = f"{SERIAL} device" in devices
    wifi = adb("shell", "settings", "get", "global", "wifi_on", timeout=8)
    wifi = (wifi.splitlines() or ["?"])[0].strip()
    gni_rc = subprocess.run(
        ["pgrep", "-f", "libexec/gnirehtet"],
        capture_output=True,
        timeout=5,
        env=env_path(),
    ).returncode
    gnirehtet = "up" if gni_rc == 0 else "down"
    socks = mini_socks()
    wifi_wan = mini_wifi()
    phone = phone_wan() if device else "no_adb"

    def proxy_wan(ip: str) -> bool:
        return ip.startswith("181.77.")

    ok = (
        device
        and wifi == "0"
        and gnirehtet == "up"
        and proxy_wan(phone)
        and proxy_wan(socks)
        and not wifi_wan.startswith("181.77.")
        and phone not in {"fail", "dns_fail", "no_adb"}
    )
    status = "ok" if ok else "Erro"
    print(
        f"{status} wifi_on={wifi} gnirehtet={gnirehtet} "
        f"phone={phone} socks={socks} mini_wifi={wifi_wan} adb={'device' if device else 'off'}"
    )


if __name__ == "__main__":
    main()
