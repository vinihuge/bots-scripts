"""Regra 7: tapete de banheiro (porte de pcp-run/build_tapete.py).

Compra pela média de 30 d (7 d só informativa), alvo 7 dias na fábrica, nunca vai para Full,
pedido de compra só com SKU e quantidade.
"""
import math

from .bundle import fmt_ts

CORES_BG = {'BRANCO': '#ffffff', 'AZUL': '#cfe2f3', 'CINZA': '#d9d9d9', 'MARROM': '#d7bfae', 'PRETO': '#b7b7b7'}
CSS = """<style>@page{size:A4 landscape;margin:7mm}body{font-family:Arial,Helvetica,sans-serif;font-size:8pt;color:#111}
h2{font-size:11pt;margin:0 0 5px;padding-bottom:3px;border-bottom:2px solid #1f3a5f;color:#1f3a5f}h2.pb{page-break-before:always}h2.prov{color:#a00000;border-bottom-color:#a00000}
table{border-collapse:collapse;width:100%}th{background:#1f3a5f;color:#fff;font-weight:bold;padding:3px 4px;text-align:left;border:1px solid #1f3a5f;vertical-align:bottom}
td{padding:4px 4px;border:1px solid #c9d0da;white-space:nowrap}td.sku{font-size:.9em}
td.num{text-align:right;white-space:nowrap}td.r{background:#f8d0d0;font-weight:bold}td.g{background:#d4efd4}td.n{background:#eee}
td.sol{background:#fff3b0;text-align:right;font-size:1.3em;font-weight:bold}td.tot{background:#e4eaf2;font-weight:bold}
p.n{font-size:7pt;color:#333;margin:5px 0 0}</style>"""


def fmt_int(x): return f"{int(round(x)):,}".replace(',', '.')
def fmt_d(x, n=1): return f"{x:,.{n}f}".replace(',', 'X').replace('.', ',').replace('X', '.')
def fmt_rs(x): return f"{x:,.0f}".replace(',', '.')


def compute(cfg, b, custos):
    T = cfg['tapete']
    META, JB, JI = T['meta_dias'], T['venda_base_dias'], T['venda_info_dias']
    custo = custos.custo_sku_planilha(T.get('capital_sku_planilha', '')) if custos.plan_rows else None
    if custo is None:
        custo = float(T.get('custo_placa_reserva', 3.12))
    prev = {r['sku']: r for r in (b.prev or []) if 'sku' in r}
    rows = []
    for r in b.wsku:
        if 'sku' not in r:
            continue
        if r.get('catalogName') != T.get('catalogo') and not r['sku'].startswith(T['sku_prefixo']):
            continue
        cor = r['sku'].replace(T['sku_prefixo'], '').replace('-KIT-1', '')
        d = r[f'sales{JB}Days'] / JB
        d7 = r[f'sales{JI}Days'] / JI
        est = r['available']
        alvo = META * d
        comprar = max(0, math.ceil(alvo - est - 1e-9))
        comprar7 = max(0, math.ceil(META * d7 - est - 1e-9))
        cob = est / d if d else float('inf')
        cob7 = est / d7 if d7 else float('inf')
        pv = prev.get(r['sku'], {}).get('available')
        rows.append(dict(sku=r['sku'], cor=cor, produto='tapete box ' + cor.lower(), onhand=r['onhand'], alloc=r['allocated'],
                         est=est, d=d, d7=d7, alvo=alvo, cob=cob, cob7=cob7, comprar=comprar, comprar7=comprar7, prev=pv, proc=r.get('procureTransitNum') or 0,
                         ups_cost=r.get('costPrice'), capital=est * custo))
    rows.sort(key=lambda x: x['cob'])
    return rows, custo


def html_doc(cfg, b, rows, custo, prov, data_run):
    T = cfg['tapete']
    META = T['meta_dias']
    snap = fmt_ts(b.ts_upseller) + ' BRT'
    prev_rot = fmt_ts(b.ts_prev) if b.ts_prev else 'anterior'
    pv_ = lambda x: '' if x['prev'] is None else fmt_int(x['prev'])
    st_cls = lambda x: 'r' if x['cob'] < META else ('g' if x['cob'] <= 30 else 'n')
    st_txt = lambda x: f'abaixo de {META} d' if x['cob'] < META else 'ok'
    tot = dict(est=sum(x['est'] for x in rows), d=sum(x['d'] for x in rows), alvo=sum(x['alvo'] for x in rows),
               comprar=sum(x['comprar'] for x in rows), comprar7=sum(x['comprar7'] for x in rows), cap=sum(x['capital'] for x in rows),
               proc=sum(x['proc'] for x in rows), onhand=sum(x['onhand'] for x in rows), alloc=sum(x['alloc'] for x in rows),
               prev=sum((x['prev'] or 0) for x in rows))
    pc = 'prov' if prov else ''
    pt = 'PROVISÓRIA · ' if prov else ''
    h = [f"<!DOCTYPE html><html><head><meta charset='utf-8'>{CSS}</head><body>",
         f"<h2 class='{pc}' style='white-space:nowrap'>{pt}Tapetinho de banheiro · Fábrica · UpSeller (My Warehouse) · por cor, do mais perto de romper ao mais folgado · estoque de {snap} · meta {META} dias</h2>",
         f"<table><thead><tr><th>#</th><th>SKU</th><th>Produto</th><th>Mín / Ideal ({META} d)</th><th>Em mãos</th><th>Reservado</th><th>Estoque (disp.)</th><th>Disp. {prev_rot}</th>"
         f"<th>Venda/dia ({T['venda_base_dias']} d)</th><th>Cob. (d)</th><th>Status</th><th>COMPRAR</th><th>Venda/dia ({T['venda_info_dias']} d)</th><th>Cob. {T['venda_info_dias']} d (d)</th><th>Comprar (média {T['venda_info_dias']} d)*</th>"
         "<th>Compra em trânsito</th><th>Capital estimado (R$)</th></tr></thead><tbody>"]
    for i, x in enumerate(rows, 1):
        bg = CORES_BG.get(x['cor'], '#fff')
        h.append(f"<tr><td class='num'>{i}</td><td class='sku'>{x['sku']}</td><td style='background:{bg}'>{x['produto']}</td>"
                 f"<td class='num'>{fmt_int(math.ceil(x['alvo'] - 1e-9))}</td><td class='num'>{fmt_int(x['onhand'])}</td><td class='num'>{fmt_int(x['alloc'])}</td>"
                 f"<td class='num'>{fmt_int(x['est'])}</td><td class='num'>{pv_(x)}</td><td class='num'>{fmt_d(x['d'])}</td>"
                 f"<td class='num {st_cls(x)}'>{fmt_d(x['cob'])}</td><td class='{st_cls(x)}'>{st_txt(x)}</td>"
                 f"<td class='sol'>{fmt_int(x['comprar'])}</td><td class='num'>{fmt_d(x['d7'])}</td><td class='num'>{fmt_d(x['cob7'])}</td><td class='num'>{fmt_int(x['comprar7'])}</td>"
                 f"<td class='num'>{fmt_int(x['proc'])}</td><td class='num'>{fmt_rs(x['capital'])}</td></tr>")
    h.append(f"<tr><td class='tot'></td><td class='tot'></td><td class='tot'>Total</td><td class='tot num'>{fmt_int(math.ceil(tot['alvo'] - 1e-9))}</td>"
             f"<td class='tot num'>{fmt_int(tot['onhand'])}</td><td class='tot num'>{fmt_int(tot['alloc'])}</td>"
             f"<td class='tot num'>{fmt_int(tot['est'])}</td><td class='tot num'>{fmt_int(tot['prev'])}</td><td class='tot num'>{fmt_d(tot['d'])}</td><td class='tot'></td><td class='tot'></td>"
             f"<td class='tot num'>{fmt_int(tot['comprar'])}</td><td class='tot'></td><td class='tot'></td><td class='tot num'>{fmt_int(tot['comprar7'])}</td>"
             f"<td class='tot num'>{fmt_int(tot['proc'])}</td><td class='tot num'>{fmt_rs(tot['cap'])}</td></tr></tbody></table>")
    h.append(f"<p class='n'>Estoque = disponível no UpSeller (em mãos − reservado para pedidos). Disp. {prev_rot} = disponível da leitura anterior ({prev_rot}). "
             f"Venda/dia ({T['venda_base_dias']} d) = vendas {T['venda_base_dias']} d do UpSeller ÷ {T['venda_base_dias']} (mesmo método da fábrica do step). Cob. = estoque ÷ venda/dia. "
             f"COMPRAR = {META} × venda/dia ({T['venda_base_dias']} d) − estoque, só o que falta (arredondado para cima). "
             f"* Comprar (média {T['venda_info_dias']} d) = mesma conta com vendas {T['venda_info_dias']} d ÷ {T['venda_info_dias']}, só informativo. "
             "Compra em trânsito = coluna \"Em Trânsito\" do UpSeller, mostrada e não descontada. Tapete nunca vai para Full. "
             f"Capital estimado = estoque × R$ {fmt_d(custo, 2)}/placa (planilha Precificacao_Versal, Base Produtos, KIT 1: custo produto sem embalagem).</p>")
    ped = [x for x in rows if x['comprar'] > 0]
    cols = T.get('pedido_colunas', ['SKU', 'Quantidade (placas)'])
    h.append(f"<h2 class='pb {pc}'>{pt}Pedido de compra ao fornecedor · Tapetinho de banheiro · {fmt_int(tot['comprar'])} placas · {data_run}</h2>")
    h.append(f"<table style='width:55%'><thead><tr><th>#</th><th>{cols[0]}</th><th>{cols[1]}</th></tr></thead><tbody>")
    if not ped:
        h.append("<tr><td class='num'></td><td class='sku'>—</td><td class='sol'>0</td></tr>")
    for i, x in enumerate(ped, 1):
        h.append(f"<tr><td class='num'>{i}</td><td class='sku'>{x['sku']}</td><td class='sol'>{fmt_int(x['comprar'])}</td></tr>")
    h.append(f"<tr><td class='tot'></td><td class='tot'>Total</td><td class='tot num'>{fmt_int(tot['comprar'])}</td></tr></tbody></table></body></html>")
    return ''.join(h), tot


def calc_json(rows):
    return [dict(sku=x['sku'], estoque_disp=x['est'], em_maos=x['onhand'], reservado=x['alloc'], venda_dia=round(x['d'], 3),
                 venda_dia_7d_ups=round(x['d7'], 3), alvo_7d=round(x['alvo'], 1), cob_d=round(x['cob'], 1), comprar=x['comprar'],
                 comprar_media_7d=x['comprar7'], cob_7d=round(x['cob7'], 1), disp_anterior=x['prev'], compra_transito_ups=x['proc'],
                 capital_estoque=round(x['capital'], 2)) for x in rows]
