#!/usr/bin/env python3
"""Acha chunks lazy do router de purchase."""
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
    # trechos em volta de purchase
    outp = os.path.join(os.environ.get('TMPDIR') or '/tmp', 'upseller-router-po.txt')
    keys = ('purchase/orders', 'PURCHASE_ORDERS', 'in-transit', 'chunk', 'procure')
    chunks = []
    for k in keys:
        i = txt.find(k)
        if i >= 0:
            chunks.append(f'--- {k} @{i} ---\n{txt[max(0,i-180):i+500]}\n')
    # webpack chunk map: numbers to files
    files = re.findall(r'(bundle\.[a-zA-Z0-9._-]+\.js)', txt)
    print('router mentions bundle files', len(files), 'unique', len(set(files)))
    for f in sorted(set(files))[:40]:
        print(' ', f)
    open(outp, 'w').write('\n'.join(chunks))
    print('wrote', outp, 'router_len', len(txt))
    return 0


if __name__ == '__main__':
    sys.exit(main())
