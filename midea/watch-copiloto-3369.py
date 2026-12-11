#!/usr/bin/env python3
"""Deterministic Cursor status for #3369. No timestamps. No secrets."""
import base64
import json
import urllib.request
from pathlib import Path

AGENT_ID = "bc-b490095f-ee16-4807-bbfd-1660eada65d7"
RUN_ID = "run-d22e4def-ee3e-4694-ac0a-89e6d5d73be9"
ENV = Path("/Users/viniciushugenthobler/.hermes/profiles/midea/.env")


def load_key() -> str:
    for line in ENV.read_text().splitlines():
        if line.startswith("CURSOR_API_KEY_1="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("missing CURSOR_API_KEY_1")


def get(url: str, key: str) -> dict:
    req = urllib.request.Request(url)
    req.add_header("Authorization", "Basic " + base64.b64encode(key.encode() + b":").decode())
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode())


def main() -> None:
    key = load_key()
    agent = get(f"https://api.cursor.com/v1/agents/{AGENT_ID}", key)
    latest = agent.get("latestRunId") or RUN_ID
    run = get(f"https://api.cursor.com/v1/agents/{AGENT_ID}/runs/{latest}", key)
    pr = ""
    for branch in (run.get("git") or {}).get("branches") or []:
        if branch.get("prUrl"):
            pr = branch["prUrl"]
            break
    print(
        "|".join(
            [
                str(agent.get("status") or ""),
                str(run.get("status") or ""),
                str(latest),
                pr,
            ]
        )
    )


if __name__ == "__main__":
    main()
