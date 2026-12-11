#!/usr/bin/env python3
"""Monitor 90/30 min: linhas ativas + PRAZO_VENCIDO.

v0.1.28 — stdout sem slot-relógio no caminho PRAZO_VENCIDO. Depois de
Unique hub no mesmo pending humano, silêncio até o muxer PID morrer ou
aparecer SIGUSR1 novo no log do host. Quiet hours 22–07 BRT: não
reimprime o mesmo PRAZO_VENCIDO. SLOT90 só no inventário sem vencido
(job 90 min). --prazo-only nunca imprime SLOT.
"""
from __future__ import annotations

import datetime
import os
import pathlib
import re
import sys

REG = pathlib.Path.home() / "second-brain" / "tarefas.md"
PENDING = pathlib.Path.home() / ".hermes" / "profiles" / "zeus" / "pending.md"
LOG = pathlib.Path.home() / ".hermes" / "logs" / "zeus-varredura.log"
HOST_LOG = pathlib.Path.home() / ".hermes" / "logs" / "gateway.log"

PRAZO_NOVO = re.compile(
    r"Prazo(?:\s+novo)?\s+(\d{2})/(\d{2})(?:/(\d{2,4}))?\s+(\d{2}:\d{2})"
)
ISO_PRAZO = re.compile(r"(\d{4}-\d{2}-\d{2})(?:\s+(\d{2}:\d{2}))?")
UNIQUE_HUB = re.compile(r"Unique hub", re.I)
MUXER_PID = re.compile(r"muxer PID (\d+)")
SIG_PENDING = re.compile(r"SIGUSR1[^\n]*?(\d{2})/(\d{2})\s+(\d{2}):(\d{2})")
SIG_LOG = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*SIGUSR1 received"
)


def _quiet_hours(now: datetime.datetime) -> bool:
    return now.hour >= 22 or now.hour < 7


def _pid_alive(pid: str) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError):
        return False


def _last_sigusr1() -> str:
    if not HOST_LOG.exists():
        return ""
    last = ""
    try:
        with HOST_LOG.open("r", errors="replace") as fh:
            for line in fh:
                m = SIG_LOG.match(line)
                if m:
                    last = m.group(1)[:16]
    except OSError:
        return last
    return last


def _pending_sig(line: str) -> str:
    m = SIG_PENDING.search(line)
    if not m:
        return ""
    dd, mm, hh, mi = m.groups()
    year = datetime.datetime.now().year
    return f"{year}-{mm}-{dd} {hh}:{mi}"


def _fingerprint_changed(line: str, live_sig: str) -> bool:
    m = MUXER_PID.search(line)
    if m:
        pid = m.group(1)
        if _pid_alive(pid):
            rec = _pending_sig(line)
            if rec and live_sig:
                return rec != live_sig
            return False
        return True
    return False


def _silence_human(line: str, now: datetime.datetime, live_sig: str) -> bool:
    """True = do not emit PRAZO_VENCIDO for this pending line."""
    if UNIQUE_HUB.search(line) and not _fingerprint_changed(line, live_sig):
        return True
    if _quiet_hours(now):
        return True
    return False


def _collect(now: datetime.datetime) -> tuple[list[str], list[str]]:
    live_sig = _last_sigusr1()
    rows: list[str] = []
    if REG.exists():
        sec = re.split(r"(?m)^##\s+Arquivo\s*$", REG.read_text())[0]
        for line in sec.splitlines():
            if line.startswith("| T-") and not re.search(
                r"\|\s*(concluida|cancelada)\s*\|\s*$", line
            ):
                rows.append(line.strip())
    vencidos: list[str] = []
    for line in rows:
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 6:
            continue
        tid, prazo = parts[1], parts[5]
        m = ISO_PRAZO.match(prazo)
        if not m:
            continue
        dt = datetime.datetime.strptime(
            m.group(1) + " " + (m.group(2) or "18:00"), "%Y-%m-%d %H:%M"
        )
        if dt <= now:
            vencidos.append(tid)
    if PENDING.exists():
        year = now.year
        for line in PENDING.read_text().splitlines():
            if not line.startswith("- [ ]"):
                continue
            m = PRAZO_NOVO.search(line)
            if not m:
                continue
            dd, mm, yraw, hhmm = m.group(1), m.group(2), m.group(3), m.group(4)
            if yraw:
                yy = int(yraw)
                year_i = 2000 + yy if yy < 100 else yy
            else:
                year_i = year
            dt = datetime.datetime.strptime(
                f"{year_i:04d}-{int(mm):02d}-{int(dd):02d} {hhmm}",
                "%Y-%m-%d %H:%M",
            )
            title = re.sub(r"^- \[ \] \*?\*?", "", line)[:40].strip()
            if dt <= now:
                if _silence_human(line, now, live_sig):
                    continue
                vencidos.append("pending:" + title)
    return rows, vencidos


def _slot(now: datetime.datetime, minutes: int) -> str:
    total = now.hour * 60 + now.minute
    snapped = (total // minutes) * minutes
    return f"{now:%Y-%m-%d} {snapped // 60:02d}:{snapped % 60:02d}"


def render(now: datetime.datetime, prazo_only: bool) -> str:
    rows, vencidos = _collect(now)
    flag = f" PRAZO_VENCIDO={','.join(vencidos)}" if vencidos else ""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as fh:
        fh.write(
            f"{now:%Y-%m-%d %H:%M:%S} BRT varredura n={len(rows)}{flag} "
            f"prazo_only={int(prazo_only)} unique_skip=1\n"
        )
    if prazo_only:
        if not vencidos:
            return "SEM_VENCIDOS"
        return "PRAZO_VENCIDO " + " ".join(vencidos)
    if not rows and not vencidos:
        return "SEM TAREFAS ATIVAS"
    out: list[str] = []
    if vencidos:
        out.append("PRAZO_VENCIDO " + " ".join(vencidos))
    elif rows:
        out.append(f"SLOT90 {_slot(now, 90)}")
    if rows:
        out.extend(rows)
    return "\n".join(out)


def main() -> None:
    now = datetime.datetime.now()
    prazo_only = "--prazo-only" in sys.argv
    print(render(now, prazo_only))


if __name__ == "__main__":
    main()
