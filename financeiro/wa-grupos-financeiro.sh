#!/bin/bash
# Discovery only; the ledger never acknowledges detection as processing.
exec /usr/bin/python3 "$(dirname "$0")/wa-grupos-financeiro.py" "$@"
