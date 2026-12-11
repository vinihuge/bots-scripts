#!/usr/bin/env python3
"""skuId cru + detail de um PO restante (chaves, sem preço). Sonda add com skuId."""
from __future__ import annotations

import os
import sys
import xmlrpc.client

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.http import post_json
from pcp_engine.online.upseller import Upseller, carregar_sessao

SKUS = {
    'STEP-40X30X10-LISO-PRETO-KIT-1',
    'STEP-30X30X10-TEXTURIZADO-PRETO',
    'STEP-60X28X10-TEXTURIZADO-PRETO-KIT-1',
}
WH = 14820592219175764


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
    j = cli._post('/api/warehouse-sku/list', {
        'pageNum': 1, 'pageSize': 100, 'warehouseId': str(WH),
    }, 'sku')
    rows, _ = cli._lista(j)
    hits = []
    pag = 1
    while rows and pag <= 10:
        for r in rows:
            if r.get('sku') in SKUS or r.get('warehouseSku') in SKUS:
                hits.append(r)
        if len(hits) >= 3:
            break
        pag += 1
        j = cli._post('/api/warehouse-sku/list', {
            'pageNum': pag, 'pageSize': 100, 'warehouseId': str(WH),
        }, 'sku')
        rows, _ = cli._lista(j)
        if not rows:
            break
    print('hits', len(hits))
    for r in hits:
        print('keys', sorted(r.keys()))
        print('sku', r.get('sku') or r.get('warehouseSku'),
              'skuId', r.get('skuId') or r.get('id') or r.get('idStr'),
              'productId', r.get('productId'), 'mskuId', r.get('mskuId'))

    pos = cli.procure_list('in_transit')
    print('in_transit restam', [p['po'] for p in pos])
    if pos:
        sid = pos[0]['id']
        det = post_json(base + '/api/procure/get-procure-detail', {'id': sid}, h, 20, 'UpSeller')
        data = (det.json or {}).get('data') or {}
        print('detail keys', sorted(data.keys()))
        linhas = data.get('detailsVOList') or []
        if linhas:
            print('line keys', sorted(linhas[0].keys()))
            print('line sku', linhas[0].get('sku'), 'skuId', linhas[0].get('skuId'), 'qty', linhas[0].get('qty'))
        keep = ('warehouseId', 'supplierId', 'supplierName', 'status', 'currency', 'remark', 'note')
        print('meta', {k: data.get(k) for k in keep})

    # add: corpo no estilo cancel {campos}. qty 0 não deve criar útil
    if hits:
        r0 = hits[0]
        sku_id = r0.get('skuId') or r0.get('id') or r0.get('idStr')
        dump('add min', post_json(base + '/api/procure/add-procure', {
            'warehouseId': WH,
            'detailsVOList': [{'skuId': sku_id, 'qty': 0, 'sku': r0.get('sku')}],
        }, h, 20, 'UpSeller'))

    url, db, user, pw = os.environ.get('ODOO_URL', '').rstrip('/'), os.environ.get('ODOO_DB'), os.environ.get('ODOO_USER'), os.environ.get('ODOO_PASSWORD')
    if all([url, db, user, pw]):
        uid = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common').authenticate(db, user, pw, {})
        m = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object')
        print('odoo uid', uid)
        rows = m.execute_kw(db, uid, pw, 'product.product', 'search_read',
                            [[['default_code', 'ilike', 'STEP']]],
                            {'fields': ['id', 'default_code', 'name'], 'limit': 20})
        print('STEP n', len(rows))
        for r in rows:
            print(' ', r['id'], r.get('default_code'), (r['name'] or '')[:40])
    return 0


if __name__ == '__main__':
    sys.exit(main())
