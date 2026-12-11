#!/usr/bin/env python3
"""Wrapper: só posta se o conjunto de sessões WAHA mudou."""
import runpy
import sys
from pathlib import Path

sys.argv = [sys.argv[0], "--watch"]
runpy.run_path(str(Path(__file__).with_name("waha-sessoes-auditoria.py")), run_name="__main__")
