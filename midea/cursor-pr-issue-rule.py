#!/usr/bin/env python3
"""Deliver Vinícius PR↔issue rule to busy Cursor agents. No-ops once both landed."""
import base64
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

HOME = Path("/Users/viniciushugenthobler/.hermes/profiles/midea")
STATE = HOME / "cache/scratch/cursor-pr-issue-rule.json"
PROMPT = (
    "Refs #N obrigatório, sem Closes. "
    "O vínculo é Refs #N. Nunca Fixes nem Closes, nem em doc nem em runbook. O Ian fecha no QA."
)
TARGETS = {
    "CURSOR_API_KEY_1": "bc-d27591fd-c4ac-48d8-be03-62d80c386615",
    "CURSOR_API_KEY_2": "bc-e3f66f79-2e60-4ae3-9bcd-9bc46d2b5c96",
    "CURSOR_API_KEY_3": "bc-8758c65e-53a0-43c3-8971-f1b2d6a9972c",
}


def load_env():
    env = {}
    for line in (HOME / ".env").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k] = v.strip().strip('"').strip("'")
    return env


def pending():
    if STATE.exists():
        data = json.loads(STATE.read_text())
        return data.get("pending", dict(TARGETS))
    return dict(TARGETS)


def save(left, delivered):
    STATE.write_text(json.dumps({"pending": left, "delivered": delivered}, indent=2))


def post_run(key, agent_id):
    body = json.dumps({"prompt": {"text": PROMPT}}).encode()
    req = urllib.request.Request(
        f"https://api.cursor.com/v1/agents/{agent_id}/runs",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    token = base64.b64encode(key.encode() + b":").decode()
    req.add_header("Authorization", "Basic " + token)
    try:
        raw = urllib.request.urlopen(req, timeout=40).read().decode()
    except urllib.error.HTTPError as e:
        err = e.read().decode()[:300]
        return False, f"{e.code} {err}"
    data = json.loads(raw)
    run = data.get("run") or {}
    return True, run.get("id") or "ok"


def main():
    left = pending()
    if not left:
        return
    env = load_env()
    delivered = []
    if STATE.exists():
        delivered = json.loads(STATE.read_text()).get("delivered") or []
    still = {}
    for keyname, agent_id in left.items():
        key = env.get(keyname)
        if not key:
            still[keyname] = agent_id
            print(f"missing {keyname}")
            continue
        ok, info = post_run(key, agent_id)
        if ok:
            delivered.append({"key": keyname, "agent": agent_id, "run": info})
            print(f"delivered {keyname} {agent_id} {info}")
        else:
            still[keyname] = agent_id
            print(f"wait {keyname} {agent_id} {info}")
    save(still, delivered)
    if still:
        print("still pending " + ",".join(still))
        return
    print("all delivered, no extra slack")


if __name__ == "__main__":
    main()
