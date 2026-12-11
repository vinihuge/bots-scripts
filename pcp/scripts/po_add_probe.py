#!/usr/bin/env python3
"""Probe add-procure shapes. Fake sku_id=1 — never creates a real PO.
Prints response code+msg only; never prints cookie or deviceid.
"""
from __future__ import annotations

import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.http import post_json
from pcp_engine.online.upseller import carregar_sessao, Upseller

FAKE_SKU = '1'          # non-existent — intentionally invalid
SUPPLIER_ID = '2734'    # Versal
WH_ID = '14820592219175764'  # My Warehouse
WH_INT = 14820592219175764
SUP_INT = 2734


def dump(tag, r, indent=2):
    j = r.json if isinstance(r.json, dict) else {}
    code = j.get('code')
    msg = str(j.get('msg') or j.get('message') or '')[:200]
    data = j.get('data')
    field = data.get('fieldNameLangKey') if isinstance(data, dict) else None
    is_data_error = msg.lower() == 'data_error' or 'data_error' in msg.lower()
    marker = '  <<< DIFFERENT >>>' if not is_data_error else ''
    print(f'  [{tag}] HTTP={r.status} code={code} msg={msg!r} field={field}{marker}')
    return not is_data_error, code, msg


def main():
    cfg = load_toml(os.path.join(ROOT, 'config', 'pcp-versal.toml'))
    c = cfg['online']['upseller']
    s = carregar_sessao()
    base = (os.environ.get('PCP_UPSELLER_BASE_URL') or c['base_url']).rstrip('/')
    # headers — never print s['cookie'] or s['deviceid']
    h = {
        'cookie': s['cookie'],
        'deviceid': s['deviceid'],
        'DeviceId': s['deviceid'],
        'origin': c.get('origin', 'https://app.upseller.com'),
        'referer': 'https://app.upseller.com/pt/purchase/orders/add',
        'User-Agent': c.get('user_agent', 'Mozilla/5.0'),
    }

    url = base + '/api/procure/add-procure'
    results = {}

    print('=== Probe /api/procure/add-procure (fake skuId=1, no real PO) ===\n')

    # (a) baseline: supplierId+warehouseId+detailsVOList[{skuId,procureQty}]
    b_a = {
        'supplierId': SUPPLIER_ID,
        'warehouseId': WH_ID,
        'detailsVOList': [{'skuId': FAKE_SKU, 'procureQty': 1}],
    }
    print(f'(a) body={json.dumps(b_a)}')
    diff, code, msg = dump('a', post_json(url, b_a, h, 20, 'UpSeller'))
    results['a'] = {'diff': diff, 'code': code, 'msg': msg, 'body_keys': list(b_a)}

    # (b) warehouseProcure wrapper
    b_b = {'warehouseProcure': copy.deepcopy(b_a)}
    print(f'\n(b) body={json.dumps(b_b)}')
    diff, code, msg = dump('b', post_json(url, b_b, h, 20, 'UpSeller'))
    results['b'] = {'diff': diff, 'code': code, 'msg': msg}

    # (c) skuDetailList + qty
    b_c = {
        'supplierId': SUPPLIER_ID,
        'warehouseId': WH_ID,
        'skuDetailList': [{'skuId': FAKE_SKU, 'qty': 1}],
    }
    print(f'\n(c) body={json.dumps(b_c)}')
    diff, code, msg = dump('c', post_json(url, b_c, h, 20, 'UpSeller'))
    results['c'] = {'diff': diff, 'code': code, 'msg': msg}

    # (d) details + num
    b_d = {
        'supplierId': SUPPLIER_ID,
        'warehouseId': WH_ID,
        'details': [{'skuId': FAKE_SKU, 'num': 1}],
    }
    print(f'\n(d) body={json.dumps(b_d)}')
    diff, code, msg = dump('d', post_json(url, b_d, h, 20, 'UpSeller'))
    results['d'] = {'diff': diff, 'code': code, 'msg': msg}

    # (e) integer types for ids
    b_e = {
        'supplierId': SUP_INT,
        'warehouseId': WH_INT,
        'detailsVOList': [{'skuId': int(FAKE_SKU), 'procureQty': 1}],
    }
    print(f'\n(e) body={json.dumps(b_e)}')
    diff, code, msg = dump('e', post_json(url, b_e, h, 20, 'UpSeller'))
    results['e'] = {'diff': diff, 'code': code, 'msg': msg}

    # (f) detailsVOList with warehouseId inside each line item
    b_f = {
        'supplierId': SUPPLIER_ID,
        'warehouseId': WH_ID,
        'detailsVOList': [{'skuId': FAKE_SKU, 'procureQty': 1, 'warehouseId': WH_ID}],
    }
    print(f'\n(f) body={json.dumps(b_f)}')
    diff, code, msg = dump('f', post_json(url, b_f, h, 20, 'UpSeller'))
    results['f'] = {'diff': diff, 'code': code, 'msg': msg}

    # (g) clone a real PO detail, change id→0, remove status, replace sku_ids with fake
    print('\n(g) fetching a real PO detail to clone ...')
    try:
        cli = Upseller(cfg, log=lambda m: None)
        rows = cli._paginar(
            '/api/procure/list',
            lambda pag, tam: {'sortName': '0', 'sortValue': '1',
                              'pageNum': pag, 'pageSize': 50,
                              'status': 'in_transit', 'timeType': '0'},
            'list',
        )
        if not rows:
            # try partial_received
            rows = cli._paginar(
                '/api/procure/list',
                lambda pag, tam: {'sortName': '0', 'sortValue': '1',
                                  'pageNum': pag, 'pageSize': 50,
                                  'status': 'partial_received', 'timeType': '0'},
                'list',
            )
        if rows:
            sid = str(rows[0].get('idStr') or rows[0].get('id'))
            det_r = post_json(base + '/api/procure/get-procure-detail', {'id': sid}, h, 20, 'UpSeller')
            data = copy.deepcopy((det_r.json or {}).get('data') or {})
            # safety: strip identifying / status fields; zero the id
            for drop in ('id', 'idStr', 'status', 'commonNo', 'createTime', 'updateTime',
                         'procureTime', 'cancelTime', 'cancelReason', 'createdBy',
                         'updatedBy', 'receiveStatus', 'shippingStatus'):
                data.pop(drop, None)
            data['id'] = 0
            data['idStr'] = '0'
            # replace all skuIds with fake
            for lst_key in ('detailsVOList', 'details', 'skuDetailList', 'items'):
                if isinstance(data.get(lst_key), list):
                    for item in data[lst_key]:
                        if isinstance(item, dict):
                            for k in list(item.keys()):
                                if 'skuId' in k or k == 'id':
                                    item[k] = FAKE_SKU if isinstance(item[k], str) else int(FAKE_SKU)
                            item.pop('sku', None)
                            item.pop('skuName', None)
            print(f'(g) cloned keys={sorted(data.keys())} body_len={len(json.dumps(data))}')
            diff, code, msg = dump('g', post_json(url, data, h, 20, 'UpSeller'))
            results['g'] = {'diff': diff, 'code': code, 'msg': msg}
        else:
            print('(g) no PO found to clone')
            results['g'] = {'diff': False, 'code': None, 'msg': 'no PO to clone'}
    except Exception as ex:
        print(f'(g) ERROR: {ex}')
        results['g'] = {'diff': False, 'code': None, 'msg': str(ex)}

    # (h) extra fields that often appear in Upseller PO forms: currency, inboundType, note
    b_h = {
        'supplierId': SUPPLIER_ID,
        'warehouseId': WH_ID,
        'currency': 'BRL',
        'inboundType': 1,
        'note': '',
        'remark': '',
        'detailsVOList': [{'skuId': FAKE_SKU, 'procureQty': 1, 'procurePrice': 0}],
    }
    print(f'\n(h) body={json.dumps(b_h)}')
    diff, code, msg = dump('h', post_json(url, b_h, h, 20, 'UpSeller'))
    results['h'] = {'diff': diff, 'code': code, 'msg': msg}

    # (i) supplierId+warehouseId as integers, currency, details list key name 'skuList'
    b_i = {
        'supplierId': SUP_INT,
        'warehouseId': WH_INT,
        'currency': 'BRL',
        'skuList': [{'skuId': int(FAKE_SKU), 'procureQty': 1}],
    }
    print(f'\n(i) body={json.dumps(b_i)}')
    diff, code, msg = dump('i', post_json(url, b_i, h, 20, 'UpSeller'))
    results['i'] = {'diff': diff, 'code': code, 'msg': msg}

    # (j) minimal warehouseId only (control — should return something field-related)
    b_j = {'warehouseId': WH_ID}
    print(f'\n(j) body={json.dumps(b_j)} [control: missing supplier/details]')
    diff, code, msg = dump('j', post_json(url, b_j, h, 20, 'UpSeller'))
    results['j'] = {'diff': diff, 'code': code, 'msg': msg}

    print('\n=== Summary ===')
    different = [k for k, v in results.items() if v.get('diff')]
    all_same = [k for k, v in results.items() if not v.get('diff')]
    print(f'Shapes with DIFFERENT response (not Data_error): {different or "none"}')
    print(f'Shapes that returned Data_error: {all_same}')

    return results


if __name__ == '__main__':
    main()
