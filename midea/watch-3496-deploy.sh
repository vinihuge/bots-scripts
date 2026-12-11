#!/bin/bash
# Deterministic deploy watch for PR #3496 squash 861ea5a13. No timestamps.
set -euo pipefail
REPO=WetrackWise/wetrackwise
for id in 39791765341 39791765273; do
  gh run view "$id" -R "$REPO" --json name,status,conclusion,headSha \
    --jq '"\(.name)|\(.status)|\(.conclusion // "")|\(.headSha)"'
done
