#!/usr/bin/env python3
"""Deterministic fingerprint of PR #5219 checks. No timestamps."""
import json
import subprocess

out = subprocess.check_output(
    [
        "gh",
        "pr",
        "view",
        "5219",
        "-R",
        "WetrackWise/wetrackwise",
        "--json",
        "state,isDraft,headRefOid,statusCheckRollup",
    ],
    text=True,
)
data = json.loads(out)
sha = data.get("headRefOid") or ""
parts = []
for check in data.get("statusCheckRollup") or []:
    name = check.get("name") or check.get("context") or "?"
    status = check.get("status") or ""
    conclusion = check.get("conclusion") or ""
    parts.append(f"{name}:{status}:{conclusion}")
print(f"{data.get('state')}|{int(bool(data.get('isDraft')))}|{sha}|{';'.join(sorted(parts))}")
