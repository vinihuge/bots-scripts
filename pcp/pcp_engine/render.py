"""HTML/PDF/Markdown dos 5 entregáveis do step (porte de pcp-run/make_md_v9.py com textos gerados dos dados)."""
import collections
import datetime as dt
import html
import os
import re
import shutil
import subprocess
import tempfile

from .bundle import fmt_ts


def f0(x): return f"{x:,.0f}".replace(',', '.')
def f1(x): return f"{x:,.1f}".replace(',', 'X').replace('.', ',').replace('X', '.')
def n0(x): return '—' if x is None else f0(x)
def n1(x): return '—' if x is None else f1(x)
def rs(x): return 'n/d' if x is None else f0(x)


WD = ['seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom']
CORBG = {'preto': '#d0d0d0', 'azul': '#cfe2fa', 'cinza': '#ececec', 'pink': '#fbd3e6', 'verde': '#d3efd3', 'amarelo': '#fff1b8', 'vermelho': '#f6cccc', 'rosa': '#fde0ec', 'lilás': '#e3d6f6'}
R = 'num'
CSS = """@page{size:A4 landscape;margin:7mm}body{font-family:Arial,Helvetica,sans-serif;font-size:7.2pt;color:#111}
h2{font-size:11pt;margin:0 0 5px;padding-bottom:3px;border-bottom:2px solid #1f3a5f;color:#1f3a5f}h2.pb{page-break-before:always}h2.prov{color:#a00000;border-bottom-color:#a00000}
table{border-collapse:collapse;width:100%}th{background:#1f3a5f;color:#fff;font-weight:bold;padding:2px 3px;text-align:left;border:1px solid #1f3a5f;white-space:normal;vertical-align:bottom}td.sku{font-size:.84em}
td{padding:1.2px 3px;border:1px solid #c9d0da;white-space:nowrap}td.w{white-space:normal}tr{page-break-inside:avoid}thead{display:table-header-group}td.num{text-align:right;white-space:nowrap}
td.r{background:#f8d0d0;font-weight:bold}td.a{background:#fde6b8}td.g{background:#d4efd4}td.b{background:#d6e4f7}td.n{background:#eee}
td.sol{background:#fff3b0;text-align:right;font-size:1.25em;font-weight:bold}td.day{font-weight:bold;background:#e4eaf2}td.tot{background:#e4eaf2;font-weight:bold}table.big td{padding:3.2px 3px}
p.n{font-size:6.8pt;color:#333;margin:4px 0 0}"""
SIZES = [8.6, 8.2, 7.8, 7.4, 7.0, 6.6, 6.2]


def dl(d): return dt.date.fromisoformat(d).strftime('%d/%m')


def stcls(st):
    s = st.lower()
    if s.startswith('zerado') or s.startswith('crítico') or s.startswith('full zerado'): return 'r'
    if s.startswith('abaixo'): return 'a'
    if s.startswith('ok'): return 'g'
    if s.startswith('acima') or s.startswith('excesso'): return 'b'
    return 'n'


def compact(t):
    if not t: return ''
    ds = [x.strip() for x in t.split(',')]
    return ', '.join(x[:2] for x in ds) + '/' + ds[-1][3:]


def tab_dict(titulo, cols, rows, nota, big=False): return dict(titulo=titulo, cols=cols, rows=rows, nota=nota, big=big)


class Relatorio:
    def __init__(self, cfg, b, res, sm_info, status):
        self.cfg, self.b, self.res, self.sm, self.status = cfg, b, res, sm_info, status
        self.c, self.X, self.ctx = res['calc'], res['extra'], res['ctx']
        self.c_cap = self.X['cap']
        self.custo_txt = self.ctx['custos'].texto(cfg)
        self.prov = 'PROVISÓRIA · ' if status['provisoria'] else ''
        self.ups = fmt_ts(b.ts_upseller)
        self.wtw = fmt_ts(b.ts_wtw)
        self.defas = status['defasagem_snapshots_min'] > cfg['snapshots']['max_defasagem_min']
        self.snap_txt = f"snapshot UpSeller {self.ups} · WTW {self.wtw}" + (" (DEFASADOS)" if self.defas else "")

    def capnote(self, nome, base):
        cp = self.c_cap[nome]
        s = f"Capital estimado = {base} × {self.custo_txt}. Total R$ {f0(cp['mid'])}"
        if abs(cp['hi'] - cp['lo']) > 0.5:
            s += f" (faixa R$ {f0(cp['lo'])}–{f0(cp['hi'])})"
        s += "."
        if cp['nd']:
            s += f" n/d (sem custo confiável; {f0(cp['unid_nd'])} steps fora do total): " + '; '.join(cp['nd']) + " — precisa: textura (liso/texturizado) do anúncio para casar com o custo."
        return s

    def total_row(self, ncols, labcol, label, capval, extra=None):
        r = [('', 'tot')] * ncols
        r = list(r)
        r[labcol] = (label, 'tot')
        r[-1] = (rs(capval), 'tot')
        if extra:
            for i, t in extra.items(): r[i] = (t, 'tot')
        return r

    def cap_txt(self):
        return self.ctx['cal'].descricao(self.ctx['INICIO'], max(self.ctx['FIM'], self.ctx['PRE']))

    def prod_table(self, com_custo):
        c, X, cfg = self.c, self.X, self.cfg
        rows = []
        ordem = 0
        for d, it in c['dias'].items():
            cor = collections.Counter()
            custo_dia = 0.0
            for p, t, q, sku, pr in it: cor[p.split()[2]] += q
            tot = sum(cor.values())
            top = cor.most_common(1)[0]
            acum = 0
            for i, (p, t, q, sku, pr) in enumerate(it):
                ordem += 1
                acum += q
                cc = X['prod_cap'][d][i]
                custo_dia += cc
                dd_ = dt.date.fromisoformat(d)
                r = [(f"{dl(d)} ({WD[dd_.weekday()]})" if i == 0 else '', 'day'), (str(ordem), R), (sku, 'sku'), (p, 'cor:' + p.split()[2]), (f0(q), R), (pr, 'r' if pr in ('P2 crítico', 'P1 coleta combinada') else ''), (f0(acum), R)]
                if com_custo: r.append((f0(cc), R))
                rows.append(r)
            r = [('', 'tot'), ('', 'tot'), ('', 'tot'), (f"Total {dl(d)}: {len(cor)} cores · maior cor {top[0]} {round(100 * top[1] / tot)}%", 'tot'), (f"{f0(tot)}", 'tot'), ('', 'tot'), ('', 'tot')]
            if com_custo: r.append((f0(custo_dia), 'tot'))
            rows.append(r)
        cols = ['Dia', '#', 'SKU', 'Produto', 'Steps', 'Prioridade', 'Acum. no dia'] + (['Capital estimado (R$) a produzir'] if com_custo else [])
        F, P = cfg['fabrica'], cfg['producao']
        pre = self.ctx['PRE'].strftime('%d/%m')
        coleta = self.ctx['PICKUP'].strftime('%d/%m')
        placed = collections.defaultdict(int)
        for d, k, ch in X['placed']: placed[d] += ch
        nc = sum(ch for _, ch in X['nao_coube'])
        p5 = "; ".join(f"{f0(v)} steps em {d}" for d, v in placed.items()) or "nenhuma"
        nota = (f"P2 crítico = cobertura < {F['critico_cob_dias']} d e venda ≥ {F['critico_venda_min_dia']}/d: lote cheio, alocado antes e sempre à frente de qualquer baixa prioridade (no volume e na ordem do dia) · "
                f"P2 baixa, P3 e P4: fatias de até {P['fatia_max_dia']} por dia (máx. {P['max_dias_fatia']} dias), só no que sobra da capacidade · "
                f"nenhuma cor passa de {round(100 * P['cor_max_frac_dia'])}% de um dia cheio · P5 envios = produção extra para as solicitações de envio da coleta de {coleta} ({p5}"
                + (f"; {f0(nc)} steps de P5 não couberam até {pre}, então esses envios ficam limitados ao estoque" if nc else "") + ")"
                f" · capacidade de referência {self.cap_txt()} (dias finais podem ficar abaixo dela).")
        if com_custo: nota += " · " + self.capnote('producao', 'steps a produzir').replace('Capital estimado', 'Capital estimado (custo da produção, não é estoque)')
        dias = list(c['dias'])
        ini = dl(min(dias)) if dias else '—'
        return tab_dict(f"{self.prov}Ordem de produção · {f0(c['total'])} steps · {ini} a {dl(c['fim'])} · referência {self.cap_txt()}", cols, rows, nota, big=True)

    def fab_title_note(self):
        sm = self.sm
        if sm['lida']:
            sm_txt = f"Saída Manual conferida às {fmt_ts(sm['ts'])} ({sm['primeira_out']}–{sm['ultima_out']}; última OUT lida {sm['ultima_out']})"
        else:
            sm_txt = "Saída Manual NÃO conferida"
        ab = [x for x in sm['coletas'] if not x['out']]
        bx = [x for x in sm['coletas'] if x['out']]
        tot = sum(x['qtd'] for x in ab)
        if ab:
            itens = '; '.join(f"{x['qtd']} de {x['sku']} p/ {x['destino']} {x['coleta'][8:10]}/{x['coleta'][5:7]}" for x in ab)
            ab_txt = f"Disp. líquido = UpSeller − {f0(tot)} steps de coletas combinadas sem baixa no UpSeller ({itens})"
        else:
            ab_txt = "Disp. líquido = UpSeller (nenhuma coleta combinada pendente de baixa)"
        if bx:
            ab_txt += " · já baixadas (não abatidas): " + '; '.join(f"{x['qtd']} de {x['sku']} ({x['out']})" for x in bx)
        return sm_txt, ab_txt

    def full_tables(self):
        c, cfg = self.c, self.cfg
        F, FB, S, M = cfg['fabrica'], cfg['fba'], cfg['shopee_full'], cfg['ml_full']
        TABS = []
        rows = []
        for r in c['T1']:
            rows.append([(str(r['n']), R), (r['sku'], 'sku'), (r['produto'], 'cor:' + r['cor']), (n0(r['avail']), R), (n0(r['liq']), R), (n1(r['d']), R), (n1(r['cob']), R),
                         (n0(r['minimo']), R), (n0(r['ideal']), R), (n0(r['maximo']), R), (r['status'], stcls(r['status'])),
                         (n0(r['p2']) if r['p2'] else '', R), (n0(r['p3']) if r['p3'] else '', R), (n0(r['p4']) if r['p4'] else '', R), (('<b>' + n0(r['fila']) + '</b>') if r['fila'] else '', R),
                         (compact(r['dias']), ''), (r['pronto'], ''), (r['rompe'], 'r' if r['rompe'] == 'já zerado' else ''), (rs(r['capital']), R)])
        rows.append(self.total_row(19, 2, 'Total', self.c_cap['fabrica']['mid'], {3: (n0(sum(r['avail'] for r in c['T1'])))}))
        sm_txt, ab_txt = self.fab_title_note()
        ideal_cor = ', '.join(f"{k} {v} d" for k, v in F.get('ideal_dias_por_cor', {}).items())
        TABS.append(tab_dict(f'{self.prov}Fábrica · UpSeller (My Warehouse) · steps por SKU, do mais perto de romper ao mais folgado · estoque de {self.ups} (UpSeller); {sm_txt}',
                             ['#', 'SKU', 'Produto', 'Disp. UpSeller', 'Disp. líquido', 'Venda/dia', 'Cob. (d)', 'Mín', 'Ideal', 'Máx', 'Status', 'Fila P2', 'Fila P3', 'Fila P4', 'Fila total', 'Dias de produção', 'Pronto', 'Rompe em*', 'Capital estimado (R$)'], rows,
                             f"Mín = {F['min_dias']} d × venda/dia · Ideal = {F['ideal_dias']} d ({ideal_cor}) × venda/dia · Máx = {F['max_dias']} d × venda/dia · Fila = (ideal + {F['buffer_fila_dias']} d) × venda/dia + envios do período − disp. líquido, em dezenas · {ab_txt} · *data em que zera sem produção · " + self.capnote('fabrica', 'disp. UpSeller'), big=True))
        for conta in FB['contas']:
            rows = []
            for i, r in enumerate(c['fba'][conta], 1):
                rows.append([(str(i), R), (r['sku'], 'sku'), (r['asin'], ''), (r['fnsku'], ''), (r['produto'], 'cor:' + r['cor']), (str(r['kit']), R), (n0(r['disp']), R), (n0(r['tr']), R), (n1(r['d']), R),
                             (n1(r['cob']) if r['cob'] is not None else '—', R), (n0(r['minimo']), R), (n0(r['ideal']), R), (n0(r['maximo']), R), (n0(r['falta']) if r['falta'] is not None else '—', R), (r['status'], stcls(r['status'])), (rs(r['capital']), R)])
            rows.append(self.total_row(16, 4, 'Total', self.c_cap['fba_' + conta]['mid'], {6: n0(sum(r['disp'] for r in c['fba'][conta])), 7: n0(sum(r['tr'] for r in c['fba'][conta]))}))
            om = c['omit_fba'].get(conta, 0)
            TABS.append(tab_dict(f'{self.prov}Amazon FBA · {conta} · um anúncio por linha · steps, do mais perto de romper ao mais folgado · WTW {self.wtw}' + (' (DEFASADO em relação ao UpSeller)' if self.defas else ''),
                                 ['#', 'SKU FBA', 'ASIN', 'FNSKU', 'Produto', 'Kit', 'Disp.', 'Em trânsito', 'Venda/dia', 'Cob. (d)', 'Mín', 'Ideal', 'Máx', 'Falta p/ ideal', 'Status', 'Capital estimado (R$)'], rows,
                                 f"Cobertura = (disp. + trânsito) ÷ venda/dia (venda FBA 30 d) · Mín = {FB['min_dias']} d · Ideal = {FB['ideal_dias']} d · Máx = {FB['max_dias']} d × venda/dia (crítico < {FB['critico_dias']} d; excesso > {FB['max_dias']} d) · Falta p/ ideal = {FB['ideal_dias']} d × venda/dia − (disp. + trânsito) · {om} anúncios sem estoque e sem venda omitidos · " + self.capnote('fba_' + conta, '(disp. + trânsito)')))
        rows = []
        for i, r in enumerate(c['shp'], 1):
            rows.append([(str(i), R), (f"{r['anuncio']} ({r['item']})", 'w'), (f"{r['variacao']} ({r['model']})", 'w'), (r['sku'], ''), (r['produto'], 'cor:' + r['cor']), (str(r['kit']), R), (n0(r['estoque']), R), ('n/d', R),
                         (n1(r['d_obs']), R), (n1(r['d']), R), (n1(r['cob']), R), (n0(r['minimo']), R), (n0(r['ideal']), R), (n0(r['maximo']), R), (n0(r['falta']), R), (r['status'], stcls(r['status'])), (rs(r['capital']), R)])
        rows.append(self.total_row(17, 4, 'Total', self.c_cap['shopee']['mid'], {6: n0(sum(r['estoque'] for r in c['shp']))}))
        fat = f"{S['fator_vendedor']}".replace('.', ',')
        TABS.append(tab_dict(f'{self.prov}Shopee Full · {S["conta"]} · um anúncio/variação por linha · steps, do mais perto de romper ao mais folgado · WTW {self.wtw}' + (' (DEFASADO)' if self.defas else ''),
                             ['#', 'Anúncio (item_id)', 'Variação (model_id)', 'SKU', 'Produto', 'Kit', 'Estoque Full', 'Em trânsito', 'Venda/dia obs.', 'Venda/dia base', 'Cob. (d)', 'Mín', 'Ideal', 'Máx', 'Falta p/ ideal', 'Status', 'Capital estimado (R$)'], rows,
                             f"Venda/dia base = maior entre {fat} × venda do vendedor e a venda observada (Full + vendedor) em 30 d, em steps (kits × steps por kit), inclusive anúncio com Full zerado · Mín = {S['min_dias']} d · Ideal = Máx = {S['max_dias']} d × venda/dia base · Falta p/ ideal = {S['ideal_dias']} d × base − estoque Full · em trânsito: sem dado (n/d) · " + self.capnote('shopee', 'estoque Full')))
        for conta in M['ordem_contas']:
            rows = []
            for i, r in enumerate(c['ml'][conta], 1):
                rows.append([(str(i), R), (r['item'], ''), (r['sku'], ''), (r['produto'], 'cor:' + r['cor']), (str(r['kit']), R), (r['full'], ''), (n0(r['estoque']) if r['estoque'] is not None else '—', R), ('n/d', R),
                             (str(r['q30']), R), (n1(r['d']), R), (n1(r['cob']), R), (n0(r['minimo']), R), (n0(r['ideal']), R), (n0(r['maximo']), R), (n0(r['falta']), R), (r['status'], stcls(r['status'])), (rs(r['capital']) if r['capital'] is not None else ('—' if r['estoque'] is None else 'n/d'), R)])
            rows.append(self.total_row(17, 3, 'Total', self.c_cap['ml_' + conta]['mid']))
            vazio = ' · inventário ML desta conta veio vazio.' if not any(r['full'] == 'Full' for r in c['ml'][conta]) else '.'
            TABS.append(tab_dict(f'{self.prov}Mercado Livre · {conta} · um anúncio por linha · steps, anúncios Full primeiro e depois os de maior venda · WTW {self.wtw}' + (' (DEFASADO)' if self.defas else ''),
                                 ['#', 'Anúncio (MLB)', 'SKU', 'Produto', 'Kit', 'Tipo', 'Estoque Full', 'Em trânsito', 'Venda 30 d (packs)', 'Venda/dia', 'Cob. (d)', 'Mín', 'Ideal', 'Máx', 'Falta p/ ideal', 'Status', 'Capital estimado (R$)'], rows,
                                 f"Venda/dia = packs vendidos em 30 d × kit ÷ 30 · Mín = {M['min_dias']} d · Ideal = Máx = {M['max_dias']} d × venda/dia · Falta p/ ideal = {M['ideal_dias']} d × venda/dia − estoque Full · em trânsito: sem dado (n/d) · anúncios do vendedor (fora do Full) não têm estoque no ML" + vazio + ' Capital estimado = estoque Full × custo unitário (' + ('planilha Precificacao_Versal' if cfg['capital']['fonte'] == 'planilha' else 'custo-step, Precificador dez/2026') + f"). Total R$ {f0(self.c_cap['ml_' + conta]['mid'])}."))
        TABS.append(self.prod_table(True))
        return TABS

    @staticmethod
    def pronto_txt(r):
        if r['em_estoque']: return 'em estoque'
        if r['depois_coleta']: return f"{r['pronto']} (após a coleta)"
        return r['pronto']

    def ship_tables(self, canal):
        X, cfg = self.X, self.cfg
        out = []
        coleta = self.ctx['PICKUP'].strftime('%d/%m/%Y')
        BOX = X['box']
        def cxs(v):
            cx = v / BOX
            return f1(cx) if cx % 1 else f0(cx)
        contas = {'fba': cfg['fba']['contas'], 'shp': [cfg['shopee_full']['conta']], 'ml': cfg['ml_full']['ordem_contas']}[canal]
        nome = {'fba': 'Amazon FBA', 'shp': 'Shopee Full', 'ml': 'Mercado Livre Full'}[canal]
        if canal == 'ml':
            rs_ = sorted([e for e in X['env'] if e['canal'] == 'ml'], key=lambda e: (0 if e['motivo'] == 'crítico' else 1, e['cob_hoje']))
            cols = ['#', 'ID do anúncio', 'Produto', 'Kit', 'SOLICITAR (steps)', 'Caixas', 'Cob. hoje (d)', 'Cob. após envio (d)', 'Motivo', 'Pronto em']
            tot = sum(e['q'] for e in rs_)
            if not rs_:
                rows = [[('', 'tot'), ('Total: nenhuma solicitação', 'tot'), ('', 'tot'), ('', 'tot'), ('<b>0</b>', 'tot'), ('0', 'tot'), ('', 'tot'), ('', 'tot'), ('', 'tot'), ('', 'tot')]]
                full = X['mlfull']
                por = collections.Counter(m['conta'] for m in full)
                zer = collections.Counter(m['conta'] for m in full if (m['estoque'] or 0) <= 0)
                vend = sum(m['q30'] for m in full)
                partes = [f"{conta}: {por[conta]} anúncios Full ({zer[conta]} zerados)" if por[conta] else f"{conta}: nenhum anúncio Full" for conta in contas]
                nota = (f"Nenhuma solicitação: nenhum anúncio Full com venda que precise de envio ({'; '.join(partes)}; {vend} packs vendidos no Full em 30 d). "
                        "ML só recebe estoque depois de Amazon e Shopee.")
            else:
                rows = []
                for i, e in enumerate(rs_, 1):
                    rows.append([(str(i), R), (str(e['item']), ''), (e['produto'], 'cor:' + e['cor']), (str(e['kit']), R), (f"<b>{f0(e['q'])}</b>", 'sol'), (cxs(e['q']), R),
                                 (f1(e['cob_hoje']), R), (f1(e['cob_apos']), R), (e['motivo'], 'r' if e['motivo'] == 'crítico' else 'b'), (self.pronto_txt(e), '')])
                tr = [('', 'tot')] * len(cols); tr[1] = (f"Total: {len(rs_)} anúncios", 'tot'); tr[4] = (f"<b>{f0(tot)}</b>", 'tot'); tr[5] = (cxs(tot), 'tot')
                rows.append(tr)
                nota = f"SOLICITAR = quantidade única a pedir agora para a coleta de {coleta[:5]} · crítico: leva a cobertura na coleta a {cfg['ml_full']['alvo_critico_dias']} d."
            out.append(tab_dict(f"{self.prov}Solicitações de envio · {nome} · {f0(tot)} steps · {cxs(tot)} caixas · coleta prevista {coleta}", cols, rows, nota, big=True))
            return out
        for conta in contas:
            rs_ = sorted([e for e in X['env'] if e['canal'] == canal and e['conta'] == conta], key=lambda e: (0 if e['motivo'] == 'crítico' else 1, e['cob_hoje']))
            tot = sum(e['q'] for e in rs_)
            idcol = 'ASIN' if canal == 'fba' else 'ID do anúncio'
            cols = ['#', idcol] + (['FNSKU'] if canal == 'fba' else []) + ['Produto', 'Kit', 'SOLICITAR (steps)', 'Caixas', 'Packs', 'Cob. hoje (d)', 'Cob. após envio (d)', 'Motivo', 'Pronto em']
            rows = []
            for i, e in enumerate(rs_, 1):
                idv = e['asin'] if canal == 'fba' else f"{e['item']} / {e['model']}"
                r = [(str(i), R), (idv, '' if canal == 'fba' else 'w')] + ([(e['fnsku'], '')] if canal == 'fba' else [])
                r += [(e['produto'], 'cor:' + e['cor']), (str(e['kit']), R), (f"<b>{f0(e['q'])}</b>", 'sol'), (f1(e['caixas']) if e['caixas'] % 1 else f0(e['caixas']), R),
                      (f0(e['packs']) if e['packs'] else '—', R), (f1(e['cob_hoje']), R), (f1(e['cob_apos']), R), (e['motivo'], 'r' if e['motivo'] == 'crítico' else 'b'), (self.pronto_txt(e), '')]
                rows.append(r)
            tr = [('', 'tot')] * len(cols); tr[2 if canal == 'fba' else 1] = (f"Total: {len(rs_)} anúncios", 'tot')
            ic = cols.index('SOLICITAR (steps)'); tr[ic] = (f"<b>{f0(tot)}</b>", 'tot'); tr[ic + 1] = (cxs(tot), 'tot')
            rows.append(tr)
            titulo = f"{self.prov}Solicitações de envio · {nome} {conta} · {f0(tot)} steps · {cxs(tot)} caixas · coleta prevista {coleta}"
            alvo = cfg['fba']['alvo_critico_dias'] if canal == 'fba' else cfg['shopee_full']['alvo_critico_dias']
            nota = ''
            if canal == 'fba':
                kits = '/'.join(str(k) for k in cfg['fba']['kits_bloqueados'])
                bl = self.ctx.get('kit_removidos', {}).get(conta, [])
                nota = f"Sem KIT-{kits} em envio FBA, Versal ou Hamburgo (bloqueio do config) · " + (
                    f"nesta run o bloqueio tirou {len(bl)} linha(s): " + '; '.join(f"{x['produto']} kit {x['kit']}, {f0(x['q'])} steps" for x in bl) + " · " if bl else "")
            nota += (f"SOLICITAR = quantidade única a pedir agora para a coleta de {coleta[:5]} · caixa = {BOX} steps (kits em múltiplos do kit) · crítico: leva a cobertura na coleta a {alvo} d · "
                     f"excesso fábrica: fábrica acima do máx ({cfg['fabrica']['max_dias']} d) na coleta, 12 ou 6 steps, anúncio até o máx do canal · conta a produção até {self.ctx['PRE'].strftime('%d/%m')} e o consumo até {coleta[:5]}; "
                     f"a fábrica fica ≥ mínimo ({cfg['fabrica']['min_dias']} d) depois do envio · Cob. após envio = cobertura do anúncio na coleta depois de receber · Pronto em = quando a fábrica tem o produto (em estoque = já disponível) · {self.snap_txt}.")
            if canal == 'fba' and cfg['fba'].get('coluna_asin_obrigatoria', True):
                assert 'ASIN' in cols, 'regra 8: tabela de envio FBA sem coluna ASIN'
                assert all(e['asin'] for e in rs_), 'regra 8: envio FBA sem ASIN'
            out.append(tab_dict(titulo, cols, rows, nota, big=True))
        return out


def cell(tx, cl):
    if cl.startswith('cor:'): return f"<td style='background:{CORBG.get(cl[4:], '#fff')}'>{tx}</td>"
    return f"<td class='{cl}'>{tx}</td>" if cl else f"<td>{tx}</td>"


def tab_html(t, i, sz):
    cls = ('pb ' if i else '') + ('prov' if t['titulo'].startswith('PROVISÓRIA') else '')
    h = [f"<h2 class='{cls.strip()}'>{html.escape(t['titulo'])}</h2><table class='{'big' if t['big'] else ''}' style='font-size:{sz}pt'><thead><tr>" + ''.join(f"<th>{html.escape(x)}</th>" for x in t['cols']) + "</tr></thead><tbody>"]
    for r in t['rows']: h.append("<tr>" + ''.join(cell(tx, cl) for tx, cl in r) + "</tr>")
    h.append(f"</tbody></table><p class='n'>{html.escape(t['nota'])}</p>")
    return ''.join(h)


def find_chrome(cfg):
    cands = [cfg.get('saida', {}).get('chrome') or '', os.environ.get('PCP_CHROME', ''),
             '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/Applications/Chromium.app/Contents/MacOS/Chromium']
    for c in cands:
        if c and os.path.exists(c): return c
    for n in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'chrome'):
        p = shutil.which(n)
        if p: return p
    return None


class PdfRenderer:
    def __init__(self, cfg, enabled=True):
        self.chrome = find_chrome(cfg) if enabled else None
        self.enabled = enabled
        self.falhas = []
        self.tmp = tempfile.mkdtemp(prefix='pcp-')

    def medir(self, TABS, sz_list):
        doc = f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{CSS}body{{margin:0;width:1069px}}</style></head><body>" + ''.join(tab_html(t, i, sz_list[i]) for i, t in enumerate(TABS))
        doc += '<script>var o=[];document.querySelectorAll("table").forEach(function(t){o.push(t.scrollWidth)});document.body.setAttribute("data-w",o.join(","))</script></body></html>'
        p = os.path.join(self.tmp, 'medir.html')
        open(p, 'w', encoding='utf-8').write(doc)
        out = subprocess.run([self.chrome, '--headless=new', '--no-sandbox', '--disable-gpu', '--window-size=1069,900', '--dump-dom', 'file://' + p], capture_output=True, text=True, timeout=120).stdout
        m = re.search(r'data-w="([^"]*)"', out)
        if not m: return None
        return [int(x) for x in m.group(1).split(',')]

    def render(self, TABS, base, md_path=None):
        sel = [SIZES[-1]] * len(TABS)
        if self.chrome:
            feito = [False] * len(TABS)
            for sz in SIZES:
                w = self.medir(TABS, [sz] * len(TABS))
                if w is None: break
                for i, x in enumerate(w):
                    if not feito[i] and x <= 1070: sel[i] = sz; feito[i] = True
        H = [f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>"]
        L = []
        for i, t in enumerate(TABS):
            H.append(tab_html(t, i, sel[i]))
            L.append('## ' + t['titulo'] + '\n'); L.append('| ' + ' | '.join(t['cols']) + ' |'); L.append('|' + '---|' * len(t['cols']))
            for r in t['rows']: L.append('| ' + ' | '.join(re.sub('<[^>]+>', '', tx) for tx, cl in r) + ' |')
            L.append('\n_' + t['nota'] + '_\n')
        H.append('</body></html>')
        open(base + '.html', 'w', encoding='utf-8').write(''.join(H))
        if md_path: open(md_path, 'w', encoding='utf-8').write('\n'.join(L) + '\n')
        if not self.enabled: return
        if not self.chrome:
            self.falhas.append(f"{os.path.basename(base)}.pdf (Chrome não encontrado; defina PCP_CHROME)")
            return
        r = subprocess.run([self.chrome, '--headless=new', '--no-sandbox', '--disable-gpu', '--no-pdf-header-footer', f'--print-to-pdf={base}.pdf', 'file://' + os.path.abspath(base + '.html')], capture_output=True, timeout=180)
        if not os.path.exists(base + '.pdf') or os.path.getsize(base + '.pdf') == 0:
            self.falhas.append(f"{os.path.basename(base)}.pdf (Chrome saiu com {r.returncode})")


def gerar(cfg, b, res, sm_info, status, out_dir, prefixo, pdf):
    rel = Relatorio(cfg, b, res, sm_info, status)
    rnd = PdfRenderer(cfg, enabled=pdf)
    p = os.path.join(out_dir, prefixo)
    rnd.render(rel.full_tables(), p + '-run', md_path=p + '-simulada.md')
    rnd.render([rel.prod_table(False)], p + '-ordem-producao')
    rnd.render(rel.ship_tables('fba'), p + '-envio-fba')
    rnd.render(rel.ship_tables('shp'), p + '-envio-shopee-full')
    rnd.render(rel.ship_tables('ml'), p + '-envio-ml-full')
    return rnd
