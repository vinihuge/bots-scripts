#!/usr/bin/env python3
"""Lê detail de um PO (chaves) e sonda cancel com id falso. Não cancela PO real."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.http import post_json
from pcp_engine.online.upseller import carregar_sessao, Upseller


def show(tag, r):
    j = r.json if isinstance(r.json, dict) else {}
    print(f'{tag} HTTP {r.status} code={j.get("code")} msg={str(j.get("msg") or "")[:100]}')
    data = j.get('data')
    if isinstance(data, dict):
        print('  data keys', sorted(data.keys()))
        for k in ('detailsVOList', 'details', 'skuList', 'items'):
            if isinstance(data.get(k), list) and data[k]:
                print(f'  {k}[0] keys', sorted(data[k][0].keys()) if isinstance(data[k][0], dict) else type(data[k][0]))
    elif data is not None:
        print('  data type', type(data).__name__, 'repr', repr(data)[:80])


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
    cli = Upseller(cfg, log=lambda m: None)
    rows = cli._paginar(
        '/api/procure/list',
        lambda pag, tam: {'sortName': '0', 'sortValue': '1', 'pageNum': pag, 'pageSize': 50,
                          'status': 'in_transit', 'timeType': '0'},
        'list',
    )
    sid = str(rows[0].get('idStr') or rows[0].get('id'))
    r = post_json(base + '/api/procure/get-procure-detail', {'id': sid}, h, 20, 'UpSeller')
    show('detail', r)
    d = (r.json or {}).get('data') or {}
    # campos úteis sem preço
    keep = ('id', 'idStr', 'commonNo', 'warehouseId', 'warehouseName', 'supplierId', 'supplierName',
            'status', 'procureTime', 'currency', 'remark')
    print('  meta', {k: d.get(k) for k in keep})
    fake = '1'
    for body in [
        {'id': fake},
        {'idStr': fake},
        {'ids': [fake]},
        {'idList': [fake]},
        {'procureId': fake},
    ]:
        show(f'cancel {body}', post_json(base + '/api/procure/cancel-procure', body, h, 20, 'UpSeller'))
    for body in [
        {'ids': [fake]},
        {'idList': [fake]},
        {'id': [fake]},
        {'idStrs': [fake]},
    ]:
        show(f'batch {body}', post_json(base + '/api/procure/batch-cancel-procure', body, h, 20, 'UpSeller'))
    show('add {warehouseId}', post_json(base + '/api/procure/add-procure', {
        'warehouseId': d.get('warehouseId'), 'supplierId': d.get('supplierId'),
    }, h, 20, 'UpSeller'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
