#!/usr/bin/env python3
"""Night watch. Slack first. SSH only if Stef has not replied on the thread."""
import json
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

THREAD = "1792034906.424949"
CHANNEL = "C0C997NJW2J"
STEF = "U0C8VKJGCS3"
now = datetime.now(ZoneInfo("America/Sao_Paulo"))
if now.date().isoformat() != "2026-10-15" or now.hour >= 12:
    sys.exit(0)

env = {}
for line in Path("/Users/viniciushugenthobler/.hermes/profiles/zeus/.env").read_text().splitlines():
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, v = line.split("=", 1)
    env[k] = v.strip().strip('"').strip("'")
token = env.get("SLACK_BOT_TOKEN") or env.get("SLACK_TOKEN")
data = urllib.parse.urlencode({"channel": CHANNEL, "ts": THREAD, "limit": "30"}).encode()
req = urllib.request.Request(
    "https://slack.com/api/conversations.replies",
    data=data,
    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/x-www-form-urlencoded"},
)
try:
    with urllib.request.urlopen(req, timeout=30) as r:
        body = json.loads(r.read().decode())
except Exception:
    print("*Você faz:* olha o #south-system. Não deu para ler a resposta do Stef.")
    sys.exit(0)

if not body.get("ok"):
    print("*Você faz:* olha o #south-system. A leitura do fio falhou.")
    sys.exit(0)

replied = any(
    m.get("user") == STEF and m.get("ts") != THREAD
    for m in (body.get("messages") or [])
)
if replied:
    sys.exit(0)

stamp = Path("/Users/viniciushugenthobler/.hermes/profiles/zeus/cache/stef-silence-told.txt")
if stamp.exists() and stamp.read_text().strip() == THREAD:
    sys.exit(0)
stamp.parent.mkdir(parents=True, exist_ok=True)
stamp.write_text(THREAD + "\n")
print("*Você não faz nada.*")
print("O Stef não respondeu no #south-system. A mensagem foi recusada antes dele ver. A regra de responder está no disco dele e ainda não vale até o listener de lá reconectar.")
print("https://wetrackwise.slack.com/archives/C0C997NJW2J/p1792034906424949")
