#!/bin/bash
# Wrapper do motor PCP no Hermes: liga a sessão do UpSeller do profile pcp (UPSELLER_COOKIE/UPSELLER_DEVICE_ID do .env)
# e o acesso WTW (.env.wtw) ao motor, sem imprimir segredos e sem passar os demais segredos do profile (Slack, Odoo) ao processo.
# Uso: ./pcp-run.sh run --online --coleta AAAA-MM-DD --manifest-base inputs/<pasta anterior>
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
  python3 "$AQUI/pcp.py" "$@"
