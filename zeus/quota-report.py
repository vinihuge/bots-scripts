#!/usr/bin/env python3
"""Cota das assinaturas de token. Stdout é a mensagem do Slack.

Não imprime token, key, e-mail nem corpo cru de auth. Token xAI expirando
é renovado pelo pool do Hermes (a cadeia gira; refresh à mão invalida).
"""
from __future__ import annotations

import base64
import json
import math
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
WEEK = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
ROOT_AUTH = Path.home() / ".hermes" / "auth.json"
MIDEA_ENV = Path.home() / ".hermes" / "profiles" / "midea" / ".env"
HERMES_AGENT = Path.home() / ".hermes" / "hermes-agent"
LAUNCHER = HERMES_AGENT / ".hermes" / "bin" / "hermes"
SKEW_S = 15 * 60
PRODUCT = {
    "Api": "API",
    "GrokBuild": "Build",
    "GrokAppBuilder": "App Builder",
    "GrokChat": "chat",
    "GrokImagine": "Imagine",
}


def _boot() -> None:
    if os.environ.get("QUOTA_BOOT") == "1":
        sys.path.insert(0, str(HERMES_AGENT))
        import hermes_bootstrap  # noqa: F401

        return
    text = LAUNCHER.read_text()
    py = next(part for part in text.split() if part.endswith("python3"))
    os.environ["QUOTA_BOOT"] = "1"
    os.execv(py, [py, "-I", str(Path(__file__).resolve())])


_boot()
sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent.account_usage import fetch_account_usage  # noqa: E402
from agent.credential_pool import load_pool  # noqa: E402


def brt(iso: str | None) -> str:
    if not iso:
        return "sem data"
    text = iso.replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    local = dt.astimezone(TZ)
    return f"{WEEK[local.weekday()]} {local.strftime('%d/%m/%Y %H:%M')}"

def falta(reset: datetime | str | None, now: datetime | None = None) -> str:
    if not reset:
        return "—"
    try:
        if isinstance(reset, str):
            reset = datetime.fromisoformat(reset.replace("Z", "+00:00"))
        if reset.tzinfo is None:
            reset = reset.replace(tzinfo=timezone.utc)
        seconds = (reset - (now or datetime.now(timezone.utc))).total_seconds()
        if seconds < 0:
            return "—"
        if seconds == 0:
            return "agora"
        minutes = int(seconds // 60)
        if not minutes:
            return "em <1min"
        days, rest = divmod(minutes, 1440)
        hours, mins = divmod(rest, 60)
        parts = ([f"{days}d"] if days else []) + ([f"{hours}h"] if hours else []) + ([f"{mins}min"] if mins else [])
        return "em " + " ".join(parts)
    except (TypeError, ValueError, OverflowError):
        return "—"


def jwt_exp(token: str) -> int | None:
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        claim = json.loads(base64.urlsafe_b64decode(part))
        exp = claim.get("exp")
        return int(exp) if isinstance(exp, (int, float)) else None
    except Exception:
        return None


def http_json(method: str, url: str, headers: dict, body: dict | None = None, timeout: int = 25):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method)
    for key, value in headers.items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, {}
    except Exception:
        return 0, {}


def load_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


COLS = ("Assinatura", "Conta", "Usado", "Reseta", "Falta", "Nota")


def pct(value) -> str:
    try:
        number = float(value)
        return f"{number:.0f}%" if math.isfinite(number) and 0 <= number <= 100 else "—"
    except (TypeError, ValueError, OverflowError):
        return "—"


def table(rows: list[tuple[str, str, str, str, str, str]]) -> str:
    widths = [len(col) for col in COLS]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))

    def fmt(row: tuple[str, ...]) -> str:
        return "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row))

    lines = [fmt(COLS), fmt(tuple("-" * w for w in widths))]
    lines.extend(fmt(row) for row in rows)
    return "```\n" + "\n".join(lines) + "\n```"


def xai_rows() -> tuple[list[tuple[str, str, str, str, str, str]], bool]:
    pool = load_pool("xai-oauth")
    now = int(datetime.now(timezone.utc).timestamp())
    rows: list[tuple[str, str, str, str, str, str]] = []
    percents: list[float] = []
    who = {"pessoal": "pessoal", "cinara": "Cinara"}
    note = {"pessoal": "semana · xAI OAuth · cérebro", "cinara": "semana · xAI OAuth · reserva"}
    seen: set[str] = set()
    for entry in pool.entries():
        if entry.label not in who or entry.label in seen:
            continue
        seen.add(entry.label)
        label = who.get(entry.label, entry.label)
        token = entry.access_token or ""
        exp = jwt_exp(token)
        if not token or exp is None or exp < now + SKEW_S:
            refreshed = pool.try_refresh_matching(credential_id=entry.id)
            if refreshed is None or not refreshed.access_token:
                rows.append(("xAI", label, "não li", "—", "—", "token não renovou"))
                continue
            token = refreshed.access_token
        status, body = http_json(
            "GET",
            "https://cli-chat-proxy.grok.com/v1/billing?format=credits",
            {
                "Authorization": f"Bearer {token}",
                "x-xai-token-auth": "xai-grok-cli",
                "Accept": "application/json",
            },
        )
        if status != 200 or not isinstance(body, dict):
            rows.append(("xAI", label, "não li", "—", "—", f"billing {status or 'falhou'}"))
            continue
        cfg = body.get("config") if isinstance(body.get("config"), dict) else body
        used = cfg.get("creditUsagePercent")
        try:
            used_n = float(used)
        except (TypeError, ValueError, OverflowError):
            used_n = float("nan")
        if not math.isfinite(used_n) or not 0 <= used_n <= 100:
            rows.append(("xAI", label, "não li", "—", "—", "percentual ausente/inválido"))
            continue
        percents.append(used_n)
        period = cfg.get("currentPeriod") if isinstance(cfg.get("currentPeriod"), dict) else {}
        reset_at = period.get("end") or cfg.get("billingPeriodEnd")
        rows.append(("xAI", label, pct(used_n), brt(reset_at), falta(reset_at), note.get(entry.label, "semana")))
        products = cfg.get("productUsage")
        if isinstance(products, list) and len(products) > 1:
            for item in products:
                if not isinstance(item, dict) or item.get("usagePercent") is None:
                    continue
                name = PRODUCT.get(str(item.get("product") or ""), str(item.get("product") or ""))
                if name:
                    rows.append((f"  {name}", label, pct(item.get("usagePercent")), "—", "—", "parte da barra"))
    for key, label in who.items():
        if key not in seen:
            rows.append(("xAI", label, "não li", "—", "—", "credencial ausente"))
    return rows, len(percents) == len(who) and all(p >= 90 for p in percents)


def codex_rows() -> list[tuple[str, str, str, str, str, str]]:
    snap = fetch_account_usage("openai-codex")
    if snap is None or not snap.windows:
        return [("ChatGPT Pro", "Codex", "não li", "—", "—", "janela indisponível · chat não entra")]
    plan = snap.plan or "Pro"
    rows = []
    for window in snap.windows:
        reset = window.reset_at.astimezone(TZ) if window.reset_at else None
        when = f"{WEEK[reset.weekday()]} {reset.strftime('%d/%m/%Y %H:%M')}" if reset else "—"
        label = (window.label or "janela").lower()
        value = pct(window.used_percent)
        rows.append((f"ChatGPT {plan}", "Codex", value if value != "—" else "não li", when if value != "—" else "—", falta(window.reset_at) if value != "—" else "—", f"{label} · Hermes Codex · chat não entra"))
    return rows


def cursor_rows(now=None) -> list[tuple[str, str, str, str, str, str]]:
    from cursor_usage import PROFILES, METER_NAMES, CursorUnavailable, stored_cookie, read_dashboard_profile

    rows = []
    seen_cookies = set()
    for profile, who in PROFILES:
        try:
            cookie = stored_cookie(profile, who)  # no Chrome or Keychain dependency
            if cookie in seen_cookies:
                raise CursorUnavailable("sessão Cursor duplicada entre perfis")
            seen_cookies.add(cookie)
            meters = read_dashboard_profile(profile, who, cookie=cookie, now=now)
            reason = "medidor Cursor indisponível"
        except CursorUnavailable as exc:
            meters, reason = {}, str(exc)
        except Exception:
            meters, reason = {}, "leitura Cursor indisponível"
        for label in METER_NAMES:
            used, reset = meters.get(label, (None, None))
            if used is None or reset is None:
                rows.append((label, who, "não li", "—", "—", reason))
            else:
                rows.append((label, who, f"{used:.0f}%", brt(reset), falta(reset, now), "API Cursor · uso da janela"))
    return rows


def other_rows() -> list[tuple[str, str, str, str, str, str]]:
    return [
        ("Claude Max", "chat/Code", "não li", "—", "—", "sem API pessoal verificada"),
        ("Claude Max", "crédito cloud", "não li", "—", "—", "saldo sem API pessoal verificada"),
    ]


def main() -> int:
    xai, both_tight = xai_rows()
    now = datetime.now(TZ).strftime("%H:%M")
    head = "*Você faz:* as duas contas xAI passaram de 90%." if both_tight else "*Sem ação automática baseada nas duas xAI.*"
    rows = xai + codex_rows() + cursor_rows() + other_rows()
    print("\n".join([
        ":thread: Update 2x - cota das assinaturas",
        head,
        f"Lido {now}. Percentual = uso da janela da fonte indicada; —/não li não é zero.",
        table(rows),
    ]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
