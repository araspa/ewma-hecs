# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Reads a power plan out of the text of a bill.

A bill is full of things nobody else should see: a name, an address, an account
number. Only the lines about prices and times are kept, and only those are shown
to the AI that reads them. Every number it finds is then put in front of the
person to check, the same as a plan picked from the list.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from typing import Any

from .tariff import DAY_GROUPS

MAX_LINES = 60
MAX_PERIODS = 12

PERSONAL = re.compile(
    r"account|customer|invoice|\bnmi\b|mpan|meter (no|num)|address|\babn\b|bpay|"
    r"reference|\bref\b|phone|\btel\b|e-?mail|\S+@\S+\.\S+|\bdear\b|\bmrs?\b|\bms\b|"
    r"\bcard\b|\bbsb\b|biller|direct debit|due date|payment|\bpaid\b|balance|"
    r"amount due|\btotal\b|\bname\b|issued|statement|premises|property|occupier|"
    r"resident|attention|\battn\b|\bmiss\b|po box|post ?code|\bzip\b|"
    r"www\.|https?:|\bacct|\bacc\b|\ba/c\W{0,3}(?:no|num|\d{5})|\bbirth|\bdob\b|"
    # What a discount says about the health or age of the people who live there.
    r"concession|medical|life.support|pension",
    re.IGNORECASE,
)
# A house number, a name and a street word: an address, even beside a price.
STREET = re.compile(
    r"\b\d+[a-z]?[,\s]+(?:[a-z'-]+\s+){1,3}"
    r"(?:street|st|road|rd|avenue|ave|drive|court|place|crescent|cres|terrace|tce|"
    r"lane|ln|highway|hwy|parade|pde|boulevarde?|blvd|close|way|grove|gardens|gdns|"
    r"esplanade|mews|quay|parkway|pkwy|promenade|cct)\b",
    re.IGNORECASE,
)
# Street words that a price line can use too, as in "Tariff 33 economy circuit" or
# "from 1 July price rise". They count only with no month or price word before them.
MAYBE_STREET = re.compile(
    r"(?<!tariff )\b\d+[a-z]?[,\s]+(?:(?!(?:prices?|rates?|tariffs?|loads?|controlled|"
    r"dedicated|separate|off|kwh|c|cents?|hours?|days?|weeks?|months?|per|to|from|"
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b)[a-z'-]+\s+){1,3}"
    r"(?:circuit|circle|loop|rise|view|vista|walk|row|ridge|heights|retreat|square|"
    r"chase|cove|glade|dr)\b",
    re.IGNORECASE,
)
# A state or county code with a postcode, as Australia, Britain and America write it.
# "Act 1234" in small letters is a meter reading (actual), so ACT stays in capitals.
POSTCODE = re.compile(
    r"\b(?:(?i:NSW|VIC|QLD|WA|SA|TAS|NT)|ACT)\s+\d{4}\b"
    r"|\b[A-Z]{1,2}\d[A-Z\d]?\s+\d[A-Z]{2}\b"
    r"|\b[A-Z]{2}\s+\d{5}\b"
)
# A phone number written in groups, with dots or slashes as well as spaces.
PHONE = re.compile(r"\b\d{2,4}[.\s/-]\d{3,4}[.\s/-]\d{3,4}\b")
# Eight digits or more, however they are spaced: accounts, phones, meter numbers.
LONG_NUMBER = re.compile(r"\d(?:[\s-]?\d){7,}")
# A price or a time of day. A word like "peak" alone is not enough to keep a line.
PRICE = re.compile(
    r"\d\s*(?:c|p|cents?|pence|kwh)\b|\d\s*¢|[¢$£€]\s*\d|(?:/|\bper)\s*(?:kwh|day)\b|"
    r"\b\d{1,2}:\d{2}\b|\b\d{1,2}(?:[:.]\d{2})?\s?[ap]m\b|"
    r"\b\d{1,2}\.\d{2}\s*(?:to|until|-|\u2013)\s*\d{1,2}\.\d{2}\b",
    re.IGNORECASE,
)
CLOCK = re.compile(r"^\s*(\d{1,2})[:.](\d{2})\s*$")


def rate_lines(text: str) -> str:
    """The lines of a bill that say what power costs; a name can get through."""
    kept = []
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if not line or len(line) > 200 or not any(c.isdigit() for c in line):
            continue
        if PERSONAL.search(line) or LONG_NUMBER.search(line) or PHONE.search(line):
            continue
        if STREET.search(line) or MAYBE_STREET.search(line) or POSTCODE.search(line):
            continue
        if PRICE.search(line):
            kept.append(line)
    return "\n".join(kept[:MAX_LINES])


def question(lines: str) -> str:
    """What the AI is asked. It sees the price lines and nothing else."""
    return (
        "These lines are from a home electricity bill or plan. Work out the plan.\n"
        "Give every price for one kWh in whole currency units, so 28.5 cents is "
        "0.285. Include tax if the lines show prices both ways.\n"
        "base_rate is the price at any time that no period covers. If every hour "
        "is in a period, use the most common price.\n"
        "periods is a JSON list. Each item has name, rate, start and end as HH:MM "
        'on a 24 hour clock, days as "all", "weekdays" or "weekends", and '
        'direction as "import" for power bought or "export" for power sold. '
        "Use an empty list for one price all day.\n"
        "Use 0 for anything the lines do not say. Do not guess a price.\n\n" + lines
    )


def _money(value: Any, most: float | None) -> float | None:
    """A price in whole units. Above `most` it was given in cents, and is put right."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or abs(number) > 1000:
        return None
    if most is not None and abs(number) > most:
        number /= 100
    return round(number, 6)


def _clock(value: Any) -> str | None:
    found = CLOCK.match(str(value))
    if not found:
        return None
    hour, minute = int(found[1]), int(found[2])
    if hour == 24 and minute == 0:
        hour = 0
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


def read_plan(answer: Mapping[str, Any], cents: bool = True) -> dict[str, Any] | None:
    """The AI's answer as a plan the wizard understands; None when it is no use.

    `cents` says the money here has a small unit a hundred to the whole one, so a
    price of 28 for one kWh can only have been meant as 0.28.
    """
    rate_most, day_most = (2.0, 5.0) if cents else (None, None)
    base = _money(answer.get("base_rate"), rate_most)
    # Prices as given, to tell later which unit the export price was given in.
    given = [_money(answer.get("base_rate"), None)]
    periods = answer.get("periods")
    if isinstance(periods, str):
        try:
            periods = json.loads(periods or "[]")
        except ValueError:
            periods = []
    windows: list[dict[str, Any]] = []
    for item in periods if isinstance(periods, list) else []:
        if not isinstance(item, Mapping):
            continue
        export = item.get("direction") == "export"
        # An export price is put in whole units below, once the import side is known.
        rate = _money(item.get("rate"), None if export else rate_most)
        start, end = _clock(item.get("start")), _clock(item.get("end"))
        if rate is None or start is None or end is None:
            continue
        if start == end != "00:00":  # midnight to midnight is all day
            continue
        days = item.get("days")
        if not export:
            given.append(_money(item.get("rate"), None))
        windows.append(
            {
                "name": str(item.get("name") or "Period")[:40],
                "rate": rate,
                "start": start,
                "end": end,
                "days": days if days in DAY_GROUPS else "all",
                "months": [],
                "direction": "export" if export else "import",
            }
        )
    # The first period that fits sets the price, so one for every hour goes last.
    windows.sort(key=lambda w: w["days"] == "all" and w["start"] == w["end"])
    bought = [w["rate"] for w in windows if w["direction"] == "import"]
    if not base or base < 0:
        if not bought:
            return None
        base = max(bought)
    # Nobody pays a whole unit or more for one kWh. So an export price that high and
    # above the dearest import price, or given when every import price was in cents,
    # is in cents too: 1.5 for selling is 1.5 cents. Some plans do pay more than they
    # charge, so 0.45 for selling stays 0.45 when buying costs 0.30.
    known = [g for g in given if g]
    most = rate_most or 0.0
    in_cents = bool(known) and all(abs(g) > most for g in known)
    dearest = max([base, *bought])

    def sold(value: Any) -> float | None:
        number = _money(value, None)
        if (
            number is not None
            and rate_most is not None
            and (in_cents or (abs(number) > dearest and abs(number) >= 1))
        ):
            number = round(number / 100, 6)
        return number

    for window in windows:
        if window["direction"] == "export":
            window["rate"] = sold(window["rate"])
    return {
        "plan_type": "tou" if windows else "flat",
        "plan_name": str(answer.get("plan_name") or "My plan")[:60],
        "base_rate": base,
        "export_rate": sold(answer.get("export_rate")) or 0.0,
        "supply": abs(_money(answer.get("supply"), day_most) or 0.0),
        "windows": windows[:MAX_PERIODS],
    }
