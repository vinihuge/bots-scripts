#!/bin/bash
# Análise do dia (produzir hoje + envio Full hoje). Passa Upseller + WTW + Odoo. Sem Slack.
# Uso: ./analise-hoje.sh
AQUI="$(cd "$(dirname "$0")" && pwd)"
PERFIL="$(cd "$AQUI/.." && pwd)"
set -a
. "$PERFIL/.env" >/dev/null 2>&1
. "$AQUI/.env.wtw"
set +a
cd "$AQUI" || exit 2
exec env -i HOME="$HOME" PATH="/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin" LANG="${LANG:-en_US.UTF-8}" \
  PCP_UPSELLER_COOKIE="${UPSELLER_COOKIE:-}" PCP_UPSELLER_DEVICEID="${UPSELLER_DEVICE_ID:-}" \
  PCP_UPSELLER_BASE_URL="${UPSELLER_BASE_URL:-https://app.upseller.com}" \
  PCP_WTW_USERNAME="${PCP_WTW_USERNAME:-}" PCP_WTW_PASSWORD="${PCP_WTW_PASSWORD:-}" PCP_WTW_CLIENT_ID="${PCP_WTW_CLIENT_ID:-}" \
  PCP_WTW_CONN_AMAZON_VERSAL="${PCP_WTW_CONN_AMAZON_VERSAL:-}" PCP_WTW_CONN_AMAZON_HAMBURGO="${PCP_WTW_CONN_AMAZON_HAMBURGO:-}" \
  PCP_WTW_CONN_SHOPEE_VERSAL="${PCP_WTW_CONN_SHOPEE_VERSAL:-}" PCP_WTW_CONN_ML_VERSAL="${PCP_WTW_CONN_ML_VERSAL:-}" \
  PCP_WTW_CONN_ML_HAMBURGO="${PCP_WTW_CONN_ML_HAMBURGO:-}" \
  ODOO_URL="${ODOO_URL:-}" ODOO_DB="${ODOO_DB:-}" ODOO_USER="${ODOO_USER:-}" ODOO_PASSWORD="${ODOO_PASSWORD:-}" \
  python3 "$AQUI/analise_hoje.py" "$@"
