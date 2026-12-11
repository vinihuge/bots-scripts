#!/usr/bin/env bash
# Deterministic monitor for pi-* production after PR #3445 squash 4523194d.
# No timestamps. Output change wakes the cron agent.
set -euo pipefail
REPO=WetrackWise/wetrackwise
for id in 39817334047 39817334227 39817334159 39817334256 39817334275; do
  gh run view "$id" -R "$REPO" --json name,status,conclusion,headSha \
    --jq '"\(.name)|\(.status)|\(.conclusion // "")|\(.headSha)"'
done
