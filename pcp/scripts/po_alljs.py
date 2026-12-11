#!/usr/bin/env python3
"""Baixa todos os JS da página de PO e procura warehouseProcure / cancel-procure."""
from __future__ import annotations

import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.upseller import carregar_sessao

NEEDLES = ('warehouseProcure', 'cancel-procure', 'add-procure', 'purchaseOrdersCancel')


def main():
    cfg = load_toml(os.path.join(ROOT, 'config', 'pcp-versal.toml'))
    c = cfg['online']['upseller']
    s = carregar_sessao()
    base = (os.environ.get('PCP_UPSELLER_BASE_URL') or c['base_url']).rstrip('/')
    h = {
        'Cookie': s['cookie'], 'deviceid': s['deviceid'],
        'User-Agent': c.get('user_agent', 'Mozilla/5.0'),
        'Referer': base + '/pt/purchase/orders/in-transit',
    }
    html = urllib.request.urlopen(
        urllib.request.Request(base + '/pt/purchase/orders/in-transit', headers=h), timeout=30
    ).read().decode('utf-8', 'replace')
    scripts = re.findall(r'src=["\']([^"\']+\.js[^"\']*)["\']', html)
    outp = os.path.join(os.environ.get('TMPDIR') or '/tmp', 'upseller-alljs.txt')
    chunks = []
    print('scripts', len(scripts))
    for src in scripts:
        url = src if src.startswith('http') else (base + src if src.startswith('/') else base + '/' + src)
        name = src.split('/')[-1][:80]
        try:
            txt = urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60).read().decode('utf-8', 'replace')
        except Exception as e:
            print('fail', name, type(e).__name__)
            continue
        hits = {n: txt.count(n) for n in NEEDLES}
        if any(hits.values()):
            print(name, hits, 'len', len(txt))
            for n, cnt in hits.items():
                if not cnt:
                    continue
                j = txt.find(n)
                chunks.append(f'=== {name} {n} x{cnt} ===\n{txt[max(0,j-200):j+400]}\n')
        else:
            print(name, 'no')
    open(outp, 'w').write('\n'.join(chunks))
    print('wrote', outp)
    return 0


if __name__ == '__main__':
    sys.exit(main())
