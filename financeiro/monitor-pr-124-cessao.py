#!/usr/bin/env python3
"""Fingerprint estável do PR #124 / issue #123 até merge e Deploy Finance Tenant.

Sem timestamps. stdout idêntico = o monitor não acorda o agente.
"""
from __future__ import annotations

import json
import subprocess

REPO = "vinihuge/UpsellerScrapper"
PR = "124"
ISSUE = "123"
DEPLOY = "Deploy Finance Tenant"


def gh_json(args: list[str]) -> dict | list:
    out = subprocess.check_output(["gh", *args], text=True)
    return json.loads(out or "{}")


def checks_sig(pr: str) -> str:
    try:
        raw = subprocess.check_output(
            ["gh", "pr", "checks", pr, "-R", REPO],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.CalledProcessError as exc:
        raw = (exc.stdout or "") + (exc.stderr or "")
    lines = []
    for ln in raw.splitlines():
        parts = ln.split()
        if not parts:
            continue
        name = parts[0]
        status = parts[1] if len(parts) > 1 else "?"
        lines.append(f"{name}:{status}")
    return ",".join(sorted(lines)) or "none"


def deploy_sig(sha: str) -> str:
    if not sha:
        return "none"
    data = gh_json(
        [
            "run",
            "list",
            "-R",
            REPO,
            "--workflow",
            DEPLOY,
            "--limit",
            "20",
            "--json",
            "headSha,conclusion,status,databaseId",
        ]
    )
    for run in data if isinstance(data, list) else []:
        if run.get("headSha") == sha:
            return f"{run.get('databaseId')}:{run.get('status')}:{run.get('conclusion') or ''}"
    return "none"


def main() -> None:
    pr = gh_json(
        [
            "pr",
            "view",
            PR,
            "-R",
            REPO,
            "--json",
            "state,headRefOid,mergedAt,mergeable,mergeCommit",
        ]
    )
    if not isinstance(pr, dict):
        raise SystemExit("pr json")
    issue = gh_json(["issue", "view", ISSUE, "-R", REPO, "--json", "state"])
    if not isinstance(issue, dict):
        raise SystemExit("issue json")
    sha = str(pr.get("headRefOid") or "")
    merge_sha = ""
    mc = pr.get("mergeCommit") or {}
    if isinstance(mc, dict):
        merge_sha = str(mc.get("oid") or "")
    deploy_sha = merge_sha or (sha if pr.get("state") == "MERGED" else "")
    print(
        "pr={state} sha={sha} merged={merged} mergeable={mergeable} "
        "checks={checks} issue={issue} deploy={deploy}".format(
            state=pr.get("state"),
            sha=sha,
            merged=pr.get("mergedAt") or "no",
            mergeable=pr.get("mergeable"),
            checks=checks_sig(PR),
            issue=issue.get("state"),
            deploy=deploy_sig(deploy_sha),
        )
    )


if __name__ == "__main__":
    main()
