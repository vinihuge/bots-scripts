#!/bin/bash
# Deterministic fingerprint for control-plane-prod after PR 5502 squash.
# No timestamps.
gh run view 46769203536 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '[.status, (.conclusion // ""), .headSha] | join("|")'
