#!/usr/bin/env bash
# Deterministic monitor for control-plane-prod after PR #4211 merge.
# No timestamps. Output change wakes the cron agent.
set -euo pipefail
gh run view 41636351113 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '"\(.status)|\(.conclusion // "")|\(.headSha)"'
