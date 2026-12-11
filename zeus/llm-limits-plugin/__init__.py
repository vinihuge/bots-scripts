"""Staged native Slack command; no LLM or second Socket Mode client.

Copy this directory to the Zeus profile's plugins directory only after the
Slack app declares /llm-limits. The factory runs on Hermes' existing AsyncApp.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

PROFILE = Path.home() / ".hermes/profiles/zeus"
SCRIPT = PROFILE / "scripts/quota-report.py"
OWNER = "U0ABDHX9FAQ"
COMMAND = "/llm-limits"
MAX_OUTPUT = 24000
ERROR = "Não consegui ler as cotas agora. Tente novamente mais tarde."
DENIED = "Este comando é reservado ao proprietário."
logger = logging.getLogger("gateway.zeus_llm_limits")
_FAIL_LOG = PROFILE / "logs" / "llm-limits.log"

# Raw API plan/product/notes are untrusted. Only fixed identifiers and fixed
# source descriptions reach Slack; absent usage is never presented as zero.
ACCOUNTS = {
    ("xAI", "pessoal"): ("xAI OAuth", "pessoal", "billing OAuth indisponível"),
    ("xAI", "Cinara"): ("xAI OAuth", "Cinara", "billing OAuth indisponível"),
    ("ChatGPT Pro", "Codex"): ("ChatGPT Pro · Codex", "Codex", "janela Codex indisponível; não mede chat"),

    **{(meter, account): (meter, account,
                          "medidor semanal Grok Bot no Cursor indisponível" if meter == "Grok Bot"
                          else "medidor mensal Cursor indisponível")
       for account in ("Vinícius", "Support", "Cinara")
       for meter in ("Cursor Models", "Other Models", "Grok Bot")},
    ("Claude Max", "chat/Code"): ("Claude Max · chat/Code", "chat/Code", "sem API pessoal verificada"),
    ("Claude Max", "crédito cloud"): ("Claude Max · cloud", "crédito cloud", "sem API de saldo verificada"),
}
# Product breakdown is optional and only emitted for fixed xAI product names.
PRODUCTS = {name: (f"xAI OAuth · {name}", "parcela do billing indisponível")
            for name in ("API", "Build", "App Builder", "chat", "Imagine")}
PRODUCTS["Api"] = PRODUCTS["API"]
USED = re.compile(r"(?:\d{1,3}%|não li|—)\Z")
RESET = re.compile(r"(?:—|sem data|(?:seg|ter|qua|qui|sex|sáb|dom) \d{2}/\d{2}/\d{4} \d{2}:\d{2})\Z")
RESET_PARTS = re.compile(r"(seg|ter|qua|qui|sex|sáb|dom) (\d{2})/(\d{2})/(\d{4}) (\d{2}):(\d{2})\Z")
WEEK = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
BRT = ZoneInfo("America/Sao_Paulo")


def _remaining(reset: str, now: datetime) -> str:
    """Count only a valid source-provided full date, never infer a year."""
    match = RESET_PARTS.fullmatch(reset)
    if not match:
        return "—"
    weekday, day, month, year, hour, minute = match.groups()
    local_now = now.astimezone(BRT)
    try:
        target = datetime(int(year), int(month), int(day), int(hour), int(minute), tzinfo=BRT)
    except ValueError:
        return "—"
    seconds = (target.astimezone(timezone.utc) - local_now.astimezone(timezone.utc)).total_seconds()
    if seconds < 0 or WEEK[target.weekday()] != weekday:
        return "—"
    minutes = int(seconds // 60)
    if seconds == 0:
        return "agora"
    if minutes == 0:
        return "em <1min"
    days, rest = divmod(minutes, 1440)
    hours, mins = divmod(rest, 60)
    parts = ([f"{days}d"] if days else []) + ([f"{hours}h"] if hours else []) + ([f"{mins}min"] if mins else [])
    return "em " + " ".join(parts)


def _owner_token() -> str:
    """Read only the Zeus bot-token line; never log or transmit it."""
    try:
        for line in (PROFILE / ".env").read_text().splitlines():
            if line.startswith("SLACK_BOT_TOKEN="):
                return line.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        pass
    return ""


def _is_zeus(adapter) -> bool:
    expected = _owner_token()
    actual = getattr(getattr(adapter, "config", None), "token", "")
    return bool(expected and isinstance(actual, str) and hmac.compare_digest(expected, actual))


def _format_report(raw: str, *, now: datetime | None = None) -> str:
    """Build a fresh safe table, never forwarding arbitrary stdout verbatim."""
    if len(raw) > MAX_OUTPUT:
        raise ValueError("oversized report")
    now = now or datetime.now(BRT)
    if now.tzinfo is None:
        raise ValueError("naive clock")
    match = re.search(r"```\n(.*?)\n```", raw, re.S)
    if not match:
        raise ValueError("missing table")
    lines = match.group(1).splitlines()
    if len(lines) < 3 or not lines[0].startswith("Assinatura  "):
        raise ValueError("invalid header")
    separators = list(re.finditer(r"-{2,}", lines[1]))
    if len(separators) != 6:
        raise ValueError("invalid columns")
    starts = [m.start() for m in separators]
    rows = []
    for line in lines[2:]:
        cells = [line[starts[i]:starts[i + 1]].strip() for i in range(5)]
        cells[0] = line[starts[0]:starts[1]].rstrip()  # retain product indentation
        cells.append(line[starts[5]:].strip())
        name, account, used, reset, _falta, _note = cells
        key = (name, account)
        product = PRODUCTS.get(name[2:]) if account in ("pessoal", "Cinara") and name.startswith("  ") else None
        if key not in ACCOUNTS and product is None:
            continue  # Unknown account/product/API text cannot be shown.
        if not USED.fullmatch(used) or not RESET.fullmatch(reset) or not re.fullmatch(r"(?:—|agora|em [0-9dhmin <]+)", _falta):
            raise ValueError("invalid reading")
        if used.endswith("%") and int(used[:-1]) > 100:
            raise ValueError("invalid percentage")
        if product is not None:
            safe_name, unavailable = product
            safe_account = account
            source = "xAI OAuth · parcela do billing"
        else:
            safe_name, safe_account, unavailable = ACCOUNTS[key]
            source = ("Codex API · não mede chat" if key == ("ChatGPT Pro", "Codex")
                      else "xAI OAuth · billing" if name == "xAI"
                      else "Cursor dashboard API · uso semanal (Grok Bot)" if name == "Grok Bot"
                      else "Cursor dashboard API · uso mensal" if name in ("Cursor Models", "Other Models")
                      else "fonte verificada")
        available = used.endswith("%")
        rows.append((safe_name, safe_account, used if available else "não li",
                     reset if available else "—", _remaining(reset, now) if available else "—",
                     source if available else unavailable))
    if not rows:
        raise ValueError("no recognized readings")
    header = ["Plano", "Conta", "Usado", "Reseta", "Falta", "Estado/fonte"]
    widths = [max(len(row[i]) for row in (header, *rows)) for i in range(len(header))]
    def render(row):
        return "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row))
    table = "\n".join([render(header),
                       render(["-" * w for w in widths]), *(render(r) for r in rows)])
    return "Cotas consultadas agora (API; não li ≠ 0%).\n```\n" + table + "\n```"


def _log_fail(stage: str, exc: BaseException, extra: str = "") -> None:
    kind = type(exc).__name__
    logger.warning("llm-limits failure stage=%s type=%s", stage, kind)
    rc = getattr(exc, "rc", None)
    if extra == "" and isinstance(rc, int):
        extra = f"rc={rc}"
    try:
        _FAIL_LOG.parent.mkdir(parents=True, exist_ok=True)
        line = f"stage={stage} type={kind}"
        if extra:
            line += f" {extra}"
        with _FAIL_LOG.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def _slack_data(posted: object) -> dict:
    if isinstance(posted, dict):
        return posted
    data = getattr(posted, "data", None)
    return data if isinstance(data, dict) else {}


def _post_http(token: str, channel: str, text: str) -> dict:
    import json
    import urllib.parse
    import urllib.request
    req = urllib.request.Request(
        "https://slack.com/api/chat.postMessage",
        data=urllib.parse.urlencode(
            {"channel": channel, "text": text, "unfurl_links": "false", "unfurl_media": "false"}
        ).encode(),
        method="POST",
    )
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode())
    if not isinstance(body, dict):
        return {}
    return {"ok": bool(body.get("ok")), "ts": body.get("ts") or "", "channel": body.get("channel") or ""}


def _sync_report() -> str:
    # Same process as the gateway: no child, no SIGCHLD, no execv. QUOTA_BOOT
    # must be set before loading the script or _boot() replaces this process.
    import contextlib
    import importlib.util
    import io
    os.environ["HERMES_HOME"] = str(PROFILE)
    os.environ["QUOTA_BOOT"] = "1"
    sys.modules.pop("_zeus_quota_report", None)
    spec = importlib.util.spec_from_file_location("_zeus_quota_report", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError("quota script failed")
    module = importlib.util.module_from_spec(spec)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        spec.loader.exec_module(module)
        rc = module.main()
    if rc:
        err = RuntimeError("quota script failed")
        err.rc = rc
        raise err
    return _format_report(buf.getvalue())


async def _run_report() -> str:
    return await asyncio.wait_for(asyncio.to_thread(_sync_report), timeout=110)


async def process(ack, command, respond, client, runner, bot_token=""):
    """Ack immediately; only the authorized user causes a quota read."""
    if (not isinstance(command, dict) or command.get("command") != COMMAND
            or command.get("user_id") != OWNER
            or not isinstance(command.get("channel_id"), str)
            or not re.fullmatch(r"[CGD][A-Z0-9]+", command["channel_id"])):
        await ack(response_type="ephemeral", text=DENIED)
        return
    channel = command["channel_id"]
    await ack(response_type="ephemeral", text="Consultando as cotas…")
    stage = "report"
    try:
        report = await runner() if asyncio.iscoroutinefunction(runner) else await asyncio.to_thread(runner)
        # Bolt's injected client posts a real bot message. SlackResponse is not a
        # dict — read .data — and fall back to HTTP if the SDK shape is empty.
        stage = "post"
        posted = {}
        token = getattr(client, "token", None) or bot_token or ""
        try:
            posted = await client.chat_postMessage(channel=channel, text=report,
                                                   unfurl_links=False, unfurl_media=False)
        except Exception:
            if not token:
                raise
        stage = "confirm"
        data = _slack_data(posted)
        if not data.get("ok") or not data.get("ts"):
            if not token:
                raise RuntimeError("channel post unconfirmed")
            data = await asyncio.to_thread(_post_http, token, channel, report)
        if not data.get("ok") or not data.get("ts"):
            raise RuntimeError("channel post unconfirmed")
    except Exception as exc:
        # Only fixed stage and class name: never log exception messages, traceback,
        # stdout/stderr, payload, or credentials from a provider/Slack SDK.
        _log_fail(stage, exc)
        await respond(response_type="ephemeral", text=ERROR)


async def handle(ack, command, respond, client):
    """Bolt-injected parameters only; keep the test runner out of its DI."""
    await process(ack, command, respond, client, _run_report)


def _factory(app, adapter):
    # Multiplexed gateway may wire profile plugins to every Slack adapter.
    if not _is_zeus(adapter):
        return
    cfg = getattr(adapter, "config", None)
    bot_token = getattr(cfg, "token", None) or "" if cfg is not None else ""

    async def handle(ack, command, respond, client):
        await process(ack, command, respond, client, _run_report, bot_token)

    app.command(COMMAND)(handle)


def register(ctx):
    ctx.register_platform_handler("slack", _factory)
