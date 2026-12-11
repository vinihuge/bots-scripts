#!/usr/bin/env bash
# Deterministic monitor for PR #4896 squash 5a18dd302b4a67bc020cf0a3818f14d80e55d6f6.
# No timestamps. Output change wakes the cron agent.
set -euo pipefail
pi=$(gh run view 44583583787 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '[.status,(.conclusion // ""),.headSha] | join("|")')
printf 'pi-shopee-production|%s\n' "$pi"
