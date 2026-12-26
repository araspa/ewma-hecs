# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Car and load care: what the helpers learn each update, and what they write.

Three things here write to a device: a car's own charge limit, a car's own
timer and a set temperature. Each writes only while the Control switch is on.
Putting back a value HECS raised can run with control off. For every car
even this waits for a confirmed home location.

A car or load that is deleted, or gets another switch, is stopped here too,
also when that was done while HECS was not running.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from math import ceil, isfinite
from typing import TYPE_CHECKING, Any, NamedTuple

from homeassistant.components import persistent_notification
from homeassistant.const import (
    ATTR_DEVICE_ID,
    ATTR_ENTITY_ID,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Context, HomeAssistant, State, callback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from . import readings
from .const import (
    CONF_CURRENT,
    CONF_ENTITY,
    CONF_KIND,
    CONF_LIMIT_ENTITY,
    CONF_NAME,
    CONF_PLUGGED,
    CONF_POWER,
    CONF_SOC,
    CONF_START,
    CONF_STOP,
    CONF_SWITCH,
    CONF_TIMER_END,
    CONF_TIMER_START,
    CONF_TRACKER,
    CONF_WAKE,
    HOT_WATER_MAX_C,
    KIND_AC,
    KIND_HOT_WATER,
    KIND_OTHER,
    PUSH_CAR_LIMIT_BACK,
    PUSH_CAR_LIMIT_FAILED,
    PUSH_CAR_READY,
    PUSH_CHARGER_NO_POWER,
    PUSH_HOT_WATER,
    PUSH_POOL,
    SUB_CAR,
)
from .core import ev, loads
from .core.raised import RETRIES, RETRY_S, Raised
from .devices import (
    CHARGING_KW,
    NO_ANSWER,
    NOT_STARTING,
    REFUSED,
    Car,
    Load,
    tracker_home,
)

if TYPE_CHECKING:
    from .coordinator import Data, HecsCoordinator
    from .meters import Meters

_LOGGER = logging.getLogger(__name__)

WRITE_WITHIN_S = 30.0
STOP_SHOWN_S = 30.0  # HECS that goes waits this long to see that a car stopped
POOL_REPEAT = timedelta(hours=6)  # v2 W: a pool's minutes are told this often at most
ON_SUN = ("Running on spare sun", "Riding through a cloud")
THERMOSTATS = ("water_heater", "climate")
_TIMER_PROBLEM = "Could not confirm both timer settings. Check the car's timer."
_CAR_ENTITIES = (
    CONF_TRACKER,
    CONF_PLUGGED,
    CONF_SWITCH,
    CONF_CURRENT,
    CONF_LIMIT_ENTITY,
    CONF_TIMER_START,
    CONF_TIMER_END,
    CONF_WAKE,
    CONF_SOC,
    CONF_POWER,
)
# What HECS stops a charge with, and what tells it that the car is there
_CHARGER = (
    CONF_TRACKER,
    CONF_PLUGGED,
    CONF_SWITCH,
    CONF_CURRENT,
    CONF_START,
    CONF_STOP,
)
LEFT_ON = "hecs_left_on"  # the note about a car or load that could not be stopped
NOT_BACK = "hecs_not_put_back"  # the note about a setting that stayed changed
LEFT_WAIT_S = 600.0  # an old switch may show up this long after HECS starts


def _action_entities(action: Any) -> set[str]:
    """Collect explicit targets, including a switch used by both start and stop."""
    if isinstance(action, list | tuple):
        return {e for item in action for e in _action_entities(item)}
    if not isinstance(action, Mapping):
        return set()
    targets: set[str] = set()
    for field, value in action.items():
        if field in (ATTR_ENTITY_ID, ATTR_DEVICE_ID):
            values = value if isinstance(value, list | tuple) else [value]
            # Device IDs can appear under either target or service data.
            # Keep them separate from direct entity mappings.
            prefix = "device:" if field == ATTR_DEVICE_ID else ""
            for item in values:
                if not isinstance(item, str) or "{{" in item or "{%" in item:
                    continue
                if key := item.strip().lower():
                    targets.add(prefix + key)
        elif isinstance(value, Mapping | list | tuple):
            targets.update(_action_entities(value))
    return targets


def car_mapping_conflicts(
    cars: Mapping[str, Mapping[str, Any]],
) -> dict[str, set[str]]:
    """Return every affected vehicle and field, both at setup and on reload."""
    seen: dict[str, tuple[str, str]] = {}
    errors: dict[str, set[str]] = {}
    for key, data in cars.items():
        for field in (*_CAR_ENTITIES, CONF_START, CONF_STOP):
            value = data.get(field)
            if field in (CONF_START, CONF_STOP):
                entities = _action_entities(value)
            else:
                entities = {value.strip().lower()} if isinstance(value, str) else set()
            for entity in entities:
                if not entity:
                    continue
                owner, other = seen.setdefault(entity, (key, field))
                # Actions can legitimately operate the same car's charger.
                if owner == key and (
                    field == other or field in (CONF_START, CONF_STOP)
                ):
                    continue
                errors.setdefault(owner, set()).add(other)
                errors.setdefault(key, set()).add(field)
    return errors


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
    if (
        state is None
        or state.attributes.get("restored")
        or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE)
    ):
        return None
    try:
        return time.fromisoformat(state.state.split(" ")[-1])
    except ValueError:
        return None


class _RemovedLimit(NamedTuple):
    """A deferred restore, including the location check after removing a car."""

    entity_id: str
    saved: float
    tracker: str
    raised: float
    owner: str | None


@dataclass
class _Left:
    """A switch HECS turned on and no longer runs: the load is on its old switch."""

    load: Load
    tried: bool = False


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
        # Loads deleted, or given another switch, while HECS was not running
        self.left: list[_Left] = []
        self.left_until = 0.0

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
            car.seen_off = hub._seen_off  # kept up to date there
            car.depart.update(here, state.home)
            plugged = state.plugged if state.location_ok else state.home
            kw = state.home_kw if state.charging else 0.0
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
            load.pool.read(now, day, temp, running=load.powered is True)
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
        if self.left:
            await self._guarded("old switches", self._left_turn(now))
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
        if stopping:
            # All at once, because each may have to wait for its meter.
            await asyncio.gather(
                *(
                    self._guarded(f"current {car.key}", self._own_current(now, car))
                    for car in self.hub.cars.values()
                )
            )
            self._tell_not_back()

    def _owes_current(self, car: Car) -> bool:
        """Whether HECS stopped the car and now puts the owner's current back."""
        return car.reset_pending and car.owes_current

    def _current_left(self, car: Car) -> bool:
        """Whether that current stays, because no write of the owner's is on its way."""
        waits = car.reset_tries and car.problem is None
        return car.owes_current and not waits

    async def _own_current(self, now: float, car: Car) -> None:
        """Give the charger the owner's current back, as soon as the car stopped.

        HECS is about to go, so no later update does this. The current never goes up
        before the meter shows the stop: the car may still be drawing power.
        """
        if car.problem is not None or not self._owes_current(car):
            return  # the stop did not even arrive, or there is nothing to put back
        fields = (CONF_POWER, CONF_SWITCH, CONF_PLUGGED, CONF_CURRENT)
        entities = {str(car.data[field]) for field in fields if car.data.get(field)}
        news = asyncio.Event()

        @callback
        def heard(_event: Any) -> None:
            news.set()

        stops = [
            async_track_state_change_event(self.hass, entities, heard),
            async_track_state_report_event(self.hass, entities, heard),
        ]
        until = asyncio.get_running_loop().time() + STOP_SHOWN_S
        try:
            # After one write, the setting itself may only show it a little later.
            while self._owes_current(car) and not car.reset_tries:
                news.clear()
                car.read()
                car.command = ev.CarCommand(None, 0, "Stopped")
                async with asyncio.timeout(WRITE_WITHIN_S):
                    await car.apply(now, Context())
                if self._owes_current(car) and not car.reset_tries:
                    async with asyncio.timeout_at(until):
                        await news.wait()
        except TimeoutError:
            pass  # not seen to stop in time, so the owner is told
        finally:
            for stop in stops:
                stop()

    def _tell_not_back(self) -> None:
        """Tell the owner which settings HECS changed and could not put back."""
        unit = self.hass.config.units.temperature_unit
        names = [
            f"the charge limit {item.entity_id} ({item.saved:g}%)"
            for item in self.orphans
        ]
        for car in self.hub.cars.values():
            what = f"the charge limit of {car.name}"
            shown = readings.number(self.hass, car.limit_entity)
            if car.limit_entity and self._not_back(car.limit, what, shown):
                names.append(f"{what} ({car.limit.saved:g}%)")
            if self._current_left(car):
                own = f"{car.original_amps:g} A"
                names.append(f"the charger current of {car.name} ({own})")
        for load in self.hub.loads.values():
            what = f"the set temperature of {load.name}"
            state = self.hass.states.get(str(load.data.get(CONF_ENTITY)))
            shown = _number(state.attributes.get("temperature")) if state else None
            if self._not_back(load.boosted, what, shown):
                names.append(f"{what} ({load.boosted.saved:g}{unit})")
        persistent_notification.async_dismiss(self.hass, NOT_BACK)
        if names:
            persistent_notification.async_create(
                self.hass,
                f"HECS stopped, but could not put back {', '.join(names)}. "
                "Please check it yourself.",
                "Check what was not put back",
                NOT_BACK,
            )

    def _not_back(self, raised: Raised, what: str, shown: float | None) -> bool:
        """Whether the owner's value is still owed, and no write is on its way.

        A value that somebody else chose since then is theirs, so it is no news.
        """
        if not raised.held:
            return False
        if shown is None:
            return True  # unknown is not put back
        ours = (raised.written, raised.before, raised.shown)
        if not any(value is not None and abs(shown - value) <= 0.5 for value in ours):
            return False
        given_up = raised.tries >= RETRIES or what in self.failed
        return given_up or not raised.restoring

    def _mapping_current(self, car: Car) -> bool:
        """The old coordinator may still be stopping after settings changed."""
        sub = self.hub.config_entry.subentries.get(car.key)
        return (
            sub is not None
            and sub.subentry_type == SUB_CAR
            and all(
                sub.data.get(field) == car.data.get(field)
                for field in (*_CAR_ENTITIES, CONF_START, CONF_STOP)
            )
        )

    @staticmethod
    def _removed_limit(
        entity: Any, saved: Any, tracker: Any, raised: Any, owner: Any
    ) -> _RemovedLimit | None:
        """Never guess the old car's location or what HECS actually wrote."""
        old, target = _number(saved), _number(raised)
        if (
            isinstance(entity, str)
            and entity.startswith(("input_number.", "number."))
            and isinstance(tracker, str)
            and tracker.startswith(("device_tracker.", "binary_sensor."))
            and old is not None
            and target is not None
            and 0 <= old < target <= 100
            and (owner is None or isinstance(owner, str))
        ):
            return _RemovedLimit(entity, old, tracker, target, owner)
        return None

    def _reassigned(self, item: _RemovedLimit) -> bool:
        """Never use the old tracker to authorise a write to a new vehicle."""
        for sub in self.hub.config_entry.subentries.values():
            if sub.subentry_type != SUB_CAR:
                continue
            data = sub.data
            if (
                any(data.get(field) == item.entity_id for field in _CAR_ENTITIES)
                or item.entity_id in _action_entities(data.get(CONF_START))
                or item.entity_id in _action_entities(data.get(CONF_STOP))
            ):
                return True
            if sub.subentry_id == item.owner:
                car = self.hub.cars.get(sub.subentry_id)
                if (
                    car is None
                    or car.tracker != item.tracker
                    or not self._mapping_current(car)
                ):
                    return True
            elif item.tracker in (data.get(CONF_TRACKER), data.get(CONF_PLUGGED)):
                return True
        return False

    def adopt_orphans(self, saved: dict[str, Any], cars: dict[str, Car]) -> None:
        """Keep provable restores only, including across a reload."""
        found: dict[str, _RemovedLimit] = {}
        ambiguous: set[str] = set()

        def remember(item: _RemovedLimit | None) -> None:
            if item is None or self._reassigned(item):
                return
            if found.setdefault(item.entity_id, item) != item:
                ambiguous.add(item.entity_id)

        orphans = saved.get("limit_orphans")
        for row in orphans if isinstance(orphans, list) else []:
            if isinstance(row, list | tuple) and len(row) in (4, 5):
                remember(
                    self._removed_limit(
                        row[0],
                        row[1],
                        row[2],
                        row[3],
                        row[4] if len(row) == 5 else None,
                    )
                )
        stored = saved.get("cars")
        for key, data in (stored if isinstance(stored, dict) else {}).items():
            if not isinstance(data, dict):
                continue
            car = cars.get(key)
            limit = data.get("limit")
            if not isinstance(limit, dict) or limit.get("saved") is None:
                continue
            item = self._removed_limit(
                data.get("limit_entity"),
                limit["saved"],
                data.get("tracker"),
                limit.get("shown")
                if limit.get("shown") is not None
                else limit.get("written"),
                key,
            )
            if car is not None:
                if (
                    item
                    and car.limit_entity == item.entity_id
                    and car.tracker == item.tracker
                ):
                    continue  # same device and tracker, so the car resumes care
                if (
                    data.get("tracker") is None
                    and car.limit_entity
                    and car.limit_entity == data.get("limit_entity")
                ):
                    # Raised before a tracker was needed. The same limit still owes
                    # the owner's value, and _limit writes only to a car seen at home.
                    continue
                car.limit.load({})
            remember(item)
        self.orphans = [found[key] for key in sorted(found.keys() - ambiguous)]
        self._adopt_loads(saved)

    async def _put_back_orphans(self) -> None:
        """Only restore an unclaimed entity still showing the value we raised."""
        left: list[_RemovedLimit] = []
        for item in self.orphans:
            if self._reassigned(item):
                continue
            entity_id = item.entity_id
            state = self.hass.states.get(entity_id)
            if state is None:
                left.append(item)  # it can come later than HECS after a restart
                continue
            current = readings.number(self.hass, entity_id)
            if (
                tracker_home(self.hass, item.tracker) is not True
                or current is None
                or state.attributes.get("restored")
            ):
                left.append(item)
                continue
            if abs(current - item.raised) > 0.5 or abs(current - item.saved) <= 0.5:
                continue  # owner edit, or already restored
            done = await self._send(
                f"the charge limit {entity_id}",
                entity_id.partition(".")[0],
                "set_value",
                {ATTR_ENTITY_ID: entity_id, "value": item.saved},
            )
            if not done:
                left.append(item)
        if left != self.orphans:
            self.orphans = left
            self.hub.save_soon()

    def _adopt_loads(self, saved: dict[str, Any]) -> None:
        """Remember what HECS left on behind a switch that no load has any more."""
        stored, care = saved.get("loads"), saved.get("load_care")
        care = care if isinstance(care, dict) else {}
        # The package itself imports this module, so this can not be at the top.
        from . import STOPPED  # noqa: PLC0415

        stopped = self.hass.data.get(STOPPED, {}).get(self.hub.config_entry.entry_id)
        self.left = []
        for key, row in (stored if isinstance(stored, dict) else {}).items():
            entity_id = row.get("entity") if isinstance(row, dict) else None
            if not isinstance(entity_id, str) or "." not in entity_id:
                continue
            now = self.hub.loads.get(key)
            if now is not None and now.data.get(CONF_ENTITY) == entity_id:
                continue  # the same switch, so the load goes on with it
            climate = entity_id.startswith("climate.")
            data = {
                CONF_NAME: f"{now.name} ({entity_id})" if now else entity_id,
                CONF_ENTITY: entity_id,
                CONF_KIND: KIND_AC if climate else KIND_OTHER,
            }
            old = Load(self.hass, entity_id, data)
            before = stopped.loads.get(key) if stopped else None
            old.control.ours = (
                row.get("ours") is True
                and not self._by_hand(entity_id, row.get("switched_at"))
                # Seen off since HECS let go of it, so somebody else started it.
                and not (stopped and before and stopped._restarted(before))
            )
            old.restore_care(care.get(key))
            if old.control.ours or old.boosted.held:
                self.left.append(_Left(old))
        self.left_until = dt_util.utcnow().timestamp() + LEFT_WAIT_S

    def _by_hand(self, entity_id: str, switched_at: Any) -> bool:
        """Whether a person switched it on after HECS last did, so it is theirs."""
        state = self.hass.states.get(entity_id)
        if state is None or state.context.user_id is None:
            return False
        if readings.on(self.hass, entity_id) is not True:
            return False
        ours = _number(switched_at)
        return ours is None or state.last_changed.timestamp() > ours

    def _in_use(self, entity_id: str) -> bool:
        """Whether a load or car in the settings has this switch now."""
        return any(
            entity_id in (sub.data.get(f) for f in (CONF_ENTITY, *_CAR_ENTITIES))
            or entity_id in _action_entities(sub.data.get(CONF_START))
            or entity_id in _action_entities(sub.data.get(CONF_STOP))
            for sub in self.hub.config_entry.subentries.values()
        )

    async def _undone(self, now: float, item: _Left) -> bool:
        """Switch an old switch off, one time, and put a raised temperature back."""
        load = item.load
        load.read()
        if not self.hub.watch_only:
            if load.control.ours and load.is_on is not None and not item.tried:
                item.tried = True
                await self._let_go(load.name, self._stop_load(now, load))
            if load.boosted.held:
                await self._let_go(load.name, self._put_back(now, load))
            load.read()
        if load.is_on is False:
            load.control.ours = False  # a later start is somebody else's
        return not load.control.ours and not load.boosted.held

    async def _stop_left(self, now: float, *, last: bool = False) -> list[str]:
        """Undo what HECS left on. Returns what did not work in time."""
        waiting: list[_Left] = []
        names: list[str] = []
        for item in self.left:
            load = item.load
            if self._in_use(load.key) or await self._undone(now, item):
                continue
            seen = self.hub.watch_only and load.is_on is not None
            if last or seen or now >= self.left_until:
                names.append(load.name)
            else:
                waiting.append(item)
        self.left = waiting
        return names

    async def _left_turn(self, now: float) -> None:
        self._tell_left(await self._stop_left(now))

    def _tell_left(self, names: list[str]) -> None:
        """Tell the owner what HECS started and could not undo."""
        if names:
            persistent_notification.async_create(
                self.hass,
                f"You deleted or changed {', '.join(names)} in HECS, but HECS could "
                "not undo what it had started there. Please check that it is off, "
                "and that its temperature or charging current is set as you want it.",
                title="Check what was left on",
                notification_id=LEFT_ON,
            )

    async def async_close(self) -> None:
        """Let go of a car or load that was deleted or given another switch.

        Runs when HECS stops or reloads. A part with the same settings is left
        running, because HECS picks it up again. An old switch that HECS still waits
        for since its own start is tried one last time.
        """
        now = dt_util.utcnow().timestamp()
        subs = self.hub.config_entry.subentries
        left: list[str] = []
        for car in self.hub.cars.values():
            sub = subs.get(car.key)
            same = sub is not None and all(
                sub.data.get(field) == car.data.get(field) for field in _CHARGER
            )
            gone = sub is None or sub.data.get(CONF_CURRENT) != car.data.get(
                CONF_CURRENT
            )
            if (car.control.ours or car.stopping) and not same:
                stop = self._stop_car if car.control.ours else self._stop_again
                done = await self._let_go(car.name, stop(now, car))
                await self._guarded(f"current {car.key}", self._own_current(now, car))
                if not done or self._current_left(car):
                    left.append(car.name)
                car.control.ours, car.stopping = False, 0
            elif car.owes_current and gone:
                left.append(car.name)  # unplugged before it could be put back
            elif car._left_on() and not self._in_use(car.data[CONF_SWITCH]):
                left.append(car.name)  # the car stopped itself, our switch is still on
            if gone:
                car.original_amps = None  # told by now, so the next start need not
        for load in self.hub.loads.values():
            sub = subs.get(load.key)
            if sub and sub.data.get(CONF_ENTITY) == load.data.get(CONF_ENTITY):
                continue
            done = True
            if load.control.ours:
                done = await self._let_go(load.name, self._stop_load(now, load))
            if load.boosted.held:
                done &= await self._let_go(load.name, self._put_back(now, load))
            if not done:
                left.append(load.name)
            # Another switch must not inherit the run or the old temperature.
            load.control.ours, load.control.run_until = False, None
            # A raise that never showed is saved, so the next start still watches for it.
            if load.boosted.over_at is None:
                load.boosted = Raised()
        left.extend(await self._stop_left(now, last=True))
        self._tell_left(left)

    async def _let_go(self, name: str, work: Coroutine[Any, Any, bool]) -> bool:
        """Whether it worked. Whatever a device raises, the rest is still stopped."""
        try:
            async with asyncio.timeout(WRITE_WITHIN_S):
                return await work
        except Exception as err:
            _LOGGER.warning("Could not stop %s: %s", name, err)
            return False

    async def _stop_car(self, now: float, car: Car) -> bool:
        """Stop a charge that HECS started. Never one away from home."""
        car.read()
        if car.state.home is False:
            return True
        car.problem = None
        site = ev.SiteState(now, 0.0, 0.0)
        car.command = car.control.decide(ev.OFF, car.state, site, 0.0)
        await car.apply(now, Context())
        if car.command.on is False:
            return car.problem is None
        return car.state.charging is False

    async def _stop_again(self, now: float, car: Car) -> bool:
        """Ask one last time for a stop that the charger did not carry out yet."""
        switch = str(car.data.get(CONF_SWITCH) or "")
        state = self.hass.states.get(switch)
        if state and readings.on(self.hass, switch) is False:
            return True  # its meter only shows that a little later
        if state and state.last_changed.timestamp() > car.sent_at:
            # Switched since, so it is not sure to be ours. Leave it on, and tell the
            # owner, unless a person switched it on.
            return self._by_hand(switch, car.sent_at)
        car.sent_at = float("-inf")  # no later update can wait for its turn
        return await self._stop_car(now, car) or (
            car.sent_at == now and car.problem is None
        )

    async def _stop_load(self, now: float, load: Load) -> bool:
        """Switch off what HECS switched on."""
        load.read()
        load.problem, load.control.run_until = None, None
        load.control._seen_at = None  # no update can make this wait for its turn
        load.command = load.control.decide(loads.OFF, now, load.is_on, 0.0, room_kw=0.0)
        await load.apply(Context())
        return load.is_on is not None and load.problem is None

    async def _put_back(self, now: float, load: Load) -> bool:
        """Set a raised temperature back to what the owner chose."""
        state = self.hass.states.get(str(load.data.get(CONF_ENTITY)))
        if state is None or _number(state.attributes.get("temperature")) is None:
            return False
        what = f"the set temperature of {load.name}"
        self.failed.discard(what)  # an older failure says nothing about this write
        await self._boost(now, load, False)
        return what not in self.failed

    async def _guarded(self, key: str, work: Any) -> None:
        """One helper's turn. A mistake in one never stops the update."""
        try:
            await work
        except Exception:
            if key not in self.failed:
                self.failed.add(key)
                _LOGGER.exception("Car and load care failed for %s", key)

    async def _limit(self, now: float, car: Car, allowed: bool) -> None:
        if not car.location_ok or not self._mapping_current(car):
            return  # defer restores too, without consuming a retry
        entity_id = car.limit_entity or ""
        state = self.hass.states.get(entity_id)
        if state is None or state.attributes.get("restored"):
            return
        if (
            allowed
            and car.state.charging
            and not car.control.ours
            and car.mode != ev.NOW
        ):
            return  # a charge started by hand owns the limit too
        current = readings.number(self.hass, entity_id)
        wanted = None
        if (
            allowed
            and not self.hub.grid.off
            and car.controllable
            and car.mode != ev.OFF
            and car.can_start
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
        hub, timer = self.hub, car.timer
        if car.mode != ev.SMART or (car.location_ok and car.state.plugged is False):
            timer.release()
            if car.problem == _TIMER_PROBLEM:
                car.problem = None
            return
        booking = hub.bookings.get(car.key)

        def permitted() -> bool:
            # A user may start a charge while the first endpoint is being written.
            if car.data.get(CONF_POWER):
                power = car.home_charge_power()
                if power is None or power >= CHARGING_KW:
                    return False
            if readings.is_charging(self.hass, car.data.get(CONF_PLUGGED)) is True:
                return False
            return (
                allowed
                and hub.control
                and not car.controllable
                and car.can_start
                and car.mode == ev.SMART
                and car.state.charging is False
                and self._mapping_current(car)
                and hub.bookings.get(car.key) is booking
            )

        if not permitted():
            return
        ids = (car.data[CONF_TIMER_START], car.data[CONF_TIMER_END])

        def clocks() -> tuple[time | None, time | None]:
            return (
                _clock(self.hass.states.get(ids[0])),
                _clock(self.hass.states.get(ids[1])),
            )

        start, end = clocks()
        if start is None or end is None or ids[0] == ids[1]:
            return
        current = (start, end)
        if not timer.observe(current) or booking is None or not booking.slots:
            return
        # The device accepts one interval. Never bridge a gap or write the
        # next day's time into a clock that would start a day too early.
        slots = hub.slots
        indexes = sorted(booking.slots)
        first = indexes[0]
        if first < 0 or indexes[-1] >= len(slots):
            return
        begins = slots[first].start
        ends = begins
        for index in indexes:
            slot = slots[index]
            if abs(slot.start.timestamp() - ends.timestamp()) > 1:
                break
            spec = car.control.spec
            hours = min(slot.hours, booking.slots[index] / spec.kw(spec.max_amps))
            ends = slot.start + timedelta(hours=hours)
        if begins.timestamp() - now >= 86400:
            return
        times = timer.decide(
            now, window=(begins, ends), now=here, current=current, booked=True
        )
        if times is None:
            return

        async def write(entity_id: str, value: time) -> bool:
            domain = entity_id.partition(".")[0]
            return await self._send(
                f"the timer of {car.name}",
                domain,
                "set_value" if domain == "time" else "set_datetime",
                {ATTR_ENTITY_ID: entity_id, "time": value.strftime("%H:%M:%S")},
            )

        after_start = (times[0], end)
        ok = start == times[0] or await write(ids[0], times[0])
        if ok and permitted() and clocks() == after_start and end != times[1]:
            ok = await write(ids[1], times[1])
        if ok and clocks() == times:
            timer.baseline = times
            if car.problem == _TIMER_PROBLEM:
                car.problem = None
        else:
            # A failed pair can leave a much longer window. Restore only our
            # confirmed first edit, and only if nothing else has changed.
            if start != times[0] and permitted() and clocks() == after_start:
                await write(ids[0], start)
            if clocks() == current:
                timer.retry(now, RETRY_S)
            else:
                timer.hands_off = True
            car.problem = _TIMER_PROBLEM
        hub.save_soon()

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
        elif load.key in self.heating and (
            # A raise that never showed is only still watched, in case it does.
            not load.boosted.held or load.boosted.over_at is not None
        ):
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
        except Exception as err:
            # Another integration may raise anything. The callers must hear that the
            # write failed, or a timer with only a new start is never put back.
            if what not in self.failed:
                self.failed.add(what)
                if isinstance(err, (*REFUSED, *NO_ANSWER)):
                    _LOGGER.warning("Could not change %s: %s", what, err)
                else:
                    _LOGGER.exception("Could not change %s", what)
            return False
        self.failed.discard(what)
        return True
