#!/usr/bin/env python3
"""Lista viva de documentos abertos — entregável #3 PCP.

READ-ONLY. Sem POST de escrita. Sem impressão de credenciais.

Saídas:
  - stdout: JSON completo
  - inputs/lista_documentos_YYYYMMDD_HHMMSS.json

Uso: ./lista-documentos.sh
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import xmlrpc.client

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pcp_engine.config import ROOT, load_toml   # noqa: E402
from pcp_engine.online import upseller as ups   # noqa: E402

BRT = dt.timezone(dt.timedelta(hours=-3))
CFG_PATH = os.path.join(ROOT, 'config', 'pcp-versal.toml')
INPUTS_DIR = os.path.join(ROOT, 'inputs')
SUPPLIER_VERSAL_ID = '2734'
IN_DAYS = 30   # janela INs avulsos


# ---------------------------------------------------------------------------
# Odoo helpers
# ---------------------------------------------------------------------------

def _odoo_connect():
    url = (os.environ.get('ODOO_URL') or '').rstrip('/')
    db  = os.environ.get('ODOO_DB')
    user = os.environ.get('ODOO_USER')
    pw  = os.environ.get('ODOO_PASSWORD')
    if not all([url, db, user, pw]):
        return None, None, None, 'Odoo: ODOO_URL/DB/USER/PASSWORD ausentes no env'
    common = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/common', allow_none=True)
    uid = common.authenticate(db, user, pw, {})
    if not uid:
        return None, None, None, 'Odoo: authenticate recusou (credenciais incorretas)'
    models = xmlrpc.client.ServerProxy(f'{url}/xmlrpc/2/object', allow_none=True)

    def kw(model, method, *args, **kwargs):
        return models.execute_kw(db, uid, pw, model, method, list(args), kwargs)

    return kw, db, pw, None


def ler_ops_odoo():
    """Retorna lista de OPs abertas (confirmed/progress/to_close)."""
    kw, _db, _pw, err = _odoo_connect()
    if err:
        return [], err

    estados = ['confirmed', 'progress', 'to_close']
    mos = kw(
        'mrp.production', 'search_read',
        [['state', 'in', estados]],
        fields=['name', 'product_id', 'product_qty', 'qty_produced',
                'state', 'origin', 'date_start', 'date_deadline'],
    )

    # Resolve product_id → default_code
    pids = list({m['product_id'][0] for m in mos if m.get('product_id')})
    prods = {}
    if pids:
        for p in kw('product.product', 'read', pids,
                    fields=['id', 'default_code']):
            prods[p['id']] = p.get('default_code') or ''

    ops = []
    for m in mos:
        pid = (m.get('product_id') or [None])[0]
        sku = prods.get(pid, '')
        qty = float(m.get('product_qty') or 0)
        data_raw = m.get('date_start') or m.get('date_deadline')
        if data_raw and hasattr(data_raw, 'strftime'):
            data_str = data_raw.strftime('%Y-%m-%d')
        elif isinstance(data_raw, str):
            data_str = data_raw[:10]
        else:
            data_str = None
        ops.append(dict(
            name=m['name'],
            sku=sku,
            qty=qty,
            state=m['state'],
            data_prevista=data_str,
            origin=m.get('origin') or '',
        ))
    return ops, None


# ---------------------------------------------------------------------------
# Upseller helpers
# ---------------------------------------------------------------------------

def ler_pos_upseller(cfg, versal_id=SUPPLIER_VERSAL_ID):
    """Lê POs in_transit + partial_received. Filtra pelo supplier Versal."""
    u = ups.Upseller(cfg, log=lambda _: None)
    todos = []
    for status in ('in_transit', 'partial_received'):
        try:
            rows = u.procure_list(status)
            for r in rows:
                r['status_lido'] = status
            todos.extend(rows)
        except Exception as e:
            # Não aborta; sinaliza no resultado
            todos.append({'_erro': str(e), 'status_lido': status})
    return todos


def ler_ins_recentes(cfg, dias=IN_DAYS):
    """IN concluídos dos últimos N dias."""
    u = ups.Upseller(cfg, log=lambda _: None)
    # max_pag=5 cobre ~500 registros; ajuste se necessário
    try:
        return u.inout_in_list(status=1, max_pag=5), None
    except Exception as e:
        return [], str(e)


# ---------------------------------------------------------------------------
# Cross-references
# ---------------------------------------------------------------------------

def _po_tem_op(po, ops_odoo):
    """True se existe OP com origin contendo 'PCP-' e sku batendo com alguma linha do PO."""
    skus_po = {ln['sku'] for ln in (po.get('linhas') or []) if ln.get('sku')}
    for op in ops_odoo:
        origin = op.get('origin') or ''
        if 'PCP-' not in origin.upper():
            continue
        if op.get('sku') and op['sku'] in skus_po:
            return True
    return False


def _in_tem_po_ref(entrada):
    """True se a entrada IN tem po_ref preenchido."""
    ref = (entrada.get('po_ref') or '').strip()
    return bool(ref)


def _corte_30d(ins, agora):
    """Filtra INs dos últimos 30 dias."""
    limite = agora - dt.timedelta(days=IN_DAYS)
    out = []
    for i in ins:
        d = i.get('datetime')
        if d:
            try:
                ts = dt.datetime.fromisoformat(d.replace(' ', 'T'))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=BRT)
                limite_tz = limite if limite.tzinfo else limite.replace(tzinfo=BRT)
                if ts >= limite_tz:
                    out.append(i)
                # Else: too old — skip
                continue   # já tratado (dentro ou fora da janela), não cai no fallback
            except ValueError:
                pass
        # sem data ou parse falhou: inclui para segurança
        out.append(i)
    return out


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    agora = dt.datetime.now(BRT)
    ts_str = agora.strftime('%Y%m%d_%H%M%S')
    gerado_em = agora.isoformat(timespec='seconds')

    cfg = load_toml(CFG_PATH)
    versal_id = (
        cfg.get('online', {})
           .get('upseller', {})
           .get('procure', {})
           .get('supplier_versal_id', SUPPLIER_VERSAL_ID)
    )

    # 1. OPs Odoo
    print('[lista_documentos] Lendo Odoo mrp.production…', file=sys.stderr)
    ops_odoo, ops_err = ler_ops_odoo()
    if ops_err:
        print(f'[lista_documentos] AVISO Odoo: {ops_err}', file=sys.stderr)

    # 2. POs Upseller
    print('[lista_documentos] Lendo Upseller POs (in_transit + partial_received)…', file=sys.stderr)
    pos_raw = ler_pos_upseller(cfg, versal_id)

    # 3. INs recentes
    print('[lista_documentos] Lendo Upseller INs (últimos 30 d)…', file=sys.stderr)
    ins_raw, ins_err = ler_ins_recentes(cfg)
    if ins_err:
        print(f'[lista_documentos] AVISO INs: {ins_err}', file=sys.stderr)

    # --- Montar pos_upseller ---
    pos_upseller = []
    for po in pos_raw:
        if '_erro' in po:
            # propagate error entry
            pos_upseller.append({'_erro': po['_erro'], 'status_lido': po.get('status_lido')})
            continue

        # Detecta se é Versal
        sup_id = str(po.get('supplier_id') or '')
        sup_nome = (po.get('supplier') or '').lower()
        is_versal = (sup_id == str(versal_id)) or ('versal' in sup_nome)

        sem_op = False
        if is_versal:
            sem_op = not _po_tem_op(po, ops_odoo)

        entry = dict(
            po=po.get('po'),
            id=po.get('id'),
            supplier=po.get('supplier'),
            supplier_id=sup_id,
            warehouse=po.get('warehouse'),
            status=po.get('status_lido'),
            linhas=[
                dict(
                    sku=ln.get('sku'),
                    sku_id=ln.get('sku_id'),
                    qty=ln.get('qty'),
                    received=ln.get('received'),
                    restante=ln.get('restante'),
                )
                for ln in (po.get('linhas') or [])
            ],
        )
        if is_versal:
            entry['sem_op'] = sem_op
        pos_upseller.append(entry)

    # --- Montar ops_odoo ---
    ops_saida = []
    for op in ops_odoo:
        ops_saida.append(dict(
            name=op['name'],
            sku=op['sku'],
            qty=op['qty'],
            state=op['state'],
            data_prevista=op['data_prevista'],
            origin=op['origin'],
        ))

    # --- Montar entradas_avulsas ---
    ins_30d = _corte_30d(ins_raw, agora)
    entradas_avulsas = []
    for i in ins_30d:
        if not _in_tem_po_ref(i):
            entradas_avulsas.append(dict(
                no=i.get('no'),
                datetime=i.get('datetime'),
                po_ref=i.get('po_ref') or None,
                items=i.get('items'),
            ))

    # --- Resultado ---
    resultado = dict(
        gerado_em=gerado_em,
        avisos=[e for e in [
            f'Odoo: {ops_err}' if ops_err else None,
            f'INs: {ins_err}' if ins_err else None,
        ] if e],
        resumo=dict(
            pos_upseller_total=len([p for p in pos_upseller if '_erro' not in p]),
            pos_versal_sem_op=sum(
                1 for p in pos_upseller
                if p.get('sem_op') is True
            ),
            ops_odoo_total=len(ops_saida),
            ins_30d_total=len(ins_30d),
            entradas_avulsas_total=len(entradas_avulsas),
        ),
        pos_upseller=pos_upseller,
        ops_odoo=ops_saida,
        entradas_avulsas=entradas_avulsas,
    )

    # --- Salvar ---
    os.makedirs(INPUTS_DIR, exist_ok=True)
    fname = os.path.join(INPUTS_DIR, f'lista_documentos_{ts_str}.json')
    with open(fname, 'w', encoding='utf-8') as f:
        json.dump(resultado, f, ensure_ascii=False, indent=2)
    print(f'[lista_documentos] Salvo em: {fname}', file=sys.stderr)

    # --- stdout ---
    print(json.dumps(resultado, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
