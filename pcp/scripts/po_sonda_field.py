#!/usr/bin/env python3
"""Imprime fieldNameLangKey das sondas. id falso. Sem cancel real."""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.http import post_json
from pcp_engine.online.upseller import carregar_sessao


def dump(tag, r):
    j = r.json if isinstance(r.json, dict) else {}
    print(tag, 'code', j.get('code'), 'msg', j.get('msg'), 'data', json.dumps(j.get('data'), ensure_ascii=False)[:300])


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
    bodies = [
        {'id': 1},
        {'id': 1, 'status': 'canceled'},
        {'idStr': '1', 'status': 'canceled'},
        {'id': 1, 'cancelReason': 'x'},
        {'id': 1, 'reason': 'x'},
        {'id': 1, 'note': 'x'},
        {'id': 1, 'force': True},
        {'procureId': 1, 'id': 1},
    ]
    for b in bodies:
        dump(f'cancel {b}', post_json(base + '/api/procure/cancel-procure', b, h, 20, 'UpSeller'))
    dump('stop {id:1}', post_json(base + '/api/procure/stop-procure', {'id': 1}, h, 20, 'UpSeller'))
    dump('del {id:1}', post_json(base + '/api/procure/del-procure', {'id': 1}, h, 20, 'UpSeller'))
    dump('batch ids int', post_json(base + '/api/procure/batch-cancel-procure', {'ids': [1]}, h, 20, 'UpSeller'))
    dump('batch idList int', post_json(base + '/api/procure/batch-cancel-procure', {'idList': [1]}, h, 20, 'UpSeller'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
