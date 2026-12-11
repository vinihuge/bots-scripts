#!/bin/bash
set -euo pipefail
gh pr view 3663 -R WetrackWise/wetrackwise --json state,isDraft,headRefOid,statusCheckRollup --jq '
  . as $p
  | ($p.statusCheckRollup // [])
  | map(select(.name | test("static"; "i")))
  | first
  | "\($p.state)|draft=\($p.isDraft)|\($p.headRefOid)|static=\(.status // "missing")|\(.conclusion // "none")|\(.name // "none")"
'
