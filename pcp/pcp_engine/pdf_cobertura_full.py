"""PDF landscape: cobertura Full por loja."""
from __future__ import annotations

import html
import os

from .render import CSS, PdfRenderer, find_chrome, n0, n1, tab_dict

COLS = [
    'SKU',
    'Anúncio',
    'Disp',
    'A caminho',
    'Reserva',
    'Tot',
    'Venda/d',
    'Cob disp',
    'Cob tot',
    'Excesso',
    'Faixa',
]


def _fmt_cob(x):
    if x is None:
        return '—'
    if float(x) >= 999:
        return '∞'
    return n1(float(x))


def _row_pdf(r):
    hi = 'a' if r.get('atencao') else ''
    sku = r.get('sku') or ''
    cells = [
        (sku, 'sku'),
        ((r.get('anuncio') or '')[:48], 'w'),
        (n0(r.get('disp')), 'num'),
        (n0(r.get('a_caminho')), 'num'),
        (n0(r.get('reserva')), 'num'),
        (n0(r.get('tot')), 'num'),
        (n1(r.get('venda_dia')), 'num'),
        (_fmt_cob(r.get('cob_disp')), 'num'),
        (_fmt_cob(r.get('cob_tot')), 'num'),
        (n0(r.get('excesso')), 'num'),
        (r.get('faixa') or '', ''),
    ]
    if hi:
        cells = [(tx, hi if cl != 'sku' else 'sku ' + hi) for tx, cl in cells]
    return cells


def tabelas_por_loja(dados):
    reg = dados.get('regras') or {}
    sub = (
        f"limiar {reg.get('limiar_dias', 60)}d · alvo drenar {reg.get('alvo_drenar_dias', 45)}d · "
        f"{reg.get('venda', 'venda=canal 30d')}"
    )
    dia = (dados.get('quando') or '')[:10]
    tabs = [
        tab_dict(
            'PCP — cobertura Full',
            [],
            [],
            f'{dia} · {sub}',
            big=False,
        )
    ]
    lojas_ordem = reg.get('lojas') or list((dados.get('lojas') or {}).keys())
    por = dados.get('lojas') or {}
    for i, nome in enumerate(lojas_ordem):
        linhas = por.get(nome) or []
        if linhas:
            rows = [_row_pdf(r) for r in linhas]
        else:
            rows = [[('—', '')] + [('—', '')] * (len(COLS) - 1)]
        titulo = ('pb ' if i >= 0 else '') + nome
        nota = f'{len(linhas)} SKUs STEP · destacado cob tot > {reg.get("limiar_dias", 60)}d'
        tabs.append(tab_dict(titulo, COLS, rows, nota, big=True))
    return tabs


def gerar_pdf(cfg, dados, dest_dir, log=print, enabled=True):
    base = os.path.join(dest_dir, 'pcp-cobertura-full')
    tabs = tabelas_por_loja(dados)
    # Remove capa vazia duplicada — primeira tab vira cabeçalho no HTML custom
    hdr = tabs[0]
    body_tabs = tabs[1:]
    rnd = PdfRenderer(cfg, enabled=enabled)
    html_parts = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'><style>",
        CSS,
        "td.hi{background:#fde6b8}",
        "</style></head><body>",
        f"<h2>{html.escape(hdr['titulo'])}</h2>",
        f"<p class='n'>{html.escape(hdr['nota'])}</p>",
    ]
    from .render import tab_html

    for i, t in enumerate(body_tabs):
        html_parts.append(tab_html(t, i + 1, 7.0))
    html_parts.append('</body></html>')
    open(base + '.html', 'w', encoding='utf-8').write(''.join(html_parts))
    if not enabled:
        return None
    chrome = find_chrome(cfg)
    if not chrome:
        log('  PDF omitido (Chrome não encontrado)')
        return None
    import subprocess

    try:
        r = subprocess.run(
            [
                chrome,
                '--headless=new',
                '--no-sandbox',
                '--disable-gpu',
                '--no-pdf-header-footer',
                f'--print-to-pdf={base}.pdf',
                'file://' + os.path.abspath(base + '.html'),
            ],
            capture_output=True,
            timeout=90,
        )
    except subprocess.TimeoutExpired:
        log('  PDF falhou (Chrome timeout)')
        return None
    if not os.path.exists(base + '.pdf'):
        log(f'  PDF falhou (exit {r.returncode})')
        return None
    return base + '.pdf'