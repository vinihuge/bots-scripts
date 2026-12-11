#!/usr/bin/env python3
"""Rascunho do par PO Upseller + OP Odoo. Default: --dry-run (não grava).

Upseller: endpoint de *create* de PO ainda não está no mapa (só /api/procure/list).
Odoo: mrp.production create é API XML-RPC; só com --apply (não use nesta v1).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))


def ultima_analise():
    runs = sorted(glob.glob(os.path.join(ROOT, 'runs', 'hoje-*', 'analise.json')))
    if not runs:
        raise SystemExit('Erro: nenhuma analise.json em runs/hoje-*')
    return runs[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true', default=True)
    ap.add_argument('--apply', action='store_true', help='grava de verdade (proibido na v1)')
    args = ap.parse_args()
    path = ultima_analise()
    data = json.load(open(path, encoding='utf-8'))
    itens = data.get('produzir_hoje') or []
    print(f'fonte {path}')
    print(f'produzir_hoje: {len(itens)} linhas, {data.get("steps_programados")} steps')
    if args.apply:
        print('Erro: --apply recusado nesta v1. Relê a análise e confirma o recorte no turno.')
        return 2
    print('dry-run: nenhum POST de escrita.')
    print('Upseller PO create: NÃO MAPEADO (só procure/list). Sem UI.')
    print('Odoo OP create (não enviado):')
    for p in itens:
        print(json.dumps({
            'model': 'mrp.production',
            'vals': {
                'product_qty': p['qtd'],
                'origin': f"PCP-hoje {p['sku']}",
                'sku': p['sku'],
            },
            'nota': 'product_id/bom_id resolvidos no apply, depois do OK',
        }, ensure_ascii=False))
    print('Alfred: não cobra até existir commonNo do PO + name da OP.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
