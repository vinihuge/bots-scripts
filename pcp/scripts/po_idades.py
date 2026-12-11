#!/usr/bin/env python3
"""Lista POs ativos com idade. Sem escrita. Sem segredo no stdout."""
from __future__ import annotations

import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online import upseller as ups

BRT = dt.timezone(dt.timedelta(hours=-3))
CORTE_DIAS = 30


def idade(po, agora):
    raw = None
    # normalizar_po não guarda tempo; relê bruto se preciso
    return raw


def main():
    cfg = load_toml(os.path.join(ROOT, 'config', 'pcp-versal.toml'))
    cli = ups.Upseller(cfg, log=lambda m: print(m, flush=True))
    agora = dt.datetime.now(BRT)
    corte = agora - dt.timedelta(days=CORTE_DIAS)
    velhos, novos = [], []
    for st in ('in_transit', 'partial_received'):
        rows = cli._paginar(
            cfg['online']['upseller'].get('procure_list_path', '/api/procure/list'),
            lambda pag, tam, st=st: {
                'sortName': '0', 'sortValue': '1', 'pageNum': pag,
                'pageSize': min(tam, 50), 'status': st, 'timeType': '0',
            },
            f'procure/list:{st}',
        )
        for r in rows:
            t = r.get('procureTime') or r.get('createTime') or r.get('gmtCreate')
            when = ups._quando(t)
            po = str(r.get('commonNo') or r.get('idStr'))
            sid = str(r.get('idStr') or r.get('id'))
            sup = str(r.get('supplierName') or '')
            rec = {'po': po, 'id': sid, 'status': st, 'when': when, 'supplier': sup,
                   'qty': r.get('procureQty'), 'received': r.get('receivedQty')}
            dtpo = None
            if when:
                try:
                    dtpo = dt.datetime.strptime(when[:19], '%Y-%m-%d %H:%M:%S').replace(tzinfo=BRT)
                except ValueError:
                    dtpo = None
            rec['dias'] = (agora - dtpo).days if dtpo else None
            (velhos if dtpo and dtpo < corte else novos).append(rec)
    print(f'corte {corte.date()} ({CORTE_DIAS}d) agora {agora.isoformat()}')
    print(f'velhos {len(velhos)} novos {len(novos)}')
    print('--- velhos ---')
    for x in sorted(velhos, key=lambda z: z.get('when') or ''):
        print(f"{x['po']} {x['status']} {x['when']} {x['dias']}d {x['supplier']} id={x['id']}")
    print('--- novos ---')
    for x in sorted(novos, key=lambda z: z.get('when') or ''):
        print(f"{x['po']} {x['status']} {x['when']} {x['dias']}d {x['supplier']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
