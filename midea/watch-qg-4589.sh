#!/usr/bin/env bash
# Deterministic monitor for Quality Gate + gitleaks on PR #4589 SHA 37ad9d376.
# No timestamps. Output change wakes the cron agent.
set -euo pipefail
qg=$(gh run view 43425064762 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '[.status,(.conclusion // ""),.headSha] | join("|")')
gl=$(gh run view 43425064986 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '[.status,(.conclusion // ""),.headSha] | join("|")')
printf 'qg|%s\ngl|%s\n' "$qg" "$gl"
