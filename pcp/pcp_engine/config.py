"""Carrega o config TOML (tomllib no Python >= 3.11; tomli vendorizado no 3.8–3.10)."""
import copy
import os

try:  # Python 3.11+
    import tomllib as _toml
except ImportError:  # pragma: no cover - Python 3.8–3.10 (ex.: python3 do macOS)
    from ._vendor import tomli as _toml

from .errors import UsageError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_toml(path):
    try:
        with open(path, "rb") as f:
            return _toml.load(f)
    except FileNotFoundError:
        raise UsageError(f"arquivo não encontrado: {path}")
    except Exception as e:  # erro de sintaxe TOML
        raise UsageError(f"TOML inválido em {path}: {e}")


def _parse_value(s):
    try:
        return _toml.loads(f"v = {s}")["v"]
    except Exception:
        return s


def apply_overrides(cfg, sets):
    """--set secao.chave=valor (valor em sintaxe TOML; texto sem aspas vira string)."""
    cfg = copy.deepcopy(cfg)
    for item in sets or []:
        if "=" not in item:
            raise UsageError(f"--set precisa de chave=valor: {item}")
        k, v = item.split("=", 1)
        parts = k.strip().split(".")
        node = cfg
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        node[parts[-1]] = _parse_value(v.strip())
    return cfg


def load_config(path, sets=None):
    cfg = load_toml(path)
    cfg = apply_overrides(cfg, sets)
    cfg["_path"] = os.path.abspath(path)
    validate(cfg)
    return cfg


REQUIRED = {
    "produto": ["sku_contem", "tamanhos", "cores", "caixa_steps"],
    "fabrica": ["min_dias", "max_dias", "ideal_dias", "buffer_fila_dias", "critico_cob_dias", "critico_venda_min_dia"],
    "producao": ["lote_multiplo", "fatia_max_dia", "max_dias_fatia", "cor_max_frac_dia", "p5_bloco_max", "p5_dias_finais"],
    "calendario": ["dias_uteis", "feriados", "capacidade"],
    "fba": ["contas", "min_dias", "ideal_dias", "max_dias", "critico_dias", "alvo_critico_dias", "kits_bloqueados"],
    "shopee_full": ["loja", "fator_vendedor", "corte_steps_30d", "critico_dias", "alvo_critico_dias", "max_dias"],
    "ml_full": ["lojas", "critico_dias", "alvo_critico_dias", "max_dias"],
    "envio": ["ordem"],
    "saida_manual": ["obrigatoria"],
    "snapshots": ["max_defasagem_min"],
    "capital": ["fonte"],
    "tapete": ["sku_prefixo", "meta_dias", "venda_base_dias", "venda_info_dias"],
}


def validate(cfg):
    for sec, keys in REQUIRED.items():
        if sec not in cfg:
            raise UsageError(f"config: falta a seção [{sec}]")
        for k in keys:
            if k not in cfg[sec]:
                raise UsageError(f"config: falta {sec}.{k}")
    if not cfg["calendario"]["capacidade"]:
        raise UsageError("config: calendario.capacidade vazio")
    if cfg["capital"]["fonte"] not in ("planilha", "custo_step"):
        raise UsageError("config: capital.fonte deve ser 'planilha' ou 'custo_step'")
    if cfg["tapete"].get("vai_para_full"):
        raise UsageError("config: tapete.vai_para_full = true não é suportado (regra: tapete nunca vai para Full)")
    for e in cfg["envio"]["ordem"]:
        c, m = e.split(":")
        if c not in ("fba", "shp", "ml") or m not in ("critico", "excesso"):
            raise UsageError(f"config: envio.ordem item inválido {e}")


def resolve(cfg, path):
    """Caminho relativo no config = relativo à raiz do pcp-engine."""
    if not path:
        return path
    return path if os.path.isabs(path) else os.path.join(ROOT, path)
