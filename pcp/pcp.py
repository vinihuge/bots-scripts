#!/usr/bin/env python3
"""Motor PCP Versal. Uso: python3 pcp.py run --inputs inputs/2026-12-09   (ver README.md)"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pcp_engine.cli import main  # noqa: E402

if __name__ == '__main__':
    sys.exit(main())
