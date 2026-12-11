#!/usr/bin/env python3
"""8h: avisa se há atualização de software pendente. Não instala.

Stdout vazio = nada pendente ou aparelho offline. Só imprime se houver
pacote/download/agendamento. Sem serial, IP, IMEI nem overlay.
"""
from __future__ import annotations

import os
import re
import subprocess

DEVICES = [
    ("A17 antigo", "RXCYA03MSAE"),
    ("A17 novo", "RQGL407S0VM"),
    ("M21s", "RQ8R307BLDR"),
]


def env() -> dict[str, str]:
    e = os.environ.copy()
    e.pop("ADB_SERVER_SOCKET", None)
    e.pop("ANDROID_ADB_SERVER_ADDRESS", None)
    e["PATH"] = "/opt/homebrew/bin:" + e.get("PATH", "")
    return e


def adb(serial: str, *args: str, timeout: int = 20) -> str:
    r = subprocess.run(
        ["adb", "-s", serial, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env(),
    )
    return ((r.stdout or "") + (r.stderr or "")).strip()


def online(serial: str) -> bool:
    return "device" in adb(serial, "get-state")


def soagent_mismatch(serial: str) -> bool:
    out = adb(serial, "shell", "dumpsys", "activity", "services", "com.sec.android.soagent")
    prev = re.search(r"Previous firmware version\s*:\s*(\S+)", out)
    curr = re.search(r"Current firmware version\s*:\s*(\S+)", out)
    if not prev or not curr:
        out2 = adb(serial, "logcat", "-d", "-t", "80", "-s", "SOAgent:I", "FotaAgent:I")
        prev = re.search(r"Previous firmware version\s*:\s*(\S+)", out2) or prev
        curr = re.search(r"Current firmware version\s*:\s*(\S+)", out2) or curr
    if prev and curr and prev.group(1) != curr.group(1):
        return True
    return False


def fota_notification(serial: str) -> bool:
    note = adb(serial, "shell", "dumpsys", "notification")
    for m in re.finditer(
        r"NotificationRecord\(.*?pkg=com\.(?:wssyncmldm|sec\.android\.soagent).*?(?=\n\s*NotificationRecord|\Z)",
        note,
        re.S,
    ):
        chunk = m.group(0).lower()
        if any(k in chunk for k in ("download", "install", "baix", "instala")):
            return True
    return False


def pending(serial: str) -> bool:
    badge = adb(serial, "shell", "settings", "get", "system", "badge_for_fota").strip()
    if badge not in ("", "null", "0"):
        return True
    if fota_notification(serial):
        return True
    return soagent_mismatch(serial)


def main() -> int:
    hits: list[str] = []
    for name, serial in DEVICES:
        try:
            if not online(serial):
                continue
            if pending(serial):
                hits.append(name)
        except (subprocess.TimeoutExpired, OSError):
            continue
    if hits:
        print(
            "Atualização de software pendente em "
            + ", ".join(hits)
            + ". Não instalei. <@U0CJLLXKMG8>"
        )
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
