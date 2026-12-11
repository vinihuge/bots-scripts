#!/usr/bin/env python3
"""Deterministic monitor for control-plane-prod run 44408089173. Prints status|conclusion|headSha."""
import json
import subprocess
import sys

proc = subprocess.run(
    [
        "gh",
        "run",
        "view",
        "44408089173",
        "-R",
        "WetrackWise/wetrackwise",
        "--json",
        "status,conclusion,headSha",
    ],
    capture_output=True,
    text=True,
    check=False,
)
if proc.returncode != 0:
    print("error||")
    sys.exit(0)
data = json.loads(proc.stdout)
status = data.get("status") or ""
conclusion = data.get("conclusion") or ""
head = data.get("headSha") or ""
print(f"{status}|{conclusion}|{head}")
