#!/usr/bin/env python3
"""Fecha POs Upseller >30d: in_transit=cancel, partial_received=stop. Verifica no fim."""
from __future__ import annotations

import datetime as dt
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.http import post_json
from pcp_engine.online.upseller import Upseller, carregar_sessao, _quando

BRT = dt.timezone(dt.timedelta(hours=-3))
CORTE = 30


def listar(cli, st, corte):
    rows = cli._paginar(
        '/api/procure/list',
        lambda pag, tam, st=st: {
            'sortName': '0', 'sortValue': '1', 'pageNum': pag, 'pageSize': 50,
            'status': st, 'timeType': '0',
        },
        f'list:{st}',
    )
    out = []
    for r in rows:
        when = _quando(r.get('procureTime') or r.get('createTime'))
        dtpo = None
        if when:
            try:
                dtpo = dt.datetime.strptime(when[:19], '%Y-%m-%d %H:%M:%S').replace(tzinfo=BRT)
            except ValueError:
                dtpo = None
        rec = dict(po=str(r.get('commonNo')), id=str(r.get('idStr') or r.get('id')),
                   st=st, when=when, supplier=str(r.get('supplierName') or ''),
                   velho=bool(dtpo and dtpo < corte))
        out.append(rec)
    return out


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
    corte = dt.datetime.now(BRT) - dt.timedelta(days=CORTE)
    alvos = [x for st in ('in_transit', 'partial_received') for x in listar(cli, st, corte) if x['velho']]
    print(f'alvos {len(alvos)} apply={apply}')
    ok, fail = 0, 0
    for x in alvos:
        iid = int(x['id']) if x['id'].isdigit() else x['id']
        path = '/api/procure/cancel-procure' if x['st'] == 'in_transit' else '/api/procure/stop-procure'
        print(f"{x['st']} {x['po']} {x['when']} {x['supplier']} -> {path.split('/')[-1]}")
        if not apply:
            continue
        r = post_json(base + path, {'id': iid}, h, 20, 'UpSeller')
        j = r.json if isinstance(r.json, dict) else {}
        code = j.get('code')
        print(f"  code={code} msg={j.get('msg')}")
        if code in (0, '0', 200):
            ok += 1
        else:
            fail += 1
        time.sleep(0.3)
    if apply:
        resta = [x for st in ('in_transit', 'partial_received') for x in listar(cli, st, corte) if x['velho']]
        print(f'ok {ok} fail {fail} velhos que restam {len(resta)}')
        for x in resta:
            print('  RESTOU', x['po'], x['st'], x['when'])
    return 0 if fail == 0 else 2


if __name__ == '__main__':
    sys.exit(main())
