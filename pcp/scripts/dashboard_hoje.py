#!/usr/bin/env python3
"""Gera HTML da análise do dia (foto fábrica + Full). Sem segredo."""
from __future__ import annotations

import glob
import html
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSS = """
body{font-family:Arial,Helvetica,sans-serif;font-size:13px;color:#111;margin:16px;background:#f4f6f8}
h1{font-size:18px;margin:0 0 8px;color:#1f3a5f}
h2{font-size:14px;margin:18px 0 8px;padding-bottom:4px;border-bottom:2px solid #1f3a5f;color:#1f3a5f}
table{border-collapse:collapse;width:100%;margin:0 0 8px;background:#fff}
th{background:#1f3a5f;color:#fff;text-align:left;padding:4px 6px;font-size:11px}
td{padding:4px 6px;border:1px solid #c9d0da}
td.r{background:#f8d0d0;font-weight:bold}td.a{background:#fde6b8}td.g{background:#d4efd4}
.note{color:#444;font-size:12px}
"""


def cls_cob(cob, lo, hi):
    if cob is None:
        return 'n'
    if cob < lo:
        return 'r'
    if cob > hi:
        return 'a'
    return 'g'


def ultima():
    runs = sorted(glob.glob(os.path.join(ROOT, 'runs', 'hoje-*', 'analise.json')))
    if not runs:
        raise SystemExit('Erro: sem analise.json')
    return runs[-1]


def main():
    path = ultima()
    d = json.load(open(path, encoding='utf-8'))
    dest = os.path.join(os.path.dirname(path), 'dashboard.html')
    stable = os.path.join(ROOT, 'dashboard', 'hoje.html')
    os.makedirs(os.path.dirname(stable), exist_ok=True)
    regras = d.get('regras') or {}
    fab = regras.get('fabrica') or [20, 25, 30]
    full = regras.get('full') or [35, 40, 45]
    rows_p = []
    for p in d.get('produzir_hoje') or []:
        cob = p.get('cob_hoje')
        c = cls_cob(cob, fab[0], fab[2])
        rows_p.append(
            f"<tr><td>{html.escape(p.get('sku',''))}</td><td>{p.get('qtd')}</td>"
            f"<td class='{c}'>{cob}</td><td>{html.escape(p.get('motivo',''))}</td></tr>"
        )
    rows_e = []
    for e in d.get('enviar_full_hoje') or []:
        cob = e.get('cob')
        c = cls_cob(cob, full[0], full[2])
        rows_e.append(
            f"<tr><td>{html.escape(e.get('canal',''))}</td><td>{html.escape(e.get('sku',''))}</td>"
            f"<td>{e.get('qtd_steps')}</td><td class='{c}'>{cob}</td>"
            f"<td>{html.escape(e.get('motivo',''))}</td></tr>"
        )
    pos = d.get('documentos', {}).get('po_upseller') or []
    ops = d.get('documentos', {}).get('op_odoo') or []
    body = f"""<!doctype html><html lang="pt-BR"><meta charset="utf-8">
<title>PCP hoje</title><style>{CSS}</style>
<body>
<h1>PCP — foto do dia</h1>
<p class="note">{html.escape(d.get('quando',''))} · fábrica {fab[0]}–{fab[2]}d · Full {full[0]}–{full[2]}d
 · {html.escape(d.get('nota') or '')}</p>
<h2>Produzir hoje ({d.get('steps_programados')} / {d.get('capacidade_hoje')} steps)</h2>
<table><thead><tr><th>SKU</th><th>Qtd</th><th>Cob d</th><th>Motivo</th></tr></thead>
<tbody>{''.join(rows_p) or '<tr><td colspan=4>nada</td></tr>'}</tbody></table>
<h2>Envio Full hoje</h2>
<table><thead><tr><th>Canal</th><th>SKU</th><th>Steps</th><th>Cob d</th><th>Motivo</th></tr></thead>
<tbody>{''.join(rows_e) or '<tr><td colspan=5>nada abaixo de 35d</td></tr>'}</tbody></table>
<h2>Documentos vivos</h2>
<p class="note">PO Upseller abertos: {len(pos)} · OP Odoo: {len(ops)} · não lança nesta página.</p>
</body></html>
"""
    for pth in (dest, stable):
        open(pth, 'w', encoding='utf-8').write(body)
        print('gravado', pth)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
