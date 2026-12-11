"""CLI do motor PCP Versal. Ver README.md."""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import traceback

from . import __version__, errors
from .bundle import Bundle, conferir_saida_manual, conferir_snapshots, fmt_ts
from .config import ROOT, load_config
from . import steps, tapete, render

DEFAULT_CONFIG = os.path.join(ROOT, 'config', 'pcp-versal.toml')


def fmt1(x): return (f"{x:.1f}").replace('.', ',')


def wcsv(path, rows, cols):
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f, delimiter=';')
        w.writerow(cols)
        for r in rows:
            w.writerow([fmt1(r[c]) if isinstance(r.get(c), float) else r.get(c, '') for c in cols])


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        h.update(f.read())
    return h.hexdigest()[:16]


def git_rev():
    try:
        r = subprocess.run(['git', '-C', ROOT, 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True, timeout=5)
        d = subprocess.run(['git', '-C', ROOT, 'status', '--porcelain', '--', 'config', 'pcp_engine'], capture_output=True, text=True, timeout=5)
        return (r.stdout.strip() or '?') + ('+mod' if d.stdout.strip() else '')
    except Exception:
        return '?'


def executar(cfg, inputs, out_dir, pdf=True, log=print):
    b = Bundle(inputs)
    abater, sm_info, mot_sm = conferir_saida_manual(cfg, b)
    gap, mot_snap, av_snap = conferir_snapshots(cfg, b)
    res = steps.compute(cfg, b, abater)
    # contrafactual sem o bloqueio de kit (só para mostrar no rodapé o que a regra 6 tirou)
    res_sem = steps.compute(cfg, b, abater, kit_block=False)
    bloq = set(int(k) for k in cfg['fba']['kits_bloqueados'])
    rem = {}
    for e in res_sem['extra']['env']:
        if e['canal'] == 'fba' and e['kit'] in bloq:
            rem.setdefault(e['conta'], []).append(dict(produto=e['produto'], kit=e['kit'], q=e['q'], asin=e['asin']))
    res['ctx']['kit_removidos'] = rem
    for e in res['extra']['env']:
        assert not (e['canal'] == 'fba' and e['kit'] in bloq), 'regra 6 violada: KIT bloqueado em envio FBA'
    motivos = mot_sm + mot_snap
    avisos = sm_info['avisos'] + av_snap + res['ctx']['warnings']
    prov = bool(motivos)
    env = res['extra']['env']
    tot = lambda canal, conta=None: sum(e['q'] for e in env if e['canal'] == canal and (conta is None or e['conta'] == conta))
    t_rows, t_custo = tapete.compute(cfg, b, res['ctx']['custos'])
    status = dict(
        versao_motor=__version__, config=os.path.relpath(cfg['_path'], ROOT) if cfg['_path'].startswith(ROOT) else cfg['_path'],
        config_versao=cfg['meta'].get('versao'), git=git_rev(), gerado_em=dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).isoformat(timespec='seconds'),
        run_id=b.run_id, entrada=b.path, provisoria=prov, provisoria_motivos=motivos, avisos=avisos,
        snapshots=dict(upseller=b.ts_upseller.isoformat(), wtw=b.ts_wtw.isoformat(), saida_manual=(b.ts_saida.isoformat() if b.ts_saida else None)),
        defasagem_min=round(gap), saida_manual=dict(lida=sm_info['lida'], ultima_out=sm_info['ultima_out'], primeira_out=sm_info['primeira_out'], n_outs=sm_info['n_outs'], coletas=sm_info['coletas']),
        abatido_fabrica=abater, coleta=b.coleta.isoformat(),
        totais=dict(fba={c: tot('fba', c) for c in cfg['fba']['contas']}, shopee_full=tot('shp'), ml_full=tot('ml'),
                    fila_producao=res['calc']['total'], producao_fim=res['calc']['fim'],
                    tapete={x['cor'].lower(): x['comprar'] for x in t_rows if x['comprar'] > 0}, tapete_total=sum(x['comprar'] for x in t_rows)),
        kit_bloqueado_removido=rem, capital_fonte=cfg['capital']['fonte'],
        entradas={k: sha(b.f(k)) for k in b.files if os.path.exists(b.f(k))},
    )
    status['defasagem_snapshots_min'] = status.pop('defasagem_min')
    os.makedirs(out_dir, exist_ok=True)
    pref = b.data.isoformat()
    json.dump(res['calc'], open(os.path.join(out_dir, 'calc.json'), 'w'), ensure_ascii=False, default=str)
    json.dump(res['extra'], open(os.path.join(out_dir, 'extra.json'), 'w'), ensure_ascii=False, default=str)
    wcsv(os.path.join(out_dir, 'envios.csv'), res['envios_csv'], ['canal', 'conta', 'asin', 'item', 'model', 'produto', 'kit', 'solicitar', 'caixas', 'cob_hoje', 'cob_apos', 'motivo', 'pronto'])
    wcsv(os.path.join(out_dir, 'producao-diaria.csv'), res['prod_csv'], ['dia', 'sku', 'produto', 'qtd', 'prioridade'])
    json.dump(tapete.calc_json(t_rows), open(os.path.join(out_dir, 'tapete.json'), 'w'), ensure_ascii=False, indent=1)
    wcsv(os.path.join(out_dir, 'tapete-pedido-compra.csv'), [dict(sku=x['sku'], quantidade=x['comprar']) for x in t_rows if x['comprar'] > 0], ['sku', 'quantidade'])
    rnd = render.gerar(cfg, b, res, sm_info, status, out_dir, pref, pdf)
    th, _ = tapete.html_doc(cfg, b, t_rows, t_custo, prov, b.data.strftime('%d/%m/%Y'))
    tb = os.path.join(out_dir, pref + '-tapete-banheiro')
    open(tb + '.html', 'w', encoding='utf-8').write(th)
    if pdf and rnd.chrome:
        r = subprocess.run([rnd.chrome, '--headless=new', '--no-sandbox', '--disable-gpu', '--no-pdf-header-footer', f'--print-to-pdf={tb}.pdf', 'file://' + os.path.abspath(tb + '.html')], capture_output=True, timeout=180)
        if not os.path.exists(tb + '.pdf'):
            rnd.falhas.append('tapete-banheiro.pdf')
    elif pdf:
        rnd.falhas.append('tapete-banheiro.pdf (Chrome não encontrado)')
    status['pdf_falhas'] = rnd.falhas
    json.dump(status, open(os.path.join(out_dir, 'status.json'), 'w'), ensure_ascii=False, indent=1, default=str)
    T = status['totais']
    log(f"run {b.run_id} → {out_dir}")
    log(f"  {'PROVISÓRIA' if prov else 'FINAL'} · UpSeller {fmt_ts(b.ts_upseller)} · WTW {fmt_ts(b.ts_wtw)} · Saída Manual {'última ' + str(sm_info['ultima_out']) if sm_info['lida'] else 'NÃO LIDA'}")
    log(f"  FBA " + ' · '.join(f"{c} {v}" for c, v in T['fba'].items()) + f" · Shopee Full {T['shopee_full']} · ML Full {T['ml_full']} · fila {T['fila_producao']} (até {T['producao_fim']})")
    log(f"  tapete: " + ' / '.join(f"{k} {v}" for k, v in T['tapete'].items()) + f" (total {T['tapete_total']})")
    for m in motivos:
        log(f"  PROVISÓRIA: {m}")
    for a in avisos:
        log(f"  aviso: {a}")
    if rnd.falhas:
        log("  PDF falhou: " + '; '.join(rnd.falhas))
        return errors.PDF
    return errors.PROVISORIA if prov else errors.OK


def cmd_run(a):
    cfg = load_config(a.config, a.set)
    if a.online:
        from .online import coletar
        inputs = coletar.coletar(cfg, a.inputs_dir or os.path.join(ROOT, 'inputs'), a.coleta, manifest_base=a.manifest_base, log=print, so=a.so)
    else:
        if not a.inputs:
            raise errors.UsageError('informe --inputs PASTA (modo offline) ou --online')
        inputs = a.inputs
    out = a.out or os.path.join(ROOT, 'runs', os.path.basename(os.path.normpath(inputs)))
    if not a.pdf:
        cfg['saida']['pdf'] = False
    return executar(cfg, inputs, out, pdf=bool(a.pdf and cfg['saida'].get('pdf', True)))


def cmd_fetch(a):
    cfg = load_config(a.config, a.set)
    from .online import coletar
    coletar.coletar(cfg, a.inputs_dir or os.path.join(ROOT, 'inputs'), a.coleta, manifest_base=a.manifest_base, log=print, so=a.so)
    return errors.OK


def cmd_check(a):
    from . import regressao
    rc = regressao.main(a)
    if getattr(a, 'sem_online', False):
        return rc
    import unittest
    import warnings
    warnings.simplefilter('ignore', ResourceWarning)
    print('testes do modo online (servidores falsos locais):')
    suite = unittest.defaultTestLoader.discover(os.path.join(ROOT, 'tests'), top_level_dir=os.path.join(ROOT, 'tests'))
    res = unittest.TextTestRunner(verbosity=1, stream=sys.stdout).run(suite)
    return rc if res.wasSuccessful() else errors.REGRESSAO


def main(argv=None):
    p = argparse.ArgumentParser(prog='pcp.py', description='Motor PCP Versal (determinístico, regras em config TOML).')
    p.add_argument('--version', action='version', version=__version__)
    sub = p.add_subparsers(dest='cmd')
    r = sub.add_parser('run', help='calcula a run e gera PDFs/CSVs')
    r.add_argument('--inputs', help='pasta de entrada (offline): manifest.toml + snapshots')
    r.add_argument('--online', action='store_true', help='coleta UpSeller + WTW agora (grava uma pasta de entrada) e roda')
    r.add_argument('--coleta', help='data da coleta dos marketplaces (AAAA-MM-DD), obrigatório no --online')
    r.add_argument('--manifest-base', help='manifest com as coletas combinadas a copiar para a pasta nova (--online)')
    r.add_argument('--inputs-dir', help='onde criar a pasta de entrada no --online (padrão: inputs/)')
    r.add_argument('--so', choices=['upseller', 'wtw'], help='(--online) coletar só uma fonte; a outra vem da --manifest-base')
    r.add_argument('--out', help='pasta de saída (padrão: runs/<nome da pasta de entrada>)')
    r.add_argument('--config', default=DEFAULT_CONFIG)
    r.add_argument('--set', action='append', help='sobrescreve uma regra só nesta execução: secao.chave=valor')
    r.add_argument('--no-pdf', dest='pdf', action='store_false', help='só HTML/CSV/JSON')
    r.set_defaults(func=cmd_run)
    f = sub.add_parser('fetch', help='só coleta os snapshots (UpSeller e WTW), sem calcular')
    f.add_argument('--coleta', required=True)
    f.add_argument('--manifest-base')
    f.add_argument('--inputs-dir')
    f.add_argument('--so', choices=['upseller', 'wtw'], help='coletar só uma fonte')
    f.add_argument('--config', default=DEFAULT_CONFIG)
    f.add_argument('--set', action='append')
    f.set_defaults(func=cmd_fetch)
    c = sub.add_parser('check', help='regressão: roda o exemplo de 09/12 e compara com a referência 2026-12-09-teste')
    c.add_argument('--config', default=DEFAULT_CONFIG)
    c.add_argument('--pdf', action='store_true', help='gera também os PDFs')
    c.add_argument('--sem-online', action='store_true', help='pula os testes do modo online')
    c.set_defaults(func=cmd_check)
    a = p.parse_args(argv)
    if not getattr(a, 'func', None):
        p.print_help()
        return errors.USO
    try:
        return a.func(a)
    except errors.PcpError as e:
        print(f"ERRO [{e.code}]: {e}", file=sys.stderr)
        return e.code
    except Exception:
        traceback.print_exc()
        return errors.ERRO
