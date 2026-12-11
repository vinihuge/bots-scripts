#!/usr/bin/env python3
"""MP Necessidade — entregável #5 do PCP.

Calcula quais matérias-primas estão abaixo de 20 dias de estoque,
baseado nas OPs abertas (mrp.production) e explosão da BOM.

Saída: JSON para stdout + inputs/mp_necessidade_YYYYMMDD_HHMMSS.json

READ ONLY — sem escritas no Odoo.
"""

from __future__ import annotations

import json
import os
import sys
import xmlrpc.client
from datetime import datetime
from pathlib import Path

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

try:
    from pcp_engine.config import load_toml
    CFG_PATH = os.path.join(ROOT, 'config', 'pcp-versal.toml')
    _cfg = load_toml(CFG_PATH)
    MIN_DIAS = _cfg.get('materia_prima', {}).get('min_dias', 20)
except Exception:
    MIN_DIAS = 20


# ---------------------------------------------------------------------------
# Odoo helpers
# ---------------------------------------------------------------------------

def odoo_connect():
    """Returns (kw_fn, error_str). kw_fn(model, method, *args, **kwargs) -> result."""
    url = (os.environ.get('ODOO_URL') or '').rstrip('/')
    db = os.environ.get('ODOO_DB')
    user = os.environ.get('ODOO_USER')
    pw = os.environ.get('ODOO_PASSWORD')
    if not all([url, db, user, pw]):
        return None, 'Odoo: falta ODOO_URL/DB/USER/PASSWORD no ambiente'
    try:
        common = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common', allow_none=True)
        uid = common.authenticate(db, user, pw, {})
    except Exception as e:
        return None, f'Odoo: falha ao conectar ({e})'
    if not uid:
        return None, 'Odoo: authenticate recusou (credenciais inválidas?)'
    models = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)

    def kw(model, method, *args, **kwargs):
        return models.execute_kw(db, uid, pw, model, method, list(args), kwargs)

    return kw, None


# ---------------------------------------------------------------------------
# Data fetching
# ---------------------------------------------------------------------------

def get_open_ops(kw):
    """Returns list of open mrp.production records."""
    domain = [['state', 'in', ['confirmed', 'progress']]]
    fields = ['id', 'name', 'product_id', 'product_qty', 'bom_id', 'state']
    ops = kw('mrp.production', 'search_read', domain, fields=fields, limit=0)
    return ops or []


def get_bom_for_product(kw, product_tmpl_id):
    """Returns the first active BOM for a product template, or None."""
    domain = [['product_tmpl_id', '=', product_tmpl_id], ['active', '=', True]]
    fields = ['id', 'product_qty', 'product_tmpl_id', 'product_id']
    boms = kw('mrp.bom', 'search_read', domain, fields=fields, limit=1)
    return boms[0] if boms else None


def get_bom_lines(kw, bom_id):
    """Returns list of mrp.bom.line for given bom_id."""
    domain = [['bom_id', '=', bom_id]]
    fields = ['product_id', 'product_qty', 'product_uom_id']
    lines = kw('mrp.bom.line', 'search_read', domain, fields=fields, limit=0)
    return lines or []


def get_product_info(kw, product_ids):
    """Returns dict product_id -> {default_code, name, product_tmpl_id}."""
    if not product_ids:
        return {}
    records = kw('product.product', 'read', list(product_ids),
                 fields=['id', 'default_code', 'name', 'product_tmpl_id'])
    return {r['id']: r for r in records}


def get_stock_quant(kw, product_ids):
    """Returns dict product_id -> total on-hand qty in internal locations."""
    if not product_ids:
        return {}
    domain = [
        ['product_id', 'in', list(product_ids)],
        ['location_id.usage', '=', 'internal'],
    ]
    fields = ['product_id', 'quantity']
    quants = kw('stock.quant', 'search_read', domain, fields=fields, limit=0)
    result = {}
    for q in (quants or []):
        pid = q['product_id'][0]
        result[pid] = result.get(pid, 0.0) + (q['quantity'] or 0.0)
    return result


def get_open_po_lines(kw, product_ids):
    """Returns dict product_id -> total qty_remaining in open supplier POs."""
    if not product_ids:
        return {}
    domain = [
        ['product_id', 'in', list(product_ids)],
        ['order_id.state', 'in', ['purchase', 'draft']],
    ]
    fields = ['product_id', 'product_qty', 'qty_received']
    lines = kw('purchase.order.line', 'search_read', domain, fields=fields, limit=0)
    result = {}
    for ln in (lines or []):
        pid = ln['product_id'][0]
        remaining = max(0.0, (ln['product_qty'] or 0.0) - (ln['qty_received'] or 0.0))
        result[pid] = result.get(pid, 0.0) + remaining
    return result


def get_avg_daily_consumption(kw, product_ids, days=30):
    """
    Estimates avg daily consumption from stock.move (done outgoing) in last N days.
    Returns dict product_id -> avg_daily_qty.
    """
    if not product_ids:
        return {}
    from datetime import timedelta
    since = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d %H:%M:%S')
    domain = [
        ['product_id', 'in', list(product_ids)],
        ['state', '=', 'done'],
        ['date', '>=', since],
        ['location_dest_id.usage', '=', 'production'],  # consumed in production
    ]
    fields = ['product_id', 'product_uom_qty']
    moves = kw('stock.move', 'search_read', domain, fields=fields, limit=0)
    totals = {}
    for m in (moves or []):
        pid = m['product_id'][0]
        totals[pid] = totals.get(pid, 0.0) + (m['product_uom_qty'] or 0.0)
    return {pid: total / days for pid, total in totals.items()}


# ---------------------------------------------------------------------------
# BOM explosion
# ---------------------------------------------------------------------------

def explode_ops(kw, ops):
    """
    For each open OP, explode BOM and accumulate component consumption.
    Returns dict: component_product_id -> total_qty_needed
    """
    consumption = {}  # product_id -> qty

    # Gather all product_ids to fetch product_tmpl_id in bulk
    op_product_ids = list({op['product_id'][0] for op in ops})
    prod_info = get_product_info(kw, op_product_ids)

    # Cache BOMs by template to avoid repeated queries
    bom_cache = {}   # tmpl_id -> bom record or None
    bom_lines_cache = {}  # bom_id -> list of lines

    for op in ops:
        pid = op['product_id'][0]
        op_qty = op.get('product_qty') or 1.0
        prod = prod_info.get(pid)
        if not prod:
            continue

        tmpl_id = prod['product_tmpl_id'][0] if isinstance(prod['product_tmpl_id'], list) else prod['product_tmpl_id']

        # Prefer bom_id from OP itself
        if op.get('bom_id') and op['bom_id']:
            bom_id = op['bom_id'][0] if isinstance(op['bom_id'], list) else op['bom_id']
            if bom_id not in bom_lines_cache:
                # Fetch bom qty too
                boms = kw('mrp.bom', 'read', [bom_id], fields=['id', 'product_qty'])
                bom_cache[tmpl_id] = boms[0] if boms else None
                bom_lines_cache[bom_id] = get_bom_lines(kw, bom_id)
            bom = bom_cache.get(tmpl_id) or {'product_qty': 1.0}
            lines = bom_lines_cache.get(bom_id, [])
        else:
            if tmpl_id not in bom_cache:
                bom = get_bom_for_product(kw, tmpl_id)
                bom_cache[tmpl_id] = bom
                if bom:
                    bom_lines_cache[bom['id']] = get_bom_lines(kw, bom['id'])
            bom = bom_cache.get(tmpl_id)
            if not bom:
                continue
            lines = bom_lines_cache.get(bom['id'], [])

        bom_qty = (bom.get('product_qty') or 1.0)
        ratio = op_qty / bom_qty

        for line in lines:
            comp_id = line['product_id'][0]
            comp_qty = (line['product_qty'] or 0.0) * ratio
            consumption[comp_id] = consumption.get(comp_id, 0.0) + comp_qty

    return consumption


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    # Load .env if running standalone (profile loads it on proper invocation)
    env_path = os.path.join(os.path.dirname(ROOT), '.env')
    if os.path.exists(env_path):
        for line in open(env_path):
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, _, v = line.partition('=')
                os.environ.setdefault(k.strip(), v.strip())

    kw, err = odoo_connect()
    if err:
        print(f'ERRO: {err}', file=sys.stderr)
        # Still output valid empty JSON
        result = {
            'gerado_em': datetime.now().isoformat(),
            'min_dias': MIN_DIAS,
            'erro': err,
            'materias_primas': [],
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1

    # 1. Get open OPs
    ops = get_open_ops(kw)
    print(f'OPs abertas encontradas: {len(ops)}', file=sys.stderr)

    # 2. Explode BOMs → consumption per MP
    consumption = {}
    if ops:
        consumption = explode_ops(kw, ops)

    print(f'Componentes únicos consumidos pelas OPs: {len(consumption)}', file=sys.stderr)

    if not consumption:
        result = {
            'gerado_em': datetime.now().isoformat(),
            'min_dias': MIN_DIAS,
            'materias_primas': [],
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        _save_output(result)
        return 0

    comp_ids = set(consumption.keys())

    # 3. Get product info for all MPs
    prod_info = get_product_info(kw, comp_ids)

    # 4. Get current stock from stock.quant (internal locations)
    stock = get_stock_quant(kw, comp_ids)

    # 5. Get open supplier POs
    open_po = get_open_po_lines(kw, comp_ids)

    # 6. Get average daily consumption from production moves (last 30 days)
    avg_daily = get_avg_daily_consumption(kw, comp_ids, days=30)

    # 7. Build output
    materias_primas = []
    for comp_id, consumo_ops in consumption.items():
        prod = prod_info.get(comp_id, {})
        default_code = prod.get('default_code') or str(comp_id)
        nome = prod.get('name') or ''
        estoque = stock.get(comp_id, 0.0)
        pos_qty = open_po.get(comp_id, 0.0)
        consumo_diario = avg_daily.get(comp_id)

        if consumo_diario and consumo_diario > 0:
            cobertura_dias = round(estoque / consumo_diario, 1)
            meta_qty = MIN_DIAS * consumo_diario
            gap = max(0.0, meta_qty - estoque - pos_qty)
            gap = round(gap, 2)
        else:
            # Estimate from OP history: use consumo_ops as 30-day proxy
            estimated_daily = consumo_ops / 30.0 if consumo_ops > 0 else None
            if estimated_daily and estimated_daily > 0:
                cobertura_dias = round(estoque / estimated_daily, 1)
                meta_qty = MIN_DIAS * estimated_daily
                gap = max(0.0, meta_qty - estoque - pos_qty)
                gap = round(gap, 2)
                consumo_diario = round(estimated_daily, 2)
            else:
                cobertura_dias = None
                gap = 0.0
                consumo_diario = 0.0

        status = 'ok'
        if cobertura_dias is not None and cobertura_dias < MIN_DIAS:
            status = 'furo'
        elif cobertura_dias is None:
            status = 'sem_dados'

        materias_primas.append({
            'mp': default_code,
            'nome': nome,
            'estoque': round(estoque, 2),
            'consumo_ops': round(consumo_ops, 2),
            'consumo_diario': round(consumo_diario, 2) if consumo_diario else 0.0,
            'cobertura_dias': cobertura_dias,
            'pos_abertos_qty': round(pos_qty, 2),
            'gap': gap,
            'status': status,
        })

    # Sort by cobertura_dias asc (None last)
    materias_primas.sort(
        key=lambda x: (x['cobertura_dias'] is None, x['cobertura_dias'] if x['cobertura_dias'] is not None else 0)
    )

    result = {
        'gerado_em': datetime.now().isoformat(),
        'min_dias': MIN_DIAS,
        'materias_primas': materias_primas,
    }

    output_json = json.dumps(result, ensure_ascii=False, indent=2)
    print(output_json)
    _save_output(result)
    return 0


def _save_output(result):
    """Save result to inputs/mp_necessidade_YYYYMMDD_HHMMSS.json"""
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    out_dir = Path(ROOT) / 'inputs'
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f'mp_necessidade_{ts}.json'
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f'Salvo em: {out_path}', file=sys.stderr)


if __name__ == '__main__':
    sys.exit(main())
