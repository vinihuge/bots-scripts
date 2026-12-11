#!/usr/bin/env bash
# Deterministic monitor for Quality Gate on PR #3445 HEAD 05491c46.
# No timestamps. Output change wakes the cron agent.
set -euo pipefail
gh pr view 3445 -R WetrackWise/wetrackwise --json headRefOid,state,statusCheckRollup --jq '
  (.headRefOid) + "|" + (.state) + "|" +
  (
    [
      .statusCheckRollup[]
      | select(.name | test("Quality Gate — (static|backend|security \\(C4\\)|stack suites|frontend)$"))
      | .name + "=" + ((.status) // "") + "/" + ((.conclusion) // "")
    ]
    | sort
    | join(";")
  )
'
