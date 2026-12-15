#!/bin/bash
# Diagnóstico cobertura Full >60d. WTW + RDS GET (opcional --sem-rds). Sem Slack.
# Uso: ./analise-cobertura-full.sh [--sem-rds]
AQUI="$(cd "$(dirname "$0")" && pwd)"
PERFIL="$(cd "$AQUI/.." && pwd)"
set -a
. "$PERFIL/.env" >/dev/null 2>&1
. "$AQUI/.env.wtw" 2>/dev/null || true
set +a
cd "$AQUI" || exit 2
exec env -i HOME="$HOME" PATH="/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin" LANG="${LANG:-en_US.UTF-8}" \
  PCP_WTW_USERNAME="${PCP_WTW_USERNAME:-}" PCP_WTW_PASSWORD="${PCP_WTW_PASSWORD:-}" PCP_WTW_CLIENT_ID="${PCP_WTW_CLIENT_ID:-}" \
  PCP_WTW_CONN_AMAZON_VERSAL="${PCP_WTW_CONN_AMAZON_VERSAL:-}" PCP_WTW_CONN_AMAZON_HAMBURGO="${PCP_WTW_CONN_AMAZON_HAMBURGO:-}" \
  PCP_WTW_CONN_SHOPEE_VERSAL="${PCP_WTW_CONN_SHOPEE_VERSAL:-}" PCP_WTW_CONN_SHOPEE_HAMBURGO="${PCP_WTW_CONN_SHOPEE_HAMBURGO:-}" \
  PCP_WTW_CONN_SHOPEE_OMNI="${PCP_WTW_CONN_SHOPEE_OMNI:-}" \
  PCP_WTW_CONN_ML_VERSAL="${PCP_WTW_CONN_ML_VERSAL:-}" PCP_WTW_CONN_ML_HAMBURGO="${PCP_WTW_CONN_ML_HAMBURGO:-}" \
  PCP_RDS_BASE_URL="${PCP_RDS_BASE_URL:-}" PCP_RDS_ID_TOKEN="${PCP_RDS_ID_TOKEN:-}" \
  python3 "$AQUI/analise_cobertura_full.py" "$@"