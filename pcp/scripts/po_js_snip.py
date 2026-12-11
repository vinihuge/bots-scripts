#!/usr/bin/env python3
"""Extrai o trecho do bundle em volta de cancel-procure e add-procure."""
from __future__ import annotations

import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.upseller import carregar_sessao

NEEDLES = ('cancel-procure', 'batch-cancel-procure', 'add-procure', 'del-procure', 'stop-procure', 'intransit-save-procure')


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
    req = urllib.request.Request(base + '/pt/purchase/orders/in-transit', headers=h)
    html = urllib.request.urlopen(req, timeout=30).read().decode('utf-8', 'replace')
    scripts = re.findall(r'src=["\']([^"\']+bundle\\.index[^"\']*)["\']', html)
    if not scripts:
        scripts = [s for s in re.findall(r'src=["\']([^"\']+\.js[^"\']*)["\']', html) if 'bundle.index' in s]
    src = scripts[0]
    url = src if src.startswith('http') else base + src
    print('bundle', url.split('/')[-1])
    txt = urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60).read().decode('utf-8', 'replace')
    scratch = os.path.join(os.environ.get('TMPDIR') or '/tmp', 'upseller-bundle-snip.txt')
    out = []
    for n in NEEDLES:
        i = 0
        hits = 0
        while True:
            j = txt.find(n, i)
            if j < 0:
                break
            hits += 1
            a, b = max(0, j - 280), min(len(txt), j + 280)
            snip = txt[a:b].replace('\n', ' ')
            out.append(f'--- {n} #{hits} ---\n{snip}\n')
            i = j + len(n)
            if hits >= 3:
                break
        print(f'{n} hits={hits}')
    open(scratch, 'w').write('\n'.join(out))
    print('snip', scratch)
    return 0


if __name__ == '__main__':
    sys.exit(main())
