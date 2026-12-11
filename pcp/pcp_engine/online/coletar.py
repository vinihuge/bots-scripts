"""Coleta online -> pasta de entrada (bundle) com manifest.toml. Depois o cálculo é o mesmo do modo offline.

UpSeller e WTW são lidos em sequência imediata (mesma execução); os horários reais de cada leitura vão para
manifest [snapshots] e aparecem no PDF. `so` coleta só uma fonte e copia a outra da pasta --manifest-base
(com o horário original dela, então a defasagem acusa PROVISÓRIA quando passar do limite).
"""
import csv
import datetime as dt
import json
import os
import shutil

from ..bundle import Bundle, DEFAULT_FILES, parse_date, out_num
from ..config import load_toml, resolve
from ..errors import UsageError
from . import upseller as ups
from . import wtw as W

BRT = dt.timezone(dt.timedelta(hours=-3))
COLS_COBERTURA = ['ordem', 'conta', 'sku_fba', 'asin', 'fnsku', 'tamanho', 'textura', 'cor', 'kit_steps_por_pack', 'fba_disponivel_packs',
                  'fba_a_caminho_packs', 'fba_reservado_packs', 'fba_disponivel_steps', 'fba_a_caminho_steps', 'fba_reservado_steps',
                  'venda_fba_30d_packs', 'venda_fba_30d_steps', 'venda_fba_diaria_steps', 'dias_cobertura_fba', 'faixa',
                  'necessidade_90d_steps', 'upseller_sku', 'upseller_disponivel_steps', 'observacoes']
UPS_KEYS = ('upseller_wsku', 'saida_manual', 'upseller_anterior')
WTW_KEYS = ('fba_cobertura', 'fba_zerados', 'shopee_full_estoque', 'ml', 'vendas_30d')


def agora():
    """Hora da leitura. PCP_AGORA (ISO) fixa o relógio, só para teste/reprodução."""
    fixo = os.environ.get('PCP_AGORA')
    if fixo:
        return dt.datetime.fromisoformat(fixo).astimezone(BRT)
    return dt.datetime.now(BRT).replace(microsecond=0)


def _dump(path, obj):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=0)


def _csv_w(path, rows, cols):
    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=cols, delimiter=';', extrasaction='ignore')
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, '') for c in cols})


def _toml_val(v):
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (dt.date, dt.datetime)):
        return '"' + v.isoformat() + '"'
    return json.dumps(str(v), ensure_ascii=False)


def escrever_manifest(path, run, snaps, coletas, notas):
    L = ['# Gerado por `pcp.py run --online` / `pcp.py fetch`. Dados da run, não regras.']
    L += [f'# {n}' for n in notas]
    L.append('[run]')
    L += [f'{k} = {_toml_val(v)}' for k, v in run.items()]
    L.append('\n[snapshots]')
    L += [f'{k} = {_toml_val(v)}' for k, v in snaps.items() if v]
    for c in coletas:
        L.append('\n[[coletas_combinadas]]')
        L += [f'{k} = {_toml_val(v)}' for k, v in c.items()]
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')


def coletar_upseller(cfg, dest, hoje, log):
    cli = ups.Upseller(cfg, log=log)
    t = agora()
    wsku = cli.warehouse_skus()
    if not wsku:
        raise UsageError('UpSeller: lista de SKUs veio vazia; nada gravado')
    _dump(os.path.join(dest, DEFAULT_FILES['upseller_wsku']),
          [{'_meta': {'read_at': t.isoformat(), 'source': f"POST {cfg['online']['upseller']['sku_list_path']} (My Warehouse)", 'rows': len(wsku)}}] + wsku)
    log(f'  UpSeller My Warehouse: {len(wsku)} SKUs ({t:%H:%M})')
    ts = agora()
    outs, sem_itens = cli.saida_manual(hoje)
    ts_saida = None
    if sem_itens:
        log(f'  Saída Manual: {len(sem_itens)} OUT(s) sem itens ou sem data na lista ({", ".join(sem_itens[:5])}); NÃO gravada -> run PROVISÓRIA')
    else:
        _dump(os.path.join(dest, DEFAULT_FILES['saida_manual']),
              [{'_meta': {'read_at': ts.isoformat(), 'source': f"POST {cfg['online']['upseller']['saida_manual_path']}", 'rows': len(outs)}}] + outs)
        ts_saida = ts
        ult = max(outs, key=lambda o: out_num(o['out']))['out'] if outs else 'nenhuma'
        log(f'  Saída Manual: {len(outs)} OUTs desde {cfg["online"]["upseller"].get("saida_manual_desde_dias", 10)} d, última {ult} ({ts:%H:%M})')
    os.makedirs(os.path.join(dest, '_bruto'), exist_ok=True)
    _dump(os.path.join(dest, '_bruto', 'upseller.json'), cli.brutos)
    return t, ts_saida


def coletar_wtw(cfg, dest, base, log):
    w = cfg['online']['wtw']
    cli = W.Wtw(cfg, log=log)
    t = agora()
    D = t.date()
    utc = lambda d: dt.datetime(d.year, d.month, d.day, tzinfo=BRT).astimezone(dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
    fim_fba = D + dt.timedelta(days=int(w.get('janela_fba_ate_dia', 0)))
    fim_v = D + dt.timedelta(days=int(w.get('janela_vendas_ate_dia', -1)))
    ini_fba, ini_v = fim_fba - dt.timedelta(days=29), fim_v - dt.timedelta(days=29)
    q_desde, q_ate = utc(min(ini_fba, ini_v) - dt.timedelta(days=1)), utc(D + dt.timedelta(days=1))
    ml_desde = (t - dt.timedelta(hours=int(w.get('ml_q30_horas', 720)))).astimezone(dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
    inv, v30, vendas, shp, ml, brutos = {}, {}, [], [], {}, {}
    lojas_ml = {v: k for k, v in cfg['ml_full']['lojas'].items()}
    for loja in w['lojas']:
        mk, conta, conn = loja['plataforma'], loja['conta'], W.conexao(loja)
        rot = f'{mk}/{conta}'
        if mk == 'amazon':
            e = cli.run(mk, 'estoque', conn)
            vs = cli.run(mk, 'vendas', conn, desde_utc=q_desde, ate_utc=q_ate)
            for r in vs:
                r['dia'] = W.dia_brt(r['purchase_date'])
            for r in e:
                inv[(conta, r['seller_sku'])] = r
            for s, q in W.vendas_fba(vs, ini_fba.isoformat(), fim_fba.isoformat()).items():
                v30[(conta, s)] = q
            log(f'  WTW {rot}: {len(e)} anúncios FBA, {len(vs)} linhas de venda')
        elif mk == 'shopee':
            e = cli.run(mk, 'estoque', conn)
            vs = cli.run(mk, 'vendas', conn, desde_utc=q_desde, ate_utc=q_ate)
            ok = set(w.get('shopee_status_anuncio', ['NORMAL']))
            shp += [dict(snapshot_date=r.get('snapshot_date'), item_id=int(r['item_id']), model_id=int(r['model_id']), item_sku=r['item_sku'] or '',
                         model_sku=r['model_sku'] or '', model_name=r['model_name'] or '', item_status=r['item_status'],
                         shopee_stock=int(r['shopee_stock'] or 0), seller_stock=int(r['seller_stock'] or 0), reserved_stock=int(r['reserved_stock'] or 0))
                    for r in e if r['item_status'] in ok and 'STEP' in ((r['item_sku'] or '') + (r['model_sku'] or '')).upper()]
            rows = [dict(order_sn=r['order_sn'], dia=W.dia_brt(r['create_time']), order_status=r['order_status'], shipping_carrier=r['shipping_carrier'],
                         item_sku=r['item_sku'], item_name=r['item_name'], model_name=r['model_name'], packs=r['quantity_purchased']) for r in vs]
            vendas += W.vendas_shopee(conta, rows, ini_v.isoformat(), fim_v.isoformat())
            log(f'  WTW {rot}: {len(shp)} variações no estoque, {len(vs)} linhas de venda')
        elif mk == 'mercadolibre':
            e = cli.run(mk, 'estoque_full', conn)
            vs = cli.run(mk, 'vendas', conn, desde_utc=q_desde, ate_utc=q_ate)
            for r in vs:
                r['dia'] = W.dia_brt(r['date_created'])
            vendas += W.vendas_ml(conta, vs, ini_v.isoformat(), fim_v.isoformat())
            nick = loja.get('loja') or lojas_ml.get(conta) or conta
            ml[nick] = W.ml_loja(vs, e, ml_desde, w.get('ml_q30_inclui_cancelados', True))
            log(f'  WTW {rot}: {len(e)} itens no Full, {len(vs)} linhas de venda')
        else:
            raise UsageError(f'online.wtw.lojas: plataforma desconhecida {mk}')
        brutos[rot] = 'ok'
    cat = list(csv.DictReader(open(resolve(cfg, w.get('catalogo_fba', 'config/anuncios_fba.csv')), encoding='utf-8-sig'), delimiter=';'))
    cob, avisos = W.cobertura(cat, inv, v30, cfg)
    _csv_w(os.path.join(dest, DEFAULT_FILES['fba_cobertura']), cob, COLS_COBERTURA)
    # zerados: análise da pasta-base (grupo/necessidade histórica), com estoque FBA atualizado
    zer = []
    if base and os.path.exists(base.f('fba_zerados')):
        for r in base.fba_zerados:
            i = inv.get((r['conta'], r['sku_fba']))
            if i is not None:
                kit = int(r.get('kit_steps_por_pack') or 1)
                d_, t_ = int(i.get('fulfillable_quantity') or 0) * kit, int(i.get('inbound_quantity') or 0) * kit
                r = dict(r, fba_disponivel_steps=str(d_), fba_a_caminho_steps=str(t_), fba_disp_mais_transito_steps=str(d_ + t_))
                if d_ + t_ > 0:
                    avisos.append(f"FBA zerado {r['conta']} {r['sku_fba']} voltou a ter estoque ({d_ + t_} steps); conferir o grupo")
            zer.append(r)
        cols = list(base.fba_zerados[0].keys()) if base.fba_zerados else ['conta']
    else:
        cols = ['ordem_urgencia', 'grupo', 'conta', 'sku_fba', 'asin', 'fnsku', 'kit_steps_por_pack', 'fba_disponivel_steps', 'fba_a_caminho_steps',
                'necessidade_90d_steps', 'upseller_sku']
        avisos.append('FBA zerados: sem pasta-base; lista vazia (zerados com histórico não entram como candidatos)')
    _csv_w(os.path.join(dest, DEFAULT_FILES['fba_zerados']), zer, cols)
    _dump(os.path.join(dest, DEFAULT_FILES['shopee_full_estoque']),
          {'_meta': {'source': f"WTW shopee_item_stock ({cfg['shopee_full']['loja']})", 'read_at': t.isoformat()}, 'rows': shp})
    _dump(os.path.join(dest, DEFAULT_FILES['ml']), {'_meta': {'source': 'WTW ML vendas (packs) + fulfillment_inventory', 'read_at': t.isoformat()}, 'lojas': ml})
    _dump(os.path.join(dest, DEFAULT_FILES['vendas_30d']),
          {'_meta': {'source': 'WTW pedidos Shopee/ML (query/run)', 'janela': [ini_v.isoformat(), fim_v.isoformat()], 'read_at': t.isoformat()}, 'rows': vendas})
    for a in avisos:
        log(f'  aviso WTW: {a}')
    return t, avisos


def coletar(cfg, inputs_dir, coleta, manifest_base=None, log=print, so=None):
    if not coleta:
        raise UsageError('--coleta AAAA-MM-DD é obrigatório no modo online (data da coleta dos marketplaces)')
    coleta = parse_date(coleta)
    base = None
    if manifest_base:
        bdir = manifest_base if os.path.isdir(manifest_base) else os.path.dirname(manifest_base)
        base = Bundle(bdir)
    if so and not base:
        raise UsageError('--so precisa de --manifest-base (pasta de onde copiar a outra fonte)')
    t0 = agora()
    nome = t0.strftime('%Y-%m-%d-%H%M')
    dest = os.path.join(inputs_dir, nome)
    if os.path.exists(dest):
        dest += t0.strftime('%S')
    os.makedirs(dest, exist_ok=False)
    log(f'coleta online -> {dest}')
    try:
        return _coletar(cfg, dest, t0, coleta, base, log, so)
    except BaseException:
        falhou = dest + '-falhou'
        os.rename(dest, falhou)
        log(f'coleta interrompida; parcial em {falhou}')
        raise


def _coletar(cfg, dest, t0, coleta, base, log, so):
    snaps = {}
    notas = []
    if so != 'wtw':
        snaps['upseller'], snaps['saida_manual'] = coletar_upseller(cfg, dest, t0.date(), log)
    else:
        for k in UPS_KEYS:
            if os.path.exists(base.f(k)):
                shutil.copy(base.f(k), os.path.join(dest, DEFAULT_FILES[k]))
        snaps['upseller'], snaps['saida_manual'] = base.ts_upseller, base.ts_saida
        notas.append(f'UpSeller copiado de {base.path}')
    if base is not None and so != 'wtw':
        shutil.copy(base.f('upseller_wsku'), os.path.join(dest, DEFAULT_FILES['upseller_anterior']))
        snaps['upseller_anterior'] = base.ts_upseller
    if so != 'upseller':
        snaps['wtw'], _ = coletar_wtw(cfg, dest, base, log)
    else:
        for k in WTW_KEYS:
            shutil.copy(base.f(k), os.path.join(dest, DEFAULT_FILES[k]))
        snaps['wtw'] = base.ts_wtw
        notas.append(f'WTW copiado de {base.path}')
    coletas = base.coletas if base else []
    if not base:
        notas.append('sem --manifest-base: nenhuma coleta combinada cadastrada (edite [[coletas_combinadas]] se houver separação na fábrica)')
    escrever_manifest(os.path.join(dest, 'manifest.toml'),
                      dict(id=f'{t0:%Y-%m-%d}-online', data=t0.date(), coleta_marketplace=coleta), snaps, coletas, notas)
    Bundle(dest)  # valida
    return dest
