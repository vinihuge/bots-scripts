#!/usr/bin/env bash
# Deterministic monitor for PR #5672 squash 2f2bde7d.
# No timestamps. Output change wakes the cron agent.
set -euo pipefail
REPO=WetrackWise/wetrackwise
for id in 47451446628 47451446505 47451446498 47451446503 47451446594 47451446571; do
  gh run view "$id" -R "$REPO" --json name,status,conclusion,headSha \
    --jq '"\(.name)|\(.status)|\(.conclusion // "")|\(.headSha)"'
done
