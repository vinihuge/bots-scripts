#!/usr/bin/env python3
"""No router: chunk ids da tela in-transit de purchase orders."""
from __future__ import annotations

import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.upseller import carregar_sessao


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
    src = [x for x in re.findall(r'src=["\']([^"\']+\.js[^"\']*)["\']', html) if 'bundle.router' in x][0]
    url = src if src.startswith('http') else base + src
    txt = urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60).read().decode('utf-8', 'replace')
    outp = os.path.join(os.environ.get('TMPDIR') or '/tmp', 'upseller-router-intransit.txt')
    parts = []
    for k in ('purchaseOrdersInTransit', 'orders/in-transit', 'PURCHASE_ORDERS_IN_TRANSIT', 'PURCHASE_ORDERS_ADD'):
        i = 0
        n = 0
        while n < 3:
            j = txt.find(k, i)
            if j < 0:
                break
            n += 1
            parts.append(f'--- {k} #{n} ---\n{txt[max(0,j-120):j+800]}\n')
            i = j + len(k)
        print(k, n)
    open(outp, 'w').write('\n'.join(parts))
    print('wrote', outp)
    return 0


if __name__ == '__main__':
    sys.exit(main())
