#!/usr/bin/env python3
"""Clona detail com id=1 e tenta cancel. Não toca PO real."""
from __future__ import annotations

import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.http import post_json
from pcp_engine.online.upseller import carregar_sessao, Upseller


def dump(tag, r):
    j = r.json if isinstance(r.json, dict) else {}
    print(tag, 'code', j.get('code'), 'msg', j.get('msg'),
          'data', json.dumps(j.get('data'), ensure_ascii=False)[:300])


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
    det = post_json(base + '/api/procure/get-procure-detail', {'id': sid}, h, 20, 'UpSeller')
    data = copy.deepcopy((det.json or {}).get('data') or {})
    data['id'] = 1
    data['idStr'] = '1'
    dump('cancel body=detail id=1', post_json(base + '/api/procure/cancel-procure', data, h, 20, 'UpSeller'))
    dump('cancel wrap warehouseProcure', post_json(base + '/api/procure/cancel-procure',
                                                   {'warehouseProcure': data}, h, 20, 'UpSeller'))
    dump('stop body=detail id=1', post_json(base + '/api/procure/stop-procure', data, h, 20, 'UpSeller'))
    dump('del body=detail id=1', post_json(base + '/api/procure/del-procure', data, h, 20, 'UpSeller'))
    dump('batch [detail]', post_json(base + '/api/procure/batch-cancel-procure', [data], h, 20, 'UpSeller'))
    dump('batch {list}', post_json(base + '/api/procure/batch-cancel-procure',
                                   {'warehouseProcureList': [data]}, h, 20, 'UpSeller'))
    # add: NÃO clona PO real (criaria pedido). Só corpo vazio/mínimo.
    dump('add {}', post_json(base + '/api/procure/add-procure', {}, h, 20, 'UpSeller'))
    dump('add warehouseProcure {}', post_json(base + '/api/procure/add-procure',
                                             {'warehouseProcure': {}}, h, 20, 'UpSeller'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
