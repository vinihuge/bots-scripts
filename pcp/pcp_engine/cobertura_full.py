"""Cobertura Full >60d — funções puras (sem I/O)."""
from __future__ import annotations

import inspect

from . import envio_full as EF


def _cob_dias(estoque, venda_dia, tr=0):
    """Aceita cob_dias(est, vd) e cob_dias(disp, tr, vd)."""
    n = len(inspect.signature(EF.cob_dias).parameters)
    if n >= 3:
        return EF.cob_dias(estoque, tr, venda_dia)
    return EF.cob_dias(estoque, venda_dia)

# Ordem fixa das 7 lojas Full mapeadas no WTW.
LOJAS = (
    ('FBS Hamburgo', 'fbs', 'Hamburgo'),
    ('FBS Versal', 'fbs', 'Versal'),
    ('FBS Omni', 'fbs', 'Omni'),
    ('FBA Versal', 'fba', 'Versal'),
    ('FBA Hamburgo', 'fba', 'Hamburgo'),
    ('ML Full Versal', 'ml', 'Versal'),
    ('ML Full Hamburgo', 'ml', 'Hamburgo'),
)

LOJA_POR_CHAVE = {(tipo, conta): rotulo for rotulo, tipo, conta in LOJAS}

FBS_CONN_ENV = {
    'Hamburgo': 'PCP_WTW_CONN_SHOPEE_HAMBURGO',
    'Versal': 'PCP_WTW_CONN_SHOPEE_VERSAL',
    'Omni': 'PCP_WTW_CONN_SHOPEE_OMNI',
}


def faixa(cob_tot, venda_dia):
    if venda_dia <= 0 and cob_tot >= 999:
        return 'parado'
    if cob_tot > 180:
        return 'parado'
    if cob_tot > 90:
        return 'crítico'
    if cob_tot > EF.LIMIAR_ATENCAO_DIAS:
        return 'atenção'
    return 'ok'


def excesso_steps(tot, venda_dia, alvo=None):
    alvo = EF.ALVO_DRENAR_DIAS if alvo is None else alvo
    t = float(tot or 0)
    vd = float(venda_dia or 0)
    if vd <= 0:
        return t
    return max(0.0, t - alvo * vd)


def linha_atencao(cob_tot):
    return float(cob_tot) > EF.LIMIAR_ATENCAO_DIAS or float(cob_tot) >= 999


def montar_linha(loja, sku, anuncio, disp, a_caminho, reserva, venda_dia):
    disp = float(disp or 0)
    ac = float(a_caminho or 0)
    res = float(reserva or 0)
    tot = disp + ac + res
    vd = float(venda_dia or 0)
    cob_disp = _cob_dias(disp, vd)
    cob_tot = _cob_dias(tot, vd)
    exc = excesso_steps(tot, vd)
    return dict(
        loja=loja,
        sku=sku,
        anuncio=anuncio or '',
        disp=round(disp, 3),
        a_caminho=round(ac, 3),
        reserva=round(res, 3),
        tot=round(tot, 3),
        venda_dia=round(vd, 4),
        cob_disp=round(cob_disp, 2) if cob_disp < 999 else 999,
        cob_tot=round(cob_tot, 2) if cob_tot < 999 else 999,
        excesso=round(exc, 3),
        faixa=faixa(cob_tot, vd),
        atencao=linha_atencao(cob_tot),
    )


def ordenar_linhas(rows):
    return sorted(
        rows,
        key=lambda r: (-(r['cob_tot'] if r['cob_tot'] < 999 else 1e9), -r['excesso'], r['sku']),
    )


def linha_tem_excesso(r):
    return float(r.get('excesso') or 0) > 0


def lojas_relatorio_excesso(por_loja):
    """Por loja, só linhas com excesso_steps > 0; omite lojas vazias."""
    out = {}
    omitidas = 0
    for nome, linhas in (por_loja or {}).items():
        exc = [r for r in linhas if linha_tem_excesso(r)]
        omitidas += len(linhas) - len(exc)
        if exc:
            out[nome] = ordenar_linhas(exc)
    return out, omitidas


def reserva_por_loja_sku(registros_rds, loja_rotulo):
    """Soma quantidades RDS com status ocupando o canal, por SKU."""
    out = {}
    for it in registros_rds or []:
        if (it.get('loja') or it.get('canal') or '') != loja_rotulo:
            continue
        st = str(it.get('status') or '').lower()
        if st not in EF.STATUS_OCUPA:
            continue
        sku = it.get('sku') or ''
        if not sku:
            continue
        out[sku] = out.get(sku, 0.0) + float(it.get('quantidade') or it.get('qtd') or 0)
    return out


def cobertura_canal(linhas):
    tot = sum(float(r.get('tot') or 0) for r in linhas)
    vd = sum(float(r.get('venda_dia') or 0) for r in linhas)
    return _cob_dias(tot, vd)


def avisos_envio_excesso(loja_rotulo, linhas):
    if loja_rotulo not in EF.DESTINOS:
        return []
    cob = cobertura_canal(linhas)
    if cob > EF.ALVO_DRENAR_DIAS:
        return [
            f'{loja_rotulo}: cobertura agregada do canal {cob:.0f}d > {EF.ALVO_DRENAR_DIAS}d — '
            'envio-full-excesso não deve enviar mais para este destino.'
        ]
    return []