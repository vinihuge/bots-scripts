#!/bin/bash
set -euo pipefail
exec gh run view 43054458771 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '[.status,.conclusion,.headSha] | join("|")'
