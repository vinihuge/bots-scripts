#!/usr/bin/env python3
"""Alerta: robô do grupo do Financeiro pausado há mais de 1h com mensagens não lidas.

Roda no Mini (só leitura). Lê o jobs.json do profile Hermes `financeiro` e o
ChatStorage do WhatsApp em modo read-only. Sai com código 0 e nada no stdout se
estiver tudo bem; se o job `financeiro-eventos-whatsapp` estiver pausado há mais
de LIMITE e houver mensagens nos grupos allowlisted depois da pausa, imprime o
aviso e a lista (hora, grupo, tipo, texto curto) para entrar no aviso das 9h/18h
ou ser entregue como monitor_script de um job de 15 min.

Nunca imprime segredo; texto é truncado em 80 caracteres.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

JIDS = {
    "120363409594938470@g.us": "Marketplace FINANCEIRO",
    "120363425288431531@g.us": "Saídas da empresa",
    "120363409515914734@g.us": "Versal <> Lucaspel",
}
JOB = "financeiro-eventos-whatsapp"
APPLE_EPOCH = 978307200
HOME = Path.home()
DEFAULT_JOBS = HOME / ".hermes/profiles/financeiro/cron/jobs.json"
DEFAULT_DB = HOME / "Library/Group Containers/group.net.whatsapp.WhatsApp.shared/ChatStorage.sqlite"
BRT = timezone(timedelta(hours=-3))


def job_pausado(jobs_path: Path) -> datetime | None:
    data = json.loads(jobs_path.read_text())
    jobs = data.get("jobs", data) if isinstance(data, dict) else data
    for job in jobs:
        if job.get("name") == JOB and not job.get("enabled", True):
            quando = job.get("paused_at") or job.get("last_run_at")
            return datetime.fromisoformat(quando) if quando else datetime.now(BRT)
    return None


def mensagens_desde(db_path: Path, desde: datetime) -> list[tuple[str, str, str, str]]:
    con = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    marks = ",".join("?" * len(JIDS))
    rows = con.execute(
        f"""SELECT m.ZMESSAGEDATE, s.ZCONTACTJID, m.ZMESSAGETYPE, COALESCE(m.ZTEXT,'')
            FROM ZWAMESSAGE m JOIN ZWACHATSESSION s ON s.Z_PK=m.ZCHATSESSION
            WHERE s.ZCONTACTJID IN ({marks}) AND m.ZMESSAGEDATE > ?
            ORDER BY m.Z_PK""",
        (*JIDS, desde.timestamp() - APPLE_EPOCH),
    ).fetchall()
    out = []
    for ts, jid, tipo, texto in rows:
        hora = datetime.fromtimestamp(ts + APPLE_EPOCH, BRT).strftime("%d/%m %H:%M")
        kind = "texto" if tipo == 0 else "mídia"
        out.append((hora, JIDS[jid], kind, " ".join(texto.split())[:80]))
    return out


def relatorio(pausado_em: datetime | None, msgs: list, agora: datetime, limite: timedelta) -> str:
    if pausado_em is None or agora - pausado_em < limite or not msgs:
        return ""
    horas = (agora - pausado_em).total_seconds() / 3600
    linhas = [
        f"⚠️ Robô do grupo do Financeiro pausado há {horas:.1f}h "
        f"(desde {pausado_em.astimezone(BRT):%d/%m %H:%M} BRT) com {len(msgs)} mensagem(ns) não lida(s):"
    ]
    linhas += [f"- {h} · {g} · {k}{(': ' + t) if t else ''}" for h, g, k, t in msgs]
    return "\n".join(linhas)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--jobs", type=Path, default=DEFAULT_JOBS)
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    p.add_argument("--limite-min", type=int, default=60)
    a = p.parse_args()
    pausado = job_pausado(a.jobs)
    msgs = mensagens_desde(a.db, pausado) if pausado else []
    texto = relatorio(pausado, msgs, datetime.now(BRT), timedelta(minutes=a.limite_min))
    if texto:
        print(texto)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
