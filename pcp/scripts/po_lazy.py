#!/usr/bin/env python3
"""Lê chunks lazy de PO no CDN e extrai cancel/add."""
from __future__ import annotations

import os
import re
import urllib.request

URLS = [
    'https://cdn.upseller.cn/us-web/2026-12/2226.971478f6108eafaec894.js',
    'https://cdn.upseller.cn/us-web/2026-12/5738.9a3a198c277c27208c98.js',
]
NEEDLES = ('cancel-procure', 'add-procure', 'warehouseProcure', 'purchaseOrdersCancel', 'detailsVOList')
outp = os.path.join(os.environ.get('TMPDIR') or '/tmp', 'upseller-lazy.txt')
chunks = []
for url in URLS:
    try:
        txt = urllib.request.urlopen(url, timeout=60).read().decode('utf-8', 'replace')
    except Exception as e:
        print('fail', url.split('/')[-1], type(e).__name__, e)
        continue
    print(url.split('/')[-1], 'len', len(txt))
    for n in NEEDLES:
        cnt = txt.count(n)
        print(' ', n, cnt)
        if not cnt:
            continue
        i = 0
        for k in range(min(cnt, 4)):
            j = txt.find(n, i)
            chunks.append(f'=== {url.split("/")[-1]} {n} #{k+1} ===\n{txt[max(0,j-250):j+450]}\n')
            i = j + len(n)
open(outp, 'w').write('\n'.join(chunks))
print('wrote', outp, 'snips', len(chunks))
