#!/usr/bin/env bash
# Deterministic monitor for pi-temu-production after PR #5219 merge.
# No timestamps. Output change wakes the cron agent.
set -euo pipefail
gh run view 45859989765 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '"\(.status)|\(.conclusion // "")|\(.headSha)"'
