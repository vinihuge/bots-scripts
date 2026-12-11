#!/bin/bash
set -euo pipefail
exec gh run view 41136153366 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '[.status,.conclusion,.headSha] | join("|")'
