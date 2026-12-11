"""HTML ao vivo (estilo tabelas do PCP) a partir de analise.json — sem PDF."""

from __future__ import annotations

import datetime as dt
import html
import json
import os

from .render import CSS, cell, stcls

BRT = dt.timezone(dt.timedelta(hours=-3))


def _tab(titulo, cols, rows, nota='', big=False):
    return dict(titulo=titulo, cols=cols, rows=rows, nota=nota, big=big)


def _rows_produzir(itens):
    rows = []
    for p in itens:
        rows.append(
            [
                (p.get('sku', ''), ''),
                (f'{p.get("tam", "")} {p.get("fin", "")} {p.get("cor", "")}'.strip(), ''),
                (str(p.get('qtd', '')), 'num'),
                (str(p.get('cob_hoje', '')), 'num'),
                (p.get('motivo', ''), 'w'),
            ]
        )
    return rows


def _rows_envios(envios):
    rows = []
    for e in envios:
        cl = stcls('crítico') if float(e.get('cob') or 99) < 35 else 'n'
        rows.append(
            [
                (e.get('canal', ''), ''),
                (e.get('sku', ''), 'sku'),
                (e.get('variante', ''), ''),
                (str(e.get('qtd_steps', '')), 'num'),
                (str(e.get('cob', '')), cl),
                (e.get('motivo', ''), 'w'),
            ]
        )
    return rows


def _rows_pos(pos, supplier_filter='versal'):
    rows = []
    for p in pos:
        sup = (p.get('supplier') or '').lower()
        if supplier_filter and supplier_filter not in sup:
            continue
        st = p.get('status') or ''
        cl = 'a' if 'partial' in st else 'b' if 'transit' in st else 'n'
        rows.append(
            [
                (p.get('po', ''), ''),
                (st, cl),
                (str(p.get('restante', '')), 'num'),
                (str(p.get('linhas', '')), 'num'),
                (p.get('supplier', ''), ''),
            ]
        )
    return rows


def _rows_op(ops):
    rows = []
    for o in ops:
        rows.append(
            [
                (o.get('name', ''), ''),
                (o.get('sku', ''), 'sku'),
                (o.get('state', ''), ''),
                (str(round(float(o.get('resto') or 0), 0)), 'num'),
                (o.get('origin', ''), 'w'),
            ]
        )
    return rows


def montar_tabelas(analise):
    quando = analise.get('quando', '')
    regras = analise.get('regras') or {}
    fab = regras.get('fabrica') or [20, 25, 30]
    full = regras.get('full') or [35, 40, 45]
    hdr = (
        f'PCP hoje · snapshot {quando[:19]} · fábrica {fab[0]}–{fab[2]}d (ideal {fab[1]}) · '
        f'Full {full[0]}–{full[2]}d (ideal {full[1]})'
    )
    doc = analise.get('documentos') or {}
    produzir = analise.get('produzir_hoje') or []
    envios = analise.get('enviar_full_hoje') or []
    pos = doc.get('po_upseller') or []
    ops = doc.get('op_odoo') or []

    mp = analise.get('mp') or {}
    if isinstance(mp, list):
        mp = dict(furos=mp, falta_bom=[])
    furos = [x for x in (mp.get('furos') or []) if float(x.get('furo') or 0) > 0]
    falta = mp.get('falta_bom') or []
    wtw = analise.get('wtw') or {}
    nota_full = 'Amazon FBA / Shopee Full / ML Full quando WTW entrou na análise.'
    if wtw and not wtw.get('ok'):
        nota_full = f"WTW falhou: {wtw.get('erro')} HTTP {wtw.get('http')} — {wtw.get('detalhe')}"
    rows_mp = []
    for x in furos:
        rows_mp.append(
            [
                (x.get('sku', ''), 'sku'),
                (x.get('nome', ''), 'w'),
                (str(x.get('necessidade', '')), 'num'),
                (str(x.get('estoque', '')), 'num'),
                (str(x.get('po_aberto', '')), 'num'),
                (str(x.get('furo', '')), 'num'),
                (x.get('uom', ''), ''),
            ]
        )
    rows_bom = [
        [(x.get('sku', ''), 'sku'), (str(x.get('qtd_pa', '')), 'num'), (x.get('motivo', ''), 'w')]
        for x in falta
    ]
    tabs = [
        _tab(
            'Produzir hoje · {} SKU · {} / {} steps'.format(
                len(produzir),
                analise.get('steps_programados', 0),
                analise.get('capacidade_hoje', '—'),
            ),
            ['SKU', 'Variante', 'Steps', 'Cob. hoje (d)', 'Motivo'],
            _rows_produzir(produzir),
            nota='Pulmão fábrica 20–30d; capacidade do dia no TOML/calendário.',
            big=True,
        ),
        _tab(
            f'Enviar Full hoje · {len(envios)} linhas',
            ['Canal', 'SKU', 'Variante', 'Steps', 'Cob. (d)', 'Motivo'],
            _rows_envios(envios),
            nota=nota_full,
            big=True,
        ),
        _tab(
            f'MP furo 20d · {len(furos)}',
            ['default_code', 'Nome', 'Need', 'Estoque', 'PO aberto', 'Furo', 'UoM'],
            rows_mp,
            nota='BOM × (OP + produzir hoje + 20d venda). Sem confirmar purchase.order.',
        ),
        _tab(
            f'PA sem BOM · {len(falta)}',
            ['SKU', 'Qtd PA', 'Motivo'],
            rows_bom,
            nota='Não inventa componente. Cadastro BOM no Odoo.',
        ),
        _tab(
            'PO Upseller abertos · Versal',
            ['PO', 'Status', 'Restante (steps)', 'Linhas', 'Fornecedor'],
            _rows_pos(pos, 'versal'),
            nota='in_transit + partial_received na última análise.',
        ),
        _tab(
            f'OP Odoo abertas · {len(ops)}',
            ['OP', 'SKU', 'Estado', 'Restante', 'Origem'],
            _rows_op(ops),
            nota='mrp.production não done/cancel; não lista purchase.order.',
        ),
    ]
    return hdr, tabs


def tab_html(t, i, sz=8.2):
    cls = 'pb ' if i else ''
    h = [
        f"<h2 class='{cls.strip()}'>{html.escape(t['titulo'])}</h2>",
        f"<table class='{'big' if t['big'] else ''}' style='font-size:{sz}pt'>",
        '<thead><tr>' + ''.join(f'<th>{html.escape(x)}</th>' for x in t['cols']) + '</tr></thead><tbody>',
    ]
    for r in t['rows']:
        h.append('<tr>' + ''.join(cell(tx, cl) for tx, cl in r) + '</tr>')
    h.append(f"</tbody></table><p class='n'>{html.escape(t['nota'])}</p>")
    return ''.join(h)


def render_html(analise, titulo_extra=''):
    hdr, tabs = montar_tabelas(analise)
    if titulo_extra:
        hdr = f'{hdr} · {titulo_extra}'
    body = ''.join(tab_html(t, i) for i, t in enumerate(tabs))
    return (
        f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(hdr)}</title>"
        f'<style>{CSS}</style></head><body>'
        f"<h2 style='border:none;color:#1f3a5f;font-size:12pt'>{html.escape(hdr)}</h2>"
        f'{body}</body></html>'
    )


def gravar_dashboard(analise_path, out_path=None):
    analise = json.load(open(analise_path, encoding='utf-8'))
    out_path = out_path or os.path.join(os.path.dirname(analise_path), 'dashboard.html')
    open(out_path, 'w', encoding='utf-8').write(render_html(analise))
    return out_path


def ultima_analise_em_runs(raiz):
    import glob

    runs = sorted(glob.glob(os.path.join(raiz, 'runs', 'hoje-*', 'analise.json')))
    if not runs:
        raise FileNotFoundError('nenhuma analise.json em runs/hoje-*')
    return runs[-1]
