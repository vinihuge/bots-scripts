#!/usr/bin/env python3
"""Sonda add-procure com inboundType/supplier. Não cria se code!=0. Odoo 60x28."""
from __future__ import annotations

import os
import sys
import xmlrpc.client

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.http import post_json
from pcp_engine.online.upseller import Upseller, carregar_sessao


def dump(tag, r):
    j = r.json if isinstance(r.json, dict) else {}
    data = j.get('data')
    field = data.get('fieldNameLangKey') if isinstance(data, dict) else None
    print(f'{tag} code={j.get("code")} msg={j.get("msg")} field={field}')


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
    pos = cli.procure_list('in_transit')
    sid = pos[0]['id']
    det = post_json(base + '/api/procure/get-procure-detail', {'id': sid}, h, 20, 'UpSeller')
    data = (det.json or {}).get('data') or {}
    print('inboundType', data.get('inboundType'), 'createSource', data.get('createSource'),
          'warehouseType', data.get('warehouseType'), 'currency', data.get('currency'))
    sku_id = 14820592228030893  # 40x30 liso preto kit-1
    wh = 14820592219175764
    bodies = [
        {'warehouseId': wh, 'currency': 'BRL', 'detailsVOList': [{'skuId': sku_id, 'qty': 1}]},
        {'warehouseId': wh, 'inboundType': data.get('inboundType'), 'currency': 'BRL',
         'detailsVOList': [{'skuId': sku_id, 'qty': 1, 'procurePrice': 0}]},
        {'warehouseId': wh, 'supplierId': 0, 'currency': 'BRL',
         'detailsVOList': [{'skuId': sku_id, 'qty': 1}]},
        {'warehouseId': wh, 'note': 'PCP-hoje', 'currency': 'BRL',
         'detailsVOList': [{'skuId': sku_id, 'qty': 1, 'skuIdStr': str(sku_id)}]},
    ]
    for i, b in enumerate(bodies):
        dump(f'add {i}', post_json(base + '/api/procure/add-procure', b, h, 20, 'UpSeller'))
    dump('save', post_json(base + '/api/procure/intransit-save-procure', {
        'warehouseId': wh, 'currency': 'BRL',
        'detailsVOList': [{'skuId': sku_id, 'qty': 1}],
    }, h, 20, 'UpSeller'))

    url, db, user, pw = os.environ.get('ODOO_URL', '').rstrip('/'), os.environ.get('ODOO_DB'), os.environ.get('ODOO_USER'), os.environ.get('ODOO_PASSWORD')
    uid = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common').authenticate(db, user, pw, {})
    m = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object')
    for q in ['60X28', 'STEP-60', 'TEXTURIZADO-PRETO']:
        rows = m.execute_kw(db, uid, pw, 'product.product', 'search_read',
                            [[['default_code', 'ilike', q]]],
                            {'fields': ['id', 'default_code', 'name'], 'limit': 10})
        print('odoo', q, [(r['id'], r.get('default_code')) for r in rows])
    return 0


if __name__ == '__main__':
    sys.exit(main())
