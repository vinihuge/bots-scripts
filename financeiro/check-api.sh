#!/bin/bash
if [ -z "$FINANCE_TENANT_API_URL" ] || [ -z "$FINANCE_TENANT_API_KEY" ]; then echo "env ausente: URL=${FINANCE_TENANT_API_URL:+ok} KEY=${FINANCE_TENANT_API_KEY:+ok}" > /tmp/fin-api-check.txt; else
c=$(curl -s -o /dev/null -w '%{http_code}' -H "x-finance-tenant-key: $FINANCE_TENANT_API_KEY" "${FINANCE_TENANT_API_URL%/}/obrigacoes?limit=1"); echo "GET /obrigacoes $c" > /tmp/fin-api-check.txt; fi
cat /tmp/fin-api-check.txt
