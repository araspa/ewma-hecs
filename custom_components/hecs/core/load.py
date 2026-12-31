# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""House load model: an hourly shape plus a heating and cooling response."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .ewma import Ewma, clamp, saved_number

COOL_FROM_C = 24.0
HEAT_FROM_C = 16.0
# How many days of one weekday it takes before that day counts as much as the
# pooled workday or weekend shape. Four Mondays give a Monday half the say.
DAY_TRUST = 4.0
SUNDAY = 6
WEEKDAYS = frozenset("0123456")
CLOCK_HOURS = frozenset(str(h) for h in range(24))
# The rest of today is judged from the morning, up to this clock hour.
SPLIT_HOUR = 13
MORNING_HOURS = 10  # measured hours before the split that the correction needs
LEAST_HOURS = 12  # known hours of a day before any of them are learned


def most_seen(table: Sequence[Ewma]) -> int:
    """Days behind the clock hour that was learned most often."""
    return max(hour.n for hour in table)


def day_index(weekday: int, rest_day: bool) -> int:
    """Which of the seven day shapes a date uses. A weekday holiday runs like a Sunday."""
    return SUNDAY if rest_day and weekday < 5 else weekday


@dataclass
class Ridge:
    """Decayed straight-line fit with a prior, for kWh per degree.

    Until the weather has varied enough the slope may not fall below its prior.
    A mild spring must not teach the model that a 40 degree day is cheap.
    """

    prior: float
    strength: float = 60.0
    decay: float = 0.98
    max_slope: float = 2.0
    s0: float = 0.0
    sx: float = 0.0
    sy: float = 0.0
    sxx: float = 0.0
    sxy: float = 0.0

    def add(self, x: float, y: float) -> None:
        """Add one day."""
        for name in ("s0", "sx", "sy", "sxx", "sxy"):
            setattr(self, name, getattr(self, name) * self.decay)
        self.s0 += 1
        self.sx += x
        self.sy += y
        self.sxx += x * x
        self.sxy += x * y

    @property
    def slope(self) -> float:
        """Learned kWh per degree-hour."""
        if self.s0 < 3:
            return self.prior
        xx = self.sxx - self.sx * self.sx / self.s0
        xy = self.sxy - self.sx * self.sy / self.s0
        slope = (xy + self.strength * self.prior) / (xx + self.strength)
        if xx < self.strength:
            slope = max(slope, self.prior)
        return clamp(slope, 0.0, self.max_slope)


@dataclass
class HourUse(Ewma):
    """The usual use of one clock hour.

    Without a temperature nobody can say which part of the use was heating or
    cooling, so all of it is learned here. `blind` is the share that was learned
    that way. Heating and cooling must not be added to that share again.
    """

    blind: float = 0.0

    def learn(self, kwh: float, known: bool) -> None:
        """Learn one hour, and whether its temperature was known."""
        before = self.value
        if not self.update(kwh):
            return
        now = self.value
        if before is None or now is None:
            moved = 1.0
        elif abs(kwh - before) < 1e-9:
            moved = max(self.alpha, 1 / self.n)
        else:  # the step limits can make this less than the weight
            moved = (now - before) / (kwh - before)
        self.blind = clamp(
            self.blind + moved * ((0.0 if known else 1.0) - self.blind), 0.0, 1.0
        )

    def dump(self) -> dict[str, Any]:
        """State worth keeping across restarts."""
        saved = super().dump()
        return {**saved, "blind": self.blind} if self.blind else saved

    def load(self, data: dict[str, Any] | None) -> None:
        """Restore state. An older save has no share: its temperatures count as known."""
        super().load(data)
        if isinstance(data, dict):
            self.blind = clamp(saved_number(data.get("blind"), 0.0), 0.0, 1.0)


def _profile() -> list[HourUse]:
    return [
        HourUse(alpha=1 / 7, low=0.0, high=40.0, max_drop=0.2, max_rise=2.0)
        for _ in range(24)
    ]


@dataclass
class LoadModel:
    """Predicts the house load without cars and flexible loads."""

    default_kwh_day: float = 18.0
    cool: Ridge = field(default_factory=lambda: Ridge(prior=0.05))
    heat: Ridge = field(default_factory=lambda: Ridge(prior=0.05))
    work: list[HourUse] = field(default_factory=_profile)
    rest: list[HourUse] = field(default_factory=_profile)
    days: list[list[HourUse]] = field(
        default_factory=lambda: [_profile() for _ in range(7)]
    )
    day_error: Ewma = field(default_factory=lambda: Ewma(alpha=0.1, low=0.0, high=5.0))

    def _table(self, rest_day: bool) -> list[HourUse]:
        return self.rest if rest_day else self.work

    def weather_kw(self, t_out: float | None) -> float:
        """Extra load expected from heating or cooling at this temperature."""
        if t_out is None:
            return 0.0
        return self.cool.slope * max(t_out - COOL_FROM_C, 0.0) + self.heat.slope * max(
            HEAT_FROM_C - t_out, 0.0
        )

    def base(self, hour: int, rest_day: bool, weekday: int | None = None) -> float:
        """Expected kWh for one hour before heating and cooling.

        Each day of the week has its own shape. Until a day has been seen a few
        times its shape is blended with the pooled workday or weekend shape, so a
        new house still gets a sensible Saturday after one Saturday.
        """
        return self._shape(hour, rest_day, weekday)[0]

    def _shape(
        self, hour: int, rest_day: bool, weekday: int | None
    ) -> tuple[float, float]:
        """The base for one hour, and the share of it learned without a temperature."""
        own, other = self._table(rest_day)[hour], self._table(not rest_day)[hour]
        pooled = own.get(other.get(self.default_kwh_day / 24))
        blind = other.blind if own.value is None else own.blind
        if weekday is None:
            return pooled, blind
        day = self.days[day_index(weekday, rest_day)][hour]
        if day.value is None:
            return pooled, blind
        weight = day.n / (day.n + DAY_TRUST)
        return (
            weight * day.value + (1 - weight) * pooled,
            weight * day.blind + (1 - weight) * blind,
        )

    def predict(
        self,
        hour: int,
        rest_day: bool,
        t_out: float | None,
        weekday: int | None = None,
    ) -> float:
        """Expected kWh for one hour."""
        base, blind = self._shape(hour, rest_day, weekday)
        return base + (1 - blind) * self.weather_kw(t_out)

    def learn_day(
        self,
        hours: dict[int, float],
        temps: dict[int, float],
        rest_day: bool,
        weekday: int | None = None,
    ) -> bool:
        """Learn from a finished day. Needs at least 12 known hours.

        Each hour is learned by itself, so a car that hides the house for half of
        every day does not stop the other hours from being learned.
        """
        if len(hours) < LEAST_HOURS:
            return False
        predicted = sum(self.predict(h, rest_day, temps.get(h), weekday) for h in hours)
        actual = sum(hours.values())
        if predicted > 0.5 and most_seen(self._table(rest_day)) >= 3:
            self.day_error.update(abs(actual - predicted) / predicted)
        if len(hours) >= 20 and len(temps) >= 20:
            cool = sum(max(t - COOL_FROM_C, 0.0) for t in temps.values())
            heat = sum(max(HEAT_FROM_C - t, 0.0) for t in temps.values())
            # One season at a time, so heating never explains a hot day.
            if cool >= heat:
                self.cool.add(cool, actual)
            if heat >= cool:
                self.heat.add(heat, actual)
        for hour, kwh in hours.items():
            t_out = temps.get(hour)
            base, known = max(kwh - self.weather_kw(t_out), 0.0), t_out is not None
            self._table(rest_day)[hour].learn(base, known)
            if weekday is not None:
                self.days[day_index(weekday, rest_day)][hour].learn(base, known)
        return True

    @property
    def relative_std(self) -> float:
        """Typical daily error, as a fraction."""
        if self.day_error.n < 5:
            return 0.25
        return clamp(self.day_error.get(0.2) * 1.25, 0.05, 0.6)

    @property
    def days_learned(self) -> int:
        """Finished days seen so far."""
        return max(
            work.n + rest.n for work, rest in zip(self.work, self.rest, strict=True)
        )

    @property
    def days_by_weekday(self) -> list[int]:
        """Finished days learned for each day of the week, Monday first."""
        return [most_seen(table) for table in self.days]

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        names = ("s0", "sx", "sy", "sxx", "sxy")
        return {
            "work": [e.dump() for e in self.work],
            "rest": [e.dump() for e in self.rest],
            "days": [[e.dump() for e in table] for table in self.days],
            "cool": [getattr(self.cool, n) for n in names],
            "heat": [getattr(self.heat, n) for n in names],
            "day_error": self.day_error.dump(),
        }

    def load(self, data: Any) -> None:
        """Restore saved state."""
        if not isinstance(data, dict):
            return
        for key in ("work", "rest"):
            for learner, value in zip(
                getattr(self, key), data.get(key) or [], strict=False
            ):
                learner.load(value)
        # Saved before 1.4.0 there are no day shapes. They start empty and the
        # pooled shapes carry on until each day has been seen.
        saved_days = data.get("days")
        if isinstance(saved_days, list):
            for table, values in zip(self.days, saved_days, strict=False):
                if isinstance(values, list):
                    for learner, value in zip(table, values, strict=False):
                        learner.load(value)
        for key in ("cool", "heat"):
            values = data.get(key)
            if (
                isinstance(values, list)
                and len(values) == 5
                and all(isinstance(v, int | float) for v in values)
            ):
                for name, value in zip(
                    ("s0", "sx", "sy", "sxx", "sxy"), values, strict=True
                ):
                    setattr(getattr(self, key), name, float(value))
        self.day_error.load(data.get("day_error"))


def _score_both(one: Ewma, error: float, other: Ewma, other_error: float) -> None:
    """Count a day for both averages or for neither, so both cover the same days.

    An error over the limit counts as the limit when the other one is within it.
    A day that is over it for both is too odd to tell the two apart.
    """
    if error <= one.high or other_error <= other.high:
        one.update(min(error, one.high))
        other.update(min(other_error, other.high))


@dataclass
class InDay:
    """Scales the rest of today by how the house has run so far.

    Other planners do this every day. Studies of real homes found it as likely to
    hurt as to help, so here it starts switched off. Every evening it is tried on
    the afternoon that just happened, and it only switches on once it has beaten
    the plain forecast on this house.
    """

    plain: Ewma = field(default_factory=lambda: Ewma(alpha=0.1, low=0.0, high=5.0))
    scaled: Ewma = field(default_factory=lambda: Ewma(alpha=0.1, low=0.0, high=5.0))

    @staticmethod
    def ratio(actual: float, predicted: float, hours: int) -> float:
        """How far today is running from the forecast, halved and kept within reason."""
        if hours < 3 or predicted < 0.5:
            return 1.0
        return 1.0 + 0.5 * (clamp(actual / predicted, 0.7, 1.4) - 1.0)

    @property
    def on(self) -> bool:
        """Whether the correction has earned its place."""
        return (
            self.plain.n >= 7
            and self.plain.value is not None
            and self.scaled.value is not None
            and self.scaled.value < self.plain.value * 0.95
        )

    @staticmethod
    def fade(ratio: float, hours_ahead: float) -> float:
        """The correction for an hour that far ahead. It fades over the evening."""
        decay: float = math.pow(0.85, max(hours_ahead, 0.0))
        return 1.0 + (ratio - 1.0) * decay

    def factor(self, ratio: float, hours_ahead: float) -> float:
        """What to multiply the forecast by, or 1 while the correction is off."""
        return self.fade(ratio, hours_ahead) if self.on else 1.0

    def score(self, actual: dict[int, float], predicted: dict[int, float]) -> bool:
        """Try the correction on a finished day. Needs most of the hours."""
        morning = [h for h in actual if h < SPLIT_HOUR and h in predicted]
        later = [h for h in actual if h >= SPLIT_HOUR and h in predicted]
        if len(morning) < MORNING_HOURS or len(later) < 8:
            return False
        ratio = self.ratio(
            sum(actual[h] for h in morning),
            sum(predicted[h] for h in morning),
            len(morning),
        )
        truth = sum(actual[h] for h in later)
        plain = sum(predicted[h] for h in later)
        if plain < 0.5:
            return False
        scaled = sum(predicted[h] * self.fade(ratio, h - SPLIT_HOUR) for h in later)
        _score_both(
            self.plain,
            abs(truth - plain) / plain,
            self.scaled,
            abs(truth - scaled) / plain,
        )
        return True

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        return {"plain": self.plain.dump(), "scaled": self.scaled.dump()}

    def load(self, data: Any) -> None:
        """Restore saved state."""
        if isinstance(data, dict):
            self.plain.load(data.get("plain"))
            self.scaled.load(data.get("scaled"))


@dataclass
class Skill:
    """How the load forecast compares with a simple guess: the same day last week.

    A forecaster that cannot beat that guess is not earning its keep, and the
    number says so out loud.
    """

    model: Ewma = field(default_factory=lambda: Ewma(alpha=0.1, low=0.0, high=5.0))
    simple: Ewma = field(default_factory=lambda: Ewma(alpha=0.1, low=0.0, high=5.0))
    last: dict[str, float] = field(default_factory=dict)
    # Last week's kWh for each clock hour, so days are compared over the same hours.
    hours: dict[str, dict[str, float]] = field(default_factory=dict)

    def score(
        self,
        weekday: int,
        actual: Mapping[int, float] | float,
        predicted: Mapping[int, float] | float,
    ) -> None:
        """Score one finished day: kWh by clock hour, or day totals.

        By hour, only the hours measured on both days count, so a day with a gap in
        it is not held against a whole day. Totals cannot do that.
        """
        key = str(weekday)
        if isinstance(actual, Mapping) and isinstance(predicted, Mapping):
            before = self.hours.get(key, {})
            common = [h for h in actual if h in predicted and str(h) in before]
            if len(common) >= 20:
                self._judge(
                    sum(actual[h] for h in common),
                    sum(predicted[h] for h in common),
                    sum(before[str(h)] for h in common),
                )
            self.hours[key] = {str(h): float(kwh) for h, kwh in actual.items()}
            self.last.pop(key, None)
            return
        if isinstance(actual, Mapping) or isinstance(predicted, Mapping):
            return
        guess = self.last.get(key)
        if guess is not None:
            self._judge(actual, predicted, guess)
        self.last[key] = actual

    def _judge(self, actual: float, predicted: float, guess: float) -> None:
        if actual > 0.5:
            _score_both(
                self.model,
                abs(actual - predicted) / actual,
                self.simple,
                abs(actual - guess) / actual,
            )

    @property
    def value(self) -> float | None:
        """Share of the simple guess's error the model removes: 0.3 means 30% better."""
        if self.model.n < 5 or not self.simple.value or self.model.value is None:
            return None
        return round(1.0 - self.model.value / self.simple.value, 3)

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        return {
            "model": self.model.dump(),
            "simple": self.simple.dump(),
            "last": dict(self.last),
            "hours": {k: dict(v) for k, v in self.hours.items()},
        }

    def load(self, data: Any) -> None:
        """Restore saved state."""
        if not isinstance(data, dict):
            return
        self.model.load(data.get("model"))
        self.simple.load(data.get("simple"))
        last = data.get("last")
        if isinstance(last, dict):
            self.last = {
                str(k): float(v)
                for k, v in last.items()
                if isinstance(v, int | float) and str(k) in WEEKDAYS
            }
        # Saved before days were kept by the hour there is none of this.
        hours = data.get("hours")
        if isinstance(hours, dict):
            self.hours = {
                str(k): {
                    str(h): float(kwh)
                    for h, kwh in day.items()
                    if str(h) in CLOCK_HOURS
                    and not isinstance(kwh, bool)
                    and isinstance(kwh, int | float)
                }
                for k, day in hours.items()
                if str(k) in WEEKDAYS and isinstance(day, dict)
            }
