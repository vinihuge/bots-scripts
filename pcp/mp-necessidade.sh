#!/usr/bin/env bash
# mp-necessidade.sh — entregável #5 PCP: necessidade de matéria-prima
# Lê Odoo (read-only) e calcula MPs abaixo de MIN_DIAS de cobertura.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$(dirname "$SCRIPT_DIR")/.env"

# Load .env if present
if [[ -f "$ENV_FILE" ]]; then
  set -o allexport
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +o allexport
fi

cd "$SCRIPT_DIR"
exec python3 mp_necessidade.py "$@"
