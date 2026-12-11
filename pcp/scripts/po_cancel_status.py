#!/usr/bin/env python3
"""Tenta cancel em in_transit velho e stop em partial. --apply grava."""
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


def dump(tag, r):
    j = r.json if isinstance(r.json, dict) else {}
    data = j.get('data')
    field = data.get('fieldNameLangKey') if isinstance(data, dict) else None
    print(f'{tag} HTTP {r.status} code={j.get("code")} msg={j.get("msg")} field={field}')


def idade_rows(cli, st, corte, agora):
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
        if dtpo and dtpo < corte:
            out.append((dtpo, str(r.get('commonNo')), str(r.get('idStr') or r.get('id')),
                        st, str(r.get('supplierName') or '')))
    out.sort()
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
    agora = dt.datetime.now(BRT)
    corte = agora - dt.timedelta(days=CORTE)
    tr = idade_rows(cli, 'in_transit', corte, agora)
    pr = idade_rows(cli, 'partial_received', corte, agora)
    print(f'in_transit velhos {len(tr)} partial velhos {len(pr)} apply={apply}')
    if tr:
        dtpo, po, sid, st, sup = tr[0]
        print(f'in_transit alvo {po} {dtpo.date()} {sup}')
        if apply:
            iid = int(sid) if sid.isdigit() else sid
            dump('cancel {id}', post_json(base + '/api/procure/cancel-procure', {'id': iid}, h, 20, 'UpSeller'))
            chk = post_json(base + '/api/procure/get-procure-detail', {'id': sid}, h, 20, 'UpSeller')
            dump('re-read in_transit', chk)
            print('status', ((chk.json or {}).get('data') or {}).get('status'), po)
    else:
        print('nenhum in_transit >30d')
    if pr:
        dtpo, po, sid, st, sup = pr[0]
        print(f'partial alvo {po} {dtpo.date()} {sup}')
        if apply:
            iid = int(sid) if sid.isdigit() else sid
            dump('stop {id}', post_json(base + '/api/procure/stop-procure', {'id': iid}, h, 20, 'UpSeller'))
            dump('cancel {id} partial', post_json(base + '/api/procure/cancel-procure', {'id': iid}, h, 20, 'UpSeller'))
            chk = post_json(base + '/api/procure/get-procure-detail', {'id': sid}, h, 20, 'UpSeller')
            dump('re-read partial', chk)
            print('status', ((chk.json or {}).get('data') or {}).get('status'), po)
    return 0


if __name__ == '__main__':
    sys.exit(main())
