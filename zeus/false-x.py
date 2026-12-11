#!/usr/bin/env python3
"""Classify open PR check failures: false X (job never started) vs real."""
import json
import subprocess

REPO = "WetrackWise/wetrackwise"


def gh(*args):
    out = subprocess.check_output(["gh", *args], text=True)
    return json.loads(out) if out.strip() else None


def main():
    prs = gh(
        "pr", "list", "--repo", REPO, "--state", "open", "--limit", "30",
        "--json", "number,isDraft,title,statusCheckRollup,updatedAt",
    )
    false_n = real_n = 0
    for pr in prs:
        if pr.get("isDraft"):
            continue
        fails = []
        for c in pr.get("statusCheckRollup") or []:
            if c.get("conclusion") == "FAILURE" or (
                c.get("status") == "COMPLETED" and c.get("conclusion") not in (None, "SUCCESS", "SKIPPED", "NEUTRAL")
            ):
                if c.get("conclusion") == "FAILURE":
                    fails.append(c)
        if not fails:
            continue
        kinds = []
        for c in fails:
            url = (c.get("detailsUrl") or "")
            job_id = url.rstrip("/").split("/")[-1] if "/job/" in url else ""
            runner, steps, labels = "", 0, []
            if job_id.isdigit():
                job = gh("api", f"repos/{REPO}/actions/jobs/{job_id}")
                runner = job.get("runner_name") or ""
                steps = len(job.get("steps") or [])
                labels = job.get("labels") or []
            false = (not runner) and steps == 0 and ("ubuntu-latest" in labels or not labels)
            kinds.append("FALSE" if false else "REAL")
        kind = "FALSE" if kinds and all(k == "FALSE" for k in kinds) else "REAL"
        if kind == "FALSE":
            false_n += 1
        else:
            real_n += 1
        print(f"{kind} #{pr['number']} {pr['title'][:80]}")
    print(f"TOTAL false={false_n} real={real_n}")


if __name__ == "__main__":
    main()
