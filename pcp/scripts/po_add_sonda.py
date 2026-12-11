#!/usr/bin/env python3
"""Sonda add-procure (sem criar se falhar) e localiza SKUs/skuId. Odoo STEP."""
from __future__ import annotations

import json
import os
import sys
import xmlrpc.client

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.http import post_json
from pcp_engine.online.upseller import Upseller, carregar_sessao

SKUS = [
    'STEP-40X30X10-LISO-PRETO-KIT-1',
    'STEP-30X30X10-TEXTURIZADO-PRETO',
    'STEP-60X28X10-TEXTURIZADO-PRETO-KIT-1',
]
WH = 14820592219175764  # My Warehouse


def dump(tag, r):
    j = r.json if isinstance(r.json, dict) else {}
    data = j.get('data')
    field = data.get('fieldNameLangKey') if isinstance(data, dict) else None
    extra = ''
    if isinstance(data, dict) and data.get('id') or data.get('idStr') or data.get('commonNo'):
        extra = f" id={data.get('idStr') or data.get('id')} no={data.get('commonNo')}"
    print(f'{tag} code={j.get("code")} msg={j.get("msg")} field={field}{extra}')


def main():
    cfg = load_toml(os.path.join(ROOT, 'config', 'pcp-versal.toml'))
    c = cfg['online']['upseller']
    s = carregar_sessao()
    base = (os.environ.get('PCP_UPSELLER_BASE_URL') or c['base_url']).rstrip('/')
    h = {
        'cookie': s['cookie'], 'deviceid': s['deviceid'], 'DeviceId': s['deviceid'],
        'origin': c.get('origin', 'https://app.upseller.com'),
        'referer': 'https://app.upseller.com/pt/purchase/orders/in-transit',
        'User-Agent': c.get('user_agent', 'Mozilla/5.0'),
    }
    cli = Upseller(cfg, log=lambda m: None)
    wsku = cli.warehouse_skus()
    found = {}
    for r in wsku:
        if r.get('sku') in SKUS:
            found[r['sku']] = {k: r.get(k) for k in ('sku', 'skuId', 'id', 'idStr', 'warehouseId', 'available')}
            # print keys of row
            print('sku keys sample', sorted(r.keys())[:30])
            print('hit', r.get('sku'), 'skuId', r.get('skuId') or r.get('id'), 'wh', r.get('warehouseId'))
    if not found:
        print('SKUs não achados no warehouse-sku')
        # print any STEP-40X30 LISO PRETO
        for r in wsku:
            s0 = (r.get('sku') or '')
            if 'STEP' in s0 and '40X30' in s0 and 'PRETO' in s0 and 'LISO' in s0:
                print('candidato', s0, 'id', r.get('skuId') or r.get('id'))

    # POs que restam (novos)
    for st in ('in_transit', 'partial_received'):
        rows = cli.procure_list(st)
        print(f'restam {st}: {len(rows)}', [p['po'] for p in rows])

    # add probes — qty 0 / sku fake pra NÃO criar
    dump('add {warehouseId}', post_json(base + '/api/procure/add-procure', {'warehouseId': WH}, h, 20, 'UpSeller'))
    dump('add {id:0}', post_json(base + '/api/procure/add-procure', {'id': 0}, h, 20, 'UpSeller'))
    dump('add details empty', post_json(base + '/api/procure/add-procure', {
        'warehouseId': WH, 'detailsVOList': [],
    }, h, 20, 'UpSeller'))

    # Odoo
    url, db, user, pw = os.environ.get('ODOO_URL', '').rstrip('/'), os.environ.get('ODOO_DB'), os.environ.get('ODOO_USER'), os.environ.get('ODOO_PASSWORD')
    if not all([url, db, user, pw]):
        print('Odoo: sem env')
        return 0
    uid = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common').authenticate(db, user, pw, {})
    m = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object')
    print('odoo uid', uid)
    rows = m.execute_kw(db, uid, pw, 'product.product', 'search_read',
                        [[['default_code', 'ilike', 'STEP']]],
                        {'fields': ['id', 'default_code', 'name'], 'limit': 30})
    print('STEP products', len(rows))
    for r in rows:
        print(' ', r['id'], r.get('default_code'), (r.get('name') or '')[:50])
    return 0


if __name__ == '__main__':
    sys.exit(main())
