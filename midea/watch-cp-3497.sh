#!/usr/bin/env bash
# Deterministic monitor for control-plane-prod after PR #3497 merge.
# No timestamps. Output change wakes the cron agent.
set -euo pipefail
gh run view 39792074947 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '"\(.status)|\(.conclusion // "")|\(.headSha)"'
