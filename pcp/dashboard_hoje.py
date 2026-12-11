#!/usr/bin/env python3
"""Gera dashboard.html a partir da última analise.json (ou caminho explícito)."""

from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from pcp_engine.dashboard_hoje import gravar_dashboard, ultima_analise_em_runs  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description='HTML vivo PCP hoje (produzir / Full / PO Versal)')
    ap.add_argument('--analise', help='caminho para analise.json')
    ap.add_argument('--out', help='dashboard.html de saída')
    args = ap.parse_args()
    path = args.analise or ultima_analise_em_runs(ROOT)
    out = gravar_dashboard(path, args.out)
    print(f'dashboard: {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
