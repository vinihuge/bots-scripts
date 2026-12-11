#!/usr/bin/env bash
# Deterministic monitor for pi-shopee-production after PR #3359 merge.
# No timestamps. Output change wakes the cron agent.
set -euo pipefail
gh run view 39513692454 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '"\(.status)|\(.conclusion // "")|\(.headSha)"'
