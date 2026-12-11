#!/usr/bin/env python3
"""Brute de nomes de wrapper. id=1 falso."""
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
    data = j.get('data')
    extra = ''
    if isinstance(data, dict) and 'fieldNameLangKey' in data:
        extra = data['fieldNameLangKey']
    print(f'{tag} code={j.get("code")} msg={j.get("msg")} field={extra}')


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
    inner = {'id': 1, 'idStr': '1'}
    keys = [
        'warehouseProcure', 'WarehouseProcure', 'warehouse_procure', 'procure',
        'procureDTO', 'dto', 'data', 'param', 'params', 'body', 'request',
        'warehouseProcureDTO', 'warehouseProcureVo', 'warehouseProcureVO',
        'vo', 'entity', 'record', 'order', 'purchaseOrder', 'po',
        'warehousePurchase', 'purchase',
    ]
    for k in keys:
        r = post_json(base + '/api/procure/cancel-procure', {k: inner}, h, 15, 'UpSeller')
        j = r.json or {}
        field = (j.get('data') or {}).get('fieldNameLangKey') if isinstance(j.get('data'), dict) else None
        if j.get('code') != -1 or field != 'warehouseProcure':
            dump(k, r)
        # silencia o mesmo erro
    print('--- done wrappers (silenciados os warehouseProcure iguais) ---')
    # talvez o body TEM que ser a lista de details
    dump('details only', post_json(base + '/api/procure/cancel-procure',
                                   {'warehouseProcure': {'id': 1, 'detailsVOList': [{'id': 1, 'qty': 1}]}},
                                   h, 15, 'UpSeller'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
