#!/usr/bin/env python3
"""Diagnóstico: cobertura Full >60d por loja×SKU (somente leitura).

Não envia, não grava RDS, não altera preço/ads. Uso: ./analise-cobertura-full.sh [--sem-rds]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pcp_engine import cobertura_full as CF  # noqa: E402
from pcp_engine import envio_full as EF  # noqa: E402
from pcp_engine.config import ROOT, load_toml  # noqa: E402
from pcp_engine.errors import ApiError  # noqa: E402
from pcp_engine.online import classificar as C  # noqa: E402
from pcp_engine.online import rds_envio_full  # noqa: E402
from pcp_engine.online import wtw as W  # noqa: E402
from pcp_engine.pdf_cobertura_full import gerar_pdf  # noqa: E402

BRT = dt.timezone(dt.timedelta(hours=-3))
CFG_PATH = os.path.join(ROOT, 'config', 'pcp-versal.toml')


def log(msg):
    print(msg, flush=True)


def _float(s):
    if s is None or s == '':
        return 0.0
    return float(str(s).replace(',', '.'))


def _fba_feed(cob_fba, conta, cfg, loja_rotulo, reserva_map):
    rows = []
    for r in cob_fba:
        if r.get('conta') != conta:
            continue
        sku = r.get('sku_fba') or ''
        if not EF.chave_sku(sku, cfg) and not EF.chave_sku(r.get('upseller_sku'), cfg):
            continue
        disp = _float(r.get('fba_disponivel_steps'))
        ac = _float(r.get('fba_a_caminho_steps'))
        res = float(reserva_map.get(sku, 0))
        vd = _float(r.get('venda_fba_30d_steps')) / 30.0
        anuncio = r.get('asin') or sku
        rows.append(CF.montar_linha(loja_rotulo, sku, anuncio, disp, ac, res, vd))
    return rows


def _shopee_feed(estoque_rows, shp_v_mid, loja_rotulo, cfg, reserva_map):
    rows = []
    seen_sku = set()
    for r in estoque_rows:
        sku = r.get('model_sku') or r.get('item_sku') or ''
        if not EF.chave_sku(sku, cfg):
            continue
        kit, _ = C.kit_of(sku, r.get('model_name'), '')
        mid = int(r.get('model_id') or 0)
        vend_packs = int(shp_v_mid.get(mid, 0))
        vd = (vend_packs * kit) / 30.0
        disp = int(r.get('shopee_stock') or 0) * kit
        res = float(reserva_map.get(sku, 0))
        anuncio = r.get('item_sku') or sku
        rows.append(CF.montar_linha(loja_rotulo, sku, anuncio, disp, 0, res, vd))
        seen_sku.add(sku)
    for sku, q in reserva_map.items():
        if sku in seen_sku or not EF.chave_sku(sku, cfg):
            continue
        rows.append(CF.montar_linha(loja_rotulo, sku, sku, 0, 0, q, 0))
    return rows


def _ml_feed(loja_ml, nick, loja_rotulo, cfg, reserva_map):
    rows = []
    sales = {(s['sku'], s.get('item_id')): int(s.get('q30') or 0) for s in (loja_ml or {}).get('sales') or []}
    seen = set()
    for i in (loja_ml or {}).get('inv') or []:
        sku = i.get('seller_sku') or ''
        if not EF.chave_sku(sku, cfg):
            continue
        kit, _ = C.kit_of(sku, '', '')
        stock = int(i.get('available_quantity') or 0) * kit
        vend = 0
        for (s, _iid), q in sales.items():
            if s == sku:
                vend += q * kit
        vd = vend / 30.0
        res = float(reserva_map.get(sku, 0))
        anuncio = str(i.get('item_id') or sku)
        rows.append(CF.montar_linha(loja_rotulo, sku, anuncio, stock, 0, res, vd))
        seen.add(sku)
    for sku, q in reserva_map.items():
        if sku in seen or not EF.chave_sku(sku, cfg):
            continue
        rows.append(CF.montar_linha(loja_rotulo, sku, sku, 0, 0, q, 0))
    return rows


def coletar_wtw(cfg, log=log):
    wcli = W.Wtw(cfg, log=log)
    t = dt.datetime.now(BRT)
    D = t.date()
    utc = lambda d: dt.datetime(d.year, d.month, d.day, tzinfo=BRT).astimezone(dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
    w = cfg['online']['wtw']
    fim_fba = D + dt.timedelta(days=int(w.get('janela_fba_ate_dia', 0)))
    fim_v = D + dt.timedelta(days=int(w.get('janela_vendas_ate_dia', -1)))
    ini_fba, ini_v = fim_fba - dt.timedelta(days=29), fim_v - dt.timedelta(days=29)
    q_desde, q_ate = utc(min(ini_fba, ini_v) - dt.timedelta(days=1)), utc(D + dt.timedelta(days=1))
    ml_desde = (t - dt.timedelta(hours=int(w.get('ml_q30_horas', 720)))).astimezone(dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
    inv, v30 = {}, {}
    shp_por_conta = {}
    shp_v_mid_por_conta = {}
    ml = {}
    lojas_ml = {v: k for k, v in cfg['ml_full']['lojas'].items()}
    ok_status = set(w.get('shopee_status_anuncio', ['NORMAL']))
    _sfin = W.SHOPEE_IN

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
            rows = [
                dict(
                    item_id=int(r['item_id']),
                    model_id=int(r['model_id']),
                    item_sku=r['item_sku'] or '',
                    model_sku=r['model_sku'] or '',
                    model_name=r['model_name'] or '',
                    shopee_stock=int(r['shopee_stock'] or 0),
                )
                for r in e
                if r['item_status'] in ok_status
                and 'STEP' in ((r['item_sku'] or '') + (r['model_sku'] or '')).upper()
            ]
            shp_por_conta[conta] = rows
            mid_map = {}
            for rv in vs:
                if (
                    rv.get('shipping_carrier') == 'Full'
                    and rv.get('order_status') in _sfin
                    and ini_v.isoformat() <= W.dia_brt(rv['create_time']) <= fim_v.isoformat()
                ):
                    mid = int(rv['model_id'] or 0)
                    mid_map[mid] = mid_map.get(mid, 0) + int(rv['quantity_purchased'] or 0)
            shp_v_mid_por_conta[conta] = mid_map
            log(f'  WTW shopee/{conta}: {len(rows)} var, {len(mid_map)} model_ids Full c/ venda')
        elif mk == 'mercadolibre':
            e = wcli.run(mk, 'estoque_full', conn)
            vs = wcli.run(mk, 'vendas', conn, desde_utc=q_desde, ate_utc=q_ate)
            nick = loja.get('loja') or lojas_ml.get(conta) or conta
            ml[conta] = W.ml_loja(vs, e, ml_desde, w.get('ml_q30_inclui_cancelados', True))
            log(f'  WTW ml/{conta}: {len(e)} full')

    for conta, envk in CF.FBS_CONN_ENV.items():
        if conta in shp_por_conta:
            continue
        conn = os.environ.get(envk)
        if not conn:
            log(f'  WTW shopee/{conta}: pulado (sem {envk})')
            continue
        e = wcli.run('shopee', 'estoque', conn)
        vs = wcli.run('shopee', 'vendas', conn, desde_utc=q_desde, ate_utc=q_ate)
        rows = [
            dict(
                item_id=int(r['item_id']),
                model_id=int(r['model_id']),
                item_sku=r['item_sku'] or '',
                model_sku=r['model_sku'] or '',
                model_name=r['model_name'] or '',
                shopee_stock=int(r['shopee_stock'] or 0),
            )
            for r in e
            if r['item_status'] in ok_status
            and 'STEP' in ((r['item_sku'] or '') + (r['model_sku'] or '')).upper()
        ]
        shp_por_conta[conta] = rows
        mid_map = {}
        for rv in vs:
            if (
                rv.get('shipping_carrier') == 'Full'
                and rv.get('order_status') in _sfin
                and ini_v.isoformat() <= W.dia_brt(rv['create_time']) <= fim_v.isoformat()
            ):
                mid = int(rv['model_id'] or 0)
                mid_map[mid] = mid_map.get(mid, 0) + int(rv['quantity_purchased'] or 0)
        shp_v_mid_por_conta[conta] = mid_map
        log(f'  WTW shopee/{conta} (env): {len(rows)} var')

    catp = os.path.join(ROOT, 'config', 'anuncios_fba.csv')
    cat = list(csv.DictReader(open(catp, encoding='utf-8-sig'), delimiter=';'))
    cob_fba, avisos_wtw = W.cobertura(cat, inv, v30, cfg)
    return dict(cob_fba=cob_fba, shp_por_conta=shp_por_conta, shp_v_mid_por_conta=shp_v_mid_por_conta, ml=ml, avisos_wtw=avisos_wtw)


def montar_analise(cfg, feeds, registros_rds):
    por_loja = {}
    avisos = list(feeds.get('avisos_wtw') or [])
    for rotulo, tipo, conta in CF.LOJAS:
        reserva_map = CF.reserva_por_loja_sku(registros_rds, rotulo)
        if tipo == 'fba':
            linhas = _fba_feed(feeds['cob_fba'], conta, cfg, rotulo, reserva_map)
        elif tipo == 'fbs':
            linhas = _shopee_feed(
                feeds['shp_por_conta'].get(conta, []),
                feeds['shp_v_mid_por_conta'].get(conta, {}),
                rotulo,
                cfg,
                reserva_map,
            )
        else:
            linhas = _ml_feed(feeds['ml'].get(conta), conta, rotulo, cfg, reserva_map)
        linhas = CF.ordenar_linhas(linhas)
        por_loja[rotulo] = linhas
        avisos.extend(CF.avisos_envio_excesso(rotulo, linhas))
    return por_loja, avisos


def main():
    ap = argparse.ArgumentParser(description='Cobertura Full >60d (diagnóstico)')
    ap.add_argument('--sem-rds', action='store_true', help='não consulta GET /pcp/envio-full')
    ap.add_argument('--sem-pdf', action='store_true', help='só gera analise.json + HTML')
    args = ap.parse_args()
    cfg = load_toml(CFG_PATH)
    agora = dt.datetime.now(BRT).replace(microsecond=0)
    dest = os.path.join(ROOT, 'runs', f'cobertura-full-{agora:%Y%m%d-%H%M}')
    os.makedirs(dest, exist_ok=True)
    log(f'cobertura Full {agora.isoformat()} -> {dest}')

    registros_rds = []
    avisos = []
    if not args.sem_rds:
        try:
            registros_rds = rds_envio_full.listar(cfg, log=log)
            log(f'  RDS envio-full: {len(registros_rds)} registros')
        except ApiError as e:
            avisos.append(f'RDS GET envio-full falhou: {e}')
            log(f'  aviso: {avisos[-1]} (reserva=0)')
        except Exception as e:
            avisos.append(f'RDS GET envio-full falhou: {type(e).__name__}')
            log(f'  aviso: {avisos[-1]} (reserva=0)')
    else:
        avisos.append('RDS omitido (--sem-rds)')
        log('  RDS omitido (--sem-rds)')

    feeds = None
    try:
        log('WTW...')
        feeds = coletar_wtw(cfg, log=log)
    except Exception as e:
        msg = f'WTW falhou: {type(e).__name__}: {str(e)[:160]}'
        avisos.append(msg)
        log(f'  {msg}')
        feeds = dict(cob_fba=[], shp_por_conta={}, shp_v_mid_por_conta={}, ml={}, avisos_wtw=[])

    por_loja, avisos_m = montar_analise(cfg, feeds, registros_rds)
    avisos.extend(avisos_m)
    lojas_rel, n_omitidas = CF.lojas_relatorio_excesso(por_loja)
    n_excesso = sum(len(v) for v in lojas_rel.values())
    n_atencao = sum(1 for ls in lojas_rel.values() for r in ls if r['atencao'])

    out = dict(
        quando=agora.isoformat(),
        regras=dict(
            limiar_dias=EF.LIMIAR_ATENCAO_DIAS,
            alvo_drenar_dias=EF.ALVO_DRENAR_DIAS,
            venda='vendas 30d do canal / 30',
            lojas=[x[0] for x in CF.LOJAS],
        ),
        avisos=avisos,
        lojas=lojas_rel,
        resumo=dict(
            n_linhas_excesso=n_excesso,
            n_atencao=n_atencao,
            n_omitidas_sem_excesso=n_omitidas,
        ),
    )
    json_path = os.path.join(dest, 'analise.json')
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    log(
        f'  analise.json: {n_excesso} linhas com excesso, {n_atencao} em atenção, '
        f'{n_omitidas} omitidas sem excesso'
    )

    pdf_path = gerar_pdf(cfg, out, dest, log=log, enabled=not args.sem_pdf)
    if pdf_path:
        log(f'  PDF: {pdf_path}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())