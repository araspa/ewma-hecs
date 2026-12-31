# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Money insights: plain findings from the house's own measured hours.

Every finding is arithmetic on complete hourly rows priced with the plan, so each
figure can be worked out again by hand from the rows. Nothing here is guessed.
The sentences carry a `{money}` placeholder where the caller puts the yearly
figure with its currency.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import ceil
from statistics import median

from .ledger import HourRow
from .savings import MIN_PRICED_KWH, Clock, hour_tier, row_rates
from .session import Session
from .tariff import Tariff

# A day counts when this many of its hours were measured, as in hindsight.
MIN_HOURS = 20
# Fewer complete days than this is too little to scale to a year.
MIN_DAYS = 7
# A finding worth less than this a year is not worth a person's time.
MIN_YEARLY = 20.0
# Prices closer than this are the same rate; hour averages carry float noise.
SAME_RATE = 0.005
# Less selling than this in an hour is meter noise, not sun sold.
SOLD_MIN = 0.05
# The battery counts as full for the day once it took in this share of its size.
FILLED = 0.8
# The battery counts as idle when it gave out no more than this share of its size.
IDLE = 0.2
# Buying no more than this at dearer rates is not worth calling out.
DEAR_MIN_KWH = 2.0
# Energy that is this share of a charge can be the charge; two meters never agree.
HOLDS = 0.8
WEEK_WORDS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine")


@dataclass(frozen=True)
class Insight:
    """One finding with what it is worth over a year and what to do about it."""

    key: str  # stable id, such as "car_on_dear_power"
    title: str  # one short sentence, the finding
    detail: str  # one or two sentences with the numbers and a {money} placeholder
    action: str  # one sentence: what to do about it
    yearly: float  # currency units a year, scaled from the days seen
    days: int  # complete days of evidence behind it


@dataclass(frozen=True)
class _Hour:
    """One complete hour, priced, with its grid energy split by who used it."""

    row: HourRow
    when: datetime
    buy: float
    sell: float
    car: float  # the car's share of the grid energy
    flex: float  # the controlled loads' share, after the car's
    own: float  # what is left: the house's own use


@dataclass(frozen=True)
class _Day:
    """The complete hours of one local day and the cheapest rate on offer."""

    hours: list[_Hour]
    cheapest: float

    def gap(self, hour: _Hour) -> float:
        """How far this hour's rate sat above the day's cheapest, or zero."""
        extra = hour.buy - self.cheapest
        return extra if extra > SAME_RATE else 0.0


def insights(
    rows: Sequence[HourRow],
    tariff: Tariff,
    clock: Clock,
    *,
    has_battery: bool,
    battery_kwh: float = 0.0,
    days: int = 28,
    limit: int = 3,
    charges: Sequence[Session] = (),
) -> list[Insight]:
    """The few findings worth the most a year, largest first.

    `charges` are finished charges of cars that HECS only watches. The rows count
    what such a car uses as house use.
    """
    seen = _days(rows, tariff, clock, days)
    if len(seen) < MIN_DAYS or limit <= 0:
        return []
    own, kwh, worth = _watched(seen, charges)
    found = [
        _car(seen, kwh, worth),
        _flex(seen),
        _sun(seen, has_battery, battery_kwh),
        None if tariff.live else _peak(seen, own),
        _idle(seen, battery_kwh) if has_battery else None,
    ]
    kept = [item for item in found if item is not None and item.yearly >= MIN_YEARLY]
    kept.sort(key=lambda item: (-item.yearly, item.key))
    return kept[:limit]


def _days(
    rows: Sequence[HourRow], tariff: Tariff, clock: Clock, days: int
) -> list[_Day]:
    """Complete days among the last `days` days that have any, oldest first."""
    unique = {row.ts: row for row in rows if row.complete}
    by_day: dict[date, list[HourRow]] = {}
    for ts in sorted(unique):
        by_day.setdefault(clock(ts).date(), []).append(unique[ts])
    full = sorted(day for day, hours in by_day.items() if len(hours) >= MIN_HOURS)
    if not full:
        return []
    first = full[-1] - timedelta(days=days - 1)
    return [_day(by_day[day], tariff, clock) for day in full if day >= first]


def _day(rows: list[HourRow], tariff: Tariff, clock: Clock) -> _Day:
    """Price each hour and split its grid energy between the car, loads and house."""
    hours = []
    for row in rows:
        buy, sell = row_rates(row, tariff, clock)
        if row.grid_in >= MIN_PRICED_KWH and hour_tier(row, tariff, clock):
            buy = row.cost / row.grid_in  # part may have been past the daily limit
        grid = max(row.grid_in, 0.0)
        car = min(max(row.ev, 0.0), grid)
        flex = min(max(row.flex, 0.0), grid - car)
        hours.append(_Hour(row, clock(row.ts), buy, sell, car, flex, grid - car - flex))
    return _Day(hours, _cheapest(rows, tariff, clock))


def priced_days(
    days: Mapping[date, list[HourRow]], tariff: Tariff, clock: Clock
) -> dict[date, float]:
    """What the house's own use of grid energy cost on each of these days."""
    return {
        day: sum(h.own * max(h.buy, 0.0) for h in _day(rows, tariff, clock).hours)
        for day, rows in days.items()
    }


def _cheapest(rows: list[HourRow], tariff: Tariff, clock: Clock) -> float:
    """The lowest buy rate that day on the plan as it reads now.

    A live price or an event is read from the history. After a plan edit `cost_gap`
    uses the old prices, because it says what was paid. Advice uses the new ones.
    """
    midnight = clock(rows[0].ts).replace(hour=0, minute=0, second=0, microsecond=0)
    known = [
        row.price_in
        for row in rows
        if row.price_in is not None and not hour_tier(row, tariff, clock)
    ]
    if not (tariff.live and known):  # live prices are only in the history
        known += [
            tariff.price_past_limit(midnight + timedelta(minutes=30 * i))
            for i in range(48)
        ]
    return min(known)


def _make(
    key: str, title: str, detail: str, action: str, total: float, days: int
) -> Insight:
    """Scale a total over the days seen to a year."""
    return Insight(key, title, detail, action, round(total / days * 365, 2), days)


def _hours_of(charge: Session) -> range:
    """The start of each clock hour that a charge touched."""
    return range(int(charge.start // 3600) * 3600, ceil(charge.end), 3600)


def _placed(
    days: list[_Day], charges: Sequence[Session]
) -> Iterator[tuple[Session, list[tuple[_Day, _Hour] | None]]]:
    """Each charge with the hours it touched. None: nobody can price that hour.

    Left out when the rows already hold the car, as those of 2.1.10 and older do. A
    car that HECS controls is in `ev` too, so `ev` alone does not tell: the charge is
    house use when `ev` of all its hours is too small for it, or when the house used
    that much more than it does in a usual hour of the day.
    """
    at = {hour.row.ts: (day, hour) for day in days for hour in day.hours}
    usual: dict[int, float] = {}
    for day in days:
        middle = median(hour.row.base_load for hour in day.hours)
        usual.update((hour.row.ts, middle) for hour in day.hours)
    for charge in charges:
        spots = [at.get(ts) for ts in _hours_of(charge)]
        rows = [spot[1].row for spot in spots if spot is not None]
        ev = sum(row.ev for row in rows)
        extra = sum(row.base_load - usual[row.ts] for row in rows)
        need = charge.kwh * HOLDS
        small = ev < need and None not in spots
        if ev <= 0 or small or extra >= need:
            yield charge, spots


def _watched(
    days: list[_Day], charges: Sequence[Session]
) -> tuple[dict[int, float], float, float]:
    """The house's own use in each hour without watched cars, and their dear power.

    The dear power is the kWh and the money that the charges paid above the day's
    cheapest rate. A charge is kept as one total, so the kWh are the least that the
    money stands for. It comes off the house's dearest hours first, but no more than
    its money allows. Without a price that can be trusted, all of it does.
    """
    own = {hour.row.ts: hour.own for day in days for hour in day.hours}
    kwh = worth = 0.0
    for charge, found in _placed(days, charges):
        spots = [spot for spot in found if spot is not None]
        if not spots or charge.grid_kwh <= 0:
            continue
        paid = charge.cost / charge.grid_kwh
        rates = [hour.buy for _, hour in spots]
        # Outside the rates of its hours, the plan was edited since.
        in_range = min(rates) - SAME_RATE <= paid <= max(rates) + SAME_RATE
        priced = in_range and len(spots) == len(found)
        left, money = charge.grid_kwh, charge.cost
        for _, hour in sorted(spots, key=lambda spot: -spot[1].buy):
            most, over = left, hour.buy - min(rates)
            if priced and over > SAME_RATE:
                # What is left cost at least its cheapest hour, so no more fits here.
                most = min(left, max(money - left * min(rates), 0.0) / over)
            taken = min(most, own[hour.row.ts])
            own[hour.row.ts] -= taken
            left -= taken
            money -= taken * hour.buy
        if not priced:
            continue
        cheapest = max(day.cheapest for day, _ in spots)
        gap = paid - cheapest
        if gap <= SAME_RATE:
            continue
        extra = charge.grid_kwh * gap
        if any(hour.car or hour.flex for _, hour in spots):
            # On sun, two devices can claim the same bought power. What the house
            # has no room for is counted with the controlled car or the loads.
            extra -= max(money - left * cheapest, 0.0)
        if extra > 0:
            kwh += extra / max(max(rates) - cheapest, gap)
            worth += extra
    return own, kwh, worth


def _car(days: list[_Day], kwh: float, worth: float) -> Insight | None:
    """Car energy bought above the day's cheapest rate, from what watched cars bought."""
    for day in days:
        for hour in day.hours:
            if day.gap(hour) and hour.car > 0:
                kwh += hour.car
                worth += hour.car * day.gap(hour)
    if worth <= 0:
        return None
    return _make(
        "car_on_dear_power",
        "The car charged at dearer times",
        f"{_kwh(kwh)} of car charging came from the grid above the day's cheapest "
        f"rate {_span(len(days))}. Charging cheaper is worth about {{money}} a year.",
        "Charge the car in the cheapest hours or on spare sun.",
        worth,
        len(days),
    )


def _flex(days: list[_Day]) -> Insight | None:
    """Controlled load energy bought above the day's cheapest rate, after the car's."""
    kwh = worth = 0.0
    for day in days:
        for hour in day.hours:
            if day.gap(hour) and hour.flex > 0:
                kwh += hour.flex
                worth += hour.flex * day.gap(hour)
    if worth <= 0:
        return None
    return _make(
        "flex_on_dear_power",
        "Controlled loads ran at dearer times",
        f"{_kwh(kwh)} for the loads HECS controls came from the grid above the "
        f"day's cheapest rate {_span(len(days))}. Running them cheaper is worth "
        "about {money} a year.",
        "Let the loads run in the cheapest hours or on spare sun.",
        worth,
        len(days),
    )


def _sun_sold(row: HourRow) -> float:
    """Sun sold in one hour. What the battery gave was sold first, as in `bill`."""
    return max(min(row.grid_out - row.batt_out, row.pv), 0.0)


def _sun_stored(row: HourRow) -> float:
    """Sun put in the battery in one hour. It took bought power first, as in `bill`."""
    return max(min(row.batt_in - row.grid_in, row.pv), 0.0)


def _sun(days: list[_Day], has_battery: bool, battery_kwh: float) -> Insight | None:
    """Sun sold in the day, then power bought back after the last hour of selling."""
    kwh = worth = 0.0
    hit = filled = sunny = 0
    full = battery_kwh * FILLED
    for day in days:
        sold = [hour for hour in day.hours if _sun_sold(hour.row) > SOLD_MIN]
        if not sold:
            continue
        after = [hour for hour in day.hours if hour.when > sold[-1].when]
        exported = sum(_sun_sold(hour.row) for hour in sold)
        later = sum(max(hour.row.grid_in, 0.0) for hour in after)
        if later <= 0:
            continue
        paid = sum(max(hour.row.grid_in, 0.0) * hour.buy for hour in after) / later
        earned = sum(_sun_sold(hour.row) * hour.sell for hour in sold) / exported
        if paid - earned <= SAME_RATE:
            continue
        energy = min(exported, later)
        kwh += energy
        worth += energy * (paid - earned)
        hit += 1
        filled += 0 < full <= sum(hour.row.batt_in for hour in day.hours)
        sunny += 0 < full <= sum(_sun_stored(hour.row) for hour in day.hours)
    if worth <= 0:
        return None
    if not has_battery:
        action = (
            "Run the washing, the dishwasher or the pool pump while the sun is up, "
            "or think about a battery."
        )
    elif sunny * 2 >= hit:
        action = "The battery filled up early on most of those days, so a bigger one would keep more sun."
    elif filled * 2 >= hit:  # with bought power, so its size is not the reason
        action = (
            "Charge the battery less from the grid so it has room for the sun each day."
        )
    else:
        action = "Lower the battery reserve so it has room for the sun each morning."
    return _make(
        "sun_sold_then_bought",
        "Sun sold, then power bought back",
        f"On {hit} of {len(days)} days the house sold sun, then bought "
        f"{_kwh(kwh)} back later the same day. Keeping that sun is worth about "
        "{money} a year.",
        action,
        worth,
        len(days),
    )


def _peak(days: list[_Day], own: dict[int, float]) -> Insight | None:
    """The house's own use bought in the dearest rate of each day."""
    kwh = worth = 0.0
    counts: Counter[int] = Counter()
    for day in days:
        dearest = max(hour.buy for hour in day.hours)
        if dearest - day.cheapest <= SAME_RATE:
            continue
        for hour in day.hours:
            if hour.buy < dearest - SAME_RATE:
                continue
            counts[hour.when.hour] += 1
            kwh += own[hour.row.ts]
            worth += own[hour.row.ts] * day.gap(hour)
    if worth <= 0:
        return None
    band = _band(counts)
    when = f", {band}" if band else ""
    return _make(
        "peak_share",
        "Power bought at the dearest rate",
        f"The house bought {_kwh(kwh)} at the dearest rate {_span(len(days))}, "
        "not counting the car and the controlled loads. Buying it at the cheapest "
        "rate is worth about {money} a year.",
        f"Run what you can outside the dearest hours{when}.",
        worth,
        len(days),
    )


def _band(counts: Counter[int]) -> str:
    """The usual dearest hours, read from the rows, as 'between 15:00 and 21:00'."""
    top = max(counts.values())
    usual = {hour for hour, seen in counts.items() if seen * 2 >= top}
    start, length = 0, 0
    for hour in sorted(usual):
        if (hour - 1) % 24 in usual:
            continue
        run = 1
        while (hour + run) % 24 in usual:
            run += 1
        if run > length:
            start, length = hour, run
    if not length:  # dear at every hour of the clock
        return ""
    return f"between {start:02d}:00 and {(start + length) % 24:02d}:00"


def _idle(days: list[_Day], battery_kwh: float) -> Insight | None:
    """Days the battery sat mostly unused while the house bought at dearer rates."""
    if battery_kwh <= 0:
        return None
    kwh = worth = 0.0
    hit = 0
    for day in days:
        used = sum(hour.row.batt_out for hour in day.hours)
        if used > battery_kwh * IDLE:
            continue
        dear = [hour for hour in day.hours if day.gap(hour) and hour.row.grid_in > 0]
        bought = sum(hour.row.grid_in for hour in dear)
        if bought <= DEAR_MIN_KWH:
            continue
        levels = [hour.row.soc for hour in day.hours if hour.row.soc is not None]
        # The most it can have held that day; full when the level was never read.
        held = (
            min(battery_kwh, max(levels) / 100 * battery_kwh) if levels else battery_kwh
        )
        unused = max(held - used, 0.0)
        gap = sum(hour.row.grid_in * day.gap(hour) for hour in dear) / bought
        energy = min(unused, bought)
        if energy <= 0:
            continue
        kwh += energy
        worth += energy * gap
        hit += 1
    if worth <= 0:
        return None
    return _make(
        "battery_left_unused",
        "The battery sat unused while power was dear",
        f"On {hit} of {len(days)} days the battery gave out no more than "
        f"{_kwh(battery_kwh * IDLE)} while the house bought power above the cheapest "
        f"rate. Using {_kwh(kwh)} of it is worth about {{money}} a year.",
        "Check the battery reserve and the battery mode.",
        worth,
        len(days),
    )


def _kwh(value: float) -> str:
    """Energy rounded the way a person says it."""
    if value < 10:
        return f"{value:.1f} kWh"
    return f"{round(value)} kWh"


def _span(days: int) -> str:
    """'in four weeks' or 'in 10 days'."""
    weeks, rest = divmod(days, 7)
    if rest or not 1 <= weeks <= len(WEEK_WORDS):
        return f"in {days} days"
    return f"in {WEEK_WORDS[weeks - 1]} week{'s' if weeks > 1 else ''}"
