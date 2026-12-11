#!/usr/bin/env bash
# Deterministic monitor for control-plane-prod after PR #3515 merge.
# No timestamps. Output change wakes the cron agent.
set -euo pipefail
gh run view 40030794189 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '"\(.status)|\(.conclusion // "")|\(.headSha)"'
