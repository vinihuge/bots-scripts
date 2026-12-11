#!/usr/bin/env python3
"""Sonda cancel/add/detail com corpos mínimos. Não cancela de verdade se o body for vazio."""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.http import post_json
from pcp_engine.online.upseller import carregar_sessao, Upseller


def show(tag, r):
    j = r.json if isinstance(r.json, dict) else None
    code = j.get('code') if j else None
    msg = ''
    if j:
        msg = str(j.get('msg') or j.get('message') or '')[:120]
        # não dump data grande
        keys = list(j.keys())[:8]
    else:
        keys = []
        msg = (r.texto or '')[:120]
    print(f'{tag} HTTP {r.status} code={code} keys={keys} msg={msg}')


def main():
    cfg = load_toml(os.path.join(ROOT, 'config', 'pcp-versal.toml'))
    c = cfg['online']['upseller']
    s = carregar_sessao()
    base = (os.environ.get('PCP_UPSELLER_BASE_URL') or c['base_url']).rstrip('/')
    h = {
        'cookie': s['cookie'], 'deviceid': s['deviceid'],
        'origin': c.get('origin', 'https://app.upseller.com'),
        'referer': 'https://app.upseller.com/pt/purchase/orders/in-transit',
        'User-Agent': c.get('user_agent', 'Mozilla/5.0'),
    }
    cli = Upseller(cfg, log=lambda m: print(m, flush=True))
    rows = cli._paginar(
        '/api/procure/list',
        lambda pag, tam: {'sortName': '0', 'sortValue': '1', 'pageNum': pag, 'pageSize': min(tam, 50),
                          'status': 'in_transit', 'timeType': '0'},
        'procure/list:in_transit',
    )
    sample = rows[0]
    sid = str(sample.get('idStr') or sample.get('id'))
    po = str(sample.get('commonNo'))
    print(f'sample po={po} id={sid} (só detail/probe, sem cancel)')
    for path, body in [
        ('/api/procure/get-procure-detail', {'idStr': sid}),
        ('/api/procure/get-procure-detail', {'id': sid}),
        ('/api/procure/cancel-procure', {}),
        ('/api/procure/batch-cancel-procure', {}),
        ('/api/procure/add-procure', {}),
        ('/api/procure/stop-procure', {}),
        ('/api/procure/del-procure', {}),
    ]:
        r = post_json(base + path, body, h, 20, 'UpSeller')
        show(f'{path} {json.dumps(body)}', r)
    return 0


if __name__ == '__main__':
    sys.exit(main())
