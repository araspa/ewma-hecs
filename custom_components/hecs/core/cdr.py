# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Australian power plans, read from the plan data every retailer must publish.

The data is the Consumer Data Right energy product data, the same data the
government price comparison sites use. It needs no account. This module only turns
JSON that was already fetched into HECS plans; the fetching lives elsewhere.

The house's postcode is never sent anywhere: a retailer's whole plan list is
fetched and the plans for the postcode are picked out here.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from ..const import (
    CONF_BASE_RATE,
    CONF_EXPORT_RATE,
    CONF_PLAN_NAME,
    CONF_PLAN_TYPE,
    CONF_SUPPLY,
    CONF_WINDOWS,
    PLAN_FLAT,
    PLAN_TOU,
)

GST = 1.1  # buying prices and the daily charge are published without the 10% GST
PLACES = 5  # money is kept to a thousandth of a cent
PLAN_HOST = (
    "cdr.energymadeeasy.gov.au"  # the regulator's server, which holds most plans
)
DAY = 1440  # minutes in a day
GROUPS: dict[str, frozenset[str]] = {  # the day groups a plan window accepts
    "all": frozenset({"MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"}),
    "weekdays": frozenset({"MON", "TUE", "WED", "THU", "FRI"}),
    "weekends": frozenset({"SAT", "SUN"}),
}
GROUP_WORDS = {
    "all": "every day",
    "weekdays": "weekdays",
    "weekends": "weekends",
}  # for notes
HOLIDAYS = "PUBLIC_HOLIDAYS"  # HECS counts a public holiday as a Sunday
TYPE_NAMES = {  # plain names for the published kinds of timed price
    "PEAK": "Peak",
    "OFF_PEAK": "Off-peak",
    "SHOULDER": "Shoulder",
    "SHOULDER1": "Shoulder",
    "SHOULDER2": "Shoulder",
}
PER = {  # how a block of rates is counted, for notes
    "P1D": " a day",
    "P1W": " a week",
    "P1M": " a month",
    "P3M": " a quarter",
    "P1Y": " a year",
}
DEMAND_PER = {"DAY": " a day", "MONTH": " a month", **PER}
MONTHS = (  # month names for notes
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


@dataclass(frozen=True)
class Listed:
    """One plan from a retailer's plan list."""

    plan_id: str
    name: str
    brand: str
    kind: str  # "MARKET", "STANDING" or "REGULATED"
    distributors: tuple[str, ...]


@dataclass(frozen=True)
class Parsed:
    """A HECS plan made from a published plan, and what could not be carried over."""

    options: dict[str, Any]  # the same keys as plans.Template.options()
    notes: tuple[str, ...]


@dataclass(frozen=True)
class _Piece:
    """One stretch of time, in minutes after midnight, on a group of days."""

    start: int
    end: int
    days: str

    @property
    def span(self) -> int:
        """Minutes it lasts on one day; the same start and end means all day."""
        return (self.end - self.start) % DAY or DAY


@dataclass(frozen=True)
class _Rate:
    """A price, the times it applies and its published kind."""

    price: float
    kind: str
    pieces: tuple[_Piece, ...]

    @property
    def weekly(self) -> int:
        """Minutes it covers in a week."""
        return sum(p.span * len(GROUPS[p.days]) for p in self.pieces)


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _map(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _amount(value: Any) -> float | None:
    """A published money amount, which comes as text, or None."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _shown(value: float) -> str:
    """A number for a sentence: 0.1878, 0.25, 10."""
    return f"{value:.4f}".rstrip("0").rstrip(".")


def _buy(price: float) -> float:
    return round(price * GST, PLACES)


# ---------------------------------------------------------------- the lists


def brands(summary: Mapping[str, Any]) -> list[tuple[str, str]]:
    """(name, base address) for each retailer whose plans can be read, by name."""
    found: dict[str, str] = {}
    for brand in _list(_map(summary).get("data")):
        if not isinstance(brand, Mapping):
            continue
        name = _text(brand.get("brandName"))
        industries = brand.get("industries")
        if isinstance(industries, list) and "energy" not in industries:
            continue
        base = _base(brand)
        if name and base and name not in found:
            found[name] = base
    return sorted(found.items(), key=lambda item: (item[0].casefold(), item[0]))


def _base(brand: Mapping[str, Any]) -> str | None:
    """Where a brand's plans are served.

    The register names it in productBaseUri. A reply of the register's first version
    lacks that field; then only an address on the regulator's server is trusted. A
    retailer's own public address does not serve plans.
    """
    for key in ("productBaseUri", "publicBaseUri"):
        address = _text(brand.get(key)).rstrip("/")
        try:
            parts = urlsplit(address)
        except ValueError:  # not an address at all
            continue
        if parts.scheme != "https" or not parts.hostname:
            continue
        if key == "productBaseUri" or parts.hostname == PLAN_HOST:
            return address
    return None


def plans_for(
    pages: Iterable[Mapping[str, Any]], postcode: str, *, customer: str = "RESIDENTIAL"
) -> list[Listed]:
    """The electricity plans on offer at a postcode, from one retailer's list pages."""
    wanted = postcode.strip()
    found: dict[str, Listed] = {}
    for page in pages:
        for plan in _list(_map(_map(page).get("data")).get("plans")):
            listed = _listed(plan, wanted, customer.strip().upper())
            if listed and listed.plan_id not in found:
                found[listed.plan_id] = listed
    return sorted(found.values(), key=lambda p: (p.name.casefold(), p.plan_id))


def _listed(plan: Any, postcode: str, customer: str) -> Listed | None:
    if not isinstance(plan, Mapping):
        return None
    plan_id = _text(plan.get("planId"))
    fuel = _text(plan.get("fuelType")).upper()
    if not plan_id or fuel not in ("ELECTRICITY", "DUAL"):
        return None
    if _text(plan.get("customerType")).upper() != customer:
        return None
    place = _map(plan.get("geography"))
    excluded = {_text(code) for code in _list(place.get("excludedPostcodes"))}
    included = {_text(code) for code in _list(place.get("includedPostcodes"))}
    if postcode in excluded or (included and postcode not in included):
        return None
    distributors = (_text(name) for name in _list(place.get("distributors")))
    return Listed(
        plan_id=plan_id,
        name=_text(plan.get("displayName")) or plan_id,
        brand=_text(plan.get("brandName")) or _text(plan.get("brand")),
        kind=_text(plan.get("type")).upper(),
        distributors=tuple(name for name in distributors if name),
    )


# ---------------------------------------------------------------- one plan


class _Reader:
    """Reads one electricity contract, gathering notes as it goes."""

    def __init__(self, contract: Mapping[str, Any], on: date) -> None:
        self.contract = contract
        self.on = on
        self.notes: list[str] = []

    def note(self, text: str) -> None:
        """Keep a note once."""
        if text not in self.notes:
            self.notes.append(text)

    # -- times and days

    def days(self, names: Any, label: str) -> str:
        """The window day group nearest to the published days."""
        given = {_text(n).upper() for n in _list(names)} - {""}
        if "BUSINESS_DAYS" in given:
            given = (given - {"BUSINESS_DAYS"}) | GROUPS["weekdays"]
        plain = given - {HOLIDAYS}
        if not plain:
            if given:
                self.note(
                    f"This plan has a {label} price only on public holidays; "
                    "HECS uses it on weekends."
                )
                return "weekends"
            self.note(f"Some {label} times give no days; HECS uses them every day.")
            return "all"
        for group, members in GROUPS.items():
            if plain != members:
                continue
            if group == "weekdays" and HOLIDAYS in given:
                self.note(
                    "HECS counts public holidays as weekends, so it does not use "
                    f"the {label} price on them."
                )
            return group
        group = max(
            GROUPS, key=lambda g: len(plain & GROUPS[g]) / len(plain | GROUPS[g])
        )
        self.note(
            f"HECS could not match the days of the {label} price exactly "
            f"and uses {GROUP_WORDS[group]}."
        )
        return group

    def pieces(self, spans: Any, label: str) -> tuple[_Piece, ...]:
        """The time windows of one price, joined where one runs into the next."""
        found: list[_Piece] = []
        for span in _list(spans):
            if not isinstance(span, Mapping):
                continue
            start = self.clock(span.get("startTime"), 0)
            end = self.clock(span.get("endTime"), DAY)
            if start is None or end is None:
                self.note(
                    "HECS could not read some times in this plan and left them out."
                )
                continue
            found.append(_Piece(start, _end(end), self.days(span.get("days"), label)))
        return tuple(_joined(found))

    def clock(self, value: Any, missing: int) -> int | None:
        """Minutes after midnight from a time such as 07:00, 0700 or T07:00:00."""
        if value is None:
            return missing
        text = _text(value).upper().removeprefix("T")
        bare = text.split("Z")[0].split("+")[0].split("-")[0]
        if bare != text:
            self.note("HECS reads this plan's times as local time.")
        digits = bare.replace(":", "")
        if not digits.isdigit() or len(digits) not in (4, 6):
            return None
        hours, minutes = int(digits[:2]), int(digits[2:4])
        if minutes > 59 or hours > 24 or (hours == 24 and minutes):
            return None
        return hours * 60 + minutes

    # -- prices

    def first(self, block: Any, what: str) -> float | None:
        """The first price of a block of rates, with a note if later ones differ."""
        rates = [r for r in _list(_map(block).get("rates")) if isinstance(r, Mapping)]
        if not rates:
            return None
        first = _amount(rates[0].get("unitPrice"))
        if first is None:
            return None
        volume = _amount(rates[0].get("volume"))
        later = [_amount(r.get("unitPrice")) for r in rates[1:]]
        changed = [p for p in later if p is not None and p != first]
        if volume is not None and changed:
            self.step(what, changed[0] > first, volume, _map(block).get("period"))
        return first

    def step(self, what: str, more: bool, volume: float, period: Any) -> None:
        """The note for a price that changes after a set amount."""
        per = PER.get(_text(period).upper(), "")
        word = "more" if more else "less"
        self.note(
            f"This plan {what} {word} after the first {_shown(volume)} kWh{per}; "
            "HECS uses the first rate."
        )

    def period(self) -> Mapping[str, Any]:
        """The tariff period in force on the day asked about."""
        periods = [
            p
            for p in _list(self.contract.get("tariffPeriod"))
            if isinstance(p, Mapping)
        ]
        if not periods:
            return {}
        covering = [p for p in periods if _covers(p, self.on)]
        if not covering:
            self.note(
                "HECS could not tell which dates this plan's prices are for "
                "and uses the first set."
            )
            return periods[0]
        chosen = covering[0]
        if len(covering) > 1:
            self.note(
                "This plan lists more than one set of prices for the same dates; "
                "HECS uses the first."
            )
        if len(periods) > 1:
            self.note(
                "This plan's prices change with the season; HECS uses the prices from "
                f"{_day_text(chosen.get('startDate'))} to {_day_text(chosen.get('endDate'))}."
            )
        return chosen

    def buying(self, period: Mapping[str, Any]) -> tuple[float | None, list[_Rate]]:
        """(base price, timed prices) for buying, before GST."""
        kind = _text(period.get("rateBlockUType"))
        if kind == "singleRate" or (not kind and "singleRate" in period):
            return self.first(period.get("singleRate"), "charges"), []
        rates: list[_Rate] = []
        for item in _list(period.get("timeOfUseRates")):
            if not isinstance(item, Mapping):
                continue
            kind = _text(item.get("type")).upper()
            label = TYPE_NAMES.get(kind, "timed").lower()
            price = self.first(item, f"charges for {label} power")
            if price is not None:
                rates.append(
                    _Rate(price, kind, self.pieces(item.get("timeOfUse"), label))
                )
        if not rates:
            return None, []
        rates = _useful_kinds(rates)
        off_peak = [r for r in rates if r.kind == "OFF_PEAK"]
        base = min(off_peak or rates, key=lambda r: r.price)
        timed = [r for r in rates if r is not base]
        if any(not r.pieces for r in timed):
            self.note(
                "HECS could not read the times of a price in this plan and left it out."
            )
        if base.pieces and not _whole_week(rates):
            self.note(
                "This plan gives no buying price for some hours; "
                f"HECS uses {_shown(_buy(base.price))} per kWh then."
            )
        return base.price, timed

    def selling(self) -> tuple[float, list[_Rate]]:
        """(all-day price, timed prices) for selling, as published."""
        tariffs = [
            t
            for t in _list(self.contract.get("solarFeedInTariff"))
            if isinstance(t, Mapping) and _in_force(t, self.on)
        ]
        own = [t for t in tariffs if _text(t.get("payerType")).upper() != "GOVERNMENT"]
        if len(own) < len(tariffs):
            self.note(
                "This plan also lists a government payment for selling power; "
                "HECS uses the retailer's own selling price."
            )
        singles = [
            t for t in own if _text(t.get("tariffUType")) != "timeVaryingTariffs"
        ]
        all_day = self.all_day(singles)
        timed: list[_Rate] = []
        for tariff in own:
            for item in _list(tariff.get("timeVaryingTariffs")):
                price = self.first(item, "pays")
                if price is not None:
                    pieces = self.pieces(_map(item).get("timeVariations"), "selling")
                    timed.append(
                        _Rate(price, _text(_map(item).get("type")).upper(), pieces)
                    )
        if own and all_day is None and not timed:
            self.note("HECS could not read this plan's selling price and uses 0.")
        if all_day is not None:
            return all_day, timed
        if not timed:
            return 0.0, []
        if any(r.pieces for r in timed) and not _whole_week(timed):
            self.note(
                "This plan gives no selling price for some hours; HECS uses 0 then."
            )
            return 0.0, timed
        timed = _useful_kinds(timed)
        widest = max(timed, key=lambda r: r.weekly)
        return widest.price, [r for r in timed if r is not widest]

    def all_day(self, singles: list[Mapping[str, Any]]) -> float | None:
        """The all-day selling price. A first step listed on its own goes first."""
        stepped = [
            t for t in singles if _first_volume(t.get("singleTariff")) is not None
        ]
        ordered = stepped + [t for t in singles if t not in stepped]
        prices = [
            (tariff, price)
            for tariff in ordered
            if (price := self.first(tariff.get("singleTariff"), "pays")) is not None
        ]
        if not prices:
            return None
        tariff, first = prices[0]
        others = [p for _, p in prices[1:] if p != first]
        block = _map(tariff.get("singleTariff"))
        volume = _first_volume(block)
        if others and volume is not None:
            self.step("pays", others[0] > first, volume, block.get("period"))
        elif others:
            self.note(
                f"This plan lists more than one selling price; HECS uses {_shown(first)} per kWh."
            )
        return first

    def supply(self, period: Mapping[str, Any]) -> float | None:
        """The daily charge, before GST."""
        single = _amount(period.get("dailySupplyCharge"))
        if single is not None:
            return single
        bands = [
            b
            for b in _list(period.get("bandedDailySupplyCharges"))
            if isinstance(b, Mapping)
        ]
        first = _amount(bands[0].get("unitPrice")) if bands else None
        if first is not None:
            self.note(
                "This plan's daily charge changes with use; HECS uses the first band."
            )
        return first

    # -- what is left out

    def leftovers(self, period: Mapping[str, Any]) -> None:
        """One plain note for each thing HECS does not count."""
        self.demand(period)
        self.controlled_load()
        for key, text in (
            ("discounts", "This plan has discounts that HECS does not count."),
            ("fees", "This plan has fees that HECS does not count."),
            (
                "incentives",
                "This plan has rewards or sign-up offers that HECS does not count.",
            ),
            (
                "greenPowerCharges",
                "This plan offers GreenPower at an extra cost that HECS does not count.",
            ),
        ):
            if _list(self.contract.get(key)):
                self.note(text)

    def demand(self, period: Mapping[str, Any]) -> None:
        """The note for demand charges, with the price when it is given."""
        charges = [
            d for d in _list(period.get("demandCharges")) if isinstance(d, Mapping)
        ]
        if not charges:
            return
        # An amount a day and an amount a month cannot be compared, so keep them apart.
        amounts: dict[str, set[float]] = {}
        for charge in charges:
            amount = _amount(charge.get("amount"))
            if amount is not None:
                per = DEMAND_PER.get(_text(charge.get("chargePeriod")).upper(), "")
                amounts.setdefault(per, set()).add(_buy(amount))
        most = " and ".join(
            f"{_shown(max(found))} per kW{per}" for per, found in amounts.items()
        )
        if not amounts:
            said = "a demand charge"
        elif sum(len(found) for found in amounts.values()) == 1:
            said = f"a demand charge of {most}"
        else:
            said = f"demand charges of up to {most}"
        self.note(
            f"This plan has {said} that HECS does not fill in. If it is on your bill, "
            "type it in as a price per kW per day."
        )

    def controlled_load(self) -> None:
        """The note for controlled load prices, with the prices when they are given."""
        loads = _list(self.contract.get("controlledLoad"))
        if not loads:
            return
        prices = sorted({_buy(p) for p in _load_prices(loads)})
        if not prices:
            self.note(
                "This plan has a controlled load price that HECS does not count yet."
            )
            return
        words = [_shown(p) for p in prices]
        shown = " and ".join(
            [", ".join(words[:-1]), words[-1]] if len(words) > 1 else words
        )
        what = (
            "a controlled load price" if len(words) == 1 else "controlled load prices"
        )
        self.note(
            f"This plan has {what} of {shown} per kWh that HECS does not count yet."
        )


def to_plan(detail: Mapping[str, Any], *, on: date) -> Parsed:
    """A HECS plan from one published plan detail, priced as on the given day."""
    plan = _map(detail)
    if isinstance(plan.get("data"), Mapping):
        plan = plan["data"]
    contract = plan.get("electricityContract")
    if not isinstance(contract, Mapping) or not contract:
        raise ValueError("This plan has no electricity prices.")
    reader = _Reader(contract, on)
    model = _text(contract.get("pricingModel")).upper()
    if model.startswith("FLEXIBLE"):
        reader.note(
            "This plan's prices follow the market, so these prices are only a guide."
        )
    if model == "QUOTA":
        reader.note(
            "This plan includes a set amount of power for a fixed fee; "
            "HECS uses the price per kWh."
        )
    period = reader.period()
    base, timed = reader.buying(period)
    if base is None:
        reader.note(
            "HECS could not read this plan's price per kWh. Type it in by hand."
        )
    export, export_timed = reader.selling()
    windows = _windows(timed, "import") + _windows(export_timed, "export")
    zone = _text(period.get("timeZone")) or _text(contract.get("timeZone")) or "AEST"
    if windows and zone.upper() == "AEST":
        reader.note(
            "This plan's times follow standard time all year, so in summer its prices "
            "change an hour later on the clock where clocks go forward."
        )
    supply = reader.supply(period)
    reader.leftovers(period)
    options = {
        CONF_PLAN_TYPE: PLAN_TOU if windows else PLAN_FLAT,
        CONF_PLAN_NAME: _text(plan.get("displayName")) or "My plan",
        CONF_BASE_RATE: None if base is None else _buy(base),
        CONF_EXPORT_RATE: round(export, PLACES),
        CONF_SUPPLY: None if supply is None else _buy(supply),
        CONF_WINDOWS: windows,
    }
    return Parsed(options, tuple(reader.notes))


# ---------------------------------------------------------------- helpers


def _whole_week(rates: list[_Rate]) -> bool:
    """Whether every hour of the week has a price, give or take a minute at the edges."""
    return all(
        any(
            (minute - piece.start) % DAY < piece.span
            for rate in rates
            for piece in rate.pieces
            if day in GROUPS[piece.days]
        )
        for day in GROUPS["all"]
        for minute in range(2, DAY, 5)
    )


def _windows(rates: list[_Rate], direction: str) -> list[dict[str, Any]]:
    """Plan windows for timed prices, in the shape the options use."""
    found: list[dict[str, Any]] = []
    for rate, name in zip(rates, _names(rates), strict=True):
        if direction == "import":
            price, label = _buy(rate.price), name
        else:
            price = round(rate.price, PLACES)
            label = "No selling price" if rate.price == 0 else f"{name} selling price"
        found += [
            {
                "name": label,
                "rate": price,
                "start": _hhmm(piece.start),
                "end": _hhmm(piece.end),
                "days": piece.days,
                "months": [],
                "direction": direction,
            }
            for piece in rate.pieces
        ]
    return found


def _useful_kinds(rates: list[_Rate]) -> list[_Rate]:
    """The prices, without their kind when three or more all have the same one."""
    if len(rates) > 2 and len({r.kind for r in rates}) == 1:
        return [replace(r, kind="") for r in rates]
    return rates


def _names(rates: list[_Rate]) -> list[str]:
    """Plain names: the published kind, or how dear the price is without one."""
    prices = sorted({r.price for r in rates})
    names = []
    for rate in rates:
        if rate.price == 0:
            names.append("Free power")
        elif rate.kind in TYPE_NAMES:
            names.append(TYPE_NAMES[rate.kind])
        elif rate.price == prices[-1]:
            names.append("Peak")
        elif rate.price == prices[0]:
            names.append("Off-peak")
        else:
            names.append("Shoulder")
    return names


def _end(minutes: int) -> int:
    """An end given as the last minute, such as 08:59, means up to 09:00."""
    return minutes + 1 if minutes % 30 == 29 else minutes


def _hhmm(minutes: int) -> str:
    """HH:MM, with midnight at the end of a day written 00:00."""
    minutes %= DAY
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _joined(pieces: list[_Piece]) -> list[_Piece]:
    """Pieces on the same days that run into each other become one, as at midnight."""
    merged = list(pieces)
    while True:
        pair = next(
            (
                (a, b)
                for a in merged
                for b in merged
                if b is not a
                and b.days == a.days
                and a.end % DAY == b.start % DAY
                and a.span + b.span < DAY
            ),
            None,
        )
        if pair is None:
            return merged
        a, b = pair
        merged[merged.index(a)] = _Piece(a.start, b.end, a.days)
        merged.remove(b)


def _month_day(value: Any) -> tuple[int, int] | None:
    """(month, day) from the mm-dd of a tariff period."""
    parts = _text(value).split("-")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return None
    month, day = int(parts[0]), int(parts[1])
    return (month, day) if 1 <= month <= 12 and 1 <= day <= 31 else None


def _covers(period: Mapping[str, Any], on: date) -> bool:
    """Whether a tariff period, which may wrap past the new year, covers the day."""
    start = _month_day(period.get("startDate"))
    end = _month_day(period.get("endDate"))
    if start is None or end is None:
        return False
    today = (on.month, on.day)
    if start <= end:
        return start <= today <= end
    return today >= start or today <= end


def _day_text(value: Any) -> str:
    found = _month_day(value)
    return "an unknown date" if found is None else f"{found[1]} {MONTHS[found[0] - 1]}"


def _iso_day(value: Any) -> date | None:
    text = _text(value)[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _in_force(tariff: Mapping[str, Any], on: date) -> bool:
    """Whether a selling price applies on the day; unreadable dates are ignored."""
    start = _iso_day(tariff.get("startDate"))
    end = _iso_day(tariff.get("endDate"))
    return (start is None or start <= on) and (end is None or on <= end)


def _first_volume(block: Any) -> float | None:
    rates = _list(_map(block).get("rates"))
    return _amount(_map(rates[0]).get("volume")) if rates else None


def _load_prices(loads: list[Any]) -> list[float]:
    """Every controlled load price per kWh, before GST."""
    found: list[float] = []
    for item in loads:
        load = _map(item)
        for block in [load.get("singleRate"), *_list(load.get("timeOfUseRates"))]:
            for rate in _list(_map(block).get("rates")):
                price = _amount(_map(rate).get("unitPrice"))
                if price is not None:
                    found.append(price)
    return found
