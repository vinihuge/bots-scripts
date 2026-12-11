#!/usr/bin/env python3
"""On-demand public DJEN communication lookup by validated CNJ number."""
import argparse
import datetime
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

from datajud import save_private, validate_number

# CNJ PCP Swagger 1.0.0, GET /api/v1/comunicacao (query parameters
# numeroProcesso, dataDisponibilizacaoInicio, dataDisponibilizacaoFim).
# https://api.swaggerhub.com/apis/cnj/pcp/1.0.0
BASE = "https://comunicaapi.pje.jus.br/api/v1/comunicacao"
MAX_RESPONSE = 2_000_000
MAX_ITEMS = 100


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def open_official(request, timeout):
    # Do not follow a redirect that could disclose the case number elsewhere.
    return urllib.request.build_opener(NoRedirect).open(request, timeout=timeout)


def date_arg(value):
    try:
        parsed = datetime.date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must be YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise argparse.ArgumentTypeError("date must be YYYY-MM-DD")
    return value


def validate_response(payload, number):
    if not isinstance(payload, dict):
        raise ValueError("invalid DJEN response")
    count, items = payload.get("count"), payload.get("items")
    if type(count) is not int or count < 0 or not isinstance(items, list):
        raise ValueError("missing DJEN count/items")
    # Swagger 1.0.0 documents no pagination parameters; fail closed if larger.
    if count != len(items) or len(items) > MAX_ITEMS:
        raise ValueError("incomplete or excessive DJEN results")
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("malformed DJEN communication")
        case = item.get("numero_processo")
        if not isinstance(case, str) or case.replace("-", "").replace(".", "") != number:
            raise ValueError("mismatched DJEN process")
    return payload


def fetch(url):
    request = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    for attempt in range(2):
        try:
            with open_official(request, timeout=15) as response:
                # Prevent redirected reads from an unapproved host.
                if hasattr(response, "geturl") and response.geturl().split("?", 1)[0] != BASE:
                    raise ValueError("unexpected DJEN redirect")
                raw = response.read(MAX_RESPONSE + 1)
                if len(raw) > MAX_RESPONSE:
                    raise ValueError("DJEN response exceeds limit")
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            if exc.code != 503 or attempt:
                raise
    raise ValueError("DJEN unavailable")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--numero", required=True, help="CNJ number (formatted or 20 digits)")
    parser.add_argument("--output", required=True, help="private local JSON output path")
    parser.add_argument("--inicio", type=date_arg, help="optional availability date YYYY-MM-DD")
    parser.add_argument("--fim", type=date_arg, help="optional availability date YYYY-MM-DD")
    parser.add_argument("--dry-run", action="store_true", help="write offline request preview")
    parser.add_argument("--redact", action="store_true", help="omit number and communications in output")
    args = parser.parse_args(argv)
    try:
        number = validate_number(args.numero)
        if args.inicio and args.fim and args.inicio > args.fim:
            raise ValueError("reversed date range")
        params = {"numeroProcesso": number}
        if args.inicio:
            params["dataDisponibilizacaoInicio"] = args.inicio
        if args.fim:
            params["dataDisponibilizacaoFim"] = args.fim
        url = BASE + "?" + urllib.parse.urlencode(params)
        if args.dry_run:
            result = {"dry_run": True, "method": "GET", "url": url}
        else:
            payload = validate_response(fetch(url), number)
            result = {"url": url, "numeroProcesso": number, "response": payload,
                      "warning": "Publicação não equivale a ciência nem confirma início ou fim de prazo."}
        if args.redact:
            result = {"endpoint": BASE, "dry_run": args.dry_run, "redacted": True}
        save_private(args.output, result)
        return 0
    except Exception as exc:
        # Never print process numbers, URLs, communication text or server bodies.
        print("DJEN request failed (" + type(exc).__name__ + ")", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
