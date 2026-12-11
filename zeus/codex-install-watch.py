#!/usr/bin/env python3
"""Imprime só os logins das installations WHAM. Sem token. Estável se nada mudou."""
import json
import urllib.request
from pathlib import Path


def main():
    auth = json.loads((Path.home() / ".codex" / "auth.json").read_text())
    tok = auth["tokens"]
    req = urllib.request.Request(
        "https://chatgpt.com/backend-api/wham/github/installations",
        headers={
            "Authorization": f"Bearer {tok['access_token']}",
            "ChatGPT-Account-Id": tok["account_id"],
            "User-Agent": "codex-cli",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.loads(r.read().decode() or "{}")
    logins = sorted(
        f"{i.get('account_type','?')}:{i.get('account_login','?')}"
        for i in (data.get("installations") or [])
    )
    print("\n".join(logins) if logins else "none")


if __name__ == "__main__":
    main()
