#!/usr/bin/env python3
"""Monitor 30 min v0.1.28: PRAZO_VENCIDO de pending Open, ou SEM_VENCIDOS.

Sem SLOT. Unique hub no mesmo pending humano = silêncio até PID/SIGUSR1
novo. Quiet hours 22–07 BRT sem reimprimir o mesmo texto.
"""
from pathlib import Path
import runpy
import sys

sys.argv.append("--prazo-only")
runpy.run_path(str(Path(__file__).with_name("tarefas-varredura-monitor.py")), run_name="__main__")
