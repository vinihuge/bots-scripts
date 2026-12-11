"""WeTrackWise, só leitura: POST /<marketplace>/query/run (token Cognito) e transformação para o formato do bundle.

Token (nunca impresso): PCP_WTW_ID_TOKEN, ou PCP_WTW_TOKEN_FILE, ou login SRP com PCP_WTW_USERNAME + PCP_WTW_PASSWORD.
Conexões por loja: config [[online.wtw.lojas]] (connection_id; pode vir de env, ver campo connection_id_env).
Erro de autenticação -> WtwAuthError (exit 11).
"""
import collections
import datetime as dt
import os

from ..config import load_toml, resolve
from ..errors import WtwAuthError, ApiError, UsageError
from . import cognito
from .classificar import is_step, kit_of, size_of, finish_of, colors_of, is_defect
from .http import post_json

BRT = dt.timezone(dt.timedelta(hours=-3))
UTC = dt.timezone.utc


def carregar_token(cfg, env=os.environ):
    w = cfg['online']['wtw']
    tok = env.get('PCP_WTW_ID_TOKEN')
    arq = env.get('PCP_WTW_TOKEN_FILE')
    if not tok and arq:
        if not os.path.exists(arq):
            raise WtwAuthError(f'WTW: arquivo de token não existe ({arq})')
        tok = open(arq).read().strip()
    if tok:
        return tok
    u, p = env.get('PCP_WTW_USERNAME'), env.get('PCP_WTW_PASSWORD')
    pool = env.get('PCP_WTW_USER_POOL_ID') or w.get('cognito_user_pool_id')
    cli = env.get('PCP_WTW_CLIENT_ID') or w.get('cognito_client_id')
    if not (u and p):
        raise WtwAuthError('WTW: sem credencial (defina PCP_WTW_ID_TOKEN, PCP_WTW_TOKEN_FILE ou PCP_WTW_USERNAME + PCP_WTW_PASSWORD).')
    if not (pool and cli):
        raise WtwAuthError('WTW: falta cognito_user_pool_id/cognito_client_id (config [online.wtw] ou PCP_WTW_USER_POOL_ID/PCP_WTW_CLIENT_ID).')
    return cognito.login_srp(pool, cli, u, p, w.get('timeout_s', 60))


class Wtw:
    def __init__(self, cfg, token=None, log=print):
        self.cfg = cfg
        self.w = cfg['online']['wtw']
        self.q = load_toml(resolve(cfg, self.w.get('queries', 'config/wtw_queries.toml')))
        self.token = token or carregar_token(cfg)
        self.log = log

    def base(self, mkt):
        return os.environ.get(f'PCP_WTW_{mkt.upper()}_BASE') or self.w[f'{mkt}_base']

    def run(self, mkt, nome, conn, **ctx):
        sql = self.q[mkt][nome]['sql'].format(**ctx)
        url = self.base(mkt).rstrip('/') + f'/{mkt}/query/run'
        lim = int(self.w.get('limite_linhas', 100000))
        r = post_json(url, {'sql': sql, 'connectionId': conn, 'limit': lim, 'saveHistory': False},
                      {'Authorization': f'Bearer {self.token}'}, self.w.get('timeout_s', 60), 'WTW')
        if r.status in (401, 403):
            raise WtwAuthError(f'WTW: token recusado em {mkt}/{nome} (HTTP {r.status}). Renove o login e rode de novo.')
        if r.status >= 400 or not isinstance(r.json, dict):
            msg = (r.json or {}).get('message') or (r.json or {}).get('error') if isinstance(r.json, dict) else r.texto[:160]
            raise ApiError(f'WTW: {mkt}/{nome} HTTP {r.status}: {str(msg)[:200]}')
        j = r.json
        if j.get('truncated'):
            raise ApiError(f'WTW: {mkt}/{nome} truncado em {lim} linhas; aumente online.wtw.limite_linhas')
        return linhas(j)


def linhas(j):
    """Aceita {columns:[..], rows:[[..]]} ou {rows:[{..}]} ou {data:[{..}]}."""
    cols = j.get('columns') or j.get('cols') or []
    cols = [c['name'] if isinstance(c, dict) else c for c in cols]
    rows = j.get('rows') if j.get('rows') is not None else j.get('data', [])
    out = []
    for r in rows:
        if isinstance(r, dict):
            out.append(r)
        else:
            out.append(dict(zip(cols, r)))
    return out


def conexao(loja):
    env = loja.get('connection_id_env')
    v = (os.environ.get(env) if env else None) or loja.get('connection_id')
    if not v:
        raise UsageError(f"WTW: falta connection_id da loja {loja['plataforma']} {loja['conta']} (config [[online.wtw.lojas]] ou env {env})")
    return v


def dia_brt(ts):
    """'2026-12-07 22:42:27' (UTC, como o ClickHouse devolve) -> '2026-12-07' em BRT."""
    s = str(ts).replace('T', ' ')[:19]
    t = dt.datetime.strptime(s, '%Y-%m-%d %H:%M:%S') if len(s) >= 19 else dt.datetime.strptime(s[:10], '%Y-%m-%d')
    return t.replace(tzinfo=UTC).astimezone(BRT).strftime('%Y-%m-%d')


# ---------------- transformações (puras, testáveis offline) ----------------
SHOPEE_IN = {'COMPLETED', 'SHIPPED', 'PROCESSED', 'TO_CONFIRM_RECEIVE', 'READY_TO_SHIP'}


def _linha(platform, conta, canal, pedido, dia, status, sku, model, title, packs, incl, motivo):
    kit, ks = kit_of(sku, model, title)
    fin, fs = finish_of(sku, model, title, platform.lower().replace('mercado livre', 'ml'), conta)
    return dict(fonte='WTW', plataforma=platform, conta=conta, canal=canal, pedido=pedido, data_brt=dia, status=status, sku=sku,
                variacao=model, titulo=(title or '')[:120], pacotes=packs, kit=kit, kit_origem=ks, steps=packs * kit,
                tamanho=size_of(sku, model, title) or '?', acabamento=fin, acabamento_origem=fs, cores='/'.join(colors_of(sku, model, title)),
                defeito=int(is_defect(sku, title)), incluido=int(incl), motivo=motivo)


def vendas_shopee(conta, rows, d0, d1):
    """rows: order_sn, dia (BRT), order_status, shipping_carrier, item_sku, item_name, model_name, packs."""
    out = []
    for r in rows:
        if not (d0 <= r['dia'] <= d1):
            continue
        sku, title, model = r['item_sku'] or '', r['item_name'] or '', r['model_name'] or ''
        if not is_step(sku, title):
            continue
        st, carrier, packs = r['order_status'], r['shipping_carrier'] or '', int(r['packs'] or 0)
        if st in SHOPEE_IN:
            incl, mot = True, 'ok'
        else:
            incl, mot = False, {'CANCELLED': 'cancelado', 'UNPAID': 'não pago', 'TO_RETURN': 'devolução'}.get(st, st)
        if incl and packs == 0:
            incl, mot = False, 'active_qty=0'
        canal = 'Shopee Full' if carrier == 'Full' else 'Shopee (vendedor)'
        out.append(_linha('Shopee', conta, canal, r['order_sn'], r['dia'], f'{st} / {carrier}', sku, model, title, packs, incl, mot))
    return out


def vendas_ml(conta, rows, d0, d1):
    """rows: order_id, dia, status, logistic_type, sku, title, quantity, item_id."""
    out = []
    for r in rows:
        if not (d0 <= r['dia'] <= d1):
            continue
        sku, title = r['sku'] or '', r['title'] or ''
        if not is_step(sku, title):
            continue
        st, lt, packs = r['status'], r['logistic_type'] or '', int(r['quantity'] or 0)
        incl, mot = (False, 'cancelado') if st == 'cancelled' else (True, 'ok')
        canal = 'Mercado Livre Full' if lt == 'fulfillment' else 'Mercado Livre (vendedor)'
        x = _linha('Mercado Livre', conta, canal, str(r['order_id']), r['dia'], f'{st} / {lt}', sku, '', title, packs, incl, mot)
        x['item_id'] = r.get('item_id')
        out.append(x)
    return out


def ml_loja(rows, inv_rows, desde_utc, incluir_cancelados=True):
    """Formato wtw_ml.json por loja. sales = packs por (sku, item) desde `desde_utc` (janela rolante de 30×24 h antes do
    snapshot, como o levantamento de 07/12), só SKUs de step; inv = estoque Full (fulfillment_inventory)."""
    q = collections.OrderedDict()
    for r in rows:
        sku = r['sku'] or ''
        if str(r['date_created'])[:19] < desde_utc or 'STEP' not in sku.upper():
            continue
        if r['status'] == 'cancelled' and not incluir_cancelados:
            continue
        k = (sku, r['item_id'])
        q[k] = q.get(k, 0) + int(r['quantity'] or 0)
    sales = sorted((dict(sku=k[0], item_id=k[1], q30=v) for k, v in q.items()), key=lambda x: x['sku'])  # por SKU, como o levantamento
    inv = [dict(item_id=r['item_id'], seller_sku=r.get('seller_sku') or '', logistic_type='fulfillment',
                available_quantity=int(r.get('available_quantity') or 0)) for r in inv_rows]
    return dict(sales=sales, inv=inv)


def vendas_fba(rows, d0, d1):
    """packs AFN por seller_sku na janela (Canceled fora; Pending conta, como no levantamento de 07/12)."""
    q = collections.Counter()
    for r in rows:
        if r['fulfillment_channel'] != 'AFN' or r['order_status'] == 'Canceled' or not (d0 <= r['dia'] <= d1):
            continue
        q[r['seller_sku']] += int(r['quantity_ordered'] or 0)
    return q


def _br(x, n=1):
    return f'{x:.{n}f}'.replace('.', ',')


def faixa(cob, d, tem_estoque, cfgf):
    if d <= 0:
        return 'sem venda em 30d' if tem_estoque else 'sem venda em 30d (sem estoque)'
    if cob < cfgf['critico_dias']:
        return f"crítico (<{cfgf['critico_dias']})"
    if cob < 60:
        return '45–60'
    if cob <= 100:
        return '60–100'
    return 'excesso (>100)'


def cobertura(catalogo, inv, vendas30, cfg, dias=30, horizonte=90):
    """catalogo: linhas da cobertura anterior (campos fixos). inv: {(conta, seller_sku): linha fba_inventory}.
    vendas30: {(conta, seller_sku): packs}. Devolve (linhas, avisos)."""
    avisos, out = [], []
    vistos = set()
    for r in catalogo:
        k = (r['conta'], r['sku_fba'])
        vistos.add(k)
        i = inv.get(k)
        if i is None:
            avisos.append(f"FBA {k[0]} {k[1]}: não veio no fba_inventory; considerado 0")
            i = {}
        kit = int(r['kit_steps_por_pack'] or 1)
        disp_p = int(i.get('fulfillable_quantity') or 0)
        tr_p = int(i.get('inbound_quantity') or 0)
        res_p = int(i.get('reserved_quantity') or 0)
        v_p = int(vendas30.get(k, 0))
        disp, tr, res, v = disp_p * kit, tr_p * kit, res_p * kit, v_p * kit
        d = v / dias
        x = dict(r)
        x.update(fba_disponivel_packs=str(disp_p), fba_a_caminho_packs=str(tr_p), fba_reservado_packs=str(res_p),
                 fba_disponivel_steps=str(disp), fba_a_caminho_steps=str(tr), fba_reservado_steps=str(res),
                 venda_fba_30d_packs=str(v_p), venda_fba_30d_steps=str(v), venda_fba_diaria_steps=_br(d, 2))
        if d > 0:
            cob = (disp + tr) / d
            nec = horizonte * d - (disp + tr)
            x.update(dias_cobertura_fba=_br(cob), faixa=faixa(cob, d, True, cfg['fba']), necessidade_90d_steps=_br(nec) if nec > 0 else '0')
        else:
            x.update(dias_cobertura_fba='sem venda' if disp + tr > 0 else '', faixa=faixa(0, 0, disp + tr > 0, cfg['fba']), necessidade_90d_steps='')
        for c in list(x):
            if c.startswith('crit_') or c == 'upseller_disponivel_steps':
                x[c] = ''
        out.append(x)
    for k, i in inv.items():
        if k not in vistos and (int(i.get('fulfillable_quantity') or 0) + int(i.get('inbound_quantity') or 0) > 0 or vendas30.get(k)):
            avisos.append(f"FBA {k[0]} {k[1]} ({i.get('asin')}): anúncio fora do catálogo (config/anuncios_fba.csv); não entra no cálculo até ser cadastrado")
    return out, avisos
