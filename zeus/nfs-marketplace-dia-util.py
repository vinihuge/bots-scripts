#!/usr/bin/env python3
"""Lembrete só no último dia útil do mês (America/Sao_Paulo).

Dia útil = seg–sex, menos feriado nacional, sexta-feira santa e
carnaval (segunda e terça). Corpus Christi, 24/12 e 31/12 contam.
Stdout vazio nos outros dias — cron no_agent não entrega.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")


def easter(year: int) -> date:
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def holidays(year: int) -> set[date]:
    e = easter(year)
    fixed = [
        (1, 1),
        (4, 21),
        (5, 1),
        (9, 7),
        (10, 12),
        (11, 2),
        (11, 15),
        (11, 20),
        (12, 25),
    ]
    days = {date(year, m, d) for m, d in fixed}
    days.add(e - timedelta(days=2))  # sexta-feira santa
    days.add(e - timedelta(days=47))  # terça de carnaval
    days.add(e - timedelta(days=48))  # segunda de carnaval
    return days


def last_business_day(year: int, month: int) -> date:
    if month == 12:
        d = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        d = date(year, month + 1, 1) - timedelta(days=1)
    off = holidays(year) | holidays(d.year)
    while d.weekday() >= 5 or d in off:
        d -= timedelta(days=1)
    return d


def reminder(today: date) -> str:
    if today != last_business_day(today.year, today.month):
        return ""
    return (
        f"*Último dia útil — {today.strftime('%d/%m/%Y')}.*\n"
        "Cancela as NFs de devolução e cancelamento das contas de marketplace."
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", help="YYYY-MM-DD, só pra teste")
    args = parser.parse_args()
    if args.date:
        today = date.fromisoformat(args.date)
    else:
        today = datetime.now(TZ).date()
    text = reminder(today)
    if text:
        print(text)


if __name__ == "__main__":
    main()
