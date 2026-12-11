#!/usr/bin/env python3
"""Deterministic status of T0 #2210 sandbox payments. No secrets, no timestamps."""
import json, os, subprocess, urllib.request, urllib.error

IDS = [
    "pay_or5rzjobptqkicte",  # avulsa
    "pay_p78l3lpw6n0o6nf1",  # assinatura
    "pay_rlh99mto1tzwzq0k",  # recusa
]

env = os.environ.copy()
env["AWS_PROFILE"] = "wetrackwise"
env["AWS_DEFAULT_REGION"] = "us-east-1"
raw = subprocess.check_output(
    [
        "aws", "ssm", "get-parameter",
        "--region", "us-east-1",
        "--name", "/wetrackwise/payments/asaas-staging",
        "--with-decryption",
        "--output", "json",
    ],
    env=env,
)
api_key = json.loads(json.loads(raw)["Parameter"]["Value"]).get("apiKey") or ""
if not api_key.startswith("$aact_hmlg_"):
    print("PARE prefix")
    raise SystemExit(0)

headers = {
    "access_token": api_key,
    "Content-Type": "application/json",
    "User-Agent": "wtw-sonda-2210",
}
lines = []
for pid in IDS:
    req = urllib.request.Request(
        f"https://api-sandbox.asaas.com/v3/payments/{pid}",
        headers=headers,
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode())
        status = body.get("status") or "UNKNOWN"
        cc = body.get("creditCard") or {}
        tok = cc.get("creditCardToken")
        tok_flag = "token=null" if tok is None else ("token=present" if tok else "token=empty")
        brand = cc.get("creditCardBrand") or "-"
        last4 = cc.get("creditCardNumber") or "-"
        lines.append(f"{pid} {status} {tok_flag} brand={brand} last4={last4}")
    except urllib.error.HTTPError as e:
        lines.append(f"{pid} HTTP{e.code}")
    except Exception as ex:
        lines.append(f"{pid} ERR")
print("\n".join(lines))
