"""Cálculo da run do step (fábrica, FBA, Shopee Full, ML, fila de produção e solicitações de envio).

Porte fiel de pcp-run/build_run_v9.py (09/12/2026), com todas as constantes vindas do config e os dados
vindos do Bundle. A ordem das operações em ponto flutuante foi mantida para reproduzir a run de referência.
"""
import collections
import datetime as dt
import math
import re

from .calendario import Calendario
from .capital import Custos


def num(x):
    try:
        return float(str(x).replace(',', '.'))
    except Exception:
        return 0.0


def fmt(x, n=1):
    return (f"{x:.{n}f}").replace('.', ',')


def compute(cfg, b, abater, kit_block=True):
    P, FAB, PROD, FBA, SHP, ML, ENV = (cfg['produto'], cfg['fabrica'], cfg['producao'], cfg['fba'],
                                       cfg['shopee_full'], cfg['ml_full'], cfg['envio'])
    cal = Calendario(cfg)
    custos = Custos(cfg)
    LOTE = int(PROD['lote_multiplo'])
    J = int(FAB.get('venda_janela_dias', 30))
    SALES = f"sales{J}Days"
    EST = FAB.get('estoque_campo', 'available')
    TAMS = '|'.join(P['tamanhos'])
    CORLIST = list(P['cores'])
    COR = dict(P.get('cor_nome', {}))
    BOX = int(P['caixa_steps'])
    KITS_BLOQ = set(int(k) for k in FBA['kits_bloqueados']) if kit_block else set()
    warnings = []

    def ceilL10(x):
        return int(math.ceil(round(x, 6) / float(LOTE)) * LOTE)

    def cor_de(S):
        c = [c for c in CORLIST if c in S]
        return c

    # ---------------- fábrica ----------------
    fab = {}
    ideal_cor = FAB.get('ideal_dias_por_cor', {})
    for r in b.wsku:
        if 'sku' not in r:
            continue
        s = r['sku']
        S = s.upper()
        if P['sku_contem'] not in S or any(x in S for x in P.get('sku_exclui', [])):
            continue
        m = re.search(r'(' + TAMS + r')', S)
        if not m:
            warnings.append(f"SKU de fábrica sem tamanho reconhecido, ignorado: {s}")
            continue
        tam = m.group(1).lower()
        fin = 'liso' if 'LISO' in S else 'texturizado'
        cs = cor_de(S)
        if not cs:
            warnings.append(f"SKU de fábrica sem cor reconhecida, ignorado: {s}")
            continue
        cor = COR.get(cs[0], cs[0].lower())
        d = r[SALES] / J
        sched = abater.get(s, 0)
        liq = r[EST] - sched
        tgt = ideal_cor.get(cor, FAB['ideal_dias'])
        fab[(tam, fin, cor)] = dict(sku=s, tam=tam, fin=fin, cor=cor, onhand=r.get('onhand'), avail=r[EST], sched=sched, liq=liq, d=d,
                                    cob=(liq / d if d else 999.0), meta=tgt, min20=FAB['min_dias'] * d, max30=FAB['max_dias'] * d,
                                    env_fba=0.0, env_sf_rep=0.0, env_sf_mig=0.0, do_estoque=0.0, prodA=0, prodB=0)
        f = fab[(tam, fin, cor)]
        f['free'] = max(0.0, liq - tgt * d)
        f['free_ini'] = f['free']
    faltou_abater = [k for k in abater if not any(f['sku'] == k for f in fab.values())]
    for k in faltou_abater:
        warnings.append(f"coleta combinada com SKU fora da fábrica do step: {k} (não abatido)")

    def key_from(sku):
        S = sku.upper()
        for k, v in fab.items():
            if v['sku'].upper() == S:
                return k

    PARC, NPARC = int(PROD.get('parcela_steps', 30)), int(PROD.get('parcelas_max', 3))

    def parcelas(need, kit=1):
        need = int(math.ceil(need))
        if need <= 0:
            return []
        n = max(1, min(NPARC, math.ceil(need / PARC)))
        p = int(math.ceil(need / n / 10.0) * 10)
        out = []
        rest = need
        while rest > 0 and len(out) < n:
            x = min(p, rest)
            out.append(x)
            rest -= x
        if rest > 0:
            out[-1] += rest
        if len(out) > 1 and out[-1] < 10:
            out[-2] += out[-1]
            out.pop()
        if kit > 1:
            out = [int(math.ceil(x / kit) * kit) for x in out]
        return out

    def aloca(k, qtd, tipo):
        f = fab[k]
        e = min(qtd, f['free'])
        f['free'] -= e
        f['do_estoque'] += e
        f['env_' + tipo] += qtd
        f['est_' + tipo] = f.get('est_' + tipo, 0.0) + e
        if tipo == 'fba':
            f['prodA'] += qtd - e
        elif tipo == 'sf_rep':
            f['prodB'] += qtd - e
        return e, qtd - e

    # ---------------- FBA (repartição legado) ----------------
    g = [r for r in b.fba if r['conta'] in FBA['contas']]
    z = [r for r in b.fba_zerados if r['conta'] in FBA['contas']]
    ZGR = tuple(FBA.get('zerado_candidato_grupos', []))
    cands_l = sorted([r for r in g if r['faixa'] in FBA['faixas_legado']], key=lambda r: num(r['dias_cobertura_fba']))
    for r in cands_l:
        if int(r['kit_steps_por_pack']) in KITS_BLOQ:
            continue
        kit = int(r['kit_steps_por_pack'])
        need = num(r['necessidade_90d_steps'])
        ps = parcelas(need, kit)
        k = key_from(r['upseller_sku'])
        if k is None or not ps:
            continue
        aloca(k, ps[0], 'fba')
    for r in z:
        if ZGR and r['grupo'].startswith(ZGR) and r.get('upseller_sku'):
            if int(r['kit_steps_por_pack'] or 1) in KITS_BLOQ:
                continue
            k = key_from(r['upseller_sku'])
            ps = parcelas(num(r['necessidade_90d_steps']))
            if k is None or not ps:
                continue
            aloca(k, ps[0], 'fba')

    # ---------------- Shopee Full (loja) ----------------
    dd = b.vendas
    st = b.shopee_stock
    idx = {(r['item_sku'], r['model_name']): r for r in st}
    agg = collections.defaultdict(lambda: dict(full=0, seller=0))
    meta = {}
    for r in dd:
        if r['plataforma'] != 'Shopee' or r['conta'] != SHP['conta'] or not r['incluido'] or r['defeito']:
            continue
        k = (r['sku'], r['variacao'])
        a = agg[k]
        a['full' if r['canal'] == 'Shopee Full' else 'seller'] += r['steps']
        meta[k] = (r['tamanho'], r['acabamento'], r['cores'], r['kit'])
    for k, s in idx.items():
        if s['shopee_stock'] and k not in agg:
            agg[k] = dict(full=0, seller=0)
            meta[k] = None
    FATOR = SHP['fator_vendedor']
    CORTE = SHP['corte_steps_30d']
    KITG = SHP['kit_grande_min']
    META_FULL = SHP['ideal_dias']
    shp = []
    for k, a in agg.items():
        if k not in idx:
            warnings.append(f"Shopee: venda sem anúncio no estoque Full ({k[0]} / {k[1]}), ignorada")
            continue
        s = idx[k]
        m = meta[k]
        if m is None:
            ms = s['model_sku'].upper()
            kit = int(re.search(r'KIT-(\d+)', ms).group(1)) if 'KIT-' in ms else 1
            tam = re.search(r'(' + TAMS + r')', ms).group(1).lower()
            fin = 'liso' if 'LISO' in ms else 'texturizado'
            m = (tam, fin, '/'.join(c for c in CORLIST if c in ms), kit)
        tam, fin, cores, kit = m
        stk = (s['shopee_stock'] or 0) * kit
        cl = [COR.get(c, c.lower()) for c in cores.split('/')]
        keys = [(tam, fin, c) for c in cl]
        tot30 = a['full'] + a['seller']
        rate = max(FATOR * a['seller'] / J, tot30 / J)
        base = f'{fmt(FATOR)}× vendedor' if FATOR * a['seller'] / J >= tot30 / J else 'venda observada (Full+vendedor)'
        no_full = (a['full'] > 0 or stk > 0) if SHP.get('incluir_full_zerado', True) else stk > 0
        grupo = 'repor (já no Full)' if no_full else 'migrar (hoje sai da fábrica)'
        shp.append(dict(grupo=grupo, item_id=s['item_id'], model_id=s['model_id'], anuncio=k[0], variacao=k[1], model_sku=s['model_sku'], kit=kit,
                        prod=' + '.join(' '.join(x) for x in keys), keys=keys, full30=a['full'], seller30=a['seller'], d_obs=tot30 / J, d=rate, base=base, estoque_full=stk,
                        cob=(stk / rate if rate else 999.0), need45=max(0.0, META_FULL * rate - stk), semana=0, p2=0, p3=0, status='', do_estoque=0.0, da_producao=0.0))
    shp.sort(key=lambda x: (x['grupo'] != 'repor (já no Full)', -x['d']))
    for x in shp:
        keys = x['keys']
        if x['kit'] >= KITG:
            x['status'] = 'ainda não: kit grande, fora desta onda'
            continue
        if x['full30'] + x['seller30'] < CORTE:
            x['status'] = f'corte: vende menos de {CORTE} steps em {J} d'
            continue
        if x['cob'] >= SHP['min_dias']:
            x['status'] = f'ok: Full com {fmt(x["cob"], 0)} d'
            continue
        ps = parcelas(x['need45'], x['kit'])
        if not ps:
            continue
        if any(k not in fab for k in keys):
            x['status'] = 'pendente: produto sem SKU de fábrica no UpSeller'
            continue
        if x['grupo'].startswith('repor'):
            x['semana'], x['p2'], x['p3'] = ps[0], (ps[1] if len(ps) > 1 else 0), (ps[2] if len(ps) > 2 else 0)
            for k in keys:
                e, p = aloca(k, ps[0] / len(keys), 'sf_rep')
                x['do_estoque'] += e
                x['da_producao'] += p
        else:
            disp = min(fab[k]['free'] for k in keys) * len(keys)
            q = int(min(ps[0], disp) // (x['kit'] * len(keys))) * x['kit'] * len(keys)
            q = int(q // 10 * 10) if q >= 10 else 0
            if q <= 0:
                continue
            x['semana'] = q
            for k in keys:
                e, p = aloca(k, q / len(keys), 'sf_mig')
                x['do_estoque'] += e

    # ---------------- produção: necessidade e lotes ----------------
    BUF = FAB['buffer_fila_dias']
    for k, f in fab.items():
        env = f['env_fba'] + f['env_sf_rep'] + f['env_sf_mig']
        f['env_total'] = env
        f['nec_total'] = max(0.0, (f['meta'] + BUF) * f['d'] + env - f['liq'])
        B_ = f['prodB']
        A_ = max(0.0, f['nec_total'] - B_)
        f['prodB'] = int(round(min(B_, f['nec_total'])))
        f['necA'] = A_
        f['necB'] = float(f['prodB'])
        f['loteA'] = ceilL10(A_) if A_ > 0 else 0
        f['loteB'] = ceilL10(f['necB']) if f['necB'] > 0 else 0
        f['producao'] = f['loteA'] + f['loteB']
    tier_q = {}
    for k, f in fab.items():
        liq, d, meta_ = f['liq'], f['d'], f['meta']
        p1 = max(0, -liq)
        a = ceilL10(p1) if p1 else 0
        base = max(0.0, (meta_ + BUF) * d - liq)
        fb_ = max(0.0, base - a)
        bq = ceilL10(a + fb_) - a if fb_ > 0 else 0
        rest = f['loteA'] - a - bq
        fp = f['env_fba'] - f.get('est_fba', 0)
        fba_ = min(rest, ceilL10(fp)) if fp > 0 else 0
        tier_q[k] = {1: a, 2: bq + rest - fba_, 3: fba_, 4: f['loteB']}
        f['t1'], f['t2'], f['t3'], f['t4'] = a, bq + rest - fba_, fba_, f['loteB']
        assert f['t1'] + f['t2'] + f['t3'] + f['t4'] == f['producao'], k

    # ---------------- sequenciamento ----------------
    COB_CRIT, VENDA_CRIT = FAB['critico_cob_dias'], FAB['critico_venda_min_dia']
    FATIA, COR_MAX, MAX_DIAS_FATIA = PROD['fatia_max_dia'], PROD['cor_max_frac_dia'], PROD['max_dias_fatia']
    SNAP = b.ts_upseller.date() if b.ts_upseller.utcoffset() is None else b.ts_upseller.astimezone(b.ts_upseller.tzinfo).date()
    INICIO = cal.proximo_util(SNAP)
    cap = cal.cap
    util = cal.util

    def is_crit(k):
        f = fab[k]
        return f['d'] >= VENDA_CRIT and f['cob'] < COB_CRIT

    def prio_rotulo(k, t):
        if t == 1:
            return 'P1 coleta combinada'
        if t == 2:
            return 'P2 crítico' if is_crit(k) else 'P2 baixa'
        if t == 5:
            return 'P5 envios'
        return {3: 'P3 FBA', 4: 'P4 Shopee Full'}[t]

    def fatia_de(total):
        n = min(math.ceil(total / FATIA), MAX_DIAS_FATIA)
        return ceilL10(total / n)

    def schedule():
        rem = {(k, t): q for k, tq in tier_q.items() for t, q in tq.items() if q > 0}
        fat0 = {key: fatia_de(q) for key, q in rem.items()}
        crit = {key: (key[1] <= 2 and (key[1] == 1 or is_crit(key[0]))) for key in rem}
        order = sorted(rem, key=lambda x: (0 if crit[x] else 1, x[1], (0 if x[1] <= 2 else -fat0[x]), fab[x[0]]['cob'], x[0]))
        fat = {key: fatia_de(q) for key, q in rem.items()}
        d = INICIO
        out = []
        guard = 0
        while any(v > 0 for v in rem.values()):
            guard += 1
            if guard > 3660:
                raise RuntimeError('sequenciamento não termina (capacidade zero?)')
            if not util(d):
                d += dt.timedelta(days=1)
                continue
            left = cap(d)
            hoje = collections.Counter()
            hoje_cor = collections.Counter()
            capdia = left
            teto_cor = int(COR_MAX * capdia // 10 * 10)
            for key in order:
                if left <= 0:
                    break
                if rem[key] <= 0:
                    continue
                teto = None if crit[key] else fat[key]
                room = (teto - hoje[key]) if teto is not None else None
                if room is not None and room <= 0:
                    continue
                q = min(rem[key], left, room if room is not None else rem[key])
                q = min(q, teto_cor - hoje_cor[key[0][2]])
                if q <= 0:
                    continue
                hoje[key] += q
                hoje_cor[key[0][2]] += q
                rem[key] -= q
                left -= q
            for key, q in hoje.items():
                out.append((d, key, q))
            d += dt.timedelta(days=1)
        return out

    def fix_tail(s):
        byday = collections.OrderedDict()
        for d, key, q in s:
            byday.setdefault(d, []).append([key, q])
        days = list(byday)
        for i in range(len(days) - 1, 0, -1):
            d = days[i]
            cores = {key[0][2] for key, q in byday[d]}
            tot = sum(q for key, q in byday[d])
            if len(cores) >= 2 or tot >= PROD.get('dia_final_min_frac', 0.5) * cap(d):
                continue
            for j in range(i - 1, -1, -1):
                cand = [e for e in byday[days[j]] if e[0][0][2] not in cores and e[0][1] >= 3 and len({x[0][0][2] for x in byday[days[j]]}) > 2]
                if not cand:
                    continue
                e = sorted(cand, key=lambda e: (-e[0][1], e[1]))[0]
                byday[days[j]].remove(e)
                for x in byday[d]:
                    if x[0] == e[0]:
                        x[1] += e[1]
                        break
                else:
                    byday[d].append(e)
                break
        return [(d, key, q) for d, it in byday.items() for key, q in it]

    sch = fix_tail(schedule())
    TOTAL_FILA = sum(q for _, _, q in sch)
    assert TOTAL_FILA == sum(f['producao'] for f in fab.values()) == sum(sum(tq.values()) for tq in tier_q.values())
    for key in {(k, t) for k, tq in tier_q.items() for t, q in tq.items() if q > 0}:
        assert sum(q for _, kk, q in sch if kk == key) == tier_q[key[0]][key[1]], key
    assert all(q % LOTE == 0 and q > 0 for _, _, q in sch)

    def ordena_dia(items):
        def ic(x):
            return 0 if (x[0][1] <= 2 and (x[0][1] == 1 or is_crit(x[0][0]))) else 1
        rkc = {}
        for it in items:
            (k, t), q = it
            v = (ic(it), t, fab[k]['cob'])
            c = k[2]
            rkc[(v[0], c)] = min(rkc.get((v[0], c), v), v)
        return sorted(items, key=lambda x: (ic(x), rkc[(ic(x), x[0][0][2])], x[0][0][2], x[0][1], fab[x[0][0]]['cob']))

    for k, f in fab.items():
        f['rompe'] = (INICIO + dt.timedelta(days=int(f['cob']))) if f['d'] and f['cob'] < 900 else None
        f['crit'] = is_crit(k)
        f['q1'], f['q2'], f['q3'], f['q4'] = tier_q[k][1], tier_q[k][2], tier_q[k][3], tier_q[k][4]

    def status_fab(f):
        if not f['d']:
            return 'sem venda'
        if f['liq'] <= 0:
            return 'zerado'
        c = f['cob']
        return 'abaixo do mín' if c < FAB['min_dias'] else ('ok' if c <= FAB['max_dias'] else 'acima do máx')

    fv = sorted(fab.values(), key=lambda f: (f['cob'], f['sku']))
    T1 = []
    for i, f in enumerate(fv, 1):
        d = f['d']
        T1.append(dict(n=i, sku=f['sku'], produto=f"{f['tam']} {f['fin']} {f['cor']}", cor=f['cor'], avail=f['avail'], abatido=f['sched'], liq=f['liq'], d=d,
                       cob=f['cob'] if d else None, minimo=FAB['min_dias'] * d, ideal=f['meta'] * d, maximo=FAB['max_dias'] * d, status=status_fab(f),
                       fila=0, p1=f['q1'], p2=f['q2'], p3=f['q3'], p4=f['q4'], dias='', pronto='',
                       rompe=f['rompe'].strftime('%d/%m') if (f['rompe'] and f['liq'] > 0) else ('já zerado' if (d and f['liq'] <= 0) else ''), crit='sim' if f['crit'] else ''))

    # ---------------- tabela FBA ----------------
    gk = {(r['conta'], r['sku_fba']): r for r in g}
    fba_rows = {c: [] for c in FBA['contas']}
    omit_fba = collections.Counter()
    FMIN, FIDEAL, FMAX, FCRIT = FBA['min_dias'], FBA['ideal_dias'], FBA['max_dias'], FBA['critico_dias']
    for r in g:
        disp = num(r['fba_disponivel_steps'])
        tr = num(r['fba_a_caminho_steps'])
        d = num(r['venda_fba_diaria_steps'])
        if not d and disp + tr == 0:
            omit_fba[r['conta']] += 1
            continue
        cob = (disp + tr) / d if d else None
        if d == 0:
            st_, cls = f'sem venda {J} d', 2
        elif cob < FCRIT:
            st_, cls = f'crítico (<{FCRIT})', 0
        elif cob < FMIN:
            st_, cls = f'abaixo do mín ({FCRIT}–{FMIN})', 0
        elif cob <= FMAX:
            st_, cls = 'ok', 0
        else:
            st_, cls = f'excesso (>{FMAX})', 0
        fba_rows[r['conta']].append(dict(sku=r['sku_fba'], asin=r['asin'], fnsku=r['fnsku'], produto=f"{r['tamanho']} {r['textura']} {r['cor']}", cor=r['cor'], kit=int(r['kit_steps_por_pack']),
                                         disp=disp, tr=tr, d=d, cob=cob, minimo=FMIN * d, ideal=FIDEAL * d, maximo=FMAX * d, falta=max(0.0, FIDEAL * d - (disp + tr)), status=st_, cls=cls))
    for r in z:
        if r['grupo'].startswith('4'):
            if (r['conta'], r['sku_fba']) not in gk:
                omit_fba[r['conta']] += 1
            continue
        if (r['conta'], r['sku_fba']) in gk:
            continue
        d = num(r['venda_diaria_historica_steps'])
        disp = num(r['fba_disponivel_steps'])
        tr = num(r['fba_a_caminho_steps'])
        sem_suc = r['grupo'].startswith('1')
        st_ = 'zerado (histórico, sem sucessor)' if sem_suc else ('zerado (substituído)' if r['grupo'].startswith('2') else 'zerado (anúncio excluído)')
        fba_rows[r['conta']].append(dict(sku=r['sku_fba'], asin=r['asin'], fnsku=r['fnsku'], produto=f"{r['tamanho']} {r['textura']} {r['cor']}", cor=r['cor'], kit=int(r['kit_steps_por_pack']),
                                         disp=disp, tr=tr, d=d, cob=0.0, minimo=FMIN * d, ideal=FIDEAL * d, maximo=FMAX * d, falta=(FIDEAL * d if sem_suc else None), status=st_, cls=(0 if sem_suc else 1)))
    for c in fba_rows:
        fba_rows[c].sort(key=lambda x: (x['cls'], (x['cob'] if x['cob'] is not None else 1e9), -x['d']))

    # ---------------- Shopee Full (tabela) ----------------
    shp_rows = []
    for x in shp:
        if not x['grupo'].startswith('repor'):
            continue
        rate = x['d']
        stk = x['estoque_full']
        cob = (stk / rate) if rate else None
        if not rate:
            st_ = 'sem venda'
        elif stk <= 0:
            st_ = 'zerado'
        elif cob < SHP['min_dias']:
            st_ = 'abaixo do mín'
        elif cob <= SHP['max_dias']:
            st_ = 'ok'
        else:
            st_ = 'acima do máx'
        if x['kit'] >= KITG:
            st_ += ' (kit grande)'
        if x['full30'] + x['seller30'] < CORTE and stk == 0:
            st_ = 'sem venda relevante'
        shp_rows.append(dict(item=x['item_id'], model=x['model_id'], anuncio=x['anuncio'], variacao=x['variacao'], sku=x['model_sku'], produto=x['prod'], cor=x['keys'][0][2], kit=x['kit'],
                             estoque=stk, d_obs=x['d_obs'], d=rate, cob=cob, minimo=SHP['min_dias'] * rate, ideal=SHP['ideal_dias'] * rate, maximo=SHP['max_dias'] * rate,
                             falta=max(0.0, SHP['ideal_dias'] * rate - stk), status=st_, keys=x['keys']))
    shp_rows.sort(key=lambda x: ((x['cob'] if x['cob'] is not None else 1e9), -x['d']))

    # ---------------- ML (por conta) ----------------
    ms = b.ml
    mlm_sku = {}
    for r in dd:
        if r['plataforma'] == 'Mercado Livre' and r['incluido'] and not r['defeito']:
            mlm_sku[(r['conta'], r['sku'])] = (r['tamanho'], r['acabamento'], r['cores'], r['kit'])

    def prod_ml(conta, sku):
        m = mlm_sku.get((conta, sku))
        S = sku.upper()
        if m:
            tam, fin, cor, kit = m
            cor_l = COR.get(cor, cor.lower())
            inf = ''
            if fin == '?':
                cs = [kk for kk in fab if kk[0] == tam and kk[2] == cor_l]
                if len(cs) == 1:
                    fin = cs[0][1]
                    inf = ' (inferido)'
                else:
                    fin = '?'
            return f'{tam} {fin} {cor_l}{inf}', cor_l, kit
        tam = re.search(r'(' + TAMS + r')', S)
        tam = tam.group(1).lower() if tam else '?'
        fin = 'liso' if 'LISO' in S else ('texturizado' if 'TEXTURIZADO' in S else '?')
        cor = [c for c in CORLIST if c in S]
        cor = COR.get(cor[0], cor[0].lower()) if cor else '?'
        kit = int(re.search(r'KIT-(\d+)', S).group(1)) if 'KIT-' in S else 1
        if fin == '?':
            cs = [kk for kk in fab if kk[0] == tam and kk[2] == cor]
            if len(cs) == 1:
                fin = cs[0][1] + ' (inferido)'
        return f'{tam} {fin} {cor}', cor, kit

    ml_rows = {c: [] for c in ML['ordem_contas']}
    MMIN, MIDEAL, MMAX = ML['min_dias'], ML['ideal_dias'], ML['max_dias']
    for shop, v in ms.items():
        conta = ML['lojas'].get(shop)
        if conta is None:
            warnings.append(f"ML: loja {shop} sem conta no config (ml_full.lojas), ignorada")
            continue
        items = {}
        for s_ in v['sales']:
            items.setdefault(s_['item_id'], dict(item=s_['item_id'], sku=s_['sku'], q30=0, tipo='vendedor', packs_full=0))['q30'] += s_['q30']
        for s_ in v['inv']:
            it = items.setdefault(s_['item_id'], dict(item=s_['item_id'], sku=s_['seller_sku'], q30=0, tipo='vendedor', packs_full=0))
            if s_['logistic_type'] == 'fulfillment':
                it['tipo'] = 'Full'
                it['packs_full'] = s_['available_quantity']
        rows = []
        for it in items.values():
            prod, cor, kit = prod_ml(conta, it['sku'])
            d = it['q30'] * kit / J
            full = it['tipo'] == 'Full'
            stk = it['packs_full'] * kit
            cob = (stk / d) if (full and d) else None
            if full and not d:
                st_ = 'Full sem venda'
            elif full:
                st_ = 'Full zerado' if stk <= 0 else ('abaixo do mín' if cob < MMIN else ('ok' if cob <= MMAX else 'acima do máx'))
            else:
                st_ = 'fora do Full' if d else 'sem venda'
            rows.append(dict(item=it['item'], sku=it['sku'], produto=prod, cor=cor, kit=kit, full=('Full' if full else 'vendedor'), estoque=(stk if full else None), q30=it['q30'], d=d, cob=cob,
                             minimo=MMIN * d, ideal=MIDEAL * d, maximo=MMAX * d, falta=max(0.0, MIDEAL * d - (stk if full else 0)), status=st_, pk=prod))
        rows.sort(key=lambda x: (0 if x['full'] == 'Full' else 1, (x['cob'] if x['cob'] is not None else 1e9), -x['d']))
        ml_rows[conta] = rows

    # ---------------- capital ----------------
    custo = custos.custo
    CAP = {}

    def cap_new(nome):
        CAP[nome] = dict(lo=0.0, mid=0.0, hi=0.0, nd=[], unid=0.0, unid_nd=0.0)

    def cap_row(nome, steps_by_prod, label):
        t = CAP[nome]
        tot = 0.0
        ok = True
        for tam, fin, cor, stp in steps_by_prod:
            c = custo(tam, fin, cor)
            if c is None:
                ok = False
                continue
            t['lo'] += c[0] * stp
            t['mid'] += c[1] * stp
            t['hi'] += c[2] * stp
            tot += c[1] * stp
            t['unid'] += stp
        if not ok:
            t['nd'].append(label)
            t['unid_nd'] += sum(x[3] for x in steps_by_prod)
            return None
        return tot

    for n in ['fabrica'] + ['fba_' + c for c in FBA['contas']] + ['shopee'] + ['ml_' + c for c in ML['ordem_contas']] + ['producao']:
        cap_new(n)
    for r in T1:
        tam, fin, cor = r['produto'].split()[:3]
        r['capital'] = cap_row('fabrica', [(tam, fin, cor, r['avail'])], r['sku'])
    for conta in FBA['contas']:
        for r in fba_rows[conta]:
            p = r['produto'].split()
            stp = r['disp'] + r['tr']
            r['capital'] = cap_row('fba_' + conta, [(p[0], p[1], r['cor'], stp)], f"{r['sku']} ({r['asin']}) {int(stp)} steps — textura não informada")
    for r in shp_rows:
        ks = r['keys']
        stp = r['estoque']
        r['capital'] = cap_row('shopee', [(k[0], k[1], k[2], stp / len(ks)) for k in ks], f"{r['sku']} ({r['item']}/{r['model']})")
    for conta in ML['ordem_contas']:
        for r in ml_rows[conta]:
            stp = r['estoque'] or 0
            pp = r['pk'].replace(' (inferido)', '').split()
            fin = pp[1]
            if not stp:
                r['capital'] = 0.0
                continue
            r['capital'] = cap_row('ml_' + conta, [(pp[0], fin, pp[2], stp)], f"{r['item']} {r['sku']} {int(stp)} steps — acabamento não identificado")

    # ================= solicitações de envio (uma quantidade por anúncio, coleta) =================
    PICKUP = b.coleta
    SNAP_CH = b.ts_wtw.date()
    PRE = PICKUP - dt.timedelta(days=1) if ENV.get('producao_ate', 'vespera') == 'vespera' else PICKUP
    TAIL = cal.uteis_ate(PRE, int(PROD['p5_dias_finais']))
    CAP_EXC_COB = SHP.get('teto_excecao_cob_dias', 15)
    CAP_MAIN = SHP.get('teto_por_anuncio') or None

    def lcm(a, c):
        return a * c // math.gcd(a, c)

    def floorL(x, L):
        return int(math.floor(x / L + 1e-9)) * L

    def ceilL(x, L):
        return int(math.ceil(x / L - 1e-9)) * L

    cands = []
    gmap = {(r['conta'], r['sku_fba']): r for r in g}
    blocked = []
    for conta in FBA['contas']:
        for r in fba_rows[conta]:
            gr = gmap.get((conta, r['sku']))
            if gr is None:
                zs = [x for x in z if x['conta'] == conta and x['sku_fba'] == r['sku'] and ZGR and x['grupo'].startswith(ZGR)]
                if not zs:
                    continue
                gr = zs[0]
            k = key_from(gr['upseller_sku']) if gr.get('upseller_sku') else None
            if k is None or not r['d']:
                continue
            if r['kit'] in KITS_BLOQ:
                blocked.append(dict(conta=conta, sku=r['sku'], asin=r['asin'], produto=r['produto'], kit=r['kit']))
                continue
            cands.append(dict(canal='fba', conta=conta, keys=[k], kit=r['kit'], stock=r['disp'] + r['tr'], d=r['d'], crit_lim=FCRIT, tgt=FBA['alvo_critico_dias'], maxd=FMAX,
                              exc_q=FBA.get('excesso_qtds', [12, 6]), sku=r['sku'], asin=r['asin'], fnsku=r['fnsku'], produto=r['produto'], cor=r['cor']))
    for r in shp_rows:
        if r['status'].startswith('sem venda') or not r['d']:
            continue
        cands.append(dict(canal='shp', conta=SHP['conta'], keys=r['keys'], kit=r['kit'], stock=r['estoque'], d=r['d'], crit_lim=SHP['critico_dias'], tgt=SHP['alvo_critico_dias'], maxd=SHP['max_dias'],
                          exc_q=SHP.get('excesso_qtds', [12, 6]), sku=r['sku'], asin=None, fnsku=None, produto=r['produto'], cor=r['cor'], item=r['item'], model=r['model'], anuncio=r['anuncio'], variacao=r['variacao']))
    for conta in ML['ordem_contas']:
        for r in ml_rows[conta]:
            if r['full'] != 'Full' or not r['d']:
                continue
            pp = r['pk'].replace(' (inferido)', '').split()
            k = (pp[0], pp[1], pp[2])
            if k not in fab:
                continue
            cands.append(dict(canal='ml', conta=conta, keys=[k], kit=r['kit'], stock=r['estoque'] or 0, d=r['d'], crit_lim=ML['critico_dias'], tgt=ML['alvo_critico_dias'], maxd=MMAX,
                              exc_q=ML.get('excesso_qtds', [12, 6]), sku=r['sku'], asin=None, fnsku=None, produto=r['pk'], cor=r['cor'], item=r['item']))
    for i, c in enumerate(cands):
        c['id'] = i
        c['L'] = lcm(BOX, c['kit'])
        c['cob_hoje'] = c['stock'] / c['d']
        c['ch_pick'] = max(0.0, c['stock'] - c['d'] * (PICKUP - SNAP_CH).days)

    def prod_by(sched, k, day):
        return sum(q for d, (kk, t), q in sched if kk == k and d <= day)

    def fab_proj(sched, campo):
        out = {}
        for k, f in fab.items():
            n = (PRE - SNAP).days
            p = prod_by(sched, k, PRE)
            out[k] = f['liq'] + p - f['d'] * n - f[campo]
        return out

    ORDEM = [(e.split(':')[0], 'crit' if e.split(':')[1] == 'critico' else 'exc') for e in ENV['ordem']]

    def allocate(sched, cap_shp):
        slack = fab_proj(sched, 'min20')
        exc_f = fab_proj(sched, 'max30')
        slack0 = dict(slack)
        res = {}
        for canal, modo in ORDEM:
            cs = [c for c in cands if c['canal'] == canal]
            if modo == 'crit':
                cs = [c for c in cs if c['cob_hoje'] < c['crit_lim']]
                cs.sort(key=lambda c: (c['cob_hoje'], -c['d']))
            else:
                cs = [c for c in cs if c['cob_hoje'] >= c['crit_lim'] and res.get(c['id'], {}).get('q', 0) == 0]
                cs.sort(key=lambda c: (-min(exc_f[k] for k in c['keys']), -c['cob_hoje']))
            for c in cs:
                L = c['L']
                nk = len(c['keys'])
                if modo == 'crit':
                    need = ceilL(max(0.0, c['tgt'] * c['d'] - c['ch_pick']), L)
                    room = floorL(c['maxd'] * c['d'] - c['ch_pick'], L)
                    want = min(need, room)
                    capped = False
                    if canal == 'shp' and cap_shp:
                        if (c['ch_pick'] + cap_shp) / c['d'] >= CAP_EXC_COB and want > cap_shp:
                            want = cap_shp
                            capped = True
                    motivo = 'crítico'
                else:
                    qs = [ceilL(x, L) for x in c['exc_q']]
                    room = floorL(c['maxd'] * c['d'] - c['ch_pick'], L)
                    m = min(min(slack[k], exc_f[k]) for k in c['keys']) * nk
                    capped = False
                    want = None
                    for qx in qs:
                        if qx <= room and qx <= m:
                            want = qx
                            break
                    if want is None:
                        continue
                    motivo = 'excesso fábrica'
                avail = max(0.0, min(slack[k] for k in c['keys'])) * nk
                q = min(want, floorL(avail, L))
                if nk > 1 and q // nk <= 0:
                    q = 0
                res[c['id']] = dict(want=want, q=q, motivo=motivo, capped=capped)
                for k in c['keys']:
                    slack[k] -= q / nk
                    exc_f[k] = max(0.0, exc_f[k] - q / nk)
        return res, slack, slack0

    def shortfall(res, slack0):
        short = collections.defaultdict(float)
        for c in cands:
            r = res.get(c['id'])
            if r and r['want'] > r['q'] and r['motivo'] == 'crítico':
                for k in c['keys']:
                    short[k] += (r['want'] - r['q']) / len(c['keys'])
        extra = {}
        for k, v in short.items():
            base = max(0.0, -slack0[k])
            e = math.ceil((v + base) / 10 - 1e-9) * 10
            if e > 0:
                extra[k] = e
        return extra

    BLOCO = int(PROD['p5_bloco_max'])

    def chunks_of(total):
        n = max(1, math.ceil(total / BLOCO))
        base = math.ceil(total / n / 10 - 1e-9) * 10
        out = []
        rest = total
        while rest > 0:
            x = min(base, rest)
            out.append(x)
            rest -= x
        return out

    NAO_COUBE = []

    def place_extra(extra, sched):
        tot = {d: 0 for d in TAIL}
        cor = {d: collections.Counter() for d in TAIL}
        for d, key, q in sched:
            if d in tot:
                tot[d] += q
                cor[d][key[0][2]] += q
        items = []
        for k, v in extra.items():
            for ch in chunks_of(v):
                items.append((k, ch))
        items.sort(key=lambda x: -x[1])
        placed = []
        for k, ch in items:
            ok = [d for d in TAIL if cap(d) - tot[d] >= ch and COR_MAX * cap(d) - cor[d][k[2]] >= ch]
            if not ok:
                NAO_COUBE.append((k, ch))
                continue
            d = sorted(ok, key=lambda d: (0 if any(kk[0] == k for dd, kk, q in sched if dd == d) or any(p[0] == d and p[1] == k for p in placed) else 1, d))[0]
            tot[d] += ch
            cor[d][k[2]] += ch
            placed.append((d, k, ch))
        agg_ = collections.OrderedDict()
        for d, k, ch in placed:
            agg_[(d, k)] = agg_.get((d, k), 0) + ch
        return [(d, k, ch) for (d, k), ch in agg_.items()]

    res0, _, s0 = allocate(sch, CAP_MAIN)
    extra = shortfall(res0, s0) if ENV.get('producao_extra_para_criticos', True) else {}
    placed = place_extra(extra, sch) if extra else []
    for d, k, ch in placed:
        sch.append((d, (k, 5), ch))
    res_main, _, _ = allocate(sch, CAP_MAIN)
    res_nocap, _, _ = allocate(sch, None)

    TOTAL_FILA = sum(q for _, _, q in sch)
    FIM = max(x[0] for x in sch) if sch else INICIO
    dias = collections.OrderedDict()
    for d, key, q in sch:
        dias.setdefault(d, []).append((key, q))
    dias = {d: ordena_dia(it) for d, it in dias.items()}
    sku_dias = collections.defaultdict(list)
    for d, key, q in sch:
        sku_dias[key[0]].append((d, key[1], q))
    for k, f in fab.items():
        ds = sorted(sku_dias.get(k, []))
        f['fila'] = sum(q for _, _, q in ds)
        f['pronto'] = ds[-1][0] if ds else None
        f['primeiro'] = ds[0][0] if ds else None
        f['dias_prod'] = sorted({x[0] for x in ds})
        f['q5'] = sum(q for _, t, q in ds if t == 5)
    for r in T1:
        f = fab[key_from(r['sku'])]
        r['fila'] = f['fila']
        r['dias'] = ', '.join(x.strftime('%d/%m') for x in f['dias_prod']) if f['fila'] else ''
        r['pronto'] = f['pronto'].strftime('%d/%m') if f['pronto'] else ''
    for d, it in dias.items():
        cores = collections.Counter()
        for (k, t), q in it:
            cores[k[2]] += q
        if len(cores) < 2:
            warnings.append(f"dia {d.strftime('%d/%m')} com uma só cor ({', '.join(cores)})")
    atrasados = [(' '.join(k), t) for k in fab for t in (3, 4) if tier_q[k][t] and max(d for d, kk, q in sch if kk == (k, t)) > PRE]
    for k, t in atrasados:
        warnings.append(f"lote P{t} de {k} fica pronto depois da véspera da coleta")
    ruptura_antes = [(' '.join(k), f['rompe'], f['primeiro']) for k, f in fab.items() if f['fila'] and f['rompe'] and f['primeiro'] > f['rompe']]

    def stock_end(k, day):
        f = fab[k]
        n = (day - SNAP).days
        return f['liq'] - f['d'] * n + sum(q for d, (kk, t), q in sch if kk == k and d <= day)

    HORIZ = SNAP + dt.timedelta(days=int(ENV.get('pronto_em_horizonte_dias', 60)))

    def pronto_em(res):
        cum = collections.defaultdict(float)
        out = {}
        seq = []
        for canal, modo in ORDEM:
            cs = [c for c in cands if c['canal'] == canal and c['id'] in res and res[c['id']]['q'] > 0 and (('crit' if res[c['id']]['motivo'] == 'crítico' else 'exc') == modo)]
            cs.sort(key=lambda c: (c['cob_hoje'], -c['d']))
            seq += cs
        for c in seq:
            nk = len(c['keys'])
            q = res[c['id']]['q']
            for k in c['keys']:
                cum[k] += q / nk
            found = None
            ddx = SNAP
            while ddx <= HORIZ:
                if all(stock_end(k, ddx) - fab[k]['min20'] >= cum[k] - 1e-6 for k in c['keys']):
                    found = ddx
                    break
                ddx += dt.timedelta(days=1)
            out[c['id']] = found
        return out

    pronto_main = pronto_em(res_main)
    pronto_nocap = pronto_em(res_nocap)

    def rec(c, res, pronto):
        r = res[c['id']]
        q = r['q']
        p = pronto.get(c['id'])
        return dict(canal=c['canal'], conta=c['conta'], asin=c['asin'], fnsku=c['fnsku'], item=c.get('item'), model=c.get('model'), anuncio=c.get('anuncio'), variacao=c.get('variacao'),
                    sku=c['sku'], produto=c['produto'], cor=c['cor'], kit=c['kit'], q=q, want=r['want'], caixas=q / BOX, packs=(q // c['kit'] if c['kit'] > 1 else None),
                    cob_hoje=c['cob_hoje'], cob_apos=(c['ch_pick'] + q) / c['d'], motivo=r['motivo'], capped=r['capped'],
                    pronto=(p.strftime('%d/%m') if p else ''), pronto_iso=(p.isoformat() if p else ''), em_estoque=(p is not None and p <= SNAP), depois_coleta=(p is not None and p > PRE))

    def lista(res, pronto):
        return [rec(c, res, pronto) for c in cands if c['id'] in res and res[c['id']]['q'] > 0]

    env_main = lista(res_main, pronto_main)
    env_nocap = lista(res_nocap, pronto_nocap)
    mlfull = [dict(conta=conta, item=r['item'], sku=r['sku'], produto=r['produto'], kit=r['kit'], estoque=r['estoque'], q30=r['q30'], d=r['d'], status=r['status'], cor=r['cor'])
              for conta in ml_rows for r in ml_rows[conta] if r['full'] == 'Full']
    PROD_CAP = {}
    CAP['producao'] = dict(lo=0.0, mid=0.0, hi=0.0, nd=[], unid=0.0, unid_nd=0.0)
    for d, it in dias.items():
        for (k, t), q in it:
            cc = custo(k[0], k[1], k[2])
            PROD_CAP[(d, k, t)] = cc[1] * q
            for i, x in enumerate(cc):
                CAP['producao'][('lo', 'mid', 'hi')[i]] += x * q
            CAP['producao']['unid'] += q

    # ---- saídas no mesmo formato da v9 (calc + extra) ----
    calc = dict(T1=T1, fba=fba_rows, shp=shp_rows, ml=ml_rows,
                dias={d.isoformat(): [(' '.join(k), t, q, fab[k]['sku'], prio_rotulo(k, t)) for (k, t), q in it] for d, it in dias.items()},
                fim=str(FIM), total=TOTAL_FILA, omit_fba=dict(omit_fba))
    extra_out = dict(env=env_main, env_nocap=env_nocap, mlfull=mlfull, cap=CAP,
                     prod_cap={d.isoformat(): [PROD_CAP[(d, k, t)] for (k, t), q in it] for d, it in dias.items()},
                     extra={' '.join(k): v for k, v in extra.items()}, placed=[(d.strftime('%d/%m'), ' '.join(k), ch) for d, k, ch in placed],
                     cap_shopee=CAP_MAIN, nao_coube=[(' '.join(k), ch) for k, ch in NAO_COUBE], cap_exc_cob=CAP_EXC_COB, pickup=PICKUP.strftime('%d/%m/%Y'), box=BOX)
    envios_csv = [dict(canal=r['canal'], conta=r['conta'], asin=r['asin'] or '', item=r['item'] or '', model=r['model'] or '', produto=r['produto'], kit=r['kit'], solicitar=r['q'], caixas=r['caixas'],
                       cob_hoje=round(r['cob_hoje'], 1), cob_apos=round(r['cob_apos'], 1), motivo=r['motivo'], pronto=r['pronto']) for r in env_main]
    prod_csv = []
    for d, it in dias.items():
        for (k, t), q in it:
            prod_csv.append(dict(dia=d.strftime('%d/%m'), sku=fab[k]['sku'], produto=' '.join(k), qtd=q, prioridade=prio_rotulo(k, t)))
    ctx = dict(SNAP=SNAP, SNAP_CH=SNAP_CH, PICKUP=PICKUP, PRE=PRE, TAIL=TAIL, INICIO=INICIO, FIM=FIM, cal=cal, custos=custos,
               blocked_kit=blocked, warnings=warnings, ruptura_antes=ruptura_antes, fab=fab, abater=abater)
    return dict(calc=calc, extra=extra_out, envios_csv=envios_csv, prod_csv=prod_csv, ctx=ctx)
