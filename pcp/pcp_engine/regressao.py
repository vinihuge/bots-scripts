"""Regressão: roda o exemplo de 09/12 e compara com a run de referência pcp-run/2026-12-09-teste."""
import json
import os
import shutil
import tempfile

from . import errors
from .cli import executar
from .config import ROOT, load_config

INPUTS = os.path.join(ROOT, 'inputs', '2026-12-09')
REF = os.path.join(ROOT, 'reference', '2026-12-09-teste')
# Campos da referência que não são resultado: 'custo' (tabela de custo legado, agora no config) e
# 'cap_shopee' (a v9 gravava o parâmetro morto CAP_SHOPEE_CRIT=12; o teto em uso era None = sem teto).
IGNORAR = ('custo', 'cap_shopee')
ACEITE = dict(fba_versal=180, fba_hamburgo=168, shopee_full=1146, ml_full=0, tapete={'branco': 183, 'cinza': 39, 'marrom': 20})


def _sub(ref, new, path, diffs):
    """Tudo o que está na referência tem de estar igual na saída nova (chaves novas são permitidas)."""
    if isinstance(ref, dict):
        if not isinstance(new, dict):
            diffs.append(f"{path}: tipo {type(new).__name__}")
            return
        for k, v in ref.items():
            if k in IGNORAR:
                continue
            if k not in new:
                diffs.append(f"{path}.{k}: ausente")
                continue
            _sub(v, new[k], f"{path}.{k}", diffs)
    elif isinstance(ref, list):
        if not isinstance(new, list) or len(ref) != len(new):
            diffs.append(f"{path}: tamanho {len(ref)} → {len(new) if isinstance(new, list) else type(new).__name__}")
            return
        for i, (a, b) in enumerate(zip(ref, new)):
            _sub(a, b, f"{path}[{i}]", diffs)
    elif isinstance(ref, float) or isinstance(new, float):
        if ref is None or new is None or abs(ref - new) > 1e-9:
            diffs.append(f"{path}: {ref} → {new}")
    elif ref != new:
        diffs.append(f"{path}: {ref!r} → {new!r}")


def rodar(config, sets, pdf, out):
    cfg = load_config(config, sets)
    code = executar(cfg, INPUTS, out, pdf=pdf, log=lambda *_: None)
    return code, json.load(open(os.path.join(out, 'status.json')))


def main(a):
    tmp = tempfile.mkdtemp(prefix='pcp-check-')
    falhas, ok = [], []

    def check(cond, msg):
        (ok if cond else falhas).append(msg)

    # 1) modo legado de capital (custo-step): saída inteira deve bater com a referência
    out1 = os.path.join(tmp, 'legado')
    code1, st1 = rodar(a.config, ['capital.fonte=custo_step'], False, out1)
    check(code1 == errors.PROVISORIA, f"exit {code1} (esperado 3 = PROVISÓRIA, snapshots WTW 07/12 × UpSeller 09/12)")
    for f_ref, f_new in (('envios-teste.csv', 'envios.csv'), ('producao-diaria-teste.csv', 'producao-diaria.csv')):
        a_ = open(os.path.join(REF, f_ref), 'rb').read()
        b_ = open(os.path.join(out1, f_new), 'rb').read()
        check(a_ == b_, f"{f_new} idêntico a {f_ref}")
    for f_ref, f_new in (('calc_teste.json', 'calc.json'), ('extra_teste.json', 'extra.json')):
        diffs = []
        _sub(json.load(open(os.path.join(REF, f_ref))), json.load(open(os.path.join(out1, f_new))), f_new, diffs)
        check(not diffs, f"{f_new} = {f_ref} (custo-step)" + ('' if not diffs else ': ' + '; '.join(diffs[:8])))
    tref = {r['sku']: r for r in json.load(open(os.path.join(REF, 'calc_tapete-teste.json')))}
    tnew = {r['sku']: r for r in json.load(open(os.path.join(out1, 'tapete.json')))}
    for sku, r in tref.items():
        n = tnew.get(sku, {})
        same = all(n.get(k) == r[k] for k in ('estoque_disp', 'venda_dia', 'alvo_7d', 'comprar', 'comprar_media_7d', 'cob_d', 'capital_estoque'))
        check(same, f"tapete {sku}: comprar {r['comprar']} → {n.get('comprar')}")
    # 2) config padrão (capital pela planilha): quantidades iguais, só o capital muda
    out2 = os.path.join(tmp, 'padrao')
    code2, st2 = rodar(a.config, [], a.pdf, out2)
    T = st2['totais']
    check(T['fba'].get('Versal') == ACEITE['fba_versal'], f"aceite FBA Versal {T['fba'].get('Versal')} (ref {ACEITE['fba_versal']})")
    check(T['fba'].get('Hamburgo') == ACEITE['fba_hamburgo'], f"aceite FBA Hamburgo {T['fba'].get('Hamburgo')} (ref {ACEITE['fba_hamburgo']})")
    check(T['shopee_full'] == ACEITE['shopee_full'], f"aceite Shopee Full {T['shopee_full']} (ref {ACEITE['shopee_full']})")
    check(T['ml_full'] == ACEITE['ml_full'], f"aceite ML Full {T['ml_full']} (ref {ACEITE['ml_full']})")
    check(T['tapete'] == ACEITE['tapete'], f"aceite tapete {T['tapete']} (ref {ACEITE['tapete']})")
    check(open(os.path.join(out1, 'envios.csv'), 'rb').read() == open(os.path.join(out2, 'envios.csv'), 'rb').read(), "envios iguais com capital pela planilha")
    check(open(os.path.join(out1, 'producao-diaria.csv'), 'rb').read() == open(os.path.join(out2, 'producao-diaria.csv'), 'rb').read(), "produção igual com capital pela planilha")
    # 3) regras
    env = json.load(open(os.path.join(out2, 'extra.json')))['env']
    check(not [e for e in env if e['canal'] == 'fba' and e['kit'] == 2], "regra 6: nenhum KIT-2 em envio FBA")
    check(st2['kit_bloqueado_removido'].get('Hamburgo') and st2['kit_bloqueado_removido']['Hamburgo'][0]['q'] == 12, "regra 6: bloqueio tirou Hamburgo 40x30 texturizado vermelho kit 2 (12 steps), como na referência")
    check(all(e['asin'] for e in env if e['canal'] == 'fba'), "regra 8: todo envio FBA com ASIN")
    html_fba = open(os.path.join(out2, '2026-12-09-envio-fba.html'), encoding='utf-8').read()
    check('<th>ASIN</th>' in html_fba, "regra 8: coluna ASIN no PDF de envio FBA")
    sm = st2['saida_manual']
    check(sm['ultima_out'] == 'OUT10241', f"regra 4: última OUT lida = {sm['ultima_out']}")
    pink = [c for c in sm['coletas'] if 'PINK' in c['sku']]
    check(pink and pink[0]['out'] == 'OUT10238', "regra 4: 30x30 pink já baixado pela OUT10238 (não abate de novo)")
    check(sum(st2['abatido_fabrica'].values()) == 120, f"regra 4: abatidos {sum(st2['abatido_fabrica'].values())} steps (ref 120)")
    check(any('defasados' in m for m in st2['provisoria_motivos']), "regra 5: snapshots defasados → PROVISÓRIA")
    # 4) sem Saída Manual → PROVISÓRIA
    sem = os.path.join(tmp, 'sem_saida')
    shutil.copytree(INPUTS, sem)
    os.remove(os.path.join(sem, 'upseller_saida_manual.json'))
    cfg = load_config(a.config, ['snapshots.max_defasagem_min=100000'])
    code3 = executar(cfg, sem, os.path.join(tmp, 'out_sem'), pdf=False, log=lambda *_: None)
    st3 = json.load(open(os.path.join(tmp, 'out_sem', 'status.json')))
    check(code3 == errors.PROVISORIA and any('Saída Manual' in m for m in st3['provisoria_motivos']), "regra 4: sem Saída Manual a run sai PROVISÓRIA (exit 3)")
    print(f"pcp check · saída em {tmp}")
    for m in ok:
        print("  ok   ", m)
    for m in falhas:
        print("  FALHA", m)
    print(f"{len(ok)} ok, {len(falhas)} falhas")
    return errors.OK if not falhas else errors.REGRESSAO
