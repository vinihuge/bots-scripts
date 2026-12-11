#!/bin/bash
# Lista viva de documentos abertos — entregável #3 PCP.
# Uso: ./lista-documentos.sh [args...]
# READ-ONLY. Sem push git. Sem impressão de credenciais.

AQUI="$(cd "$(dirname "$0")" && pwd)"
PERFIL="$(cd "$AQUI/.." && pwd)"

# Carrega .env do perfil (ODOO_*, UPSELLER_COOKIE, UPSELLER_DEVICE_ID, etc.)
# Usa set -a mas não set -e para tolerar comentários e linhas inócuas no .env
set -a
# shellcheck source=/dev/null
. "$PERFIL/.env" >/dev/null 2>&1 || true
set +a

cd "$AQUI" || exit 2

exec env -i \
  HOME="$HOME" \
  PATH="/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin" \
  LANG="${LANG:-en_US.UTF-8}" \
  PYTHONPATH="$AQUI" \
  PCP_UPSELLER_COOKIE="${UPSELLER_COOKIE:-}" \
  PCP_UPSELLER_DEVICEID="${UPSELLER_DEVICE_ID:-}" \
  PCP_UPSELLER_BASE_URL="${UPSELLER_BASE_URL:-https://app.upseller.com}" \
  ODOO_URL="${ODOO_URL:-}" \
  ODOO_DB="${ODOO_DB:-}" \
  ODOO_USER="${ODOO_USER:-}" \
  ODOO_PASSWORD="${ODOO_PASSWORD:-}" \
  python3 "$AQUI/lista_documentos.py" "$@"
