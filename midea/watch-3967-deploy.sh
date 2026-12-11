#!/bin/bash
set -euo pipefail
exec gh run view 41069768809 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '[.status,.conclusion,.headSha] | join("|")'
