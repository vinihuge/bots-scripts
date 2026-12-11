#!/bin/bash
set -euo pipefail
gh run view 46667600613 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '[.status,.conclusion,.headSha] | join("|")'
