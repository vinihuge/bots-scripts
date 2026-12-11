#!/usr/bin/env python3
"""#bug-report é do Ian. Toda mensagem sem reply dele vira dispatch.

Não imprime token. Stdout vazio = nada novo (o cron não entrega).
Não muda SLACK_ALLOW_BOTS: all acordaria bot em todo canal e loopa.
"""
import json
import os
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

CHANNEL = "C0C98P5CTR6"
IAN = "U0C8S0M9X09"
SKIP = {
    "channel_join",
    "channel_leave",
    "channel_purpose",
    "channel_name",
    "channel_topic",
    "group_join",
    "group_leave",
    "bot_add",
    "bot_remove",
}
HOLD_S = 25 * 60
HOME = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes/profiles/zeus"))
STATE = HOME / "cache" / "bug-report-ian-state.json"
ENV = Path.home() / ".hermes/profiles/ian/.env"


def load_token():
    for line in ENV.read_text().splitlines():
        if line.startswith("SLACK_BOT_TOKEN=") and not line.strip().startswith("#"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit(0)


def slack(token, method, **params):
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(
        f"https://slack.com/api/{method}",
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    with urllib.request.urlopen(req, timeout=25) as r:
        body = json.loads(r.read().decode())
    if not body.get("ok"):
        raise SystemExit(0)
    return body


def load_state():
    if not STATE.exists():
        return {}
    try:
        return json.loads(STATE.read_text())
    except json.JSONDecodeError:
        return {}


def save_state(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state))


def needs_ian(messages):
    last_other = 0.0
    last_ian = 0.0
    for m in messages:
        if (m.get("subtype") or "") in SKIP:
            continue
        ts = float(m.get("ts") or 0)
        if m.get("user") == IAN:
            last_ian = max(last_ian, ts)
        else:
            last_other = max(last_other, ts)
    return last_other > 0 and last_other > last_ian


def permalink(ts):
    return f"https://wetrackwise.slack.com/archives/{CHANNEL}/p{ts.replace('.', '')}"


def main():
    token = load_token()
    hist = slack(token, "conversations.history", channel=CHANNEL, limit=40)
    parents = {}
    for m in hist.get("messages") or []:
        if (m.get("subtype") or "") in SKIP:
            continue
        ts = m.get("ts") or ""
        parent = m.get("thread_ts") or ts
        if parent:
            parents[parent] = m if parent == ts else parents.get(parent)

    due = []
    state = load_state()
    now = time.time()
    for parent, top in parents.items():
        if not parent:
            continue
        held = float(state.get(parent) or 0)
        if held and now - held < HOLD_S:
            continue
        rep = slack(token, "conversations.replies", channel=CHANNEL, ts=parent, limit=50)
        msgs = rep.get("messages") or []
        if not needs_ian(msgs):
            state.pop(parent, None)
            continue
        text = (top or msgs[0]).get("text") or ""
        text = " ".join(text.split())[:220]
        due.append((parent, text))

    if not due:
        save_state(state)
        return

    lines = [
        "Stdout no final. Sem pedir OK. Você é o @ian. Dono do #bug-report.",
        "Toda mensagem da lista é pedido, humano ou bot, sem mention.",
        "Na mesma thread: varre gh open e closed recente.",
        "Duplicata → link, não cria. Repetido → sobe severidade, não abre outra.",
        "Senão issue origem-slack com a severidade do post e o link da thread.",
        "Post do @analista: não abre issue no mesmo fôlego. Bug decide com o Midea. Ideia = sketch, sem issue de feature.",
        "No pedido (mensagem pai), reage com o teu emoji e tira o :eyes: se ainda estiver:",
        "- investigando: eyes",
        "- aceita (issue nova): white_check_mark",
        "- duplicata: recycle",
        "- repetido, severidade subiu: arrow_up (junto da duplicata, se for o caso)",
        "- ideia: bulb",
        "- bloqueado: no_entry",
        "Não fala produto no topo do canal. Não fecha issue de QA. Sem prefixo. Sem token.",
        "",
        "Threads sem o teu reply:",
    ]
    for parent, text in due:
        lines.append(f"- {permalink(parent)} {text}")
    lines.append("")
    lines.append("Stdout: uma linha por thread — duplicata #N ou issue nova #N, mais o permalink do reply.")
    prompt = "\n".join(lines)
    prompt_path = HOME / "cache" / "bug-report-ian-prompt.txt"
    prompt_path.write_text(prompt)
    subprocess.Popen(
        [
            "env",
            "-u",
            "HERMES_HOME",
            "hermes",
            "-p",
            "ian",
            "chat",
            "-q",
            prompt,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    for parent, _ in due:
        state[parent] = now
    save_state(state)
    print(f"bug-report-ian disparou {len(due)}")


def quiet() -> None:
    """Chamado pela leitura do Zeus. Não imprime."""
    import contextlib
    import io

    with contextlib.redirect_stdout(io.StringIO()):
        main()


if __name__ == "__main__":
    import sys

    if "--quiet" in sys.argv:
        quiet()
    else:
        main()
