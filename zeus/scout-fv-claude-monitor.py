#!/usr/bin/env python3
"""Deterministic FileVault + Claude login probe. No timestamps."""
import os
import subprocess
from pathlib import Path


def fv() -> str:
    r = subprocess.run(["fdesetup", "status"], capture_output=True, text=True)
    t = (r.stdout or "") + (r.stderr or "")
    if "FileVault is On" in t:
        return "On"
    return "Off"


def claude() -> str:
    env = os.environ.copy()
    env["PATH"] = str(Path.home() / ".local/bin") + ":" + env.get("PATH", "")
    r = subprocess.run(
        ["claude", "auth", "status"], capture_output=True, text=True, env=env
    )
    t = (r.stdout or "") + (r.stderr or "")
    if "loggedIn: true" in t:
        return "in"
    return "out"


print(f"fv={fv()} claude={claude()}")
