#!/usr/bin/env python3
"""Vigília #3990: financial source changed vira WARNING, invocação sem Error. Stdout vazio = silêncio."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BRT = ZoneInfo("America/Sao_Paulo")
DEADLINE = datetime(2026, 11, 2, 18, 0, tzinfo=BRT)
CLEAN_AFTER = timedelta(minutes=30)
STATE = Path(
    "/Users/viniciushugenthobler/.hermes/profiles/naveen/cache/scratch/pr3990-rollup-source-watch.state"
)
MIDEA = "<@U0C9J5N084Q>"
ENV = {**os.environ, "AWS_PROFILE": "wetrackwise", "AWS_DEFAULT_REGION": "us-east-1"}
TERMINAL = {"error-notified", "deadline-notified"}
PHRASE = "financial source changed"
FNS = {
    "we-pi-shopee-sales-rollup-prod": datetime(2026, 10, 31, 2, 41, 42, tzinfo=timezone.utc),
    "we-pi-amazon-sales-rollup-prod": datetime(2026, 10, 31, 2, 4, 40, tzinfo=timezone.utc),
    "we-pi-temu-sales-rollup-prod": datetime(2026, 10, 31, 2, 5, 24, tzinfo=timezone.utc),
    "we-pi-mercadolibre-sales-rollup-prod": datetime(2026, 10, 31, 2, 20, 6, tzinfo=timezone.utc),
}


def aws_json(args: list[str]) -> dict:
    r = subprocess.run(["aws", *args, "--output", "json"], capture_output=True, text=True, env=ENV)
    if r.returncode != 0:
        sys.stderr.write(r.stderr[-800:])
        sys.exit(1)
    return json.loads(r.stdout or "{}")


def filter_events(
    log_group: str, start: datetime, end: datetime, pattern: str | None, max_pages: int = 20
) -> list[dict]:
    events: list[dict] = []
    token = None
    pages = 0
    while pages < max_pages:
        pages += 1
        args = [
            "logs",
            "filter-log-events",
            "--log-group-name",
            log_group,
            "--start-time",
            str(int(start.timestamp() * 1000)),
            "--end-time",
            str(int(end.timestamp() * 1000)),
            "--limit",
            "50",
        ]
        if pattern:
            args += ["--filter-pattern", pattern]
        if token:
            args += ["--next-token", token]
        data = aws_json(args)
        events.extend(data.get("events") or [])
        token = data.get("nextToken")
        if not token:
            break
    return events


def errors_metric(fn: str, start: datetime, end: datetime) -> float:
    query = [
        {
            "Id": "e1",
            "MetricStat": {
                "Metric": {
                    "Namespace": "AWS/Lambda",
                    "MetricName": "Errors",
                    "Dimensions": [{"Name": "FunctionName", "Value": fn}],
                },
                "Period": 300,
                "Stat": "Sum",
            },
            "ReturnData": True,
        }
    ]
    data = aws_json(
        [
            "cloudwatch",
            "get-metric-data",
            "--start-time",
            start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "--end-time",
            end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "--metric-data-queries",
            json.dumps(query),
        ]
    )
    total = 0.0
    for res in data.get("MetricDataResults") or []:
        for v in res.get("Values") or []:
            total += float(v)
    return total


def classify(msg: str) -> str | None:
    if PHRASE not in msg.lower():
        return None
    low = msg.lower()
    if "[error]" in low or "\terror\t" in low or '"level": "error"' in low or '"level":"error"' in low:
        return "error"
    if "[warning]" in low or "\twarning\t" in low or '"level": "warning"' in low or '"level":"warning"' in low:
        return "warning"
    if "valueerror" in low:
        return "error"
    return "other"


def read_state() -> str:
    try:
        return STATE.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""


def write_state(value: str) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(value, encoding="utf-8")


def scan(now: datetime) -> dict:
    any_log = False
    first_log: datetime | None = None
    src_error = 0
    src_warn = 0
    metric_errors = 0.0
    by_fn: list[str] = []
    for fn, anchor in FNS.items():
        lg = f"/aws/lambda/{fn}"
        events = filter_events(lg, anchor, now, f'"{PHRASE}"')
        any_events = filter_events(lg, anchor, now, None, max_pages=1)
        if any_events:
            any_log = True
            ts = datetime.fromtimestamp(any_events[0]["timestamp"] / 1000, tz=timezone.utc)
            if first_log is None or ts < first_log:
                first_log = ts
        err = warn = 0
        for e in events:
            kind = classify(e.get("message") or "")
            if kind == "error":
                err += 1
            elif kind == "warning":
                warn += 1
        src_error += err
        src_warn += warn
        metric_errors += errors_metric(fn, anchor, now)
        by_fn.append(f"{fn.split('-')[2]} log={len(any_events)} src_err={err} src_warn={warn}")
    return {
        "any_log": any_log,
        "first_log": first_log,
        "src_error": src_error,
        "src_warn": src_warn,
        "metric_errors": metric_errors,
        "by_fn": by_fn,
    }


def main() -> None:
    now = datetime.now(timezone.utc)
    now_brt = now.astimezone(BRT)
    state = read_state()
    if state in TERMINAL:
        return
    data = scan(now)
    if data["src_error"] or data["metric_errors"] >= 1:
        write_state("error-notified")
        print(
            f"{MIDEA} depois do apply `1d4a0f75` o `financial source changed` voltou como Error "
            f"ou a Lambda somou Errors. {', '.join(data['by_fn'])}. Sem correção automática."
        )
        return
    if now_brt >= DEADLINE:
        write_state("deadline-notified")
        if not data["any_log"]:
            print(
                f"{MIDEA} prazo 2/11 18h BRT: nenhum log depois do LastModified das quatro "
                f"Lambdas de rollup. Não houve ciclo para conferir WARNING versus Error. Sem correção."
            )
            return
        print(
            f"{MIDEA} prazo 2/11 18h BRT: zero Error de `financial source changed` e Errors da Lambda "
            f"em 0 depois do apply `1d4a0f75`. WARNING da frase={data['src_warn']}. "
            f"{', '.join(data['by_fn'])}."
        )
        return
    if not data["any_log"] or data["first_log"] is None:
        return
    if now < data["first_log"] + CLEAN_AFTER:
        return
    if state == "warning-ok-notified":
        return
    write_state("warning-ok-notified")
    when = data["first_log"].astimezone(BRT).strftime("%H:%M BRT de %d/%m")
    print(
        f"{MIDEA} ciclo depois do apply `1d4a0f75`: invocação sem falha, "
        f"`financial source changed` não saiu como Error "
        f"(WARNING={data['src_warn']}). Primeiro log às {when}."
    )


if __name__ == "__main__":
    main()
