#!/usr/bin/env python3
from __future__ import annotations
import os, re, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pcp_engine.config import load_toml, ROOT
from pcp_engine.online.upseller import carregar_sessao

def main():
    cfg = load_toml(os.path.join(ROOT, 'config', 'pcp-versal.toml'))
    c = cfg['online']['upseller']
    s = carregar_sessao()
    base = (os.environ.get('PCP_UPSELLER_BASE_URL') or c['base_url']).rstrip('/')
    h = {'Cookie': s['cookie'], 'deviceid': s['deviceid'], 'User-Agent': c.get('user_agent','Mozilla/5.0'),
         'Referer': base + '/pt/purchase/orders/in-transit'}
    html = urllib.request.urlopen(urllib.request.Request(base + '/pt/purchase/orders/in-transit', headers=h), timeout=30).read().decode()
    src = [x for x in re.findall(r'src=["\']([^"\']+\.js[^"\']*)["\']', html) if 'bundle.router' in x][0]
    url = src if src.startswith('http') else base + src
    txt = urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60).read().decode()
    j = txt.find('name:"PURCHASE_ORDERS"')
    print('idx', j)
    snip = txt[max(0,j-1500):j+200]
    p = os.path.join(os.environ.get('TMPDIR') or '/tmp', 'upseller-po-parent.txt')
    open(p,'w').write(snip)
    print('wrote', p, 'len', len(snip))
    # all i.e( near purchase
    k = txt.find('path:"orders"')
    print('path orders', k)
    open(p,'a').write('\n\n--- orders ---\n'+txt[max(0,k-800):k+400])
    return 0
if __name__=='__main__':
    sys.exit(main())
