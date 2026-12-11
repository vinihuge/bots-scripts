#!/bin/bash
set -euo pipefail
exec gh run view 40984403538 -R WetrackWise/wetrackwise --json status,conclusion,headSha --jq '[.status,.conclusion,.headSha] | join("|")'
