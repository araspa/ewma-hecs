# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the house's own history says: always-on use, money insights, a replay.

The coordinator holds one `Insight` as `hub.insight` and calls it at a few
clear points: when hours close, on each tick, after the first catch-up, and
when it loads and saves. Nothing here writes to a device.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from functools import partial
from statistics import fmean
from typing import TYPE_CHECKING, Any

from homeassistant.components import persistent_notification
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from . import readings
from .const import (
    CONF_ALWAYS_ON_FROM,
    CONF_ALWAYS_ON_UNTIL,
    CONF_ENTITY,
    CONF_PLUGGED,
    CONF_POWER,
    DOMAIN,
    HOUSE_NORMAL,
    INSIGHT_DAYS,
    KIND_AC,
    MORNING_HOUR,
    OLD_HOUSE_S,
    PUSH_REPLAY,
    REPLAY_EVERY_S,
    REPLAY_RETRY_S,
    STALE_AFTER_S,
    STORE_INSIGHT,
)
from .core.baseload import MIN_NIGHTS, NIGHT_HOURS, RISE_FRACTION, Baseload
from .core.insights import MIN_DAYS, MIN_HOURS, insights
from .core.insights import Insight as Finding
from .core.ledger import HourRow, Ledger, Snapshot
from .core.replay import Replay, replay
from .core.session import Session
from .core.tariff import Tariff
from .core.weather_use import Hidden, WeatherUse, hidden, past_nights, weather_use
from .devices import CHARGING_KW, Car, Load
from .text import money

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator

_LOGGER = logging.getLogger(__name__)

REPLAY_ID = f"{DOMAIN}_replay"  # the one notification the replay ever sends
REPLAY_TITLE = "What the HECS plan would have saved"
NOTHING = "Nothing stands out"
YEAR_DAYS = 366  # a full round of seasons, for what follows the weather
LOST_S = 86400  # a load that cannot be read may still run for this long
ELSEWHERE_S = 7 * 86400  # so long something else may run a load without a sign
TIP = "insight_"  # v2 W: the start of the key of each money insight offered as a tip


def _local(ts: float) -> datetime:
    return dt_util.as_local(dt_util.utc_from_timestamp(ts))


def night_hours(options: Mapping[str, Any]) -> tuple[int, ...]:
    """The hours the owner chose for the always-on use, or the usual ones."""
    start = options.get(CONF_ALWAYS_ON_FROM, NIGHT_HOURS[0])
    end = options.get(CONF_ALWAYS_ON_UNTIL, NIGHT_HOURS[-1] + 1)
    return tuple(range(start, end))


def complete_days(rows: Sequence[HourRow]) -> int:
    """Local days with enough complete hours for the insights to count them."""
    hours: dict[date, int] = {}
    for row in {r.ts: r for r in rows if r.complete}.values():
        day = _local(row.ts).date()
        hours[day] = hours.get(day, 0) + 1
    return sum(1 for count in hours.values() if count >= MIN_HOURS)


@dataclass(frozen=True)
class _Weather:
    """What a year of history says about use that follows the weather."""

    outside: dict[date, float] = field(default_factory=dict)  # °C per past night
    use: WeatherUse | None = None
    hidden: list[Hidden] = field(default_factory=list)


class Insight:
    """The house's history turned into a few plain numbers."""

    def __init__(self, hub: HecsCoordinator) -> None:
        """Start empty. Nothing is known until hours close or a store is read."""
        self.hub = hub
        self.baseload = Baseload(night_hours=night_hours(hub.options))
        # What `watch` adds up. Not saved: a restart costs a home with such devices
        # one hour of the figure.
        self.watched = Ledger(keep_hours=48)
        # Loads seen to run while switched off, and when that was last so.
        self._elsewhere: dict[str, float] = {}
        self._lost = False  # a load with a switch dropped out while it may run
        # Whether each load with a switch ran when it was last read, and when.
        self._seen: dict[str, tuple[bool, float]] = {}
        # When the meter of such a load last gave a power.
        self._metered: dict[str, float] = {}
        # When the switch of each load last said off, and when a quiet meter was first
        # doubted because the load was switched on after its last word.
        self._off: dict[str, float] = {}
        self._doubted: dict[str, float] = {}
        # The last night in a save of 2.1.10 or older, which may hold watched use.
        self._old_nights: date | None = None
        # When the house was last set to normal, away or guests. Not saved: after a
        # restart all hours of today count as lived in the setting of now.
        self._lived: dict[str, float] = {}
        self.rising_told = False  # the always-on alert has been said for this rise
        self.replay_told = False  # the replay notification has been sent, ever
        self.found: list[Finding] = []
        self.days = 0  # complete days behind `found`
        self.looked = False  # the insights have run at least once
        self.replayed: Replay | None = None
        self.car_rows: list[dict[str, Any]] = []  # from the optional car hook
        self._closed: date | None = None  # the night last closed
        self._looked_for: date | None = None  # the morning the insights last ran for
        self._replay_tried: float | None = None
        self._replay_worked = False
        self._busy = False

    # ------------------------------------------------------------- the store

    def load(self, saved: Mapping[str, Any]) -> None:
        """Read what was kept. A store from 1.x has no value and starts empty."""
        data = saved.get(STORE_INSIGHT)
        if isinstance(data, Mapping):
            hours = data.get("night_hours")
            if self._nights_clean(hours):
                self.baseload.load(data.get("baseload"))
                self._old_nights = (
                    self.baseload.newest()
                    if hours is None
                    else dt_util.parse_date(str(data.get("old_nights")))
                )
            self.rising_told = data.get("rising_told") is True
            self.replay_told = data.get("replay_told") is True
            self._load_seen(data.get("seen"), data.get("elsewhere"))
            self._load_metered(data.get("metered"))
            self._off = self._load_times(data.get("off"))
            self._doubted = self._load_times(data.get("doubted"))
            return
        since = self.hub.since
        now = dt_util.utcnow().timestamp()
        if saved and since is not None and now - since > OLD_HOUSE_S:
            # Its monthly savings already tell the truth. Fill the sensor only.
            self.replay_told = True

    def dump(self) -> dict[str, Any]:
        """What to keep."""
        return {
            "baseload": self.baseload.dump(),
            "night_hours": list(self.baseload.night_hours),
            "old_nights": self._old_nights and self._old_nights.isoformat(),
            "rising_told": self.rising_told,
            "replay_told": self.replay_told,
            "seen": {key: list(seen) for key, seen in self._seen.items()},
            "elsewhere": dict(self._elsewhere),
            "metered": dict(self._metered),
            "off": dict(self._off),
            "doubted": dict(self._doubted),
        }

    def _load_seen(self, saved: Any, elsewhere: Any) -> None:
        """Read when each load was last seen. A restart is no news about it."""
        now = dt_util.utcnow().timestamp()
        for key, seen in saved.items() if isinstance(saved, Mapping) else ():
            match seen:
                case [bool(ran), int(ts) | float(ts)] if key in self.hub.loads:
                    self._seen[key] = (ran, min(ts, now))
        for key, last in elsewhere.items() if isinstance(elsewhere, Mapping) else ():
            load = self.hub.loads.get(key)
            if load and load.controllable and isinstance(last, int | float):
                self._elsewhere[key] = min(last, now)

    def _load_metered(self, saved: Any) -> None:
        """Read when each meter last gave a power. One no longer in use is dropped."""
        now = dt_util.utcnow().timestamp()
        used = {load.data.get(CONF_POWER) for load in self.hub.loads.values()}
        for meter, last in saved.items() if isinstance(saved, Mapping) else ():
            if meter in used and isinstance(last, int | float):
                self._metered[meter] = min(last, now)

    def _load_times(self, saved: Any) -> dict[str, float]:
        """Read one saved time for each load that is still set up."""
        now = dt_util.utcnow().timestamp()
        return {
            key: min(last, now)
            for key, last in (saved.items() if isinstance(saved, Mapping) else ())
            if key in self.hub.loads and isinstance(last, int | float)
        }

    def _nights_clean(self, hours: Any) -> bool:
        """Whether saved nights hold only what the figure counts now.

        A save without `hours` is from 2.1.10 or older, which took watched cars and
        loads for always-on use. A home with one starts again. The next save has them.
        Nights learned from other hours than the owner chose now say nothing either.
        """
        if hours is None:
            hours = [] if self.watches() else list(NIGHT_HOURS)
        return bool(hours == list(self.baseload.night_hours))

    # ------------------------------------------------------- always-on use

    def watch(self, snap: Snapshot, before: Snapshot | None) -> None:
        """Add up what watched cars and loads use, which `base_load` still holds.

        The plan needs that use, as HECS cannot move it. It is not always on, though.
        `before` is the reading that the main ledger measures from.
        """
        self._lived[self.hub.house] = snap.ts
        self._elsewhere = {
            key: ts for key, ts in self._elsewhere.items() if snap.ts - ts < ELSEWHERE_S
        }
        kw = self._watched_kw(snap.base_load)
        if before is None or kw is None:
            self.watched.last = None  # nobody knows what this time held
        if kw is not None:
            use = min(kw, snap.base_load)
            # `grid_in` holds what the meters said, also when the house used less.
            self.watched.add(Snapshot(snap.ts, pv=0, load=use, grid_in=kw, grid_out=0))

    def other_until(self) -> float:
        """When Away ended in a house that is set to Guests, or the other way round."""
        now = (HOUSE_NORMAL, self.hub.house)
        return max((ts for h, ts in self._lived.items() if h not in now), default=0.0)

    def _watched_cars(self) -> list[Car]:
        """The cars that HECS can neither start nor time."""
        cars = self.hub.cars.values()
        return [c for c in cars if not c.controllable and not c.has_timer]

    def _watched_kw(self, house_kw: float) -> float | None:
        """What watched cars and loads take by their own meters. None: not known.

        A house that uses too little to hold one rules out that it runs. A load that
        is too small to matter counts by the last word of its meter.
        """
        found = [self._car_kw(car, house_kw) for car in self._watched_cars()]
        for load in self.hub.loads.values():
            kw = self._load_kw(load, house_kw)
            if kw is None and self._too_small():
                last = readings.power(self.hub.hass, [load.data.get(CONF_POWER) or ""])
                kw = min(max(last or 0.0, 0.0), load.control.spec.kw)
            found.append(kw)
        known = [kw for kw in found if kw is not None]
        return sum(known) if len(known) == len(found) else None

    def _car_kw(self, car: Car, house_kw: float) -> float | None:
        """What a watched car takes here. A charge without a meter is only a guess."""
        state, meter = car.state, car.data.get(CONF_POWER)
        if state.plugged is False or state.home is False:
            return 0.0
        if meter is None:
            # A status may be reported only once, so its last word counts.
            hass, spec = self.hub.hass, car.control.spec
            plug = car.data.get(CONF_PLUGGED)
            charging = readings.is_charging(hass, plug)
            if charging is None and plug and readings.plugged(hass, plug) is not False:
                # It says nothing, or only that the car is plugged in.
                charging = house_kw >= spec.kw(spec.min_amps)
            return None if charging else 0.0
        kw = self._meter_kw(meter)
        if kw is None:
            return None
        # The meter counts, also above the most that the car's form allows.
        # A plug or a place that gives no reading now may hide a car that has left.
        # An owner who chose neither has a meter that counts, as it does for a load.
        lost = (
            (car.data.get(CONF_PLUGGED) and state.plugged is None)
            or (car.tracker and state.home is None)
            or self._older_than_arrival(car, meter)
        )
        return None if lost and kw >= CHARGING_KW else kw

    def _older_than_arrival(self, car: Car, meter: str) -> bool:
        """Whether the meter last spoke before the car came home. It may be elsewhere."""
        shown = self.hub.hass.states.get(meter)
        arrival = car._arrival()
        return bool(shown and arrival and shown.last_reported < arrival)

    def _load_kw(self, load: Load, house_kw: float) -> float | None:
        """What the meter of a load reads while the load is not counted as flexible."""
        meter = load.data.get(CONF_POWER)
        if load.kind == KIND_AC:
            return 0.0
        kw = self._meter_kw(meter) if meter else None
        if not load.controllable:
            return kw if meter else 0.0
        lost = self.load_lost(load, house_kw)
        if load.is_on is False:
            return kw if meter and self._runs_elsewhere(load, meter, kw) else 0.0
        # Its switch says on or nothing, so what its meter reads is taken off already.
        # Without both, nobody knows whether it runs, also when HECS did not start it.
        if load.is_on is None and kw is None:
            if load.key in self._elsewhere:
                return None
            if lost:
                self._lost = True
                return None
        return 0.0

    def load_lost(self, load: Load, house_kw: float) -> bool:
        """Whether a load may run while neither its switch nor its meter is read.

        It may when it ran as it was last read, and for a day at most. After that
        it was put away. A house that uses too little to hold it rules it out. A
        meter that went quiet before the load was switched on says nothing either.
        Loads that are too small to matter do not count.
        """
        return self._load_gone(load, house_kw) and not self._too_small()

    def _load_gone(self, load: Load, house_kw: float) -> bool:
        """Whether this is so for one load, whatever its size."""
        now = dt_util.utcnow().timestamp()
        meter, runs = load.data.get(CONF_POWER), load.is_on
        if runs is None and meter and (kw := self._meter_kw(meter)) is not None:
            runs = kw >= 0.01
        if load.is_on is False:
            self._off[load.key] = now
        if runs is not None:
            self._seen[load.key] = (runs, now)
            kw = readings.power(self.hub.hass, [meter]) if meter else None
            return self._low(load, kw) and self._rests(load) is None
        if load.key not in self._seen:
            # HECS never saw it, so Home Assistant says how long it has been gone.
            switch = self.hub.hass.states.get(load.data[CONF_ENTITY])
            since = switch.last_changed.timestamp() if switch else now
            self._seen[load.key] = (True, since)
        ran, seen = self._seen[load.key]
        return (
            (ran or load.control.ours)
            and now - seen < LOST_S
            and house_kw >= load.control.spec.kw / 2
        )

    def meter_lost(self, load: Load) -> bool:
        """Whether a load is on and its own meter stopped giving a power today.

        Its form says what it takes at full power, but it may rest, as hot water
        does when it is hot. After a day it counts as a load without a meter. The day
        starts at the last power read: a restart gives the meter a new time of change,
        and so does each new value of a sensor in amps, which is no power. Loads that
        are too small to matter do not count.
        """
        return self._meter_gone(load) and not self._too_small()

    def _meter_gone(self, load: Load) -> bool:
        """Whether this is so for one load, whatever its size."""
        meter = load.data.get(CONF_POWER)
        shown = self.hub.hass.states.get(meter) if meter else None
        if meter is None or shown is None:
            return False
        now = dt_util.utcnow().timestamp()
        if readings.power(self.hub.hass, [meter]) is not None:
            self._metered[meter] = now
            return False
        last = self._metered.setdefault(meter, shown.last_changed.timestamp())
        return load.is_on is True and now - last < LOST_S

    def _too_small(self) -> bool:
        """Whether all loads out of sight together are too small to change the figure.

        A small plug that drops out every night would hide the figure for good. Under a
        fifth of what the house uses is less than the rise that HECS tells about.
        """
        house_kw, gone = self.hub.data.meters.load or 0.0, 0.0
        for load in self.hub.loads.values():
            meter = load.data.get(CONF_POWER)
            if load.kind == KIND_AC:
                continue
            silent = self._meter_kw(meter) is None if meter else False
            if load.controllable and load.key not in self._elsewhere:
                lost = self._load_gone(load, house_kw)
            else:
                lost = silent and load.is_on is not True
            if lost or self._meter_gone(load):
                gone += load.control.spec.kw
        return gone < RISE_FRACTION * self._left_kw()

    def switched_kw(self, load: Load) -> float:
        """What a load that HECS can switch takes off the house use.

        `load.kw` is for switching, so an old reading counts there as full power. Most
        meters report only a change, though. A quiet one that last showed too little
        for a run still says that the load rests, as hot water does when it is hot.
        """
        meter = load.data.get(CONF_POWER)
        kw = readings.power(self.hub.hass, [meter]) if meter else None
        if kw is not None and self._low(load, kw) and self._rests(load):
            return max(kw, 0.0)
        return load.kw

    @staticmethod
    def _low(load: Load, kw: float | None) -> bool:
        """Whether a reading is too little for a run of this load."""
        return kw is not None and kw < max(0.05, 0.1 * load.control.spec.kw)

    def _rests(self, load: Load) -> bool | None:
        """Whether a meter that last showed too little for a run still counts.

        It may have stopped before the load was switched on, and then it knows nothing
        of this run. None: nobody knows, for a day at most. If the meter spoke in that
        day it is only quiet, so the load rests. If not, the meter is broken, and the
        load counts as one without a meter. Once a week a quiet meter is doubted again.
        """
        shown = self.hub.hass.states.get(load.data[CONF_POWER])
        switch = self.hub.hass.states.get(load.data.get(CONF_ENTITY) or "")
        if load.is_on is not True or shown is None or switch is None:
            return True
        now, spoke = dt_util.utcnow().timestamp(), shown.last_reported.timestamp()
        # HECS never saw it off, so Home Assistant says since when it is on. After a
        # restart that is the start, and the meter may have come back a little earlier.
        off = self._off.setdefault(load.key, switch.last_changed.timestamp() - 60)
        # What runs comes on top of the always-on use, once that has been learned.
        least = (self.baseload.watts or 0.0) / 1000 + load.control.spec.kw / 2
        if now - spoke <= STALE_AFTER_S or spoke >= off or self._left_kw(load) < least:
            return True
        first = self._doubted.get(load.key)
        if first is None or (spoke > first and now - first >= ELSEWHERE_S):
            first = self._doubted[load.key] = now
            self.hub.save_soon()
        return None if now - first < LOST_S else spoke > first

    def _left_kw(self, but: Load | None = None) -> float:
        """What the house uses now, less what every car and every other load takes."""
        kw = self.hub.data.meters.load or 0.0
        for car in self.hub.cars.values():
            planned = car.controllable or car.has_timer
            kw -= car.state.home_kw if planned else self._car_kw(car, kw) or 0.0
        for load in self.hub.loads.values():
            meter = load.data.get(CONF_POWER)
            if load is but or (load.kind == KIND_AC and not meter):
                continue
            shown = readings.power(self.hub.hass, [meter]) if meter else None
            kw -= load.kw if shown is None else min(load.kw, max(shown, 0.0))
        return kw

    def _runs_elsewhere(self, load: Load, meter: str, kw: float | None) -> bool:
        """Whether something else runs this load while its own switch says off.

        Known once its meter has shown a run long after the switch last changed. A
        meter that is only late does not count. It is saved, as a restart of Home
        Assistant gives the switch a new time of change. 2.1.10 took such a run for
        always-on use, so its nights go then, once.
        """
        switch = self.hub.hass.states.get(load.data[CONF_ENTITY])
        shown = self.hub.hass.states.get(meter)
        if (
            kw is not None
            and kw >= max(0.05, 0.1 * load.control.spec.kw)
            and switch is not None
            and shown is not None
            and (shown.last_reported - switch.last_changed).total_seconds()
            >= STALE_AFTER_S
        ):
            if load.key not in self._elsewhere:
                self.hub.save_soon()
            self._elsewhere[load.key] = dt_util.utcnow().timestamp()
            if self._old_nights is not None:
                self.baseload.forget_until(self._old_nights)
                self._old_nights = None
                self.hub.save_soon()
        return load.key in self._elsewhere

    def _meter_kw(self, meter: str) -> float | None:
        """A meter in kW. At rest it may stay quiet, otherwise an old reading is lost."""
        kw = readings.power(self.hub.hass, [meter])
        age = readings.age(self.hub.hass, [meter])
        if kw is None or age is None or (kw >= 0.01 and age > STALE_AFTER_S):
            return None
        return max(kw, 0.0)

    def watches(self) -> bool:
        """Whether house use may hold a car or a load that HECS only watches."""
        return bool(
            self._elsewhere
            or self._watched_cars()
            or any(
                load.data.get(CONF_POWER)
                and load.kind != KIND_AC
                and not load.controllable
                for load in self.hub.loads.values()
            )
        )

    def hours_closed(self, rows: Sequence[HourRow]) -> None:
        """Hours the ledger has just closed. Only complete ones count.

        An hour also has to be known for all its time from the meters of watched cars
        and loads, in a home that has them or that lost a load from sight.
        """
        watches = self._lost or self.watches()
        for row in rows:
            if not row.complete or row.seconds <= 0:
                continue
            kwh = 0.0
            if watches:
                watched = self.watched.rows.get(row.ts)
                if watched is None or watched.seconds < row.seconds - 1:
                    continue
                if watched.grid_in > row.base_load:
                    continue  # not all of it ran in this house, and nobody knows what did
                kwh = watched.load
            here = _local(row.ts)
            kw = max(row.base_load - kwh, 0.0) * 3600 / row.seconds
            self.baseload.add(here.date(), here.hour, kw)

    def nights_again(self, days: Iterable[date], rows: Sequence[HourRow]) -> None:
        """Measure these nights again: the house use in their hours was corrected."""
        today = dt_util.now().date()
        by_day: dict[date, list[HourRow]] = {}
        for row in rows:
            by_day.setdefault(_local(row.ts).date(), []).append(row)
        for day in sorted(days):
            finished = self.baseload.drop(day)
            self.hours_closed(by_day.get(day, ()))
            # One by one: only a few nights can be open at a time.
            if finished or day < today:
                self.baseload.close(day)

    def yearly_cost(self) -> float | None:
        """The always-on use for a year at the plan's average price over a weekday.

        A plan with live prices has no such price. The prices it had count there.
        """
        if self.baseload.watts is None:
            return None
        rate = self._live_rate() if self.hub.tariff.live else self._plan_rate()
        cost = None if rate is None else self.baseload.yearly_cost(rate)
        return None if cost is None else round(cost, 2)

    def _plan_rate(self) -> float:
        """The average price of one ordinary weekday in each of the next 12 months."""
        plan = replace(self.hub.tariff, events=[])  # a free hour is not free all year
        today, rates = dt_util.now().date(), []
        for ahead in range(1, 13):
            years, month = divmod(today.month - 1 + ahead, 12)
            day = date(today.year + years, month + 1, 1)
            while day.weekday() >= 5 or plan.is_holiday(day):
                day += timedelta(days=1)
            start, end = (
                dt_util.start_of_local_day(d) for d in (day, day + timedelta(days=1))
            )
            rates.append(plan.import_over(start, end))
        return fmean(rates)

    def _live_rate(self) -> float | None:
        """The average live price of the last weeks, each hour of the day alike.

        Unknown until every hour of the day has as many prices as the use has nights.
        """
        seen: dict[int, list[float]] = {hour: [] for hour in range(24)}
        for row in self.hub.priced_rows(INSIGHT_DAYS):
            if row.price_in is not None:
                seen[_local(row.ts).hour].append(row.price_in)
        if min(len(prices) for prices in seen.values()) < MIN_NIGHTS:
            return None
        return fmean(fmean(prices) for prices in seen.values())

    def rise_w(self) -> float | None:
        """How many watts more the house uses at rest than it did."""
        watts, change = self.baseload.watts, self.baseload.change
        if watts is None or change is None or change <= -1:
            return None
        return round(watts * change / (1 + change) / 5) * 5

    def rising(self) -> bool | None:
        """Whether something new is left on. None while it may be the weather."""
        if not self.looked:
            return None
        return self.baseload.rising if self.baseload.watts is not None else False

    def rising_alert(self) -> str | None:
        """The alert text, once per rise. A fall clears it for the next rise."""
        rising = self.rising()
        if rising is None:
            return None  # nobody knows yet, so it stays as it was told
        if not rising:
            if self.rising_told:
                self.rising_told = False
                self.hub.save_soon()
            return None
        if self.rising_told:
            return None
        self.rising_told = True
        self.hub.save_soon()
        rise = self.rise_w() or 0
        return (
            f"The house now uses {rise:.0f} W more at rest than it did. "
            "Something new is left on."
        )

    # --------------------------------------------------------------- each tick

    async def async_tick(self, here: datetime) -> None:
        """Close the night after its last hour, find savings daily, replay weekly."""
        if self._busy:
            return
        morning = here.date() if here.hour >= MORNING_HOUR else None
        if self.baseload.forget_old(here.date()):
            self.hub.save_soon()
        night_over = here.hour > self.baseload.night_hours[-1]  # usually at 05:00
        if night_over and self._closed != here.date():
            self._closed = here.date()
            self.baseload.close(here.date())
            self.hub.save_soon()
        looking = here.date() - timedelta(days=0 if morning else 1)
        if self._looked_for != looking:
            self._looked_for = looking
            await self._look()
        if self._replay_due(here.timestamp()):
            await self.async_replay()

    async def _look(self) -> None:
        hub = self.hub
        rows = hub.priced_rows(INSIGHT_DAYS)
        spec = hub.battery_spec()
        work = partial(
            insights,
            rows,
            hub.tariff,
            _local,
            has_battery=hub.has_battery,
            battery_kwh=spec.capacity,
            days=INSIGHT_DAYS,
            charges=[
                charge
                for car in self._watched_cars()
                if car.data.get(CONF_POWER)  # without a meter it is a guess
                for charge in car.sessions.closed
            ],
        )
        now = dt_util.utcnow().timestamp()
        year = partial(
            self._year,
            hub.ledger.between(now - YEAR_DAYS * 86400, now),
            hub.priced_rows(YEAR_DAYS),
            hub.tariff,
            self.baseload.night_hours,
            [c for car in self._watched_cars() for c in car.sessions.closed],
        )
        self._busy = True
        try:
            self.found = await hub.hass.async_add_executor_job(work)
            self.days = await hub.hass.async_add_executor_job(complete_days, rows)
            weather = await hub.hass.async_add_executor_job(year)
            self.baseload.outside = weather.outside
            self.baseload.follows = weather.use.part if weather.use else None
            # Last: these say what something costs, not what a change would save.
            self.found += [self._words(item) for item in weather.hidden]
        except Exception:  # the insights must never stop the house
            _LOGGER.exception("The money insights could not be worked out")
            self.found, self.days = [], 0
        finally:
            self._busy = False
        self.looked = True
        self._offer()

    @staticmethod
    def _year(
        rows: list[HourRow],
        priced: list[HourRow],
        tariff: Tariff,
        hours: tuple[int, ...],
        charges: list[Session],
    ) -> _Weather:
        nights = past_nights(rows, _local, hours)
        return _Weather(
            {day: t_out for day, (_, t_out) in nights.items()},
            weather_use(nights),
            hidden(priced, tariff, _local, charges),
        )

    def _words(self, item: Hidden) -> Finding:
        """Hidden heating or cooling in plain words, in the home's own degrees."""
        unit = self.hub.hass.config.units.temperature_unit
        start = TemperatureConverter.convert(item.start, "°C", unit)
        above = TemperatureConverter.convert(item.start + 1, "°C", unit)
        degree = item.kwh_a_degree / (above - start)  # for one of the home's degrees
        name, side, things = (
            ("cooling", "above", "an air conditioner or an old fridge in a hot place")
            if item.cooling
            else ("heating", "below", "a heater, a heated floor or a towel rail")
        )
        return Finding(
            f"hidden_{name}",
            f"Part of the house's use is {name} without a meter of its own",
            f"For each degree {side} {start:.0f} {unit} outside, the house uses "
            f"{degree:.1f} kWh more a day. Over the {item.days} days measured that "
            f"took {item.kwh:.0f} kWh and cost {{money}}. This is what it costs, not "
            "what you would save.",
            f"Look for {things}. Give it a meter of its own in HECS, so that you see "
            "what it takes and when.",
            round(item.cost, 2),
            item.days,
        )

    # v2 W
    def _offer(self) -> None:
        """Offer each money insight as a weekly tip. The biggest saving goes first.

        Findings that no longer stand out are taken back. Too few days, none offered.
        """
        push = self.hub.push
        for key in [k for k in push.offers if k.startswith(TIP)]:
            del push.offers[key]
        if self.days < MIN_DAYS:
            return
        for found in self._tips():
            push.tip(**found)

    def _tips(self) -> list[dict[str, Any]]:
        """Each finding as a tip: its key, title, words and yearly worth."""
        return [
            {
                "key": f"{TIP}{f.key}",
                "title": f.title,
                "text": f"{row['detail']} {row['action']}",
                "yearly": f.yearly,
            }
            for f, row in zip(self.found, self.listed(), strict=True)
        ]

    def top(self) -> str | None:
        """The finding worth the most, or unknown while there is too little."""
        if not self.looked or self.days < MIN_DAYS:
            return None
        return self.found[0].title if self.found else NOTHING

    def listed(self) -> list[dict[str, Any]]:
        """The findings with the money written in."""
        hass = self.hub.hass
        return [
            {
                "title": f.title,
                "detail": f.detail.replace("{money}", money(hass, f.yearly)),
                "action": f.action.replace("{money}", money(hass, f.yearly)),
                "yearly": round(f.yearly, 2),
            }
            for f in self.found
        ]

    # ------------------------------------------------------------- the replay

    def _replay_due(self, now: float) -> bool:
        if self._replay_tried is None:
            return False  # the first one runs after the catch-up
        wait = REPLAY_EVERY_S if self._replay_worked else REPLAY_RETRY_S
        return now - self._replay_tried >= wait

    async def async_replay(self) -> None:
        """Run the plan over the last weeks, away from the event loop."""
        if self._busy:
            self._replay_tried = 0.0  # long ago, so the next tick runs it
            return
        hub = self.hub
        self._replay_tried = dt_util.utcnow().timestamp()
        rows = hub.priced_rows(INSIGHT_DAYS)
        self._busy = True
        try:
            result = await hub.hass.async_add_executor_job(
                partial(
                    replay,
                    rows,
                    hub.tariff,
                    _local,
                    hub.battery_spec(),
                    hub.limits(),
                    stopped=lambda: hub._closing,
                    sales_stop=hub.foresight.selling_stops(self._replay_tried),
                )
            )
        except Exception:  # a replay must never stop the house
            _LOGGER.exception("The replay of the last weeks failed")
            result = None
        finally:
            self._busy = False
        if hub._closing:
            return  # it was ended half way, so what is shown stays
        self._replay_worked = result is not None
        self.replayed = result
        if result is not None:
            self._tell(result)
        hub.async_update_listeners()

    def _tell(self, result: Replay) -> None:
        """The one notification, only when the plan would have saved something."""
        if self.replay_told or result.saved <= 0:
            return
        self.replay_told = True
        self.hub.save_soon()
        hass = self.hub.hass
        text = (
            f"Over the last {result.days} days HECS's plan would have cost "
            f"{money(hass, result.planned)} instead of {money(hass, result.actual)}. "
            f"{result.note}"
        )
        persistent_notification.async_create(hass, text, REPLAY_TITLE, REPLAY_ID)
        self.hub.push.news(PUSH_REPLAY, text=text)  # v2 W: and to the phone

    # ------------------------------------------------- optional hook for cars

    def car_sessions(self, rows: Sequence[Mapping[str, Any]]) -> None:
        """Charge sessions from the car wiring, oldest first. Care sends them."""
        self.car_rows = [dict(r) for r in rows][-50:]
