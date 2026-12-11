#!/usr/bin/env bash
# Deterministic monitor for control-plane-prod after PR #3364 merge.
# No timestamps. Output change wakes the cron agent.
set -euo pipefail
gh run view 39528587902 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '"\(.status)|\(.conclusion // "")|\(.headSha)"'
