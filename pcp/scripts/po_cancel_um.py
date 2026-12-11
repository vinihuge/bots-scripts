#!/usr/bin/env python3
"""Cancela o PO Upseller mais velho (>30d). Verifica no detail depois. Sem valor no stdout."""
from __future__ import annotations

import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.http import post_json
from pcp_engine.online.upseller import Upseller, carregar_sessao, _quando

BRT = dt.timezone(dt.timedelta(hours=-3))
CORTE = 30


def dump_code(tag, r):
    j = r.json if isinstance(r.json, dict) else {}
    data = j.get('data')
    field = data.get('fieldNameLangKey') if isinstance(data, dict) else None
    print(f'{tag} HTTP {r.status} code={j.get("code")} msg={j.get("msg")} field={field}')


def main():
    apply = '--apply' in sys.argv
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
    agora = dt.datetime.now(BRT)
    corte = agora - dt.timedelta(days=CORTE)
    velhos = []
    for st in ('in_transit', 'partial_received'):
        rows = cli._paginar(
            '/api/procure/list',
            lambda pag, tam, st=st: {
                'sortName': '0', 'sortValue': '1', 'pageNum': pag, 'pageSize': 50,
                'status': st, 'timeType': '0',
            },
            f'list:{st}',
        )
        for r in rows:
            when = _quando(r.get('procureTime') or r.get('createTime'))
            dtpo = None
            if when:
                try:
                    dtpo = dt.datetime.strptime(when[:19], '%Y-%m-%d %H:%M:%S').replace(tzinfo=BRT)
                except ValueError:
                    dtpo = None
            if dtpo and dtpo < corte:
                velhos.append((dtpo, str(r.get('commonNo')), str(r.get('idStr') or r.get('id')), st, str(r.get('supplierName') or '')))
    velhos.sort()
    print(f'velhos>{CORTE}d: {len(velhos)} apply={apply}')
    if not velhos:
        return 0
    dtpo, po, sid, st, sup = velhos[0]
    print(f'teste {po} {st} {dtpo.date()} {sup} id={sid}')
    det = post_json(base + '/api/procure/get-procure-detail', {'id': sid}, h, 20, 'UpSeller')
    dump_code('detail', det)
    data = (det.json or {}).get('data') or {}
    if not apply:
        print('dry-run: não POST cancel. passe --apply')
        return 0
    # 1) corpo = detail
    r1 = post_json(base + '/api/procure/cancel-procure', data, h, 20, 'UpSeller')
    dump_code('cancel detail-as-body', r1)
    # se falhou, wrap
    if not (isinstance(r1.json, dict) and r1.json.get('code') in (0, 200, '0')):
        r2 = post_json(base + '/api/procure/cancel-procure', {'warehouseProcure': data}, h, 20, 'UpSeller')
        dump_code('cancel wrap', r2)
        r3 = post_json(base + '/api/procure/cancel-procure', {'id': int(sid) if sid.isdigit() else sid}, h, 20, 'UpSeller')
        dump_code('cancel {id int}', r3)
    chk = post_json(base + '/api/procure/get-procure-detail', {'id': sid}, h, 20, 'UpSeller')
    dump_code('re-read', chk)
    st2 = ((chk.json or {}).get('data') or {}).get('status')
    print(f'status depois={st2} po={po}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
