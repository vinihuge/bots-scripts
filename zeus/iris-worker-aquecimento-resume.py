#!/usr/bin/env python3
"""Retoma iris-worker-1 após pausa de aquecimento, sem LLM.

Só age se existir o marcador escrito por pause.sh.
Despausa quando horario.json running não está True, ou 25 min após a pausa
— o que ocorrer primeiro.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

MARKER = Path(
    "/Users/viniciushugenthobler/.hermes/profiles/zeus/cache/iris-worker-aquecimento.pause"
)
HORARIO = Path("/Users/viniciushugenthobler/.hermes/profiles/waha/w4b/horario.json")
LOG = Path(
    "/Users/viniciushugenthobler/.hermes/profiles/zeus/logs/iris-worker-aquecimento-resume.log"
)
CONTAINER = "iris-worker-1"
MAX_PAUSE_S = 25 * 60
DOCKER = "/opt/homebrew/bin/docker"


def log(msg: str) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S %z')} {msg}\n"
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line)


def docker_paused() -> bool | None:
    try:
        out = subprocess.check_output(
            [DOCKER, "inspect", "-f", "{{.State.Paused}}", CONTAINER],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=15,
        ).strip()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError):
        return None
    return out.lower() == "true"


def slot_running() -> bool:
    try:
        data = json.loads(HORARIO.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return data.get("running") is True


def unpause() -> bool:
    if os.environ.get("IRIS_RESUME_DRY") == "1":
        log("dry-run unpause")
        return True
    try:
        subprocess.check_call(
            [DOCKER, "unpause", CONTAINER],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
        return True
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return False


def main() -> int:
    paused = docker_paused()
    if paused is False:
        if MARKER.exists():
            MARKER.unlink()
        return 0
    if paused is None:
        return 0
    if not MARKER.exists():
        return 0
    try:
        meta = json.loads(MARKER.read_text(encoding="utf-8"))
        paused_at = int(meta["paused_at"])
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        log("marcador inválido; não despauso")
        return 0
    age = int(time.time()) - paused_at
    jano_aberto = slot_running()
    if jano_aberto and age < MAX_PAUSE_S:
        return 0
    reason = "fecho_sessao" if not jano_aberto else "teto_25min"
    if unpause():
        MARKER.unlink(missing_ok=True)
        log(f"unpause {reason} age={age}s")
        return 0
    log(f"unpause falhou {reason} age={age}s")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
