"""UpSeller: leitura (SKUs, POs, IN/OUT) e escrita de PO de fábrica (procure add/cancel/stop).

Leitura: listagens paginadas. Escrita: `add_procure`, `cancel_procure`, `stop_procure`, `get_procure_detail`.
Nunca gravar token/cookie no repositório.

Sessão (nunca impressa nem gravada no bundle):
  PCP_UPSELLER_COOKIE + PCP_UPSELLER_DEVICEID   (cabeçalho Cookie inteiro e o deviceid do navegador logado)
  ou PCP_UPSELLER_SESSION_FILE = arquivo JSON {"cookie": "...", "deviceid": "..."}
Sessão expirada/ausente -> UpsellerSessionExpired (exit 10).
"""

import datetime as dt
import json
import os
import time

from ..errors import ApiError, UpsellerSessionExpired
from .http import post_json


class ProcureWriteError(ApiError):
    """Falha de negócio em endpoint de escrita (ex.: add-procure Data_error). Carrega o body enviado."""

    def __init__(self, msg, *, body=None, resposta=None):
        super().__init__(msg)
        self.body = body
        self.resposta = resposta


BRT = dt.timezone(dt.timedelta(hours=-3))
MARCAS_LOGIN = ('login', 'validated.failed', 'not login', 'nao logado', 'não logado', 'token', 'session')
CODIGOS_LOGIN = {401, 403, 2001}


def carregar_sessao(env=os.environ):
    cookie, dev = env.get('PCP_UPSELLER_COOKIE'), env.get('PCP_UPSELLER_DEVICEID')
    arq = env.get('PCP_UPSELLER_SESSION_FILE')
    if (not cookie or not dev) and arq:
        if not os.path.exists(arq):
            raise UpsellerSessionExpired(
                f'UpSeller: arquivo de sessão não existe ({arq}). Faça login no UpSeller e grave a sessão de novo.'
            )
        try:
            j = json.load(open(arq))
        except ValueError:
            raise UpsellerSessionExpired('UpSeller: arquivo de sessão ilegível (esperado JSON {"cookie", "deviceid"}).')
        cookie = cookie or j.get('cookie')
        dev = dev or j.get('deviceid') or j.get('deviceId')
    if not cookie or not dev:
        raise UpsellerSessionExpired(
            'UpSeller: sem sessão (defina PCP_UPSELLER_COOKIE e PCP_UPSELLER_DEVICEID, ou PCP_UPSELLER_SESSION_FILE).'
        )
    return {'cookie': cookie, 'deviceid': dev}


def sessao_expirada(resp):
    """True se a resposta indica sessão expirada/não logada."""
    if resp.status in (401, 403):
        return True
    if resp.json is None:
        # página HTML de login no lugar de JSON
        return resp.status < 500 and ('html' in resp.ctype.lower() or '<html' in resp.texto[:500].lower())
    j = resp.json if isinstance(resp.json, dict) else {}
    code = j.get('code')
    try:
        code = int(code)
    except (TypeError, ValueError):
        pass
    msg = str(j.get('msg') or j.get('message') or '').lower()
    if code in CODIGOS_LOGIN:
        return True
    if code not in (0, 200, None) and any(m in msg for m in MARCAS_LOGIN):
        return True
    return False


class Upseller:
    def __init__(self, cfg, sessao=None, log=print):
        self.c = cfg['online']['upseller']
        self.base = os.environ.get('PCP_UPSELLER_BASE_URL') or self.c['base_url']
        self.sessao = sessao or carregar_sessao()
        self.log = log
        self.brutos = {}

    def _post(self, path, body, rotulo):
        h = {
            'cookie': self.sessao['cookie'],
            'deviceid': self.sessao['deviceid'],
            'origin': self.c.get('origin', 'https://app.upseller.com'),
            'referer': self.c.get('referer', 'https://app.upseller.com/'),
            'User-Agent': self.c.get(
                'user_agent',
                'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36',
            ),
        }
        r = post_json(self.base.rstrip('/') + path, body, h, self.c.get('timeout_s', 30), 'UpSeller')
        if sessao_expirada(r):
            raise UpsellerSessionExpired(
                f'UpSeller: sessão expirada ou não logada ({rotulo}, HTTP {r.status}). Faça login no UpSeller, atualize a sessão e rode de novo.'
            )
        if r.status >= 400 or not isinstance(r.json, dict):
            raise ApiError(f'UpSeller: {rotulo} respondeu HTTP {r.status} sem JSON válido')
        code = r.json.get('code')
        if code not in (0, 200, '0', '200', None):
            raise ApiError(f'UpSeller: {rotulo} code={code} msg={str(r.json.get("msg"))[:120]}')
        return r.json

    def _post_raw(self, path, body, rotulo):
        """POST sem exigir code=0 (para add-procure e inspeção de erro)."""
        h = {
            'cookie': self.sessao['cookie'],
            'deviceid': self.sessao['deviceid'],
            'origin': self.c.get('origin', 'https://app.upseller.com'),
            'referer': self.c.get('referer', 'https://app.upseller.com/'),
            'User-Agent': self.c.get(
                'user_agent',
                'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36',
            ),
        }
        r = post_json(self.base.rstrip('/') + path, body, h, self.c.get('timeout_s', 30), 'UpSeller')
        if sessao_expirada(r):
            raise UpsellerSessionExpired(
                f'UpSeller: sessão expirada ou não logada ({rotulo}, HTTP {r.status}). Faça login no UpSeller, atualize a sessão e rode de novo.'
            )
        if r.status >= 400 or not isinstance(r.json, dict):
            raise ApiError(f'UpSeller: {rotulo} respondeu HTTP {r.status} sem JSON válido')
        return r.json

    @staticmethod
    def _lista(j):
        d = j.get('data')
        if isinstance(d, list):
            return d, None
        if isinstance(d, dict):
            for k in ('list', 'records', 'rows', 'data'):
                if isinstance(d.get(k), list):
                    return d[k], d.get('total') or d.get('totalCount')
        return [], 0

    def _paginar(self, path, corpo, rotulo):
        out, pag, tam = [], 1, int(self.c.get('page_size', 100))
        brutos = []
        while True:
            body = corpo(pag, tam)
            j = self._post(path, body, rotulo)
            brutos.append(j)
            rows, total = self._lista(j)
            out.extend(rows)
            if not rows or (total is not None and len(out) >= int(total)) or len(rows) < tam:
                break
            pag += 1
            if pag > int(self.c.get('max_paginas', 200)):
                raise ApiError(f'UpSeller: {rotulo} passou de {pag - 1} páginas; abortado')
            time.sleep(float(self.c.get('pausa_s', 0.3)))
        self.brutos[rotulo] = brutos
        return out

    # ---------------- My Warehouse ----------------
    def warehouse_skus(self):
        c = self.c

        def corpo(pag, tam):
            b = {
                'searchType': '1',
                'warehouseId': str(c['warehouse_id']),
                'sortName': '0',
                'sortValue': '0',
                'pageNum': pag,
                'pageSize': tam,
            }
            if c.get(
                'stock_status_list'
            ):  # verificado 09/12: stockStatusList=[] faz a API responder code=-1; omitir a chave traz todos os SKUs
                b['stockStatusList'] = list(c['stock_status_list'])
            b.update(c.get('sku_list_extra', {}))
            return b

        rows = self._paginar(c['sku_list_path'], corpo, 'warehouse-sku/list')
        return [normalizar_sku(r) for r in rows]

    def procure_list(self, status):
        """POs. status: in_transit | partial_received | completed | canceled. Sem escrita."""
        path = self.c.get('procure_list_path', '/api/procure/list')

        def corpo(pag, tam):
            return {
                'sortName': '0',
                'sortValue': '1',
                'pageNum': pag,
                'pageSize': min(tam, 50),
                'status': status,
                'timeType': '0',
            }

        rows = self._paginar(path, corpo, f'procure/list:{status}')
        return [normalizar_po(r) for r in rows]

    def inout_in_list(self, status=1, max_pag=2):
        """IN concluídos. Corta em max_pag (há milhares); não aborta."""
        path = self.c.get('in_list_path', '/api/warehouse-inout-list/in-list')
        tam = int(self.c.get('page_size', 100))
        out, brutos = [], []
        for pag in range(1, max_pag + 1):
            j = self._post(path, {'pageNum': pag, 'pageSize': tam, 'status': status}, 'in-list')
            brutos.append(j)
            rows, _total = self._lista(j)
            out.extend(rows)
            if not rows or len(rows) < tam:
                break
            time.sleep(float(self.c.get('pausa_s', 0.3)))
        self.brutos['in-list'] = brutos
        return [normalizar_inout(r, 'in') for r in out]

    # ---------------- Saída Manual ----------------
    def saida_manual(self, hoje):
        c = self.c
        desde = hoje - dt.timedelta(days=int(c.get('saida_manual_desde_dias', 10)))
        modelo = c.get('saida_manual_body', {'pageNum': '{pagina}', 'pageSize': '{tamanho}'})

        def corpo(pag, tam):
            return _preencher(
                modelo,
                dict(
                    pagina=pag,
                    tamanho=tam,
                    desde=desde.isoformat(),
                    ate=hoje.isoformat(),
                    warehouse_id=str(c['warehouse_id']),
                ),
            )

        rows = self._paginar(c['saida_manual_path'], corpo, 'saida-manual')
        outs = [normalizar_out(r) for r in rows]
        nomes = c.get('saida_manual_status_nomes', {})  # a API devolve o status como número (1 = Saiu do Estoque)
        for o in outs:
            o['status'] = str(nomes.get(o['status'], o['status']))
        outs = [o for o in outs if o['datetime'] is None or o['datetime'][:10] >= desde.isoformat()]
        sem_itens = [o['out'] for o in outs if o['items'] is None or o['datetime'] is None]
        return outs, sem_itens

    # ---------------- PO de fábrica (escrita) ----------------
    def get_procure_detail(self, id_str):
        """POST /api/procure/get-procure-detail {"id": idStr}."""
        pc = self.c.get('procure', {})
        path = pc.get('detail_path', '/api/procure/get-procure-detail')
        return self._post(path, {'id': str(id_str)}, 'get-procure-detail')

    def cancel_procure(self, po_id):
        """PO in_transit >30d: POST /api/procure/cancel-procure {"id": int}."""
        pc = self.c.get('procure', {})
        path = pc.get('cancel_path', '/api/procure/cancel-procure')
        return self._post(path, build_cancel_procure_body(po_id), 'cancel-procure')

    def stop_procure(self, po_id):
        """PO partial_received: POST /api/procure/stop-procure {"id": int}."""
        pc = self.c.get('procure', {})
        path = pc.get('stop_path', '/api/procure/stop-procure')
        return self._post(path, build_stop_procure_body(po_id), 'stop-procure')

    def add_procure(self, supplier_id, warehouse_id, linhas, *, extra_body=None):
        """Cria PO de fábrica. linhas: [{sku_id, qty}, ...]. Falha de negócio -> ProcureWriteError com body."""
        pc = self.c.get('procure', {})
        path = pc.get('add_path', '/api/procure/add-procure')
        body = build_add_procure_body(
            supplier_id,
            warehouse_id,
            linhas,
            extra=extra_body,
            field_map=pc.get('add_field_map'),
        )
        j = self._post_raw(path, body, 'add-procure')
        code = j.get('code')
        ok_codes = pc.get('add_ok_codes', [0, 200, '0', '200', None])
        if code in ok_codes:
            return j
        msg = str(j.get('msg') or j.get('message') or '')
        raise ProcureWriteError(
            f'UpSeller: add-procure code={code} msg={msg[:200]}',
            body=body,
            resposta=j,
        )


def build_add_procure_body(supplier_id, warehouse_id, linhas, *, extra=None, field_map=None):
    """Monta JSON para POST /api/procure/add-procure.

    Shape correto confirmado em 11/12/2026 via probe (po_add_probe.py):
      - lista de itens: chave 'details' (NÃO 'detailsVOList')
      - campo quantidade: 'qty' (NÃO 'procureQty')
      - skuId pode ser string ou inteiro
    Qualquer outra combinação retorna Data_error; details+qty retorna code=0 success.
    """
    fm = field_map or {}
    sk = fm.get('sku_id', 'skuId')
    qk = fm.get('qty', 'qty')            # correto: 'qty', não 'procureQty'
    dk = fm.get('details', 'details')    # correto: 'details', não 'detailsVOList'
    details = [{sk: str(ln['sku_id']), qk: int(ln['qty'])} for ln in linhas]
    body = {
        fm.get('supplier', 'supplierId'): str(supplier_id),
        fm.get('warehouse', 'warehouseId'): str(warehouse_id),
        dk: details,
    }
    if extra:
        body.update(extra)
    return body


def build_cancel_procure_body(po_id):
    return {'id': int(po_id)}


def build_stop_procure_body(po_id):
    return {'id': int(po_id)}


def fingerprint_procure_linhas(linhas, *, chave='sku'):
    """Chave de idempotência: tupla ordenada (sku ou sku_id, qty)."""
    if chave == 'sku_id':
        return tuple(sorted((str(ln['sku_id']), int(ln['qty'])) for ln in linhas))
    return tuple(sorted((str(ln.get('sku') or ln['sku_id']), int(ln['qty'])) for ln in linhas))


def po_fingerprint(po, *, por_sku=True):
    """Extrai fingerprint de PO normalizado."""
    parts = []
    for ln in po.get('linhas') or []:
        key = (ln.get('sku') if por_sku else None) or ln.get('sku_id') or ln.get('sku')
        parts.append((str(key), int(ln.get('qty') or 0)))
    return tuple(sorted(parts))


def encontrar_po_idempotente(pos, linhas_recorte, *, supplier_id=None, supplier_nome='versal'):
    """PO aberto com mesmas linhas (e fornecedor Versal). Compara por SKU Upseller e por skuId."""
    fp_sku = fingerprint_procure_linhas(linhas_recorte, chave='sku')
    fp_id = fingerprint_procure_linhas(linhas_recorte, chave='sku_id')
    for p in pos:
        sup = (p.get('supplier') or '').lower()
        sid = str(p.get('supplier_id') or '')
        if supplier_id and sid and sid != str(supplier_id):
            continue
        if supplier_nome and supplier_nome not in sup:
            continue
        if po_fingerprint(p, por_sku=True) == fp_sku:
            return p
        if fp_id and po_fingerprint(p, por_sku=False) == fp_id:
            return p
    return None


def _preencher(v, ctx):
    if isinstance(v, dict):
        return {k: _preencher(x, ctx) for k, x in v.items()}
    if isinstance(v, list):
        return [_preencher(x, ctx) for x in v]
    if isinstance(v, str):
        if v.startswith('{') and v.endswith('}') and v[1:-1] in ctx:
            return ctx[v[1:-1]]
        return v.format(**ctx) if '{' in v else v
    return v


def _primeiro(d, nomes, padrao=None):
    for n in nomes:
        if n in d and d[n] not in (None, ''):
            return d[n]
    return padrao


def _num(v):
    try:
        return float(v) if '.' in str(v) else int(v)
    except (TypeError, ValueError):
        return 0


def normalizar_sku(r):
    onhand = _num(_primeiro(r, ('onhand', 'onHand', 'onhandNum', 'stockNum', 'totalNum', 'stock'), 0))
    alloc = _num(_primeiro(r, ('allocated', 'allocatedNum', 'lockNum', 'occupyNum'), 0))
    avail = _primeiro(r, ('available', 'availableNum', 'availableStock', 'usableNum'))
    avail = _num(avail) if avail is not None else onhand - alloc
    out = dict(
        sku=str(_primeiro(r, ('sku', 'warehouseSku', 'skuCode', 'sellerSku', 'productSku'), '')),
        sku_id=str(_primeiro(r, ('skuId', 'sku_id', 'idStr', 'id'), '') or ''),
        onhand=onhand,
        allocated=alloc,
        available=avail,
    )
    for k in ('transitNum', 'procureTransitNum', 'outBoundAllocated', 'costPrice'):
        out[k] = r.get(k)
    for n in (3, 7, 15, 30):
        out[f'sales{n}Days'] = _num(_primeiro(r, (f'sales{n}Days', f'sale{n}Days', f'sales{n}'), 0))
    out['averageDailySales'] = _num(r.get('averageDailySales', 0))
    return out


def _quando(v):
    if v in (None, ''):
        return None
    if isinstance(v, (int, float)) or str(v).isdigit():
        x = int(v)
        x = x / 1000 if x > 10**11 else x
        return dt.datetime.fromtimestamp(x, BRT).strftime('%Y-%m-%d %H:%M:%S')
    return str(v).replace('T', ' ')[:19]


def normalizar_po(r):
    linhas = []
    for i in r.get('detailsVOList') or []:
        qty = _num(_primeiro(i, ('qty', 'procureQty', 'num', 'quantity'), 0))
        rec = _num(_primeiro(i, ('receivedQty', 'receiveQty', 'goodQty'), 0))
        linhas.append(
            dict(
                sku=str(_primeiro(i, ('sku', 'warehouseSku', 'skuCode', 'productSku'), '')),
                sku_id=str(_primeiro(i, ('skuId', 'sku_id', 'warehouseSkuId'), '') or ''),
                qty=qty,
                received=rec,
                restante=max(0, qty - rec),
            )
        )
    return dict(
        po=str(_primeiro(r, ('commonNo', 'orderNo', 'procureNo', 'code', 'no'), '?')),
        id=str(_primeiro(r, ('idStr', 'id'), '')),
        status=str(r.get('status') or ''),
        supplier=str(_primeiro(r, ('supplierName', 'supplier'), '')),
        supplier_id=str(_primeiro(r, ('supplierId', 'supplier_id'), '') or ''),
        warehouse=str(_primeiro(r, ('warehouseName',), '')),
        linhas=linhas,
    )


def normalizar_inout(r, tipo):
    itens = _primeiro(r, ('detailsVOList', 'items', 'skuList', 'detailList'))
    norm = None
    if isinstance(itens, list):
        norm = [
            dict(
                sku=str(_primeiro(i, ('sku', 'warehouseSku', 'skuCode', 'productSku'), '')),
                qty=_num(_primeiro(i, ('qty', 'num', 'quantity', 'goodQty', 'inNum'), 0)),
            )
            for i in itens
        ]
    return dict(
        no=str(_primeiro(r, ('commonNo', 'inoutNo', 'orderNo', 'code', 'no'), '?')),
        tipo=tipo,
        datetime=_quando(_primeiro(r, ('datetime', 'inTime', 'outTime', 'createTime', 'operateTime', 'gmtCreate'))),
        status=str(_primeiro(r, ('status', 'statusName', 'stateName', 'state'), '')),
        po_ref=str(_primeiro(r, ('orderNumber', 'procureNo', 'relatedNo', 'sourceNo'), '') or ''),
        items=norm,
    )


def normalizar_out(r):
    itens = _primeiro(
        r, ('items', 'skuList', 'details', 'detailList', 'itemList', 'inoutItemList', 'productList', 'detailsVOList')
    )
    norm = None
    if isinstance(itens, list):
        norm = [
            dict(
                sku=str(_primeiro(i, ('sku', 'warehouseSku', 'skuCode', 'productSku'), '')),
                qty=_num(_primeiro(i, ('qty', 'num', 'quantity', 'outNum', 'outboundNum', 'actualNum'), 0)),
            )
            for i in itens
        ]
    return dict(
        out=str(_primeiro(r, ('out', 'commonNo', 'outNo', 'inoutNo', 'orderNo', 'outboundNo', 'code', 'no'), '?')),
        datetime=_quando(_primeiro(r, ('datetime', 'outTime', 'createTime', 'operateTime', 'gmtCreate', 'updateTime'))),
        status=str(_primeiro(r, ('status', 'statusName', 'stateName', 'state'), '')),
        items=norm,
    )
