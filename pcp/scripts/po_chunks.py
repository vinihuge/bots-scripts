#!/usr/bin/env python3
"""Acha URL dos chunks webpack 5738/2226 (tela de PO)."""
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
    scripts = re.findall(r'src=["\']([^"\']+\.js[^"\']*)["\']', html)
    man = [x for x in scripts if 'manifest' in x][0]
    murl = man if man.startswith('http') else base + man
    mtxt = urllib.request.urlopen(urllib.request.Request(murl, headers=h), timeout=30).read().decode('utf-8', 'replace')
    print('manifest', man.split('/')[-1], 'len', len(mtxt))
    # webpack: {2226:"hash"}
    for cid in ('2226', '5738', '2641', '55738', '72641'):
        i = mtxt.find(cid)
        print(f'cid {cid} idx {i} ctx {mtxt[max(0,i-80):i+120]!r}' if i >= 0 else f'cid {cid} missing')
    # also index bundle jsonp mapping
    idx = [x for x in scripts if 'bundle.index' in x][0]
    iurl = idx if idx.startswith('http') else base + idx
    itxt = urllib.request.urlopen(urllib.request.Request(iurl, headers=h), timeout=60).read().decode('utf-8', 'replace')
    # pattern 5738:"hex"
    for cid in ('2226', '5738'):
        ms = re.findall(rf'{cid}:"([a-f0-9]+)"', itxt)
        ms2 = re.findall(rf'{cid}:"([^"]{{8,20}})"', itxt[:500000] if False else itxt)
        print('index map', cid, ms[:5], 'alt', ms2[:5])
    # public path
    m = re.search(r'publicPath:"([^"]+)"', itxt) or re.search(r'p="([^"]+/)"', mtxt)
    print('publicPath', m.group(1) if m else None)
    # try typical
    # from html script dir
    prefix = scripts[0].rsplit('/', 1)[0]
    if not prefix.startswith('http'):
        prefix = base + prefix
    print('prefix', prefix)
    for cid in ('2226', '5738'):
        # try prefix/2226.hash.js from manifest nearby
        pass
    # dump manifest snippet around 5738
    open(os.path.join(os.environ.get('TMPDIR') or '/tmp', 'upseller-manifest-snip.txt'), 'w').write(mtxt[:2000])
    print('manifest head written')
    return 0


if __name__ == '__main__':
    sys.exit(main())
