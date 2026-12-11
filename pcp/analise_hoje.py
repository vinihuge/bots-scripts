#!/usr/bin/env python3
"""Análise simples do dia: produzir hoje + envio Full hoje.

Só API. Não lança PO/OP. Não imprime segredo.
Uso: ./analise-hoje.sh
"""
from __future__ import annotations

import collections
import csv
import datetime as dt
import json
import math
import os
import re
import sys
import xmlrpc.client

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pcp_engine.config import ROOT, load_toml  # noqa: E402
from pcp_engine.dashboard_hoje import gravar_dashboard  # noqa: E402
from pcp_engine.online import classificar as C  # noqa: E402
from pcp_engine.online import upseller as ups  # noqa: E402
from pcp_engine.online import wtw as W  # noqa: E402

BRT = dt.timezone(dt.timedelta(hours=-3))
CFG_PATH = os.path.join(ROOT, 'config', 'pcp-versal.toml')


def log(msg):
    print(msg, flush=True)


def ceil_lote(x, lote):
    if x <= 0:
        return 0
    return int(math.ceil(x / float(lote)) * lote)


def ceil_caixa(x, caixa):
    if x <= 0:
        return 0
    return int(math.ceil(x / float(caixa)) * caixa)


def chave_sku(sku, cfg):
    P = cfg['produto']
    S = (sku or '').upper()
    if P['sku_contem'] not in S or any(x in S for x in P.get('sku_exclui', [])):
        return None
    tams = '|'.join(P['tamanhos'])
    m = re.search(r'(' + tams + r')', S)
    if not m:
        return None
    tam = m.group(1).lower()
    fin = 'liso' if 'LISO' in S else 'texturizado'
    cores = [c for c in P['cores'] if c in S]
    if not cores:
        return None
    cor = dict(P.get('cor_nome', {})).get(cores[0], cores[0].lower())
    return tam, fin, cor


def odoo():
    url = (os.environ.get('ODOO_URL') or '').rstrip('/')
    db = os.environ.get('ODOO_DB')
    user = os.environ.get('ODOO_USER')
    pw = os.environ.get('ODOO_PASSWORD')
    if not all([url, db, user, pw]):
        return None, 'Odoo: falta ODOO_URL/DB/USER/PASSWORD no env'
    common = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common', allow_none=True)
    uid = common.authenticate(db, user, pw, {})
    if not uid:
        return None, 'Odoo: authenticate recusou (sem detalhe)'
    models = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)

    def kw(model, method, *args, **kwargs):
        return models.execute_kw(db, uid, pw, model, method, list(args), kwargs)

    return kw, None


def ler_odoo(cfg):
    kw, err = odoo()
    if err:
        return dict(ok=False, erro=err)
    mos = kw('mrp.production', 'search_read',
             [['state', 'not in', ['done', 'cancel']]],
             fields=['name', 'product_id', 'product_qty', 'qty_produced', 'state', 'origin', 'bom_id'])
    pids = list({m['product_id'][0] for m in mos if m.get('product_id')})
    prods = {}
    if pids:
        for p in kw('product.product', 'read', pids, fields=['id', 'default_code', 'name', 'product_tmpl_id']):
            prods[p['id']] = p
    abater = collections.Counter()
    ops = []
    for m in mos:
        p = prods.get((m.get('product_id') or [None])[0], {})
        sku = p.get('default_code') or ''
        resto = max(0.0, float(m.get('product_qty') or 0) - float(m.get('qty_produced') or 0))
        ops.append(dict(name=m['name'], sku=sku, state=m['state'], resto=resto,
                        origin=m.get('origin') or '', bom=m.get('bom_id') and m['bom_id'][1]))
        if sku and resto:
            abater[sku] += resto
    pos = kw('purchase.order', 'search_read',
             [['state', 'in', ['draft', 'sent', 'to approve', 'purchase']]],
             fields=['name', 'partner_id', 'state', 'origin'])
    linhas_po = []
    if pos:
        ids = [p['id'] for p in pos]
        linhas_po = kw('purchase.order.line', 'search_read',
                       [['order_id', 'in', ids]],
                       fields=['order_id', 'product_id', 'product_qty', 'qty_received', 'state'])
    mp_prods = kw('product.product', 'search_read',
                  [['categ_id', '=', 7]],
                  fields=['id', 'default_code', 'name', 'uom_id', 'is_storable'])
    quants = kw('stock.quant', 'search_read',
                [['location_id', '=', 5], ['product_id', 'in', [p['id'] for p in mp_prods] or [0]]],
                fields=['product_id', 'quantity', 'reserved_quantity'])
    qmap = collections.Counter()
    for q in quants:
        pid = q['product_id'][0]
        qmap[pid] += float(q.get('quantity') or 0) - float(q.get('reserved_quantity') or 0)
    mps = []
    for p in mp_prods:
        mps.append(dict(sku=p.get('default_code') or '', nome=p['name'][:80],
                        storable=bool(p.get('is_storable')),
                        estoque=round(qmap.get(p['id'], 0.0), 3),
                        uom=(p.get('uom_id') or [None, ''])[1]))
    boms = kw('mrp.bom', 'search_read', [],
              fields=['id', 'product_tmpl_id', 'product_qty', 'product_id', 'code'])
    bom_ids = [b['id'] for b in boms]
    blines = kw('mrp.bom.line', 'search_read', [['bom_id', 'in', bom_ids]] if bom_ids else [['id', '=', 0]],
                fields=['bom_id', 'product_id', 'product_qty']) if bom_ids else []
    return dict(ok=True, ops=ops, abater=dict(abater), pos=[{'name': p['name'], 'state': p['state'],
                                                             'partner': (p.get('partner_id') or [None, ''])[1]}
                                                            for p in pos],
                po_linhas=len(linhas_po), mps=mps, boms=len(boms), bom_lines=len(blines),
                bom_consumo=blines, bom_cab=boms)


def fabrica(cfg, wsku, po_restante, mo_restante):
    FAB = cfg['fabrica']
    J = int(FAB.get('venda_janela_dias', 30))
    EST = FAB.get('estoque_campo', 'available')
    lote = int(cfg.get('hoje', {}).get('lote_multiplo', cfg['producao']['lote_multiplo']))
    cap = int(cfg.get('hoje', {}).get('capacidade_fallback', 650))
    hoje = dt.datetime.now(BRT).date()
    for row in cfg.get('producao', {}).get('capacidade', []) or []:
        if str(row.get('de', '')) <= hoje.isoformat() <= str(row.get('ate', '9999-12-31')):
            cap = int(row['steps_dia'])
            break
    fab = {}
    for r in wsku:
        k = chave_sku(r.get('sku'), cfg)
        if not k:
            continue
        s = r['sku']
        d = (r.get(f'sales{J}Days') or 0) / J
        po = float(po_restante.get(s, 0) + po_restante.get(k, 0))
        mo = float(mo_restante.get(s, 0))
        avail = float(r.get(EST) or 0)
        liq = avail + po + mo
        cob = liq / d if d else 999.0
        tgt = float(FAB['ideal_dias'])
        fab[k] = dict(sku=s, tam=k[0], fin=k[1], cor=k[2], avail=avail, po=po, mo=mo, liq=liq,
                      venda_dia=round(d, 3), cob=round(cob, 1),
                      min_d=FAB['min_dias'], ideal_d=tgt, max_d=FAB['max_dias'],
                      falta_min=max(0.0, FAB['min_dias'] * d - liq),
                      falta_ideal=max(0.0, tgt * d - liq),
                      slack_min=max(0.0, liq - FAB['min_dias'] * d))
    ordem = sorted(fab.values(), key=lambda x: (x['cob'], -x['venda_dia']))
    produzir, usado = [], 0
    for f in ordem:
        if f['venda_dia'] <= 0 and f['cob'] >= 20:
            continue
        need = ceil_lote(f['falta_ideal'], lote)
        if f['cob'] < FAB['min_dias'] and f['venda_dia'] >= FAB.get('critico_venda_min_dia', 5):
            need = max(need, ceil_lote(f['falta_min'], lote))
        if need <= 0:
            continue
        q = min(need, cap - usado)
        q = ceil_lote(q, lote) if q >= lote else (q if q == need else 0)
        if q <= 0:
            continue
        produzir.append(dict(sku=f['sku'], tam=f['tam'], fin=f['fin'], cor=f['cor'],
                             qtd=q, cob_hoje=f['cob'], venda_dia=f['venda_dia'],
                             motivo='abaixo do pulmão 20d' if f['cob'] < 20 else 'abaixo do ideal 25d'))
        usado += q
        if usado >= cap:
            break
    return dict(capacidade=cap, produzir=produzir, steps=usado, variantes=fab)


def fulls(cfg, cob_fba, shp_rows, ml_lojas, vendas, fab):
    caixa = int(cfg.get('hoje', {}).get('caixa_steps', cfg['produto']['caixa_steps']))
    envios = []
    slack = {k: dict(v) for k, v in fab.items()}

    def tira(k, q, canal, sku, cob, motivo):
        if not k or k not in slack or q <= 0:
            return 0
        q = min(q, int(slack[k]['slack_min']))
        q = ceil_caixa(q, caixa)
        if q <= 0 or slack[k]['slack_min'] < q:
            q = min(int(slack[k]['slack_min'] // caixa) * caixa, q)
        if q <= 0:
            return 0
        slack[k]['slack_min'] -= q
        envios.append(dict(canal=canal, sku=sku, variante=f'{k[0]} {k[1]} {k[2]}',
                           qtd_steps=q, cob=round(cob, 1), motivo=motivo))
        return q

    # FBA
    for r in cob_fba:
        kit = int(r.get('kit_steps_por_pack') or 1)
        if kit in set(int(x) for x in cfg['fba'].get('kits_bloqueados', [])):
            continue
        disp = float(str(r.get('fba_disponivel_steps') or 0).replace(',', '.'))
        tr = float(str(r.get('fba_a_caminho_steps') or 0).replace(',', '.'))
        v = float(str(r.get('venda_fba_30d_steps') or 0).replace(',', '.'))
        d = v / 30.0
        cob = (disp + tr) / d if d else 999.0
        if d <= 0 or cob >= cfg['fba']['min_dias']:
            continue
        need = ceil_caixa(max(0.0, cfg['fba']['ideal_dias'] * d - (disp + tr)), caixa)
        k = chave_sku(r.get('upseller_sku') or r.get('sku_fba'), cfg)
        tira(k, need, f"FBA {r.get('conta')}", r.get('sku_fba'), cob, f'FBA cob {cob:.0f}d < 35')

    # Shopee Full
    v_sf = collections.Counter()
    for v in vendas:
        if v.get('canal') == 'Shopee Full' and v.get('incluido'):
            v_sf[(v.get('sku') or '') + '|' + (v.get('variacao') or '')] += int(v.get('steps') or 0)
    for r in shp_rows:
        sku = r.get('model_sku') or r.get('item_sku') or ''
        if 'STEP' not in sku.upper():
            continue
        kit, _ = C.kit_of(sku, r.get('model_name'), '')
        stock = int(r.get('shopee_stock') or 0) * kit
        vend = v_sf.get(sku + '|' + (r.get('model_name') or ''), 0)
        # fallback: soma por sku
        if not vend:
            vend = sum(n for k, n in v_sf.items() if k.startswith(sku + '|') or k.startswith(sku))
        d = vend / 30.0
        cob = stock / d if d else 999.0
        if d <= 0 or cob >= cfg['shopee_full']['min_dias']:
            continue
        need = ceil_caixa(max(0.0, cfg['shopee_full']['ideal_dias'] * d - stock), caixa)
        k = chave_sku(sku, cfg)
        tira(k, need, 'Shopee Full', sku, cob, f'Shopee cob {cob:.0f}d < 35')

    # ML Full
    for nick, loja in (ml_lojas or {}).items():
        sales = {(s['sku'], s.get('item_id')): int(s.get('q30') or 0) for s in loja.get('sales') or []}
        for i in loja.get('inv') or []:
            sku = i.get('seller_sku') or ''
            if 'STEP' not in sku.upper():
                continue
            kit, _ = C.kit_of(sku, '', '')
            stock = int(i.get('available_quantity') or 0) * kit
            vend = 0
            for (s, _iid), q in sales.items():
                if s == sku:
                    vend += q * kit
            d = vend / 30.0
            cob = stock / d if d else 999.0
            if d <= 0 or cob >= cfg['ml_full']['min_dias']:
                continue
            need = ceil_caixa(max(0.0, cfg['ml_full']['ideal_dias'] * d - stock), caixa)
            k = chave_sku(sku, cfg)
            tira(k, need, f'ML Full {nick}', sku, cob, f'ML cob {cob:.0f}d < 35')

    return envios, slack


def mp_necessidade(odoo_d, produzir, cfg):
    """Explosão tosca: BOM lines × (OP aberta + produzir hoje). Alvo 20 d exige venda/dia de MP — sem histórico, só furo da OP."""
    if not odoo_d.get('ok'):
        return []
    pid_by_code = {}
    # BOM lines refer product_id; we only have names via later read if needed
    consumo = collections.Counter()  # product_id -> qty
    bom_by_tmpl = {}
    for b in odoo_d.get('bom_cab') or []:
        tmpl = (b.get('product_tmpl_id') or [None])[0]
        bom_by_tmpl[tmpl] = b['id']
    lines_by_bom = collections.defaultdict(list)
    for ln in odoo_d.get('bom_consumo') or []:
        lines_by_bom[ln['bom_id'][0]].append(ln)
    # without product_tmpl of finished SKU we only report stock vs 0
    out = []
    for p in odoo_d.get('mps') or []:
        out.append(dict(sku=p['sku'], nome=p['nome'], estoque=p['estoque'],
                        storable=p['storable'], uom=p['uom'],
                        nota='sem venda/dia de MP; 20 d exige consumo. v1 = saldo Odoo.'
                        if p['storable'] else 'is_storable=false — quant=0 não é saldo real'))
    return out


def main():
    cfg = load_toml(CFG_PATH)
    agora = dt.datetime.now(BRT).replace(microsecond=0)
    dest = os.path.join(ROOT, 'runs', f"hoje-{agora:%Y%m%d-%H%M}")
    os.makedirs(dest, exist_ok=True)
    log(f'análise hoje {agora.isoformat()} -> {dest}')
    log(f"regras: fábrica {cfg['fabrica']['min_dias']}-{cfg['fabrica']['max_dias']}d ideal {cfg['fabrica']['ideal_dias']}; "
        f"Full {cfg['fba']['min_dias']}-{cfg['fba']['max_dias']}d")

    cli = ups.Upseller(cfg, log=log)
    wsku = cli.warehouse_skus()
    log(f'  Upseller SKUs: {len(wsku)}')
    pos = []
    for st in ('in_transit', 'partial_received'):
        chunk = cli.procure_list(st)
        log(f'  PO {st}: {len(chunk)}')
        pos.extend(chunk)
    ins = cli.inout_in_list(status=1, max_pag=2)
    log(f'  IN amostra: {len(ins)}')

    po_rest = collections.Counter()
    pos_resumo = []
    for p in pos:
        tot = 0
        for ln in p['linhas']:
            po_rest[ln['sku']] += ln['restante']
            tot += ln['restante']
        pos_resumo.append(dict(po=p['po'], status=p['status'], supplier=p['supplier'], restante=tot, linhas=len(p['linhas'])))

    ins_po, ins_avulso = [], []
    po_nos = {p['po'] for p in pos}
    for i in ins:
        ref = i.get('po_ref') or ''
        (ins_po if ref in po_nos or ref.startswith('PO') else ins_avulso).append(
            dict(no=i['no'], po_ref=ref, status=i['status'], itens=len(i['items'] or [])))

    odoo_d = ler_odoo(cfg)
    if odoo_d.get('ok'):
        log(f"  Odoo OP aberta: {len(odoo_d['ops'])} | PO fornecedor: {len(odoo_d['pos'])} | MP: {len(odoo_d['mps'])}")
    else:
        log(f"  Odoo: {odoo_d.get('erro')}")

    mo_rest = collections.Counter(odoo_d.get('abater') or {})
    fab = fabrica(cfg, wsku, po_rest, mo_rest)

    cob_fba, shp, ml, vendas = [], [], {}, []
    try:
        wcli = W.Wtw(cfg, log=log)
        t = agora
        D = t.date()
        utc = lambda d: dt.datetime(d.year, d.month, d.day, tzinfo=BRT).astimezone(dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
        w = cfg['online']['wtw']
        fim_fba = D + dt.timedelta(days=int(w.get('janela_fba_ate_dia', 0)))
        fim_v = D + dt.timedelta(days=int(w.get('janela_vendas_ate_dia', -1)))
        ini_fba, ini_v = fim_fba - dt.timedelta(days=29), fim_v - dt.timedelta(days=29)
        q_desde, q_ate = utc(min(ini_fba, ini_v) - dt.timedelta(days=1)), utc(D + dt.timedelta(days=1))
        ml_desde = (t - dt.timedelta(hours=int(w.get('ml_q30_horas', 720)))).astimezone(dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
        inv, v30 = {}, {}
        lojas_ml = {v: k for k, v in cfg['ml_full']['lojas'].items()}
        for loja in w['lojas']:
            mk, conta, conn = loja['plataforma'], loja['conta'], W.conexao(loja)
            if mk == 'amazon':
                e = wcli.run(mk, 'estoque', conn)
                vs = wcli.run(mk, 'vendas', conn, desde_utc=q_desde, ate_utc=q_ate)
                for r in vs:
                    r['dia'] = W.dia_brt(r['purchase_date'])
                for r in e:
                    inv[(conta, r['seller_sku'])] = r
                for s, q in W.vendas_fba(vs, ini_fba.isoformat(), fim_fba.isoformat()).items():
                    v30[(conta, s)] = q
                log(f'  WTW amazon/{conta}: {len(e)} FBA')
            elif mk == 'shopee':
                e = wcli.run(mk, 'estoque', conn)
                vs = wcli.run(mk, 'vendas', conn, desde_utc=q_desde, ate_utc=q_ate)
                ok = set(w.get('shopee_status_anuncio', ['NORMAL']))
                shp += [dict(item_id=int(r['item_id']), model_id=int(r['model_id']), item_sku=r['item_sku'] or '',
                             model_sku=r['model_sku'] or '', model_name=r['model_name'] or '',
                             shopee_stock=int(r['shopee_stock'] or 0))
                        for r in e if r['item_status'] in ok and 'STEP' in ((r['item_sku'] or '') + (r['model_sku'] or '')).upper()]
                rows = [dict(order_sn=r['order_sn'], dia=W.dia_brt(r['create_time']), order_status=r['order_status'],
                             shipping_carrier=r['shipping_carrier'], item_sku=r['item_sku'], item_name=r['item_name'],
                             model_name=r['model_name'], packs=r['quantity_purchased']) for r in vs]
                vendas += W.vendas_shopee(conta, rows, ini_v.isoformat(), fim_v.isoformat())
                log(f'  WTW shopee/{conta}: {len(shp)} var')
            elif mk == 'mercadolibre':
                e = wcli.run(mk, 'estoque_full', conn)
                vs = wcli.run(mk, 'vendas', conn, desde_utc=q_desde, ate_utc=q_ate)
                for r in vs:
                    r['dia'] = W.dia_brt(r['date_created'])
                vendas += W.vendas_ml(conta, vs, ini_v.isoformat(), fim_v.isoformat())
                nick = loja.get('loja') or lojas_ml.get(conta) or conta
                ml[nick] = W.ml_loja(vs, e, ml_desde, w.get('ml_q30_inclui_cancelados', True))
                log(f'  WTW ml/{conta}: {len(e)} full')
        catp = os.path.join(ROOT, 'config', 'anuncios_fba.csv')
        cat = list(csv.DictReader(open(catp, encoding='utf-8-sig'), delimiter=';'))
        cob_fba, avisos = W.cobertura(cat, inv, v30, cfg)
        for a in avisos[:8]:
            log(f'  aviso WTW: {a}')
    except Exception as e:
        log(f'  WTW falhou (análise de fábrica segue): {type(e).__name__}: {e}')

    envios, _slack = fulls(cfg, cob_fba, shp, ml, vendas, fab['variantes'])
    mps = mp_necessidade(odoo_d, fab['produzir'], cfg)

    out = dict(
        quando=agora.isoformat(),
        regras=dict(fabrica=[cfg['fabrica']['min_dias'], cfg['fabrica']['ideal_dias'], cfg['fabrica']['max_dias']],
                    full=[cfg['fba']['min_dias'], cfg['fba']['ideal_dias'], cfg['fba']['max_dias']],
                    mp_dias=cfg.get('materia_prima', {}).get('min_dias', 20)),
        documentos=dict(po_upseller=pos_resumo, in_por_po=ins_po[:20], in_avulso=ins_avulso[:20],
                        op_odoo=odoo_d.get('ops') or [], po_fornecedor_odoo=odoo_d.get('pos') or []),
        produzir_hoje=fab['produzir'],
        capacidade_hoje=fab['capacidade'],
        steps_programados=fab['steps'],
        enviar_full_hoje=envios,
        mp=mps,
        nao_lancado=True,
        nota='v1: não criou PO Upseller nem OP Odoo. Alfred não cobra até haver documento.',
    )
    # sem BOM bruto no json (pode ser grande)
    out['documentos']['odoo_ok'] = bool(odoo_d.get('ok'))
    if odoo_d.get('erro'):
        out['documentos']['odoo_erro'] = odoo_d['erro']

    jpath = os.path.join(dest, 'analise.json')
    with open(jpath, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    log(f'gravado {jpath}')
    try:
        dpath = gravar_dashboard(jpath)
        log(f'dashboard {dpath}')
    except Exception as e:
        log(f'aviso dashboard: {e}')
    log('--- produzir hoje ---')
    if not fab['produzir']:
        log('  (nada abaixo do pulmão/ideal, ou capacidade 0)')
    for p in fab['produzir']:
        log(f"  {p['sku']}  {p['qtd']} steps  cob={p['cob_hoje']}d  {p['motivo']}")
    log(f"total {fab['steps']} / cap {fab['capacidade']}")
    log('--- envio Full hoje ---')
    if not envios:
        log('  (nada abaixo de 35d com slack de fábrica, ou WTW falhou)')
    for e in envios:
        log(f"  {e['canal']} {e['sku']}  {e['qtd_steps']} steps  cob={e['cob']}d")
    log('--- PO Upseller aberto ---')
    for p in pos_resumo:
        log(f"  {p['po']} {p['status']} rest={p['restante']} {p['supplier']}")
    log('não lancei documento. não chamei Alfred.')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as e:
        print(f'Erro: {type(e).__name__}: {e}', file=sys.stderr)
        sys.exit(1)
