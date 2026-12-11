#!/usr/bin/env python3
"""Par PO Upseller (Versal) + OP Odoo para o recorte do dia.

Default: dry-run (só imprime plano). --apply executa POST Upseller e create mrp.production no Odoo.
Idempotente pelo fingerprint (sku_id, qty) do recorte: reusa PO/OP já abertos.
Sem token no git; sem purchase.order no Odoo.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import xmlrpc.client

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from pcp_engine.config import ROOT as PCP_ROOT  # noqa: E402
from pcp_engine.config import load_toml
from pcp_engine.online import upseller as ups  # noqa: E402

CFG_PATH = os.path.join(PCP_ROOT, 'config', 'pcp-versal.toml')
RECORTE_PATH = os.path.join(PCP_ROOT, 'config', 'recorte_producao.json')


def carregar_recorte(path):
    return json.load(open(path, encoding='utf-8'))


def resolver_sku_ids(recorte, wsku_por_sku, *, dry_run=False):
    linhas = []
    for raw in recorte['linhas']:
        sku = raw['sku_upseller']
        sid = raw.get('sku_id')
        if not sid:
            row = wsku_por_sku.get(sku)
            if row:
                sid = row.get('sku_id')
        if not sid and dry_run:
            sid = f'PENDENTE:{sku}'
        if not sid:
            raise SystemExit(f'Erro: sku_id ausente para {sku} (passe no recorte ou rode com sessão Upseller)')
        linhas.append(
            dict(
                sku=sku,
                sku_id=str(sid),
                qty=int(raw['qty']),
                odoo_product_id=int(raw['odoo_product_id']),
                sku_odoo=raw.get('sku_odoo') or sku,
            )
        )
    return linhas


def odoo_kw():
    url = (os.environ.get('ODOO_URL') or '').rstrip('/')
    db = os.environ.get('ODOO_DB')
    user = os.environ.get('ODOO_USER')
    pw = os.environ.get('ODOO_PASSWORD')
    if not all([url, db, user, pw]):
        return None, 'Odoo: falta ODOO_URL/DB/USER/PASSWORD'
    common = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common', allow_none=True)
    uid = common.authenticate(db, user, pw, {})
    if not uid:
        return None, 'Odoo: authenticate recusou'
    models = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)

    def kw(model, method, *args, **kwargs):
        return models.execute_kw(db, uid, pw, model, method, list(args), kwargs)

    return kw, None


def op_idempotente(kw, recorte_id, linha):
    tag = f'PCP-{recorte_id} {linha["sku_odoo"]}'
    dom = [
        ['state', 'not in', ['done', 'cancel']],
        ['product_id', '=', linha['odoo_product_id']],
        ['product_qty', '=', float(linha['qty'])],
        ['origin', 'ilike', recorte_id],
    ]
    ids = kw('mrp.production', 'search', dom, limit=1)
    if not ids:
        return None
    name = kw('mrp.production', 'read', ids, fields=['name'])[0]['name']
    return dict(id=ids[0], name=name, origin=tag)


def criar_op(kw, recorte_id, linha, po_ref):
    exist = op_idempotente(kw, recorte_id, linha)
    if exist:
        return exist, False
    prod = kw('product.product', 'read', [linha['odoo_product_id']], fields=['product_tmpl_id', 'default_code'])[0]
    tmpl = prod['product_tmpl_id'][0]
    bom_ids = kw('mrp.bom', 'search', [['product_tmpl_id', '=', tmpl]], limit=1)
    origin = f'PCP-{recorte_id} PO={po_ref} {linha["sku_odoo"]} qty={linha["qty"]}'
    vals = dict(product_id=linha['odoo_product_id'], product_qty=float(linha['qty']), origin=origin)
    if bom_ids:
        vals['bom_id'] = bom_ids[0]
    oid = kw('mrp.production', 'create', [vals])
    name = kw('mrp.production', 'read', [oid], fields=['name'])[0]['name']
    return dict(id=oid, name=name, origin=origin), True


def extrair_po_criado(resposta):
    d = resposta.get('data')
    if isinstance(d, dict):
        return str(d.get('commonNo') or d.get('orderNo') or d.get('idStr') or d.get('id') or '?')
    return '?'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--recorte', default=RECORTE_PATH)
    ap.add_argument('--apply', action='store_true', help='executa escrita Upseller + Odoo')
    args = ap.parse_args()
    cfg = load_toml(CFG_PATH)
    recorte = carregar_recorte(args.recorte)
    recorte_id = recorte['id']
    supplier_id = recorte.get('supplier_id') or cfg['online']['upseller']['procure']['supplier_versal_id']
    warehouse_id = recorte.get('warehouse_id') or cfg['online']['upseller']['procure']['warehouse_id']

    wsku = {}
    cli = None
    pos = []
    if args.apply:
        cli = ups.Upseller(cfg)
        wsku = {r['sku']: r for r in cli.warehouse_skus()}
        for st in ('in_transit', 'partial_received'):
            pos.extend(cli.procure_list(st))
    linhas = resolver_sku_ids(recorte, wsku, dry_run=not args.apply)
    fp_sku = ups.fingerprint_procure_linhas(linhas, chave='sku')
    po_exist = ups.encontrar_po_idempotente(pos, linhas, supplier_id=supplier_id) if pos else None
    plano = dict(
        recorte_id=recorte_id,
        dry_run=not args.apply,
        fingerprint_sku=list(fp_sku),
        supplier_id=supplier_id,
        warehouse_id=warehouse_id,
        linhas=[{k: v for k, v in ln.items() if k != 'sku_odoo'} for ln in linhas],
        po_existente=dict(po=po_exist['po'], id=po_exist['id']) if po_exist else None,
        upseller_add_body=ups.build_add_procure_body(supplier_id, warehouse_id, linhas),
    )
    print(json.dumps(plano, ensure_ascii=False, indent=2))

    if not args.apply:
        print('dry-run: nenhum POST de escrita. Use --apply para criar PO/OP.')
        return 0

    po_ref = po_exist['po'] if po_exist else None
    if po_exist:
        print(f'idempotente: PO Upseller já existe {po_exist["po"]} id={po_exist["id"]}')
    else:
        if cli is None:
            cli = ups.Upseller(cfg)
        try:
            j = cli.add_procure(supplier_id, warehouse_id, linhas)
            po_ref = extrair_po_criado(j)
            print(f'Upseller add-procure OK → PO {po_ref}')
        except ups.ProcureWriteError as e:
            print('Upseller add-procure FALHOU (documente este body no PR):')
            print(json.dumps(e.body, ensure_ascii=False, indent=2))
            print('resposta:', json.dumps(e.resposta, ensure_ascii=False)[:500])
            return 12

    kw, err = odoo_kw()
    if err:
        print(err)
        return 2
    resultados = []
    for ln in linhas:
        op, criou = criar_op(kw, recorte_id, ln, po_ref or '?')
        resultados.append(dict(sku=ln['sku'], op=op['name'], id=op['id'], criou=criou))
    print(json.dumps(dict(po_upseller=po_ref, ops=resultados), ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
