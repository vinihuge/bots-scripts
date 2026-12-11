"""Servidor HTTP local que imita UpSeller (listas) e WTW (query/run) com os dados salvos de 07–09/12. Só para teste."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import os
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dados')


def carregar(bundle):
    wsku = json.load(open(f'{bundle}/upseller_wsku.json'))[1:]
    saida = json.load(open(f'{bundle}/upseller_saida_manual.json'))[1:]
    L = json.load(open(os.path.join(D, 'wtw_linhas_2026-12-07.json')))
    fi = json.load(open(os.path.join(D, 'wtw_fba_inventory_2026-12-07.json')))
    shp = json.load(open(f'{bundle}/wtw_shopee_full_estoque.json'))['rows']
    ml = json.load(open(f'{bundle}/wtw_ml.json'))['lojas']

    def tab(t, ren):
        ix = {c: i for i, c in enumerate(t['cols'])}
        return [{novo: r[ix[velho]] for novo, velho in ren.items()} for r in t['rows']]
    amz = {c: dict(estoque=[dict(i, inbound_quantity=i['inbound_working_quantity'] + i['inbound_shipped_quantity'] + i['inbound_receiving_quantity'])
                            for i in fi[c]['inv']],
                   vendas=tab(L[f'amazon_{c}'], dict(order_id='o.order_id', purchase_date='o.purchase_date', order_status='order_status',
                                                        fulfillment_channel='fulfillment_channel', seller_sku='seller_sku', asin='asin', title='title',
                                                        quantity_ordered='quantity_ordered'))) for c in ('Versal', 'Hamburgo')}
    shopee = dict(estoque=[dict(r, snapshot_date='2026-12-07') for r in shp],
                  vendas=tab(L['shopee_Versal'], dict(order_sn='o.order_sn', create_time='o.create_time', order_status='order_status',
                                                      shipping_carrier='shipping_carrier', item_sku='item_sku', item_name='item_name',
                                                      model_id='model_id', model_name='model_name', quantity_purchased='active_qty')))
    meli = {c: dict(estoque_full=[dict(item_id=x['item_id'], seller_sku=x['seller_sku'], available_quantity=x['available_quantity'], total_quantity=x['available_quantity'])
                                  for x in ml[n]['inv'] if x['logistic_type'] == 'fulfillment'],
                    vendas=tab(L[f'ml_{c}'], dict(order_id='o.order_id', date_created='o.date_created', status='o.status', item_id='item_id', sku='sku',
                                                  title='title', quantity='quantity', logistic_type='logistic_type')))
            for c, n in (('Versal', 'VERSALBORRACHAEPOLIMEROS'), ('Hamburgo', 'HAMBURGOSTORE'))}
    return dict(wsku=wsku, saida=saida, amazon=amz, shopee=shopee, ml=meli)


class Fake:
    """modo_upseller: 'ok' | 'expirada' | 'html'; modo_wtw: 'ok' | '401'."""

    def __init__(self, dados, modo_upseller='ok', modo_wtw='ok'):
        self.d, self.mu, self.mw = dados, modo_upseller, modo_wtw
        self.chamadas = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj, ctype='application/json'):
                b = (json.dumps(obj, default=str) if ctype == 'application/json' else obj).encode()
                self.send_response(code)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])) or b'{}')
                fake.chamadas.append((self.command, self.path))
                if self.path.startswith('/api/'):
                    if fake.mu == 'expirada':
                        return self._send(200, {'code': 2001, 'msg': 'not login', 'data': None})
                    if fake.mu == 'html':
                        return self._send(200, '<html><body>login</body></html>', 'text/html')
                    rows = fake.d['wsku'] if 'warehouse-sku' in self.path else fake.d['saida']
                    p, n = int(body.get('pageNum', 1)), int(body.get('pageSize', 100))
                    return self._send(200, {'code': 0, 'msg': 'ok', 'data': {'list': rows[(p - 1) * n:p * n], 'total': len(rows)}})
                if self.path.endswith('/query/run'):
                    if fake.mw == '401' or not self.headers.get('Authorization', '').startswith('Bearer '):
                        return self._send(401, {'message': 'Unauthorized'})
                    mk = self.path.split('/')[1]
                    conta = body['connectionId'].split(':')[-1]
                    sql = body['sql']
                    if mk == 'amazon':
                        rows = fake.d['amazon'][conta]['estoque' if 'fba_inventory' in sql else 'vendas']
                    elif mk == 'shopee':
                        rows = fake.d['shopee']['estoque' if 'shopee_item_stock' in sql else 'vendas']
                    else:
                        rows = fake.d['ml'][conta]['estoque_full' if 'fulfillment_inventory' in sql else 'vendas']
                    cols = list(rows[0].keys()) if rows else []
                    return self._send(200, {'columns': cols, 'rows': [[r.get(c) for c in cols] for r in rows], 'row_count': len(rows), 'truncated': False})
                self._send(404, {'message': 'not found'})

        self.srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.url = f'http://127.0.0.1:{self.srv.server_address[1]}'
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def fechar(self):
        self.srv.shutdown()
