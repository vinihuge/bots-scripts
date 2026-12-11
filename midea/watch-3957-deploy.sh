#!/bin/bash
set -euo pipefail
gh run view 40965948456 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '[.status,.conclusion,.headSha] | join("|")'
