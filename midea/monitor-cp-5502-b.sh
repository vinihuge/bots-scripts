#!/bin/bash
# Deterministic fingerprint for control-plane-prod after PR 5502 (successor of cancelled 46769203536).
# No timestamps. SHA esperado do deploy: squash irmão que contém 748812c.
gh run view 46771303289 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '[.status, (.conclusion // ""), .headSha] | join("|")'
