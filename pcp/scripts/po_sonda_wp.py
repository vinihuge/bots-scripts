#!/usr/bin/env python3
"""Sonda warehouseProcure. id falso."""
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
    print(tag, 'code', j.get('code'), 'msg', j.get('msg'), 'data', json.dumps(j.get('data'), ensure_ascii=False)[:250])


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
        {'warehouseProcure': {'id': 1}},
        {'warehouseProcure': {'idStr': '1'}},
        {'warehouseProcure': {'id': 1, 'idStr': '1'}},
        {'warehouseProcure': {'id': 1, 'status': 'canceled'}},
        {'warehouseProcureList': [{'id': 1}]},
        {'warehouseProcure': {'id': 1}, 'id': 1},
    ]
    for b in bodies:
        dump('cancel', post_json(base + '/api/procure/cancel-procure', b, h, 20, 'UpSeller'))
    dump('batch list', post_json(base + '/api/procure/batch-cancel-procure',
                                 {'warehouseProcureList': [{'id': 1}]}, h, 20, 'UpSeller'))
    dump('batch ids+wp', post_json(base + '/api/procure/batch-cancel-procure',
                                   {'ids': [1], 'warehouseProcure': {'id': 1}}, h, 20, 'UpSeller'))
    dump('add wp', post_json(base + '/api/procure/add-procure',
                             {'warehouseProcure': {'warehouseId': 14820592219175764, 'supplierId': 2733,
                                                   'detailsVOList': []}}, h, 20, 'UpSeller'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
