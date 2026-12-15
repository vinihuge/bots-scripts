"""Regras compartilhadas de envio Full / cobertura (sem I/O)."""
from __future__ import annotations

import re

# Destinos do fluxo envio-full-excesso (ML não entra).
DESTINOS = frozenset(
    {
        'FBS Hamburgo',
        'FBS Versal',
        'FBS Omni',
        'FBA Versal',
        'FBA Hamburgo',
    }
)

# Reserva RDS que ainda ocupa o canal (GET /pcp/envio-full).
STATUS_OCUPA = frozenset(
    {
        'reservado',
        'separado',
        'aguardando_coleta',
        'em_transito',
        'em transito',
        'partial',
    }
)

ALVO_DRENAR_DIAS = 45
LIMIAR_ATENCAO_DIAS = 60


def chave_sku(sku, cfg):
    """STEP canônico (tam, fin, cor); None se fora do universo ou DEFEITO."""
    P = cfg['produto']
    S = (sku or '').upper()
    if P['sku_contem'] not in S or any(x in S for x in P.get('sku_exclui', [])):
        return None
    tams = '|'.join(P['tamanhos'])
    m = re.search(r'(' + tams + r')', S)
    if not m:
        return None
    tam = m.group(1).lower()
    fin = 'liso' if 'LISO' in S else 'texturizado'
    cores = [c for c in P['cores'] if c in S]
    if not cores:
        return None
    cor = dict(P.get('cor_nome', {})).get(cores[0], cores[0].lower())
    return tam, fin, cor


def cob_dias(estoque, venda_dia):
    """Dias de cobertura; sem venda e estoque > 0 → infinito (999)."""
    est = float(estoque or 0)
    vd = float(venda_dia or 0)
    if vd <= 0:
        return 999.0 if est > 0 else 0.0
    return est / vd