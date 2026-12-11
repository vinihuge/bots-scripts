#!/usr/bin/env bash
# Deterministic monitor for PR #4589 squash 2dbbd64d5f2d9edb715787c7d96b5137aa5d0c4e.
# No timestamps. Output change wakes the cron agent.
set -euo pipefail
pi=$(gh run view 43429000040 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '[.status,(.conclusion // ""),.headSha] | join("|")')
olap=$(gh run view 43429000037 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '[.status,(.conclusion // ""),.headSha] | join("|")')
printf 'pi-shopee-production|%s\nwe-olap-prod|%s\n' "$pi" "$olap"
