#!/bin/bash
set -euo pipefail
exec gh run view 41181458886 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '[.status,.conclusion,.headSha] | join("|")'
