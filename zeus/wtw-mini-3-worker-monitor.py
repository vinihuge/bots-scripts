#!/usr/bin/env python3
"""Deterministic busy/idle for wtw-mini-3 Runner.Worker. No timestamps."""
import subprocess

cmd = [
    "limactl",
    "shell",
    "wtw-mini-3",
    "--",
    "bash",
    "--noprofile",
    "--norc",
    "-c",
    "pgrep -x Runner.Worker >/dev/null && echo busy || echo idle",
]
try:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    out = (r.stdout or "").strip()
    if out in ("busy", "idle"):
        print(out)
    else:
        print("unknown")
except Exception:
    print("unknown")
