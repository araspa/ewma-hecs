# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""How much of the house's own use follows the weather outside.

A cold night makes an electric heater, a heated floor or an old heat pump run, and
a hot one a cooler. The use then rises in a straight line below or above some
temperature. That line is found here from one day to the next, so that a new
fridge or a pump left on, which lifts every later day alike, does not bend it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from math import isfinite, sqrt
from statistics import fmean, median

from .baseload import MIN_HOURS as MIN_NIGHT_HOURS
from .insights import MIN_HOURS, MIN_YEARLY, priced_days
from .ledger import HourRow
from .savings import Clock
from .session import Session
from .tariff import Tariff

# The temperatures, in °C, at which heating or cooling may start.
HEAT_FROM = tuple(range(8, 21))
COOL_FROM = tuple(range(16, 27))
# Two days further apart than this may differ by more than the weather.
MAX_GAP_DAYS = 3
# Fewer changes of temperature than this can line up by chance.
MIN_PAIRS = 10
# Less than 2 W a degree is nothing that anyone could find in the house.
MIN_SLOPE = 0.002
# The line has to stand this many times above its own uncertainty.
CERTAIN = 4.0
# No meter is steadier than this from day to day.
LEAST_NOISE_KW = 0.005
# Days needed before a heater or cooler is named.
MIN_WEATHER_DAYS = 40


@dataclass(frozen=True)
class Line:
    """Use that grows by `slope` kW for each degree past `start`."""

    start: float  # °C
    slope: float  # kW per degree
    certain: float  # how many times it stands above its uncertainty


@dataclass(frozen=True)
class WeatherUse:
    """The lines found in one home. None: no such use was found."""

    heat: Line | None = None
    cool: Line | None = None

    def heating(self, t_out: float) -> float:
        """The use in kW that heating adds at this temperature."""
        line = self.heat
        return 0.0 if line is None else line.slope * max(line.start - t_out, 0.0)

    def cooling(self, t_out: float) -> float:
        """The use in kW that cooling adds at this temperature."""
        line = self.cool
        return 0.0 if line is None else line.slope * max(t_out - line.start, 0.0)

    def part(self, t_out: float) -> float:
        """The use in kW that follows the weather at this temperature."""
        return self.heating(t_out) + self.cooling(t_out)


@dataclass(frozen=True)
class Hidden:
    """Heating or cooling without a meter of its own, and what it cost."""

    cooling: bool
    start: float  # °C
    kwh_a_degree: float  # kWh a day for each degree past `start`
    kwh: float  # over the days seen
    cost: float  # over the days seen; own sun and battery power count as free
    days: int


# One day or night: its use in kW and the temperature outside.
Point = tuple[float, float]


def _middle(ratios: list[tuple[float, float]]) -> float:
    """The weighted median: half of the weight lies on each side."""
    ratios.sort()
    half, passed = sum(weight for _, weight in ratios) / 2, 0.0
    for value, weight in ratios:
        passed += weight
        if passed >= half:
            return value
    return ratios[-1][0]


def _line(
    pairs: Sequence[tuple[Point, Point]], starts: Sequence[int], sign: int
) -> Line | None:
    """The line that leaves the least unexplained, if it is certain enough.

    `sign` is -1 for heating, which grows as it gets colder, and 1 for cooling.
    """
    best: tuple[float, Line] | None = None
    for start in starts:
        moves = [
            (
                kw - kw_before,
                max(sign * (t - start), 0.0) - max(sign * (t_before - start), 0.0),
            )
            for (kw_before, t_before), (kw, t) in pairs
        ]
        useful = [(dk, dx) for dk, dx in moves if abs(dx) > 0.1]
        if len(useful) < MIN_PAIRS:
            continue
        slope = _middle([(dk / dx, abs(dx)) for dk, dx in useful])
        left = sum(abs(dk - slope * dx) for dk, dx in moves)
        if best is not None and left >= best[0]:
            continue
        noise = 1.4826 * median(abs(dk - slope * dx) for dk, dx in useful)
        spread = sqrt(sum(dx * dx for _, dx in useful))
        doubt = 1.25 * max(noise, LEAST_NOISE_KW) / spread
        best = (left, Line(float(start), slope, slope / doubt))
    if best is None or best[1].slope <= MIN_SLOPE or best[1].certain < CERTAIN:
        return None
    return best[1]


def weather_use(points: Mapping[date, Point]) -> WeatherUse | None:
    """Find the heating and cooling in the use of these days. None: neither."""
    days = sorted(points)
    pairs = [
        (points[before], points[day])
        for before, day in pairwise(days)
        if (day - before).days <= MAX_GAP_DAYS
    ]
    heat, cool = _line(pairs, HEAT_FROM, -1), _line(pairs, COOL_FROM, 1)
    if heat and cool and heat.start > cool.start:
        # Nobody heats and cools at once: keep the one that is more certain.
        heat, cool = (heat, None) if heat.certain >= cool.certain else (None, cool)
    return WeatherUse(heat, cool) if heat or cool else None


def _by_day(rows: Sequence[HourRow], clock: Clock) -> dict[date, list[HourRow]]:
    """The hours lived in as usual, with a known temperature, by local day."""
    days: dict[date, list[HourRow]] = {}
    for row in rows:
        if row.complete and row.unusual_s <= 0 and _known(row.t_out):
            days.setdefault(clock(row.ts).date(), []).append(row)
    return days


def _known(t_out: float | None) -> bool:
    return t_out is not None and isfinite(t_out)


def _outside(rows: Sequence[HourRow]) -> float:
    return fmean(row.t_out for row in rows if row.t_out is not None)


def _kw(row: HourRow) -> float:
    return row.base_load * 3600 / row.seconds


def past_nights(
    rows: Sequence[HourRow], clock: Clock, night_hours: Sequence[int]
) -> dict[date, Point]:
    """The use at rest and the temperature of each past night in the history.

    Measured as the always-on use is: the second lowest hour of the night.
    """
    night = [row for row in rows if clock(row.ts).hour in night_hours]
    return {
        day: (sorted(_kw(row) for row in hours)[1], _outside(hours))
        for day, hours in _by_day(night, clock).items()
        if len(hours) >= MIN_NIGHT_HOURS
    }


def hidden(
    rows: Sequence[HourRow],
    tariff: Tariff,
    clock: Clock,
    charges: Sequence[Session] = (),
) -> list[Hidden]:
    """Heating and cooling that hide in the house's own use, with their cost.

    `charges` are finished charges of cars that HECS only watches. Their days are
    left out, as the rows count what such a car uses as house use.
    """
    driven = {
        clock(int(ts)).date() for c in charges for ts in (c.start, max(c.start, c.end))
    }
    days = {
        day: hours
        for day, hours in _by_day(rows, clock).items()
        if len(hours) >= MIN_HOURS and day not in driven
    }
    if len(days) < MIN_WEATHER_DAYS:
        return []
    points = {
        day: (fmean(_kw(row) for row in hours), _outside(hours))
        for day, hours in days.items()
    }
    use = weather_use(points)
    if use is None:
        return []
    priced = priced_days(days, tariff, clock)
    found = []
    for cooling, line in ((False, use.heat), (True, use.cool)):
        if line is None:
            continue
        kwh = cost = 0.0
        for day, hours in days.items():
            kw, t_out = points[day]
            part = min(use.cooling(t_out) if cooling else use.heating(t_out), kw)
            used = sum(row.base_load for row in hours)
            if part <= 0 or used <= 0:
                continue
            took = part * sum(row.seconds for row in hours) / 3600
            kwh += took
            cost += took * priced[day] / used
        if cost >= MIN_YEARLY:
            found.append(
                Hidden(cooling, line.start, line.slope * 24, kwh, cost, len(days))
            )
    return sorted(found, key=lambda item: -item.cost)
