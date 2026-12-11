#!/usr/bin/env python3
"""Puxa o JS da SPA Upseller e lista paths /api/procure*. Sem imprimir cookie."""
from __future__ import annotations

import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.upseller import carregar_sessao

OUT = os.path.join(os.environ.get('TMPDIR') or '/tmp', 'upseller-js-paths.txt')


def get(url, headers, timeout=30):
    req = urllib.request.Request(url, headers=headers, method='GET')
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.headers.get('Content-Type', ''), r.read()


def main():
    cfg = load_toml(os.path.join(ROOT, 'config', 'pcp-versal.toml'))
    c = cfg['online']['upseller']
    s = carregar_sessao()
    base = (os.environ.get('PCP_UPSELLER_BASE_URL') or c['base_url']).rstrip('/')
    h = {
        'Cookie': s['cookie'],
        'deviceid': s['deviceid'],
        'User-Agent': c.get('user_agent', 'Mozilla/5.0'),
        'Accept': 'text/html,application/javascript,*/*',
        'Referer': base + '/pt/purchase/orders/in-transit',
    }
    st, ct, raw = get(base + '/pt/purchase/orders/in-transit', h)
    html = raw.decode('utf-8', 'replace')
    print(f'page HTTP {st} ctype={ct.split(";")[0]} bytes={len(raw)}')
    scripts = re.findall(r'src=["\']([^"\']+\.js[^"\']*)["\']', html)
    print(f'scripts {len(scripts)}')
    paths = set()
    for src in scripts[:40]:
        url = src if src.startswith('http') else (base + src if src.startswith('/') else base + '/' + src)
        try:
            st, ct, raw = get(url, h)
        except Exception as e:
            print(f'js fail {src[:60]} {type(e).__name__}')
            continue
        txt = raw.decode('utf-8', 'replace', errors='replace') if False else raw.decode('utf-8', 'replace')
        found = set(re.findall(r'/api/procure[A-Za-z0-9_./-]*', txt))
        found |= set(re.findall(r'/api/warehouse-inout[A-Za-z0-9_./-]*', txt))
        if found:
            print(f'js {src.split("/")[-1][:80]} hits={len(found)}')
            paths |= found
    print('--- paths ---')
    for p in sorted(paths):
        print(p)
    open(OUT, 'w').write('\n'.join(sorted(paths)) + '\n')
    print(f'gravado {OUT} n={len(paths)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
