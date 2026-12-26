# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Smarter planning: how the battery slows near full, goals, demand and caution.

The coordinator owns one Foresight as `hub.foresight` and calls it at a few set
points: once per update to watch the meters, when it builds the plan, when it
decides for cars and loads, and at the end of each day. Everything here starts
switched off or neutral, so a house that never sets a goal or a demand charge
plans exactly as before.
"""

from __future__ import annotations

import calendar
import contextlib
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from math import isfinite
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from . import readings
from .const import (
    BUSY_AFTER_START_S,
    CONF_CURTAIL,
    CONF_DEMAND_DAYS,
    CONF_DEMAND_END,
    CONF_DEMAND_KEEP_UNDER,
    CONF_DEMAND_RATE,
    CONF_DEMAND_START,
    CONF_EXPORT_CONTROL,
    CONF_PLAN,
    DEMAND_END,
    DEMAND_KEEP_UNDER,
    DEMAND_START,
    GOAL_BY,
    GOAL_STEP,
    KIND_AC,
    SLOW_SHARE,
)
from .core import ev, loads
from .core.battery import BatterySpec
from .core.caution import Caution
from .core.curtail import FAILED
from .core.demand import DemandSpec, DemandTracker, window_slots
from .core.ewma import clamp, saved_number
from .core.planner import CHARGE, MOST_SPREAD, SELF_USE, SPREAD, Limits, Plan, Slot
from .core.taper import BUCKET, BUCKETS, TaperLearner
from .core.tariff import parse_time
from .providers import SLOT_S

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator
    from .core.ledger import HourRow
    from .devices import Car, Load
    from .meters import Meters

_LOGGER = logging.getLogger(__name__)

PAUSED = "Paused: this half hour is close to the month's highest"
DEMAND_BAD = (
    "The demand charge settings do not make sense, so HECS is not tracking it. "
    "Check them in the power plan settings"
)
NO_GOAL = "No goal"
ON_TRACK = 1.0  # percent: a plan this close to the goal is on track
LOST_KWH = 0.01  # less lost sun than this in a slot is rounding, not a loss
GOOD_DAY_ROWS = 20  # hours measured before a day says anything about the sun
DAYLIGHT_H = 1.0  # less daylight than this without a sun forecast is not worth a note
LEAST_PEAK_KW = 0.001  # the planner's stand-in for a peak of nothing


def demand_spec(
    plan: Mapping[str, Any], is_holiday: Callable[[date], bool] = lambda _: False
) -> DemandSpec | None:
    """The demand charge in a power plan, or None when it has none.

    Raises ValueError when the plan has one that cannot be measured.
    """
    rate = plan.get(CONF_DEMAND_RATE)
    if rate is None or rate == 0:
        return None
    try:
        value = float(rate)
        keep = float(plan.get(CONF_DEMAND_KEEP_UNDER, DEMAND_KEEP_UNDER))
        start = parse_time(str(plan.get(CONF_DEMAND_START) or DEMAND_START))
        end = parse_time(str(plan.get(CONF_DEMAND_END) or DEMAND_END))
    except (TypeError, ValueError) as err:
        raise ValueError(str(err)) from err
    if not isfinite(value) or value < 0 or not isfinite(keep) or keep < 0:
        raise ValueError("demand rate and aim must be numbers of 0 or more")
    if value == 0:
        return None
    days = str(plan.get(CONF_DEMAND_DAYS) or "all")
    return DemandSpec(
        rate=value,
        start=start,
        end=end,
        days=days,
        keep_under=keep,
        is_holiday=is_holiday,
    )


def days_in(when: date) -> int:
    """Days in the month of this date."""
    return calendar.monthrange(when.year, when.month)[1]


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60 % 24:02d}:{minutes % 60:02d}"


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


class Foresight:
    """The glue between the coordinator and the newer planning models."""

    def __init__(self, hub: HecsCoordinator) -> None:
        """Start with nothing learned and nothing set."""
        self.hub = hub
        self.taper = TaperLearner()
        self.caution = Caution()
        self.goal = 0.0  # every day, be at least this full (percent); 0 is none
        self.goal_by = time.fromisoformat(GOAL_BY)
        self.once: tuple[float, datetime] | None = None  # a one-off goal
        self.last_month: dict[str, Any] | None = None
        self._busy_until = float("-inf")
        self._was_on: dict[str, bool] = {}
        self.held: set[str] = set()  # loads waiting for the demand guard
        self.demand: DemandTracker | None = None
        self.demand_problem: str | None = None
        try:
            spec = demand_spec(hub.options.get(CONF_PLAN) or {}, hub.is_holiday)
        except ValueError as err:
            _LOGGER.warning("Demand charge ignored: %s", err)
            self.demand_problem = DEMAND_BAD
        else:
            self.demand = DemandTracker(spec) if spec else None

    # ------------------------------------------------------------ settings

    def settings(self) -> dict[str, Any]:
        """The dashboard choices, saved with the other battery settings."""
        return {"goal": self.goal, "goal_by": self.goal_by.isoformat("minutes")}

    def restore_settings(self, data: Any) -> None:
        """Read them back. Anything odd keeps the default."""
        if not isinstance(data, dict):
            return
        goal = saved_number(data.get("goal"), self.goal)
        self.goal = float(round(clamp(goal, 0.0, 100.0) / GOAL_STEP) * GOAL_STEP)
        with contextlib.suppress(ValueError):
            self.goal_by = time.fromisoformat(str(data.get("goal_by")))

    def dump(self) -> dict[str, Any]:
        """What was learned, for the store."""
        once = self.once
        return {
            "taper": self.taper.dump(),
            "caution": self.caution.dump(),
            "demand": self.demand.dump() if self.demand else None,
            "last_month": self.last_month,
            "once": [once[0], once[1].isoformat()] if once else None,
        }

    def load(self, data: Any) -> None:
        """Restore, ignoring anything malformed."""
        if not isinstance(data, dict):
            return
        self.taper.load(data.get("taper"))
        self.caution.load(data.get("caution"))
        if self.demand is not None:
            self.demand.load(data.get("demand"))
        last = data.get("last_month")
        if isinstance(last, dict) and isinstance(last.get("month"), str):
            kw = max(saved_number(last.get("kw"), 0.0), 0.0)
            # Older versions saved 0 for a month without one measured half hour.
            if last.get("measured") is True or kw > 0:
                self.last_month = {
                    "month": last["month"],
                    "kw": kw,
                    "cost": max(saved_number(last.get("cost"), 0.0), 0.0),
                    "measured": True,
                }
        once = data.get("once")
        if not isinstance(once, list):
            return
        try:
            level, at = float(once[0]), dt_util.parse_datetime(str(once[1]))
        except (IndexError, KeyError, TypeError, ValueError):
            return
        if at is not None and at.tzinfo is not None and isfinite(level):
            self.once = clamp(level, 0.0, 100.0), at

    # ------------------------------------------------------------- watching

    def busy_until(self, ts: float) -> None:
        """Readings until this time do not show what the battery takes by itself.

        For a self-test, or anything else that moves power on purpose.
        """
        self._busy_until = max(self._busy_until, ts)

    def free(self, now: float) -> bool:
        """Whether the battery is left to itself now, so its charge rate is real."""
        if now < self._busy_until:
            return False
        battery = self.hub.battery
        return battery.mode == SELF_USE and self.hub.override is None

    def watch(self, now: float, m: Meters) -> bool:
        """Once per update, after the cars and loads were read.

        Returns whether the plan should be made again.
        """
        hub = self.hub
        started = False
        for key, car in hub.cars.items():
            started |= self._started(
                key, car.state.location_ok and bool(car.state.charging)
            )
        for key, load in hub.loads.items():
            started |= self._started(key, bool(load.is_on))
        if started:
            self.busy_until(now + BUSY_AFTER_START_S)
        if hub.has_battery:
            self.taper.update(
                now,
                soc=m.soc,
                battery_in=m.batt_in,
                battery_out=m.batt_out,
                grid_out=m.grid_out,
                free=self.free(now),
            )
        self._watch_demand(now, m)
        if self.once is not None and self.once[1].timestamp() <= now:
            self.once = None
            return True
        return False

    def _started(self, key: str, on: bool) -> bool:
        was = self._was_on.get(key, False)
        self._was_on[key] = on
        return on and not was

    def _watch_demand(self, now: float, m: Meters) -> None:
        problems = self.hub.data.problems
        if self.demand_problem:
            problems["demand"] = self.demand_problem
        else:
            problems.pop("demand", None)
        tracker = self.demand
        if tracker is None:
            return
        here = dt_util.as_local(dt_util.utc_from_timestamp(now))
        ended = tracker.update(now, here, m.grid_in)
        if ended is not None:
            month, kw = ended
            year, number = (int(x) for x in month.split("-"))
            days = calendar.monthrange(year, number)[1]
            # A month without one measured half hour is unknown, not free.
            self.last_month = (
                None
                if kw is None
                else {
                    "month": month,
                    "kw": kw,
                    "cost": tracker.spec.rate * kw * days,
                    "measured": True,
                }
            )

    # ------------------------------------------------------------- planning

    def spec(self, spec: BatterySpec) -> BatterySpec:
        """The battery for planning, with the learned slow-down once known."""
        if not self.taper.known:
            return spec
        return replace(spec, taper=self.taper.curve(spec.max_charge))

    def scenarios(
        self, base: Sequence[tuple[float, float, float]]
    ) -> Sequence[tuple[float, float, float]]:
        """The poor, expected and good days, with the learned solar caution.

        Until a week of days has been counted this is exactly what it was. After
        that the sun in every day moves by how far the learned blend sits from
        where it started, so a blend that never moved changes nothing.
        """
        if self.caution.hit_rate is None or len(base) < 2:
            return base
        poor, middle = base[0][1], base[1][1]
        start = Caution().plan_on(poor, middle)
        figure = self.caution.plan_on(poor, middle)
        if figure is None or start is None or start <= 0:
            return base
        scale = figure / start
        return [(weight, sun * scale, use) for weight, sun, use in base]

    def limits(self, limits: Limits, now: float) -> Limits:
        """What the planner may use, with the cost of a new monthly high."""
        tracker = self.demand
        if tracker is None:
            return limits
        days = days_in(dt_util.as_local(dt_util.utc_from_timestamp(now)).date())
        # Each kW over the month's highest so far costs the rate for every day.
        return replace(limits, peak_cost=tracker.spec.rate * days)

    def goals(self, now: float) -> list[tuple[datetime, float]]:
        """Upcoming requests, including those beyond the current plan."""
        found: list[tuple[datetime, float]] = []
        here = dt_util.as_local(dt_util.utc_from_timestamp(now))
        if self.goal > 0:
            for ahead in range(3):
                day = here.date() + timedelta(days=ahead)
                at = datetime.combine(day, self.goal_by, here.tzinfo)
                if at.timestamp() > now:
                    found.append((at, self.goal))
        if self.once is not None and self.once[1].timestamp() > now:
            found.append((dt_util.as_local(self.once[1]), self.once[0]))
        return sorted(found, key=lambda item: item[0].timestamp())

    @staticmethod
    def goal_slot(slots: Sequence[Slot], at: datetime) -> int | None:
        """Find the last complete slot before an in-plan deadline.

        Slot lengths measure elapsed time. Local clock arithmetic can map the
        two occurrences of an autumn clock time to the same interval.
        """
        if not slots:
            return None
        due = at.timestamp()
        last = slots[-1]
        if due > last.start.timestamp() + last.hours * 3600 + 1:
            return None
        index = None
        for i, slot in enumerate(slots):
            if slot.start.timestamp() + slot.hours * 3600 > due + 1:
                break
            index = i
        return index

    def selling_stops(self, now: float) -> bool:
        """Whether HECS itself stops the selling when it costs money, and that works.

        Not in Watch only, and not while the export limit is the owner's own or
        did not do what was asked. Then a price below zero is really paid.
        """
        hub = self.hub
        setting = hub.options.get(CONF_EXPORT_CONTROL)
        if not (
            hub.options.get(CONF_CURTAIL)
            and isinstance(setting, str)
            and hub.control
            and hub.inverter.preset is not None
            and hub.guard.aside(now) is None
        ):
            return False
        curtail = hub.guard.curtail
        return (
            curtail.state != FAILED
            and not curtail.blocked
            and curtail.message is None
            and readings.number(hub.hass, setting) is not None
        )

    def sun_note(self, slots: Sequence[Slot]) -> str:
        """Say when the sun forecast ends before the plan does. Empty when it does not.

        The plan counts an hour without a forecast as an hour without sun. That is
        right at night, so only hours with the sun up count here.
        """
        used = self.hub.solar_by_provider()
        raw = [table for table in self.hub.forecasts.solar.values() if table]
        if not self.hub.has_solar or not raw:
            return ""  # no panels, or no forecast yet, which has its own message
        if used and not any(name in self.hub.forecasts.solar for name in used):
            return ""  # the last week stands in for the forecast, at every hour
        ends = max((max(table) + SLOT_S for table in used.values() if table), default=0)
        after = [s for s in slots if s.start.timestamp() >= ends]
        if self._daylight(after) <= DAYLIGHT_H:
            return ""
        if not ends:
            return "The plan has no sun forecast, so it counts no sun"
        end = dt_util.as_local(dt_util.utc_from_timestamp(ends))
        return (
            f"The sun forecast ends at {end:%H:%M} on {calendar.day_name[end.weekday()]}"
            ", so the plan counts no sun after that"
        )

    def _daylight(self, slots: Sequence[Slot]) -> float:
        """Hours of these slots in which the sun is up."""
        # Imported late because only this needs it.
        from astral import Observer  # noqa: PLC0415
        from astral.sun import elevation  # noqa: PLC0415

        config = self.hub.hass.config
        place = Observer(config.latitude, config.longitude)
        return sum(
            s.hours
            for s in slots
            if elevation(place, dt_util.as_utc(s.start + timedelta(hours=s.hours / 2)))
            > 0
        )

    def shape(self, slots: list[Slot], now: float, limits: Limits) -> list[Slot]:
        """Mark goals, the demand window and stopped sales. Unchanged when none."""
        if any(s.sell < 0 for s in slots) and self.selling_stops(now):
            slots = [replace(s, stopped=s.sell < 0) for s in slots]
        goals = self.goals(now)
        tracker = self.demand
        if not goals and tracker is None:
            return slots
        out = list(slots)
        inverter = self.hub.inverter
        buy = not limits.allow_grid_charge and (
            inverter.preset is None or inverter.can(CHARGE)
        )
        for at, level in goals:
            index = self.goal_slot(out, at)
            if index is None:
                continue
            slot = out[index]
            out[index] = replace(slot, goal_soc=max(slot.goal_soc, level))
            if buy:
                # Grid charging is off, but a goal may still buy before its time.
                for i in range(index + 1):
                    out[i] = replace(out[i], may_charge=True)
        if tracker is not None:
            marks = window_slots(tracker.spec, [s.start for s in out])
            # On a slot 0 means no demand charge, so an aim of 0 is just above it.
            # A plan over the end of a month pays for the days of each month.
            out = [
                replace(
                    s,
                    peak_kw=max(tracker.limit_at(s.start), LEAST_PEAK_KW),
                    peak_cost=tracker.spec.rate * days_in(s.start.date()),
                )
                if on
                else s
                for s, on in zip(out, marks, strict=True)
            ]
        return out

    def set_once(self, level: float, at: datetime) -> None:
        """A one-off goal: be at least this full by then."""
        self.once = clamp(level, 0.0, 100.0), at
        self.hub.save_soon()
        self.hub.replan()

    def clear_once(self) -> None:
        """Forget the one-off goal."""
        self.once = None

    # -------------------------------------------------------------- acting

    def import_limit(self, house: float) -> float:
        """What cars may draw now: the house limit, or less near a monthly high."""
        room = self.demand.headroom if self.demand else None
        return house if room is None else min(house, room)

    @property
    def guard(self) -> bool:
        """Whether this half hour is heading for a new monthly high."""
        return bool(self.demand and self.demand.guard)

    def car_pauses(self, car: Car, mode: str) -> bool:
        """Whether a car waits for the demand guard.

        Charge now never waits. A car that is away, unplugged or full keeps its
        own words.
        """
        state = car.state
        return (
            self.guard
            and mode not in (ev.OFF, ev.NOW)
            and state.location_ok
            and state.plugged is not False
            and (state.soc is None or state.soc < car.target_soc)
        )

    def load_pauses(self, load: Load, mode: str) -> bool:
        """Whether a flexible load waits for the demand guard.

        Air-con is comfort, a run somebody asked for is theirs, and a load
        switched by hand is left alone, as always.
        """
        control = load.control
        return (
            self.guard
            and mode != loads.OFF
            and load.kind != KIND_AC
            and load.is_on is not None
            and control.run_until is None
            and not control.hands_off
            and not (load.is_on and not control.ours)
        )

    def hold_load(self, load: Load, mode: str, now: float) -> None:
        """Stop a flexible load for the demand guard, and say so while it waits.

        It is switched off only if HECS switched it on.
        """
        if not self.load_pauses(load, mode):
            self.held.discard(load.key)
            return
        if load.command.on and load.is_on is False:
            # decide() tentatively claimed the switch, but no start was
            # dispatched. A subsequent manual start belongs to the owner.
            load.control.ours = False
            load.control.awaiting_on = None
            load.control.switched_at = float("-inf")
            load.command = loads.LoadCommand(None, PAUSED)
            self.held.add(load.key)
        elif load.is_on and load.control.ours:
            load.command = load.control.stop(now, load.is_on, PAUSED)
            self.held.add(load.key)
        elif load.key in self.held:
            load.command = replace(load.command, reason=PAUSED)

    # -------------------------------------------------------------- the day

    def end_of_day(self, day: date, rows: list[HourRow]) -> None:
        """Teach the solar caution one finished day."""
        hub = self.hub
        good = [r for r in rows if r.complete]
        morning = hub.morning
        if not hub.has_solar or len(good) < GOOD_DAY_ROWS:
            return
        if not hub.sun_measured(day, rows):
            return
        if morning.get("day") != day.isoformat() or not morning.get("fair"):
            return
        middle = saved_number(morning.get("total"), -1.0)
        if middle <= 0:
            return
        spread = clamp(hub.solar.relative_std, 0.0, MOST_SPREAD) * SPREAD
        planned = self.caution.plan_on(middle * (1 - spread), middle)
        clipped = any(r.throttled_s > 0 for r in good)  # the true sun was hidden
        self.caution.day(planned, sum(r.pv for r in good), clipped=clipped)

    # -------------------------------------------------------------- reading

    def slows_from(self, max_charge: float) -> float | None:
        """The lowest level from which the battery takes under 90% of its rating."""
        if not self.taper.known or max_charge <= 0:
            return None
        curve = self.taper.curve(max_charge)
        found = None
        for index in range(BUCKETS - 1, -1, -1):
            if curve[index] >= SLOW_SHARE * max_charge:
                break
            found = index * BUCKET
        return found

    def curve_points(self) -> list[dict[str, float]]:
        """The levels the learner knows, with the most it takes there."""
        points = []
        for index in range(BUCKETS):
            level = index * BUCKET
            kw = self.taper.cap(level)
            if kw is not None:
                points.append({"level": level, "kw": round(kw, 2)})
        return points

    def next_goal(self, now: float) -> tuple[datetime, float] | None:
        """The goal that comes first."""
        goals = self.goals(now)
        return goals[0] if goals else None

    def goal_status(self, now: float) -> dict[str, Any]:
        """What the plan says about the next goal."""
        found = self.next_goal(now)
        if found is None:
            return {"text": NO_GOAL, "level": None, "by": None, "planned": None}
        at, level = found
        here = dt_util.as_local(dt_util.utc_from_timestamp(now))
        by = at.strftime("%H:%M")
        if at.date() == here.date() + timedelta(days=1):
            by += " tomorrow"
        elif at.date() != here.date():
            by += f" on {at.day} {at.strftime('%b')}"
        hub = self.hub
        plan, slots = hub.data.plan, hub.slots
        index = self.goal_slot(slots, at)
        planned = None
        if index is not None and index < len(plan.slots):
            # A plan that had to guess the level now promises nothing for later.
            planned = None if hub._planned_blind else plan.slots[index].soc
        elif (
            slots
            and index is None
            and at.timestamp() < slots[0].start.timestamp() + slots[0].hours * 3600
        ):
            planned = hub.data.meters.soc
        if planned is None:
            text = f"Not planned yet: {level:.0f}% by {by}"
        else:
            top = min(level, hub.battery_spec().max_soc)
            if planned + ON_TRACK >= top:
                text = f"On track: {level:.0f}% by {by}"
            else:
                text = f"Out of reach: about {planned:.0f}% by {by}"
        return {
            "text": text,
            "level": level,
            "by": at.isoformat(timespec="minutes"),
            "planned": None if planned is None else round(planned),
        }

    @staticmethod
    def sun_lost(plan: Plan, now: float) -> dict[str, Any]:
        """Sun that a selling limit or a stop of the selling throws away."""
        today = dt_util.as_local(dt_util.utc_from_timestamp(now)).date()
        losing = [
            s for s in plan.slots if s.start.date() == today and s.lost > LOST_KWH
        ]
        tomorrow = sum(
            s.lost for s in plan.slots if s.start.date() == today + timedelta(days=1)
        )
        first = losing[0] if losing else None
        last = losing[-1] if losing else None
        return {
            "today": round(
                sum(s.lost for s in plan.slots if s.start.date() == today), 1
            ),
            "tomorrow": round(tomorrow, 1),
            "first": first.start if first else None,
            "from": first.start.strftime("%H:%M") if first else None,
            "until": (
                (last.start + timedelta(hours=last.hours)).strftime("%H:%M")
                if last
                else None
            ),
        }

    def demand_view(self, now: float) -> dict[str, Any]:
        """The demand charge figures for the sensors."""
        tracker = self.demand
        if tracker is None:
            return {}
        spec = tracker.spec
        days = days_in(dt_util.as_local(dt_util.utc_from_timestamp(now)).date())
        last = self.last_month
        return {
            "peak": _round(tracker.measured_peak),
            "block": round(tracker.block, 2) if tracker.block_known else None,
            "projected": round(tracker.projected, 2) if tracker.block_known else None,
            "limit": round(tracker.limit, 2),
            "room": _round(tracker.headroom),
            "window": f"{_hhmm(spec.start)} to {_hhmm(spec.end)}"
            + ("" if spec.days == "all" else f", {spec.days}"),
            "last_month": last["kw"] if last else None,
            "cost": None if tracker.measured_peak is None else tracker.cost(days),
            "rate": spec.rate,
            "days": days,
        }

    @property
    def hit_rate(self) -> float | None:
        """Percent of recent days the sun gave at least what was planned on."""
        short = self.caution.hit_rate
        return None if short is None else round((1 - short) * 100)
