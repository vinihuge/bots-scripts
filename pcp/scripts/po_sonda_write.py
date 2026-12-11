#!/usr/bin/env python3
"""Sonda paths de escrita de PO. Body vazio; não cancela nada."""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.http import post_json
from pcp_engine.online.upseller import carregar_sessao

PATHS = [
    '/api/procure/cancel',
    '/api/procure/cancel-order',
    '/api/procure/close',
    '/api/procure/invalid',
    '/api/procure/void',
    '/api/procure/delete',
    '/api/procure/update',
    '/api/procure/update-status',
    '/api/procure/status',
    '/api/procure/add',
    '/api/procure/save',
    '/api/procure/create',
    '/api/procure/submit',
    '/api/procure/insert',
    '/api/procure/confirm',
]


def main():
    cfg = load_toml(os.path.join(ROOT, 'config', 'pcp-versal.toml'))
    c = cfg['online']['upseller']
    s = carregar_sessao()
    base = os.environ.get('PCP_UPSELLER_BASE_URL') or c['base_url']
    h = {
        'cookie': s['cookie'], 'deviceid': s['deviceid'],
        'origin': c.get('origin', 'https://app.upseller.com'),
        'referer': 'https://app.upseller.com/pt/purchase/orders/in-transit',
        'User-Agent': c.get('user_agent', 'Mozilla/5.0'),
    }
    for path in PATHS:
        r = post_json(base.rstrip('/') + path, {}, h, 20, 'UpSeller')
        code = None
        msg = ''
        if isinstance(r.json, dict):
            code = r.json.get('code')
            msg = str(r.json.get('msg') or r.json.get('message') or '')[:80]
        else:
            msg = (r.texto or '')[:80]
        print(f'HTTP {r.status} code={code} {path} {msg}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
