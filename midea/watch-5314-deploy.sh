#!/usr/bin/env bash
# Deterministic monitor for pi-tiktokshop-production after PR #5314 merge.
# No timestamps. Output change wakes the cron agent.
set -euo pipefail
gh run view 46104076149 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '"\(.status)|\(.conclusion // "")|\(.headSha)"'
