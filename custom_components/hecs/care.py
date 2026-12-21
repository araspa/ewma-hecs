# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Car and load care: what the helpers learn each update, and what they write.

Three things here write to a device: a car's own charge limit, a car's own
timer and a set temperature. Each writes only while the Control switch is on.
Putting back a value HECS raised can run with control off. For a tracked car
even this waits for a confirmed home location.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import datetime, time, timedelta
from math import ceil, isfinite
from typing import TYPE_CHECKING, Any, NamedTuple

import probatio as vol
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util.unit_conversion import TemperatureConverter

from . import readings
from .const import (
    CONF_ENTITY,
    CONF_TIMER_END,
    CONF_TIMER_START,
    HOT_WATER_MAX_C,
    KIND_HOT_WATER,
    PUSH_CAR_LIMIT_BACK,
    PUSH_CAR_LIMIT_FAILED,
    PUSH_CAR_READY,
    PUSH_CHARGER_NO_POWER,
    PUSH_HOT_WATER,
    PUSH_POOL,
)
from .core import ev, loads
from .core.raised import RETRIES, RETRY_S
from .devices import NOT_STARTING, Car, Load, tracker_home

if TYPE_CHECKING:
    from .coordinator import Data, HecsCoordinator
    from .meters import Meters

_LOGGER = logging.getLogger(__name__)

WRITE_WITHIN_S = 30.0
POOL_REPEAT = timedelta(hours=6)  # v2 W: a pool's minutes are told this often at most
ON_SUN = ("Running on spare sun", "Riding through a cloud")
THERMOSTATS = ("water_heater", "climate")


def _number(value: Any) -> float | None:
    """A finite number from an attribute, or None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if isfinite(value) else None


def _fit(value: float, state: State | None) -> float:
    """A value the entity accepts: up to its step, at most its top and 100."""
    attrs = state.attributes if state else {}
    step = _number(attrs.get("step"))
    if step and step > 0:
        value = ceil(value / step - 1e-9) * step
    top = _number(attrs.get("max"))
    if top is not None:
        value = min(value, top)
    return min(value, 100.0)


def _clock(state: State | None) -> time | None:
    """The time of day a time or date-and-time helper is set to."""
    if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
        return None
    try:
        return time.fromisoformat(state.state.split(" ")[-1])
    except ValueError:
        return None


class _RemovedLimit(NamedTuple):
    """A deferred restore, including the location check after removing a car."""

    entity_id: str
    saved: float
    tracker: str | None = None
    raised: float | None = None


class Care:
    """Runs the car and load helpers for one house."""

    def __init__(self, hub: HecsCoordinator) -> None:
        """Keep the house."""
        self.hub = hub
        self.failed: set[str] = set()  # writes that failed, each logged once
        # v2 W: what the phone has been told, so each alert goes once per event
        self.ready: set[str] = set()  # cars told as ready
        self.charged: set[str] = set()  # cars seen charging since they were plugged in
        self.no_power: set[str] = set()  # cars told the charger shows no power
        self.limit_failed: set[str] = set()  # cars told the limit was not put back
        self.pool_minutes: dict[str, float] = {}  # each pool's minutes, as last seen
        self.heating: set[str] = set()  # tanks told as heating on spare sun
        # v2: limits HECS raised on a car, or a limit entity, since taken out
        # of the settings. Each is put back once, then forgotten.
        self.orphans: list[_RemovedLimit] = []

    @property
    def hass(self) -> HomeAssistant:
        """Home Assistant."""
        return self.hub.hass

    def observe(self, now: float, here: datetime, m: Meters, data: Data) -> bool:
        """Learn from this update. Returns True when a load's day changed."""
        hub = self.hub
        grid_in = m.grid_in
        battery_out = m.batt_out if hub.has_battery else 0.0
        closed = False
        for car in hub.cars.values():
            state = car.state
            car.depart.update(here, state.home)
            plugged = state.plugged if state.location_ok else state.home
            kw = state.kw if state.charging else 0.0
            closed |= None is not car.sessions.update(
                now,
                plugged=plugged,
                car_kw=kw,
                grid_in=grid_in,
                battery_out=battery_out,
                buy=data.price,
                sell=data.sell,
            )
            if plugged and grid_in is not None and battery_out is not None:
                # The next car gets only what this one did not already take.
                grid = min(kw, max(grid_in, 0.0))
                grid_in -= grid
                battery_out -= min(kw - grid, max(battery_out, 0.0))
        if closed:
            hub.insight.car_sessions(self.session_rows())  # v2 W
        changed = False
        for load in hub.loads.values():
            probe = load.water_probe
            if not probe:
                continue
            day = here.date()
            temp = readings.temperature(self.hass, probe)
            load.pool.read(now, day, temp, running=load.is_on is True)
            minutes = float(load.pool.minutes(round(load.base_minutes), day))
            spec = load.control.spec
            if minutes != spec.daily_minutes:
                load.control.spec = replace(spec, daily_minutes=minutes)
                changed = True
            self._pool_news(load, minutes)
        return changed

    # v2 W ----------------------------------------------------- phone alerts

    def session_rows(self) -> list[dict[str, Any]]:
        """Every car's finished charge sessions, oldest first."""
        rows = [
            {
                "car": car.key,
                "name": car.name,
                "start": s.start,
                "end": s.end,
                "kwh": s.kwh,
                "sun_kwh": s.sun_kwh,
                "battery_kwh": s.battery_kwh,
                "grid_kwh": s.grid_kwh,
                "cost": s.cost,
                "lost_credit": s.lost_credit,
            }
            for car in self.hub.cars.values()
            for s in car.sessions.closed
        ]
        return sorted(rows, key=lambda row: row["end"])

    def _pool_news(self, load: Load, minutes: float) -> None:
        """Tell when the water changes how long the pump should run today.

        Never at start-up: the minutes first seen are only noted.
        """
        last = self.pool_minutes.get(load.key)
        self.pool_minutes[load.key] = minutes
        water = load.pool.water
        if last is None or last == minutes or water is None:
            return
        unit = self.hass.config.units.temperature_unit
        temp = TemperatureConverter.convert(water, "°C", unit)
        self.hub.push.news(
            PUSH_POOL,
            part=load.key,
            repeat=POOL_REPEAT,
            text=f"With the water at {temp:.0f}{unit}, {load.name} needs about "
            f"{minutes:.0f} minutes of filtering today.",
        )

    def _car_news(self, car: Car) -> None:
        """A car that reached its target, or a charger that shows no power."""
        push, key, state = self.hub.push, car.key, car.state
        plugged = state.plugged is True and state.location_ok
        if plugged and state.charging:
            self.charged.add(key)  # a car plugged in already full is not news
        full = (
            key in self.charged
            and car.control.full_at is not None
            and state.soc is not None
        )
        if full and key not in self.ready and state.soc is not None:
            self.ready.add(key)
            push.news(
                PUSH_CAR_READY, part=key, name=car.name, level=f"{state.soc:.0f}%"
            )
        if not plugged:
            self.charged.discard(key)
            if key in self.ready:
                self.ready.discard(key)  # told once per plug-in
                push.clear(PUSH_CAR_READY, part=key)
        stalled = plugged and car.problem == NOT_STARTING
        if stalled and key not in self.no_power:
            self.no_power.add(key)
            push.news(PUSH_CHARGER_NO_POWER, part=key, name=car.name)
        elif not stalled and key in self.no_power:
            self.no_power.discard(key)
            push.clear(PUSH_CHARGER_NO_POWER, part=key)

    def _limit_news(
        self,
        now: float,
        car: Car,
        before: tuple[bool, bool, float | None],
        current: float | None,
        wanted: float | None,
    ) -> None:
        """Tell when HECS put a raised limit back, or could not.

        Only a put-back HECS wrote is told, so Watch only never hears of one it
        did not make. A change by hand is not HECS putting anything back.
        """
        push, key, limit = self.hub.push, car.key, car.limit
        held, restoring, saved = before
        back = (
            held
            and restoring
            and saved is not None
            and not limit.held
            and current is not None
            and abs(current - saved) <= 0.5
            and (wanted is None or wanted <= saved)
        )
        if back and saved is not None:
            push.news(
                PUSH_CAR_LIMIT_BACK, part=key, name=car.name, limit=f"{saved:.0f}%"
            )
        stuck = (
            limit.held
            and limit.restoring
            and limit.saved is not None
            and limit.tries >= RETRIES
            and now - limit.sent_at >= RETRY_S
        )
        if stuck and key not in self.limit_failed and limit.saved is not None:
            self.limit_failed.add(key)
            push.news(
                PUSH_CAR_LIMIT_FAILED,
                part=key,
                name=car.name,
                limit=f"{limit.saved:.0f}%",
            )
        elif not limit.held and key in self.limit_failed:
            self.limit_failed.discard(key)
            push.clear(PUSH_CAR_LIMIT_FAILED, part=key)

    async def act(self, now: float, here: datetime, *, stopping: bool = False) -> None:
        """Raise, write or put back. Stopping only puts back."""
        allowed = self.hub.control and not stopping
        if self.orphans:
            await self._guarded("limit orphans", self._put_back_orphans())
        for car in self.hub.cars.values():
            if car.limit_entity:
                await self._guarded(f"limit {car.key}", self._limit(now, car, allowed))
            if car.has_timer and allowed:
                await self._guarded(
                    f"timer {car.key}", self._timer(now, here, car, allowed)
                )
            if not stopping:
                self._car_news(car)  # v2 W
        for load in self.hub.loads.values():
            if load.boost > 0 or load.boosted.held:
                await self._guarded(
                    f"boost {load.key}", self._boost(now, load, allowed)
                )

    # v2
    def adopt_orphans(self, saved: dict[str, Any], cars: dict[str, Car]) -> None:
        """Find raised limits whose car or limit entity is no longer set up."""
        found: dict[str, _RemovedLimit] = {}
        # A damaged file never stops the start: a part of the wrong shape is empty.
        orphans = saved.get("limit_orphans")
        stored = saved.get("cars")
        for item in orphans if isinstance(orphans, list) else []:
            if (
                isinstance(item, list | tuple)
                and len(item) in (2, 4)
                and isinstance(item[0], str)
                and isinstance(item[1], int | float)
                and isfinite(item[1])
            ):
                tracker, raised = item[2:] if len(item) == 4 else (None, None)
                if tracker is None or isinstance(tracker, str):
                    found[item[0]] = _RemovedLimit(
                        item[0], float(item[1]), tracker, _number(raised)
                    )
        for key, data in (stored if isinstance(stored, dict) else {}).items():
            if not isinstance(data, dict):
                continue
            entity_id = data.get("limit_entity")
            limit = data.get("limit")
            if not isinstance(entity_id, str) or not isinstance(limit, dict):
                continue
            value = _number(limit.get("saved"))
            if value is None:
                continue
            car = cars.get(key)
            if car is not None and car.limit_entity == entity_id:
                continue  # still set up: the car puts it back itself
            tracker = data.get("tracker") or (car.tracker if car else None)
            if tracker is not None and not isinstance(tracker, str):
                continue
            raised = _number(limit.get("shown")) or _number(limit.get("written"))
            found[entity_id] = _RemovedLimit(entity_id, value, tracker, raised)
            if car is not None:
                car.limit.load({})  # its new limit starts with nothing raised
        self.orphans = sorted(found.values())

    async def _put_back_orphans(self) -> None:
        """Write the owner's value back to each limit no longer set up."""
        left: list[_RemovedLimit] = []
        for item in self.orphans:
            entity_id, value, tracker, raised = item
            if tracker and tracker_home(self.hass, tracker) is not True:
                left.append(item)
                continue
            if self.hass.states.get(entity_id) is None:
                continue  # the entity is gone: nothing to put back
            current = readings.number(self.hass, entity_id)
            if current is not None and abs(current - value) <= 0.5:
                continue
            if (
                current is not None
                and raised is not None
                and abs(current - raised) > 0.5
            ):
                continue  # the owner changed it while HECS was waiting
            done = current is not None and await self._send(
                f"the charge limit {entity_id}",
                entity_id.partition(".")[0],
                "set_value",
                {ATTR_ENTITY_ID: entity_id, "value": value},
            )
            if not done:
                left.append(item)
        if left != self.orphans:
            self.orphans = left
            self.hub.save_soon()

    async def _guarded(self, key: str, work: Any) -> None:
        """One helper's turn. A mistake in one never stops the update."""
        try:
            await work
        except Exception:
            if key not in self.failed:
                self.failed.add(key)
                _LOGGER.exception("Car and load care failed for %s", key)

    async def _limit(self, now: float, car: Car, allowed: bool) -> None:
        if not car.location_ok:
            return  # defer restores too, without consuming a retry
        entity_id = car.limit_entity or ""
        state = self.hass.states.get(entity_id)
        current = readings.number(self.hass, entity_id)
        car_state = car.state
        wanted = None
        if (
            allowed
            and car.controllable
            and car.mode != ev.OFF
            and car_state.plugged is True
        ):
            # v2: while plugged in, not only while charging: a passing cloud
            # would otherwise write the car's limit twice, waking the car.
            wanted = _fit(car.target_soc, state)
        raised = car.limit
        before = (raised.held, raised.restoring, raised.saved)  # v2 W
        value = raised.decide(now, current=current, wanted=wanted)
        if value is not None:
            domain = entity_id.partition(".")[0]
            await self._send(
                f"the charge limit of {car.name}",
                domain,
                "set_value",
                {ATTR_ENTITY_ID: entity_id, "value": value},
            )
        self._limit_news(now, car, before, current, wanted)

    async def _timer(self, now: float, here: datetime, car: Car, allowed: bool) -> None:
        hub = self.hub
        booking = hub.bookings.get(car.key)
        if (
            not allowed
            or not car.location_ok
            or car.controllable
            or car.mode != ev.SMART
            or car.state.charging is not False
            or car.state.plugged is not True
            or booking is None
            or not booking.slots
        ):
            return
        first, last = min(booking.slots), max(booking.slots)
        slots = hub.slots
        if last >= len(slots):
            return
        ends = slots[last].start + timedelta(hours=slots[last].hours)
        ids = (car.data[CONF_TIMER_START], car.data[CONF_TIMER_END])
        current = tuple(_clock(self.hass.states.get(e)) for e in ids)
        if None in current:
            return  # a sleeping car is not woken to find out what it has
        times = car.timer.decide(
            now,
            window=(slots[first].start, ends),
            now=here,
            current=(current[0], current[1]),
        )
        if times is None:
            return
        for entity_id, value in zip(ids, times, strict=True):
            if not car.location_ok:
                return  # the first service call may have yielded to a tracker update
            domain = entity_id.partition(".")[0]
            await self._send(
                f"the timer of {car.name}",
                domain,
                "set_value" if domain == "time" else "set_datetime",
                {ATTR_ENTITY_ID: entity_id, "time": value.strftime("%H:%M:%S")},
            )

    async def _boost(self, now: float, load: Load, allowed: bool) -> None:
        entity_id = str(load.data.get(CONF_ENTITY) or "")
        domain = entity_id.partition(".")[0]
        if domain not in THERMOSTATS:
            return
        state = self.hass.states.get(entity_id)
        current = _number(state.attributes.get("temperature")) if state else None
        command = load.command
        on_sun = (
            allowed
            and load.mode != loads.OFF
            and load.is_on is True
            and load.control.ours
            and command.reason in ON_SUN
            and (domain != "climate" or load.cooling is False)
        )
        owner = load.boosted.saved if load.boosted.held else current
        wanted = None
        if on_sun and owner is not None and load.boost > 0 and state is not None:
            wanted = owner + load.boost
            top = _number(state.attributes.get("max_temp"))
            if top is not None:
                wanted = min(wanted, top)
            if domain == "water_heater" or load.kind == KIND_HOT_WATER:
                unit = self.hass.config.units.temperature_unit
                hottest = TemperatureConverter.convert(HOT_WATER_MAX_C, "°C", unit)
                wanted = min(wanted, hottest)
        value = load.boosted.decide(now, current=current, wanted=wanted)
        sent = False
        if value is not None:
            sent = await self._send(
                f"the set temperature of {load.name}",
                domain,
                "set_temperature",
                {ATTR_ENTITY_ID: entity_id, "temperature": round(value, 1)},
            )
        # v2 W: tell when a tank starts heating on spare sun, take it away after.
        # Only a raise that went through is told, so a failed write is not.
        water = domain == "water_heater" or load.kind == KIND_HOT_WATER
        saved = load.boosted.saved
        raised = sent and value is not None and saved is not None and value > saved
        if raised and water and load.key not in self.heating:
            self.heating.add(load.key)
            unit = self.hass.config.units.temperature_unit
            self.hub.push.news(
                PUSH_HOT_WATER, part=load.key, name=load.name, temp=f"{value:.0f}{unit}"
            )
        elif not load.boosted.held and load.key in self.heating:
            self.heating.discard(load.key)
            self.hub.push.clear(PUSH_HOT_WATER, part=load.key)

    async def _send(
        self, what: str, domain: str, service: str, data: dict[str, Any]
    ) -> bool:
        """One write, the same way as every other HECS write. Logged once.

        Returns whether it went through.
        """
        try:
            async with asyncio.timeout(WRITE_WITHIN_S):
                await self.hass.services.async_call(
                    domain, service, data, blocking=True, context=Context()
                )
        except (
            HomeAssistantError,
            vol.Invalid,
            ValueError,
            TypeError,
            TimeoutError,
        ) as err:
            if what not in self.failed:
                self.failed.add(what)
                _LOGGER.warning("Could not change %s: %s", what, err)
            return False
        self.failed.discard(what)
        return True
