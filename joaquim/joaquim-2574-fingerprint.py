#!/usr/bin/env python3
"""Fingerprint estável do #2574. Sem relógio. O cron do Joaquim só acorda se isto mudar."""
import json
import subprocess

REPO = "WetrackWise/wetrackwise"
QUERY = """query { repository(owner:"WetrackWise", name:"wetrackwise") {
  issue(number:2574) { state subIssues(first:20) { nodes { number state } } }
} }"""


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True)


data = json.loads(gh("api", "graphql", "-f", f"query={QUERY}"))
issue = data["data"]["repository"]["issue"]
kids = sorted((n["number"], n["state"]) for n in issue["subIssues"]["nodes"])
pr = json.loads(gh("pr", "view", "3065", "--repo", REPO, "--json", "state,mergedAt,isDraft,reviewDecision"))
print(f"epic=2574 state={issue['state']}")
print("children=" + ",".join(f"{n}:{s}" for n, s in kids))
print(
    f"pr3065={pr['state']} draft={pr['isDraft']} "
    f"review={pr['reviewDecision']} merged={bool(pr.get('mergedAt'))}"
)
