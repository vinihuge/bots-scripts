#!/usr/bin/env python3
"""Read-only CNJ public DataJud lookup by validated CNJ case number only."""
import argparse
import html
import json
import os
import re
import sys
import tempfile
import urllib.request
from pathlib import Path

# Exact aliases listed at https://datajud-wiki.cnj.jus.br/api-publica/endpoints/
ALIASES = frozenset(('stj stm tjac tjal tjam tjap tjba tjce tjdft tjes tjgo tjma tjmg tjmmg tjmrs tjms tjmsp tjmt tjpa tjpb tjpe tjpi tjpr tjrj tjrn tjro tjrr tjrs tjsc tjse tjsp tjto tse tst').split()) | frozenset('trf' + str(n) for n in range(1, 7)) | frozenset('trt' + str(n) for n in range(1, 25)) | frozenset('tre-' + state for state in ('ac al am ap ba ce dft es go ma mg ms mt pa pb pe pi pr rj rn ro rr rs sc se sp to').split())
WIKI = "https://datajud-wiki.cnj.jus.br/api-publica/acesso/"
BASE = "https://api-publica.datajud.cnj.jus.br/api_publica_"
MAX_RESPONSE = 2_000_000


def read_json_bounded(response):
    raw = response.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise ValueError("DataJud response exceeds limit")
    return json.loads(raw)


def validate_response(payload, number):
    """Reject incomplete search results rather than treating them as no matches."""
    if not isinstance(payload, dict) or payload.get("timed_out") is True:
        raise ValueError("incomplete DataJud response")
    shards = payload.get("_shards", {})
    if not isinstance(shards, dict) or shards.get("failed", 0) != 0:
        raise ValueError("failed DataJud shards")
    hits = payload.get("hits")
    if not isinstance(hits, dict) or not isinstance(hits.get("hits"), list):
        raise ValueError("missing DataJud hits")
    total = hits.get("total")
    if isinstance(total, dict):
        if total.get("relation") != "eq" or type(total.get("value")) is not int or total["value"] < 0:
            raise ValueError("uncertain DataJud total")
        total = total["value"]
    if total is not None and (type(total) is not int or total != len(hits["hits"])):
        raise ValueError("truncated DataJud hits")
    for hit in hits["hits"]:
        if not isinstance(hit, dict) or not isinstance(hit.get("_source"), dict):
            raise ValueError("malformed DataJud hit")
        if hit["_source"].get("numeroProcesso") != number:
            raise ValueError("mismatched DataJud process")
    return payload


def validate_number(value):
    match = re.fullmatch(r"([0-9]{7})-?([0-9]{2})\.?([0-9]{4})\.?([1-9])\.?([0-9]{2})\.?([0-9]{4})", value)
    if not match:
        raise ValueError("invalid CNJ number format")
    seq, dv, year, branch, tribunal, origin = match.groups()
    base = seq + year + branch + tribunal + origin
    if int(dv) != 98 - int(base + "00") % 97:
        raise ValueError("invalid CNJ check digits")
    return seq + dv + year + branch + tribunal + origin


def public_key():
    request = urllib.request.Request(WIKI, headers={"Accept": "text/html"}, method="GET")
    with urllib.request.urlopen(request, timeout=15) as response:
        page = response.read(1_000_000).decode("utf-8")
    section = page.split("APIKey atual", 1)
    if len(section) != 2:
        raise ValueError("public key not found on CNJ wiki")
    clean = html.unescape(re.sub(r"<[^>]+>", " ", section[1][:1500]))
    match = re.search(r"Authorization:\s*APIKey\s+([A-Za-z0-9_+/=-]{12,})", clean)
    if not match:
        raise ValueError("public key not found on CNJ wiki")
    return match.group(1)


def save_private(path, data):
    path = Path(path)
    if path.is_symlink():
        raise ValueError("output must not be a symlink")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".datajud-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--alias", required=True, help="official CNJ wiki alias, e.g. tjsp")
    parser.add_argument("--numero", required=True, help="CNJ number (formatted or 20 digits)")
    parser.add_argument("--output", required=True, help="local JSON path; never uploaded")
    parser.add_argument("--dry-run", action="store_true", help="write request preview offline, no wiki/API calls")
    parser.add_argument("--redact", action="store_true", help="omit CNJ number and API response from saved JSON")
    args = parser.parse_args(argv)
    try:
        if args.alias not in ALIASES:
            raise ValueError("alias not listed on official CNJ wiki")
        number = validate_number(args.numero)
        url = BASE + args.alias + "/_search"
        body = {"query": {"term": {"numeroProcesso": number}}}
        if args.dry_run:
            result = {"dry_run": True, "url": url, "body": body}
        else:
            key = public_key()
            request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Authorization": "APIKey " + key, "Content-Type": "application/json", "Accept": "application/json"}, method="POST")
            with urllib.request.urlopen(request, timeout=20) as response:
                payload = validate_response(read_json_bounded(response), number)
            result = {"url": url, "numeroProcesso": number, "response": payload}
        if args.redact:
            result = {"url": url, "dry_run": args.dry_run, "redacted": True}
        save_private(args.output, result)
        return 0
    except Exception as exc:
        # Never echo URL errors (which may include server response or credentials).
        print("DataJud request failed (" + type(exc).__name__ + ")", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
