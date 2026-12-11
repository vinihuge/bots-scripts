#!/usr/bin/env bash
# Deterministic monitor for pi-shopee-production after PR #3488 merge.
# No timestamps. Output change wakes the cron agent.
set -euo pipefail
gh run view 40031053049 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '"\(.status)|\(.conclusion // "")|\(.headSha)"'
