"""GET /pcp/envio-full (somente leitura). Falha não aborta o diagnóstico de cobertura."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from ..errors import ApiError


def _token(env=None):
    env = env or os.environ
    return (
        env.get('PCP_RDS_ID_TOKEN')
        or env.get('PCP_RDS_BEARER')
        or env.get('PCP_WTW_ID_TOKEN')
        or ''
    ).strip()


def listar(cfg, env=None, log=print, timeout_s=60):
    """Lista registros de envio Full no RDS. Levanta ApiError em falha HTTP/rede."""
    env = env or os.environ
    online = (cfg.get('online') or {}).get('rds') or {}
    base = (env.get('PCP_RDS_BASE_URL') or online.get('base_url') or '').rstrip('/')
    if not base:
        raise ApiError('RDS envio-full: falta PCP_RDS_BASE_URL ou [online.rds].base_url')
    tok = _token(env)
    if not tok:
        raise ApiError('RDS envio-full: falta token (PCP_RDS_ID_TOKEN ou PCP_WTW_ID_TOKEN)')
    path = online.get('envio_full_path') or '/pcp/envio-full'
    url = base + path
    req = urllib.request.Request(url, headers={'Accept': 'application/json', 'Authorization': f'Bearer {tok}'})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as r:
            body = r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode('utf-8', 'replace')
        except Exception:
            body = ''
        raise ApiError(f'RDS envio-full: HTTP {e.code}: {body[:200]}')
    except urllib.error.URLError as e:
        raise ApiError(f'RDS envio-full: rede: {getattr(e, "reason", e)}')
    try:
        data = json.loads(body) if body else []
    except json.JSONDecodeError:
        raise ApiError('RDS envio-full: resposta não é JSON')
    if isinstance(data, dict):
        for k in ('items', 'data', 'registros', 'list'):
            if isinstance(data.get(k), list):
                return data[k]
        return []
    if isinstance(data, list):
        return data
    raise ApiError('RDS envio-full: formato inesperado')