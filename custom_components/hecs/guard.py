# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Control safety and reading hygiene.

The battery test, the day-long trial of control, stepping aside when something
else steers the battery, stopping sales while selling costs money, the storm
watch, and keeping bad readings away from the plan. The coordinator calls this
at a few fixed points of its loop.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from math import isfinite
from typing import TYPE_CHECKING, Any

from homeassistant.components import persistent_notification
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    CoreState,
    Event,
    EventStateChangedData,
    State,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from . import readings
from .const import (
    CONF_BATTERY_CHARGE,
    CONF_BATTERY_DISCHARGE,
    CONF_BATTERY_FLIP,
    CONF_BATTERY_LAYOUT,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_CURTAIL,
    CONF_DRIVER,
    CONF_EXPORT_CONTROL,
    CONF_GRID_EXPORT,
    CONF_GRID_IMPORT,
    CONF_GRID_LAYOUT,
    CONF_GRID_POWER,
    CONF_GUST_WEATHER,
    CONF_HOST,
    CONF_IMPORT_LIMIT,
    CONF_INDOOR,
    CONF_INVERTER,
    CONF_INVERTER_ACTIONS,
    CONF_INVERTER_ROLES,
    CONF_LINKS,
    CONF_LIVE_EXPORT,
    CONF_LIVE_IMPORT,
    CONF_PLAN,
    CONF_PLAN_TYPE,
    CONF_PORT,
    CONF_SOLAR_POWER,
    CONF_UNIT,
    CONF_WARNING_ENTITIES,
    DOMAIN,
    GUST_EVERY_S,
    LAYOUT_SPLIT,
    PLAN_LIVE,
    PRICE_INTERVALS,
    PRICE_STALE_S,
    PUSH_NEGATIVE_PRICE,
    PUSH_SELF_TEST,
    PUSH_SOURCE_SILENT,
    PUSH_STEPPED_ASIDE,
    PUSH_STORM_SEEN,
    PUSH_STORM_WATCH,
    SLOW_STALE_S,
    SOURCE_STALE_S,
    SPIKE_STEP_KW,
    TRIAL_S,
)
from .core.curtail import HAND_NOTE, Curtail
from .core.ewma import saved_number
from .core.hygiene import JumpGuard, SpikeFilter, Stale
from .core.outside import OutsideWatch
from .core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from .core.selftest import STOPPED, Reading, SelfTest
from .core.storm import StormWatch, gust_ahead, storm_in, warning_texts
from .devices import NO_ANSWER, REFUSED
from .inverters import Step, match_option
from .meters import Meters, no_export
from .prices import END_KEYS, START_KEYS, moment
from .text import clock, money

if TYPE_CHECKING:
    from .coordinator import Data, HecsCoordinator

_LOGGER = logging.getLogger(__name__)

WRITE_WITHIN_S = 60.0  # the same patience as a battery order
FORECAST_WITHIN_S = 30.0  # the plan must not wait for a slow weather service
STORM_UNREAD_S = 12 * 3600.0  # a silent source's last storm counts this long
TEST_KW = 1.0
TEST_SETTLE_S = 300.0  # readings after a test step are not the battery's own

# The test sensor's states.
NOT_RUN = "not_run"
RUNNING = "running"
PASSED = "passed"
FAILED = "failed"
UNCLEAR = "unclear"
TEST_STATES = [NOT_RUN, RUNNING, PASSED, FAILED, UNCLEAR]

WARNING = "warning"
FORECAST = "forecast"

NO_INVERTER = "No inverter is set up, so there is nothing to test."
NO_INVERTER_TRIAL = "No inverter is set up, so HECS cannot take control."
WATCH_ONLY = (
    "HECS is set to watch only. Turn Watch only off under Configure, "
    "Your house and Watch only, to let it take control."
)
WATCH_ONLY_TEST = (
    "HECS is set to watch only, so it does not test the battery. "
    "Turn Watch only off under Configure, Your house and Watch only, first."
)
CONTROL_ON = "Control is already on."
TRIAL_RUNNING = "A trial is already running."
NO_TRIAL = "No trial is running."
NO_TEST = "No test is running."
UNTESTED = "The battery control has not been tested. Press Test the battery control."
UNTESTED_NOTE = (
    "HECS was updated while it had control. Its battery control has not been "
    "tested yet. Run a battery test when it suits you."
)
PRICE_OLD = "The price is out of date, so HECS is not acting on it."
TRIAL_ID = f"{DOMAIN}_trial"
TEST_ID = f"{DOMAIN}_test"
UNTESTED_ID = f"{DOMAIN}_untested"
CHANGED_NOTE = (
    "The inverter or battery settings changed after the battery test passed. "
    "Run the battery test again, so HECS knows the battery still does what it asks."
)
# The settings a battery test proves. A change to any of them needs a new test.
TESTED_SETTINGS = (
    CONF_INVERTER,
    CONF_INVERTER_ROLES,
    CONF_INVERTER_ACTIONS,
    CONF_HOST,
    CONF_BATTERY_POWER,
    CONF_BATTERY_CHARGE,
    CONF_BATTERY_DISCHARGE,
    CONF_BATTERY_FLIP,
    CONF_BATTERY_SOC,
    CONF_BATTERY_LAYOUT,
)


def fingerprint(options: Mapping[str, Any]) -> str:
    """A short fingerprint of the settings a battery test proves. Never raises."""
    chosen = {key: options.get(key) for key in TESTED_SETTINGS}
    connections = options.get(CONF_LINKS)
    if isinstance(connections, list | tuple) and connections:
        # Port and unit identify which inverter receives the order. Neither a
        # password nor a cosmetic rename changes what the owner has tested.
        fields = (CONF_DRIVER, CONF_HOST, CONF_PORT, CONF_UNIT, "serial", "modes")
        chosen[CONF_LINKS] = [
            {k: link.get(k) for k in fields}
            for link in connections
            if isinstance(link, Mapping)
        ]
    try:
        text = json.dumps(chosen, sort_keys=True, default=str)
    except (TypeError, ValueError):
        # Keys of mixed types cannot be sorted: a stable text all the same.
        text = repr(sorted((str(k), repr(v)) for k, v in chosen.items()))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# Readings that pass through a spike filter. Each one only goes one way.
SPIKY = ("grid_in", "grid_out", "pv", "batt_in", "batt_out", "load")
# Power meters that are unknown for acting once they go quiet.
FAST = {
    "grid": (CONF_GRID_POWER, CONF_GRID_IMPORT, CONF_GRID_EXPORT),
    "solar": (CONF_SOLAR_POWER,),
    "battery": (CONF_BATTERY_POWER, CONF_BATTERY_CHARGE, CONF_BATTERY_DISCHARGE),
}
FAST_FIELDS = {
    "grid": ("grid_in", "grid_out"),
    "solar": ("pv",),
    "battery": ("batt_in", "batt_out"),
}
FAST_NAMES = {
    "grid": "The grid meter",
    "solar": "The solar meter",
    "battery": "The battery power meter",
}
SLOW_NAMES = {"soc": "The battery level", "indoor": "The indoor temperature"}
# Problems this module looks after. Each tick they are cleared and set again.
KEYS = (
    "aside",
    "curtail",
    "untested",
    *(f"stale_{name}" for name in FAST),
    *(f"stale_{name}" for name in SLOW_NAMES),
)
# Weather services give gusts in their own unit. To km/h.
WIND_UNITS = {"km/h": 1.0, "m/s": 3.6, "mph": 1.609344, "kn": 1.852, "ft/s": 1.09728}


def _ids(value: Any) -> list[str]:
    """Entity ids from an option that holds one or several."""
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list | tuple):
        return [v for v in value if isinstance(v, str) and v]
    return []


def _count(number: int, word: str) -> str:
    return f"{number} {word}" if number == 1 else f"{number} {word}s"


def _iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return dt_util.utc_from_timestamp(ts).isoformat(timespec="seconds")


def _pick(attributes: Mapping[str, Any], keys: Iterable[str]) -> Any:
    lowered = {str(k).lower(): v for k, v in attributes.items()}
    return next((lowered[k] for k in keys if lowered.get(k) is not None), None)


def _saved_sign(raw: Any, other: tuple[float, str]) -> tuple[float, str]:
    """When a source told of a storm, and its words. `other` when unreadable."""
    if isinstance(raw, list | tuple) and len(raw) == 2:
        at, text = saved_number(raw[0], float("nan")), raw[1]
        if isfinite(at) and isinstance(text, str) and text:
            return min(at, other[0]), text
    return other


def _sentence(text: str) -> str:
    """A sentence ends with a full stop. Nothing stays nothing."""
    text = text.strip()
    return text if not text or text.endswith((".", "?")) else f"{text}."


def _night(hub: HecsCoordinator) -> bool:
    sun = hub.hass.states.get("sun.sun")
    if sun is not None:
        return sun.state == "below_horizon"
    return not 5 <= dt_util.now().hour < 20


class Guard:
    """Keeps the new safety features out of the coordinator's way."""

    def __init__(self, hub: HecsCoordinator) -> None:
        """Start with nothing on."""
        self.hub = hub
        self.selftest = SelfTest()
        self.outside = OutsideWatch()
        self.curtail = Curtail()
        self.limit_id: str | None = None  # the export limit HECS last wrote to
        self.storm_watch = StormWatch()
        self.storm_source: str | None = None
        self.trial_until: float | None = None
        self.trial_pending = False
        self.trial_orders = 0
        self.trial_misses = 0
        self.released = False  # the one order that gave the battery back when aside
        self._modes_seen: dict[str, str] = {}  # the last mode each entity showed
        self._mode_changed: set[str] = set()  # those with another one since the order
        self._unfollow: CALLBACK_TYPE | None = None
        # Updated from a version without the test, with control already on: the
        # missing test is a note, not a problem, until the owner turns control on.
        self.quiet = False
        self.filters = {name: SpikeFilter() for name in SPIKY}
        self.accepted: dict[str, float] = {}
        self.jump = JumpGuard()
        self.unconfirmed_soc: float | None = None
        self.fast = Stale(SOURCE_STALE_S)
        self.slow = Stale(SLOW_STALE_S)
        self.stale_fast: dict[str, int] = {}
        self.stale_slow: dict[str, int] = {}
        self.price_old = False
        self.sell_old = False
        self._forecast: str | None = None
        self._forecast_due = 0.0
        self._signs: dict[
            str, tuple[float, str]
        ] = {}  # the last storm each one told of
        self._was_testing = False
        self._logged: set[str] = set()
        # v2 W: what the phone has been told, so each alert goes once per event
        self.silent: set[str] = set()  # levels and temperatures told as stopped
        self.negative = False  # a price below zero has been told
        self.stopped = False  # the owner stopped the test: no result to tell
        self._put_back = False  # a test ended blind, and its last order may stand
        self.storm_told: str | None = None  # v2 W: the storm message on the phone
        self.tested_for: str | None = None  # the settings of the last test

    # ------------------------------------------------------------- saving

    def dump(self) -> dict[str, Any]:
        """State worth keeping across a restart."""
        return {
            "selftest": self.selftest.dump(),
            "outside": self.outside.dump(),
            "curtail": {**self.curtail.dump(), "entity": self.limit_id},
            "storm": {
                **self.storm_watch.dump(),
                "signs": {key: list(sign) for key, sign in self._signs.items()},
            },
            "storm_source": self.storm_source,
            "trial": {
                "until": self.trial_until,
                "pending": self.trial_pending,
                "orders": self.trial_orders,
                "misses": self.trial_misses,
            },
            "released": self.released,
            "quiet": self.quiet,
            "tested_for": self.tested_for,
            "modes": {
                "seen": dict(self._modes_seen),
                "changed": sorted(self._mode_changed),
            },
        }

    def load(self, data: Any) -> None:
        """Restore, ignoring anything malformed. Runs after the settings."""
        if data is None and self._untested():
            # Saved by a version before the test, with control on. The update
            # must not raise a new problem: say it once, as information.
            self.quiet = True
            persistent_notification.async_create(
                self.hub.hass,
                UNTESTED_NOTE,
                title="HECS battery test",
                notification_id=UNTESTED_ID,
            )
            return
        if not isinstance(data, dict):
            return
        try:
            self._load(data)
        except (TypeError, ValueError, OverflowError):
            # Saved state nobody can read is worth less than starting clean.
            self.__dict__.update(Guard(self.hub).__dict__)

    def _load(self, data: dict[str, Any]) -> None:
        self.selftest.load(data.get("selftest"))
        self._was_testing = self.selftest.active
        self.outside.load(data.get("outside"))
        held = data.get("curtail")
        self.curtail.load(held)
        limit = held.get("entity") if isinstance(held, dict) else None
        self.limit_id = limit if isinstance(limit, str) else None
        self.storm_watch.load(data.get("storm"))
        source = data.get("storm_source")
        self.storm_source = source if source in (WARNING, FORECAST) else None
        # A source that is away after the restart did not take its storm back.
        sign = (self.storm_watch.found_at or 0.0, self.storm_watch.text or "")
        keys = _ids(self.hub.options.get(CONF_WARNING_ENTITIES))
        storm = data.get("storm")
        told = storm.get("signs") if isinstance(storm, dict) else None
        if isinstance(told, dict):
            # Also after a long power cut: _storm_sign knows how old each one is.
            self._signs = {
                key: _saved_sign(told[key], sign)
                for key in (*keys, FORECAST)
                if key in told
            }
        elif self.storm_on():  # saved by a version that did not keep them
            self._signs = dict.fromkeys(
                keys if self.storm_source == WARNING else [FORECAST], sign
            )
        raw = data.get("trial")
        trial: dict[str, Any] = raw if isinstance(raw, dict) else {}
        until = saved_number(trial.get("until"), float("nan"))
        self.trial_until = until if isfinite(until) else None
        self.trial_pending = trial.get("pending") is True
        self.trial_orders = max(int(saved_number(trial.get("orders"), 0)), 0)
        self.trial_misses = max(int(saved_number(trial.get("misses"), 0)), 0)
        if not self.hub.control:
            # Control was turned off while HECS was away, or Watch only came on.
            self.trial_until = None
        if self.trial_pending and not self.selftest.active:
            self.trial_pending = False
        self.released = data.get("released") is True
        self.quiet = data.get("quiet") is True
        saved = data.get("tested_for")
        self.tested_for = saved if isinstance(saved, str) else None
        self._load_modes(data.get("modes"))
        if self.selftest.passed is not True:
            return
        if self.tested_for is None:
            # Passed in a version that did not keep this: trust it for these settings.
            self.tested_for = self.settings_print()
        elif self.tested_for != self.settings_print():
            # The inverter or battery was set up again: the old pass proves nothing.
            self.selftest = SelfTest()
            self.tested_for = None
            # News, not the old upgrade notice: Health may remind again.
            self.quiet = False
            if self._untested():
                # Only when a test can run now. In Watch only or with control off
                # the test result shows "not run" and nothing asks for more.
                persistent_notification.async_create(
                    self.hub.hass,
                    CHANGED_NOTE,
                    title="HECS battery test",
                    notification_id=UNTESTED_ID,
                )

    def settings_print(self) -> str:
        """A short fingerprint of the settings a battery test proves."""
        return fingerprint(self.hub.options)

    # ------------------------------------------------------------ readings

    def clean(self, now: float, m: Meters) -> Meters:
        """The meters with spikes, level jumps and quiet sources taken out."""
        hub = self.hub
        limit = hub.options.get(CONF_IMPORT_LIMIT)
        step = float(limit) if limit else SPIKE_STEP_KW
        changes: dict[str, Any] = {}
        for name in SPIKY:
            value = getattr(m, name)
            if value is None:
                continue
            spike = self.filters[name]
            spike.max_step = step
            if spike.accept(value):
                self.accepted[name] = value
            elif name in self.accepted:
                changes[name] = self.accepted[name]
        if m.soc is not None:
            changes["soc"] = self.jump.read(now, m.soc)
        # A jump cannot authorise an order. It can still stop one before
        # the five-minute confirmation window ends.
        self.unconfirmed_soc = m.soc if self.jump.doubted else None
        reported: dict[str, float | None] = {}
        for name, sources in FAST.items():
            if name == "solar" and (not hub.has_solar or _night(hub)):
                continue
            if name == "battery" and not hub.has_battery:
                continue
            # Every phase and direction contributes to a sum. Ignore any
            # leftover sensors from the other layout when checking freshness.
            keys = sources
            if name in ("grid", "battery"):
                layout = CONF_GRID_LAYOUT if name == "grid" else CONF_BATTERY_LAYOUT
                keys = (
                    sources[1:]
                    if hub.options.get(layout) == LAYOUT_SPLIT
                    else sources[:1]
                )
            ids = [e for key in keys for e in _ids(hub.options.get(key))]
            age = readings.age(hub.hass, ids, oldest=True)
            reported[name] = None if age is None else now - age
        quiet = self.fast.check(now, reported)
        self.stale_fast = {}
        missing = list(m.missing)
        for name in quiet:
            when = reported.get(name)
            self.stale_fast[name] = round((now - (when or now)) / 60)
            for field_name in FAST_FIELDS[name]:
                changes[field_name] = None
            if name not in missing and "fresh readings" not in missing:
                # When every meter is quiet the older, plainer reason says it all.
                missing.append(name)
        changes["missing"] = tuple(missing)
        self._slow(now)
        m = replace(m, **changes)
        hub.battery.look(
            batt_in=m.batt_in,
            batt_out=m.batt_out,
            grid_in=m.grid_in,
            grid_out=m.grid_out,
            pv=m.pv,
        )
        return m

    def _slow(self, now: float) -> None:
        """Levels and temperatures get an alert. An old battery level also ends sales."""
        hub = self.hub
        sources = {
            "soc": _ids(hub.options.get(CONF_BATTERY_SOC)) if hub.has_battery else [],
            "indoor": _ids(hub.options.get(CONF_INDOOR)),
        }
        reported: dict[str, float | None] = {}
        for name, ids in sources.items():
            age = readings.age(hub.hass, ids)
            reported[name] = None if age is None else now - age
        self.stale_slow = {
            name: round((now - (reported.get(name) or now)) / 3600)
            for name in self.slow.check(now, reported)
        }
        # v2 W: one message per level or temperature, taken away when it reports.
        # A quiet power meter is already told by the alerts as a stopped reading.
        push = hub.push
        for name in sorted(self.stale_slow.keys() - self.silent):
            push.news(
                PUSH_SOURCE_SILENT,
                part=name,
                name=SLOW_NAMES[name],
                hours=self.stale_slow[name],
            )
        for name in sorted(self.silent - self.stale_slow.keys()):
            push.clear(PUSH_SOURCE_SILENT, part=name)
        self.silent = set(self.stale_slow)

    def refused(self) -> dict[str, int]:
        """How many readings each spike filter refused, for diagnostics."""
        return {name: spike.rejected for name, spike in self.filters.items()}

    # --------------------------------------------------------------- prices

    def check_prices(self, here: datetime) -> bool:
        """Drop a live price that is out of date. True when buying is affected."""
        hub = self.hub
        plan = hub.options.get(CONF_PLAN) or {}
        self.price_old = self.sell_old = False
        if plan.get(CONF_PLAN_TYPE) != PLAN_LIVE:
            return False
        tariff = hub.tariff
        if self._price_old(plan.get(CONF_LIVE_IMPORT)):
            self.price_old = True
            tariff.dynamic_import = [
                r for r in tariff.dynamic_import if not r[0] <= here < r[1]
            ]
        if self._price_old(plan.get(CONF_LIVE_EXPORT)):
            self.sell_old = True
            tariff.dynamic_export = [
                r for r in tariff.dynamic_export if not r[0] <= here < r[1]
            ]
        return self.price_old

    def _price_old(self, entity_id: Any) -> bool:
        """Whether a live price entity has stopped reporting.

        Old is three of its own price intervals, or 90 minutes when it does not
        say how long a price lasts. An event entity only reports when a new day
        of prices is out, and its list carries its own times, so it never counts.
        """
        if not isinstance(entity_id, str) or entity_id.startswith("event."):
            return False
        state = self.hub.hass.states.get(entity_id)
        if state is None or state.state in ("unavailable", "unknown"):
            # Away is already handled: the kept table, or the fallback price.
            return False
        age = (dt_util.utcnow() - state.last_reported).total_seconds()
        start = moment(_pick(state.attributes, START_KEYS))
        end = moment(_pick(state.attributes, END_KEYS))
        limit = PRICE_STALE_S
        if start is not None and end is not None and end > start:
            limit = PRICE_INTERVALS * (end - start).total_seconds()
        return age > limit

    def sell_price(self, here: datetime, data: Data) -> float | None:
        """The selling price now, or None when it is unknown or out of date."""
        hub = self.hub
        plan = hub.options.get(CONF_PLAN) or {}
        live = plan.get(CONF_PLAN_TYPE) == PLAN_LIVE and plan.get(CONF_LIVE_EXPORT)
        if live and not any(s <= here < e for s, e, _ in hub.tariff.dynamic_export):
            return None
        return data.sell

    # ---------------------------------------------------------------- storm

    async def async_storm(self, now: float) -> None:
        """Read the warnings, and the wind forecast now and then."""
        hub = self.hub
        found, source = None, WARNING
        for entity_id in _ids(hub.options.get(CONF_WARNING_ENTITIES)):
            state = hub.hass.states.get(entity_id)
            said: str | None = None
            if state and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                texts = warning_texts(state.domain, state.state, state.attributes)
                said = storm_in(texts) or ""
            sign = self._storm_sign(now, entity_id, said)
            found = found or sign
        weather = hub.options.get(CONF_GUST_WEATHER)
        if isinstance(weather, str) and weather:
            wait = self._forecast_due - now
            due = wait <= 0 or wait > GUST_EVERY_S  # or the clock was ahead
            if due and hub.hass.state is CoreState.running:
                self._forecast_due = now + GUST_EVERY_S
                self._forecast = await self._gusts(weather)
            sign = self._storm_sign(now, FORECAST, self._forecast)
            if found is None:
                found, source = sign, FORECAST
        if found is not None:
            self.storm_source = source
        self.storm_watch.update(now, found)
        self._storm_news(now)

    def _storm_sign(self, now: float, key: str, said: str | None) -> str | None:
        """The storm one source tells of. `said` is "" for none, None for no answer.

        A storm is also what takes a source away. No answer is not good news, so the
        last sign then counts for a while longer, but not for ever.
        """
        if said:
            self._signs[key] = (now, said)
        elif said is None and key in self._signs:
            at, last = self._signs[key]
            at = min(at, now)  # noted while the clock was ahead
            self._signs[key] = (at, last)
            if now - at >= STORM_UNREAD_S:
                del self._signs[key]
        else:
            self._signs.pop(key, None)
        if said is None and self.hub.hass.state is not CoreState.running:
            return None  # it may still be loading, and nothing is sent before that
        return self._signs[key][1] if key in self._signs else None

    # v2 W
    def _storm_news(self, now: float) -> None:
        """Tell once when the storm watch turns on. Take it away when it ends.

        Only a battery HECS steers is kept at the storm reserve, so the words
        follow that: they change when Control or Watch only does.
        """
        push = self.hub.push
        key: str | None = None
        if self.storm_watch.on(now):
            key = PUSH_STORM_WATCH if self._steering(now) else PUSH_STORM_SEEN
        if key == self.storm_told:
            return
        if self.storm_told is not None:
            push.clear(self.storm_told)
        self.storm_told = key
        if key is not None:
            push.news(key, reason=_sentence(self.storm_watch.reason(now) or ""))

    def _steering(self, now: float) -> bool:
        """Whether HECS steers the battery now, so the plan's reserve is kept."""
        hub = self.hub
        return (
            hub.has_battery
            and hub.control
            and not hub.watch_only
            and hub.inverter.preset is not None
            and self.aside(now) is None
        )

    async def _gusts(self, entity_id: str) -> str | None:
        """Strong wind in the hourly forecast. "" for none, None for no forecast."""
        hass = self.hub.hass
        try:
            async with asyncio.timeout(FORECAST_WITHIN_S):
                answer = await hass.services.async_call(
                    "weather",
                    "get_forecasts",
                    {"entity_id": entity_id, "type": "hourly"},
                    blocking=True,
                    return_response=True,
                )
            state = hass.states.get(entity_id)
            unit = state.attributes.get("wind_speed_unit") if state else None
            scale = WIND_UNITS.get(str(unit), 1.0)
            reply: Any = answer or {}
            items: Any = (reply.get(entity_id) or {}).get("forecast") or []
            points: list[tuple[datetime, float | None, str | None]] = []
            for item in items:
                when = moment(item.get("datetime"))
                gust = item.get("wind_gust_speed")
                if when is None:
                    continue
                when = dt_util.as_local(when)  # the reason names the owner's day
                speed = gust * scale if isinstance(gust, int | float) else None
                condition = item.get("condition")
                points.append(
                    (when, speed, condition if isinstance(condition, str) else None)
                )
            if not points:
                return None
            return gust_ahead(points, dt_util.utcnow()) or ""
        except (*REFUSED, *NO_ANSWER, AttributeError) as err:
            _LOGGER.debug("No wind forecast from %s: %s", entity_id, err)
        except Exception:
            # The weather integration may raise anything, and HECS must go on.
            self._fault_once("gusts", "Reading the wind forecast went wrong")
        return None

    def storm_on(self) -> bool:
        """Whether the storm watch keeps the storm reserve now."""
        return self.storm_watch.on(dt_util.utcnow().timestamp())

    def storm_note(self, reason: str, *, switch: bool) -> str:
        """Say what the storm watch found when it is why the reserve is kept."""
        now = dt_util.utcnow().timestamp()
        found = self.storm_watch.reason(now)
        if switch or found is None or "storm reserve" not in reason:
            return reason
        return f"{reason}. Storm reserve: {found}"

    # -------------------------------------------------------------- battery

    def watch_battery(self, now: float, m: Meters, problem: str | None) -> None:
        """Look for another controller, after the battery's own check."""
        hub = self.hub
        found = hub.battery.problem
        testing = self.selftest.active
        before = self.aside(now) is not None  # v2 W: also before three give-ups
        aside_at_start = self.outside.aside(now)  # a give-up below counts too
        if found and not problem and not testing:
            # The battery ignored an order five times in a row.
            self.outside.gave_up(now, found)
            if self.trial_until is not None:
                self.trial_misses += 1
        was_aside = self.outside.aside(now)
        steering = hub.control and hub.inverter.preset is not None
        self.outside.update(
            now,
            mode=hub.battery.mode if hub.battery.owned else SELF_USE,
            in_control=steering and not testing and not was_aside,
            battery_in=m.batt_in,
            battery_out=m.batt_out,
            grid_in=m.grid_in,
            grid_out=m.grid_out,
            soc=m.soc,
            pv=m.pv,
        )
        if self.outside.aside(now) and not aside_at_start:
            hub.save_soon()
        # v2 W: tell the phone once as HECS steps aside, and take it away after.
        after = self.aside(now) is not None
        if after and not before:
            hub.push.news(PUSH_STEPPED_ASIDE, reason=self.outside.aside_reason or "")
        elif before and not after:
            hub.push.clear(PUSH_STEPPED_ASIDE)
        if not self.outside.aside(now):
            # The next time HECS steps aside it gives the battery back once more.
            self.released = False

    def give_back(self) -> bool:
        """Whether HECS has only now stepped aside and still has to give the battery back.

        The order goes out once. The battery step repeats it only while it has not
        arrived: a second controller is steering, and any other write would fight it.
        """
        if self.released:
            return False
        self.released = True
        self.hub.save_soon()
        return True

    def aside(self, now: float) -> str | None:
        """Why HECS only watches the battery now, or None."""
        if not self.hub.control:
            return None
        return self.outside.reason(now)

    def _load_modes(self, data: Any) -> None:
        """What the inverter showed since the release that was the last order.

        Any other order, or one that never arrived, is still for HECS to end.
        """
        battery = self.hub.battery
        if battery.mode != SELF_USE or battery.unsent or not isinstance(data, dict):
            return
        seen, changed = data.get("seen"), data.get("changed")
        if isinstance(seen, dict) and isinstance(changed, list):
            self._modes_seen = {
                key: mode for key, mode in seen.items() if isinstance(mode, str)
            }
            self._mode_changed = {key for key in self._modes_seen if key in changed}

    def taken_over(self) -> bool:
        """Whether the inverter got another mode after HECS gave the battery back.

        HECS then leaves it alone. Only a mode that an entity shows can tell. While the
        entity is away its last mode counts, so the same mode after that is no other one.
        """
        if self.hub.battery.mode != SELF_USE:
            return False
        entities = self._mode_entities()
        if self._unfollow is None and self._changed_while_away(entities):
            return True
        return any(
            entity_id in self._mode_changed
            and match_option([self._modes_seen[entity_id]], normal) is None
            for entity_id, normal in entities.items()
        )

    def _changed_while_away(self, entities: dict[str, tuple[str, ...]]) -> bool:
        """Compare with the modes from before a restart, until HECS sends an order.

        True while a mode that was normal cannot be read yet. The release had worked,
        so a charge on the meters may be the owner's. HECS waits for the entity.
        """
        waiting = False
        for entity_id, normal in entities.items():
            seen = self._modes_seen.get(entity_id)
            if seen is None:
                continue  # never read, so nobody can tell what is different
            state = self.hub.hass.states.get(entity_id)
            self._note_mode(state)
            if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                waiting |= match_option([seen], normal) is not None
        return waiting and not self.hub._closing

    def _mode_entities(self) -> dict[str, tuple[str, ...]]:
        """The entities that show the inverter's mode, each with its names for normal."""
        preset = self.hub.inverter.preset
        return {
            entity_id: step.value
            for step in (preset.modes.get(SELF_USE, ()) if preset else ())
            if isinstance(step, Step) and isinstance(step.value, tuple)
            for entity_id in _ids(self.hub.inverter.roles.get(step.role))
        }

    def _follow_modes(self) -> None:
        """From this order on, note each mode that really changes."""
        entities = self._mode_entities()
        if entities and self._unfollow is None:
            self._unfollow = async_track_state_change_event(
                self.hub.hass, entities, self._mode_shown
            )
        for entity_id in entities:
            self._note_mode(self.hub.hass.states.get(entity_id))
        self._mode_changed.clear()

    @callback
    def _mode_shown(self, event: Event[EventStateChangedData]) -> None:
        before = len(self._mode_changed)
        self._note_mode(event.data["new_state"])
        if len(self._mode_changed) > before and self.hub.battery.mode == SELF_USE:
            self.hub.save_soon()  # the next start has to know that the release worked

    def _note_mode(self, state: State | None) -> None:
        """Remember what an entity shows. While it is away the last mode still counts."""
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        if self._modes_seen.get(state.entity_id) != state.state:
            self._modes_seen[state.entity_id] = state.state
            self._mode_changed.add(state.entity_id)

    def test_order(self, now: float, m: Meters) -> tuple[str, float, float, str] | None:
        """The battery order of a running test: mode, kW, target and reason."""
        test = self.selftest
        if not test.active:
            self._was_testing = False
            if self._put_back:
                # The end of a test does not wait for the plan's next change.
                self._put_back = False
                battery = self.hub.battery
                ours = battery.owned and battery.mode != SELF_USE
                if ours and not self.hub.watch_only:
                    return SELF_USE, 0.0, 100.0, STOPPED
            return None
        hub = self.hub
        if hub.inverter.preset is None or hub.watch_only:
            # The inverter was taken out of the settings, or HECS only watches.
            # Nothing can be sent.
            test.cancel(now)
            test.tick(now, Reading(m.batt_in, m.batt_out, m.soc))
            self._finished()
            return None
        self._was_testing = True
        # v2 X2: what the battery takes during the test, and while it settles
        # after, says nothing about how it charges by itself.
        hub.foresight.busy_until(now + TEST_SETTLE_S)
        reading = Reading(m.batt_in, m.batt_out, m.soc)
        order = test.tick(now, reading)
        # A fixed-power proof is meaningless if it no longer fits. Do not
        # send it at a different power or keep selling without permission.
        if (
            order is not None
            and order.mode in (CHARGE, EXPORT)
            and (
                self.jump.doubted
                or order.kw > hub.battery_room(order.mode, m)
                or (order.mode == EXPORT and not self._may_sell())
            )
        ):
            test.cancel(now)
            order = test.tick(now, reading)
        if not test.active:
            self._finished()
        if order is None:
            return None
        spec = hub.battery_spec()
        floor = max(hub.reserve_soc, spec.min_soc)
        target = {CHARGE: spec.max_soc, EXPORT: floor}.get(order.mode, 100.0)
        if order.mode == HOLD:
            target = m.soc if m.soc is not None else floor
        return order.mode, order.kw, target, order.reason

    def _finished(self) -> None:
        """A test just ended: start the trial on a pass, or say why not."""
        self._was_testing = False
        hub = self.hub
        hub.save_soon()
        test = self.selftest
        if test.passed is True:
            self.tested_for = self.settings_print()
            persistent_notification.async_dismiss(hub.hass, UNTESTED_ID)
        # v2 W: the result in words, passed or not. A stop the owner pressed is
        # no result worth a message.
        if not self.stopped:
            hub.push.news(PUSH_SELF_TEST, repeat=timedelta(0), text=test.summary)
        self.stopped = False
        if not self.trial_pending:
            return
        self.trial_pending = False
        if test.passed is True and not hub.control and not hub.watch_only:
            self._begin_trial(dt_util.utcnow().timestamp())
            return
        persistent_notification.async_create(
            hub.hass,
            f"The battery test did not pass, so the trial did not start. {test.summary}",
            title="HECS trial of control",
            notification_id=TRIAL_ID,
        )

    def blind(self, now: float) -> None:
        """The meters went away: a running test cannot judge anything."""
        if self.selftest.active:
            self.selftest.cancel(now)
            # The coordinator puts the battery back itself when this lasts. When
            # the meters are back sooner, test_order does it.
            self.selftest.tick(now, Reading(None, None, None))
            self._finished()
            self._put_back = True

    def sent(self) -> None:
        """A battery order went out. Counted for the trial's report."""
        if self.trial_until is not None:
            self.trial_orders += 1
        self._follow_modes()

    # -------------------------------------------------------------- buttons

    def _may_sell(self) -> bool:
        """Whether the battery test may sell: allowed, and the level is not old."""
        return (
            self.hub.allow_export
            and not no_export(self.hub.options)
            and "soc" not in self.stale_slow
        )

    def _modes(self) -> list[str]:
        hub = self.hub
        return [
            mode
            for mode in (HOLD, CHARGE, EXPORT)
            if hub.inverter.can(mode) and (mode != EXPORT or self._may_sell())
        ]

    def _start_test(self, now: float) -> None:
        hub = self.hub
        if hub.inverter.preset is None:
            raise HomeAssistantError(NO_INVERTER)
        if hub.watch_only:
            raise HomeAssistantError(WATCH_ONLY_TEST)
        m = hub.data.meters
        spec = hub.battery_spec()
        why = self.selftest.start(
            now,
            self._modes(),
            Reading(m.batt_in, m.batt_out, m.soc),
            reserve_soc=max(hub.reserve_soc, spec.min_soc),
            max_soc=spec.max_soc,
            test_kw=TEST_KW,
        )
        if why:
            raise HomeAssistantError(why)
        self.tested_for = self.settings_print()  # what this test runs on
        self._was_testing = True
        self.stopped = False  # v2 W
        persistent_notification.async_dismiss(hub.hass, TEST_ID)

    async def async_test(self) -> None:
        """Start the battery test."""
        self._start_test(dt_util.utcnow().timestamp())
        self._changed()

    async def async_stop_test(self) -> None:
        """Stop the battery test. The next update puts the battery back."""
        if not self.selftest.active:
            raise HomeAssistantError(NO_TEST)
        self.selftest.cancel(dt_util.utcnow().timestamp())
        self.trial_pending = False
        self.stopped = True  # v2 W
        self._changed()

    async def async_take_back(self) -> None:
        """The owner says HECS is in charge again."""
        self.outside.take_back(dt_util.utcnow().timestamp())
        self.released = False
        self.hub.data.problems.pop("aside", None)
        self.hub.push.clear(PUSH_STEPPED_ASIDE)  # v2 W
        self._changed()

    async def async_try(self) -> None:
        """Turn control on for a day, after a passed test."""
        hub = self.hub
        if hub.inverter.preset is None:
            raise HomeAssistantError(NO_INVERTER_TRIAL)
        if hub.watch_only:
            raise HomeAssistantError(WATCH_ONLY)
        if hub.control:
            raise HomeAssistantError(CONTROL_ON)
        if self.trial_pending or self.trial_until is not None:
            raise HomeAssistantError(TRIAL_RUNNING)
        now = dt_util.utcnow().timestamp()
        if self.selftest.passed is not True:
            if not self.selftest.active:
                self._start_test(now)
            self.trial_pending = True
            self._changed()
            return
        self._begin_trial(now)

    async def async_end_trial(self) -> None:
        """End the trial now."""
        if self.trial_until is None:
            if not self.trial_pending:
                raise HomeAssistantError(NO_TRIAL)
            self.trial_pending = False
            self._changed()
            return
        self._end_trial()

    def _begin_trial(self, now: float) -> None:
        hub = self.hub
        hub.control = True
        self.trial_until = now + TRIAL_S
        self.trial_orders = self.trial_misses = 0
        self._changed()

    def _end_trial(self) -> None:
        hub = self.hub
        orders, misses = self.trial_orders, self.trial_misses
        self.trial_until = None
        self.trial_pending = False
        hub.control = False
        persistent_notification.async_create(
            hub.hass,
            f"The trial of control is over and Control is off again. HECS sent the "
            f"battery {_count(orders, 'order')}. The battery did not follow "
            f"{_count(misses, 'time')}. Turn Control on to keep it.",
            title="HECS trial of control",
            notification_id=TRIAL_ID,
        )
        self._changed()

    def manual_control(self) -> None:
        """The owner used the Control switch. Either way, a trial is over."""
        self.trial_until = None
        self.trial_pending = False
        # Control turned on from now on gets the full alert while untested.
        self.quiet = False

    def _changed(self) -> None:
        hub = self.hub
        hub.save_soon()
        hub.async_update_listeners()
        hub.replan()

    # --------------------------------------------------------- each update

    def expire_trial(self, now: float) -> None:
        """Revoke trial control before any commands are issued."""
        if self.trial_until is None:
            return
        # Begun while the clock was ahead: a day from now at the latest.
        self.trial_until = min(self.trial_until, now + TRIAL_S)
        if now >= self.trial_until:
            self._end_trial()

    async def async_act(self, now: float, here: datetime, data: Data) -> None:
        """Steer the export limit and report negative prices. Never raises."""
        try:
            await self._curtail(now, here, data)
        except Exception:
            self._fault_once("curtail", "Stopping sales went wrong")
        try:
            self._negative_price(here, data)
        except Exception:
            self._fault_once("negative", "Telling of a price below zero went wrong")

    # v2 W
    def _negative_price(self, here: datetime, data: Data) -> None:
        """Tell once when buying power starts to cost less than nothing."""
        push, price = self.hub.push, data.price
        if price is None or "price" in data.problems:
            # Nobody knows the price now. The fallback is neither above nor below zero.
            return
        if price < 0:
            if not self.negative:
                push.news(
                    PUSH_NEGATIVE_PRICE,
                    price=money(self.hub.hass, price),
                    until=self._below_until(here),
                )
            self.negative = True
            return
        # Also after a restart, when the message may still be on show.
        push.clear(PUSH_NEGATIVE_PRICE, keep_wait=True)
        self.negative = False

    def _below_until(self, here: datetime) -> str:
        """The local time buying power costs something again, in words."""
        tariff = self.hub.tariff
        when: datetime | None = here
        for _ in range(48):
            when = tariff.next_change(when) if when else None
            if when is None or not tariff.is_known(when):
                break  # what a fallback says is no price, so no time can be named
            if tariff.import_rate(when) >= 0:
                return clock(when)
        return "the price changes"

    def _limit(self) -> tuple[str | None, bool]:
        """The export limit to look at, and whether it is the one picked now.

        What HECS took from one setting goes back to that setting, also after the
        owner picked another one or none. Only a setting that no longer exists, as
        after a new name, leaves it to the one picked now.
        """
        hass, old = self.hub.hass, self.limit_id
        raw = self.hub.options.get(CONF_EXPORT_CONTROL)
        chosen = raw if isinstance(raw, str) and raw else None
        owed = self.curtail.saved is not None or self.curtail.pending is not None
        if not owed or old is None or old == chosen:
            return chosen, True
        # While Home Assistant starts, the old setting may only be late.
        if hass.state is CoreState.running and hass.states.get(old) is None:
            return chosen, True
        return old, False

    async def _curtail(self, now: float, here: datetime, data: Data) -> None:
        hub = self.hub
        entity_id, chosen = self._limit()
        if entity_id is None:
            return
        # Off, Watch only, aside or testing: the module only ever puts back the
        # owner's value, and keeps at it until the setting reads it back.
        enabled = (
            chosen
            and bool(hub.options.get(CONF_CURTAIL))
            and hub.control
            and hub.inverter.preset is not None
            and self.aside(now) is None
            and not self.selftest.active
        )
        # It may not be the setting that is picked now, so a message names it.
        state = hub.hass.states.get(entity_id)
        self.curtail.name = state.name if state else entity_id
        write = self.curtail.decide(
            now,
            enabled=enabled,
            sell=self.sell_price(here, data),
            grid_out=data.meters.grid_out,
            current=readings.number(hub.hass, entity_id),
        )
        if write is None:
            return
        self.limit_id = entity_id
        hub.save_soon()
        await self._write(entity_id, write.value)

    async def _write(self, entity_id: str, value: float) -> None:
        """Set the export limit, the same way the battery orders are sent."""
        domain = entity_id.partition(".")[0]
        try:
            async with asyncio.timeout(WRITE_WITHIN_S):
                await self.hub.hass.services.async_call(
                    domain,
                    "set_value",
                    {"entity_id": entity_id, "value": value},
                    blocking=True,
                    context=Context(),
                )
        except Exception as err:
            # The inverter's own integration may raise anything. When HECS stops, the
            # links must still be closed and the value owed must still be saved.
            self._log_once("write", "Could not set the export limit: %s", err)
            return
        self._logged.discard("write")

    def _log_once(self, key: str, text: str, *args: Any) -> None:
        if key in self._logged:
            return
        self._logged.add(key)
        _LOGGER.warning(text, *args)

    def _fault_once(self, key: str, text: str) -> None:
        """A mistake in HECS itself: an error in the log, with where it happened."""
        if key in self._logged:
            return
        self._logged.add(key)
        _LOGGER.exception(text)

    def new_day(self) -> None:
        """Local midnight: a failed stop of sales may be tried again."""
        self.curtail.new_day()

    async def async_close(self) -> None:
        """Put the export limit back when HECS stops.

        First, a car or load that was just deleted or given another switch is
        stopped. That needs the same moment: no update runs, nothing is saved yet.
        The value stays owed in the saved state, so the next start reads the
        setting and writes it again if it did not take. A value the owner set in
        the meantime is left alone.
        """
        if self._unfollow is not None:
            self._unfollow()
            self._unfollow = None
        self._mode_changed.clear()  # a hand back is an order too
        await self.hub.care.async_close()
        entity_id, _chosen = self._limit()
        if entity_id is None:
            return
        write = self.curtail.close(
            dt_util.utcnow().timestamp(), readings.number(self.hub.hass, entity_id)
        )
        if write is not None:
            self.limit_id = entity_id
            await self._write(entity_id, write.value)

    # -------------------------------------------------------------- health

    def problems(self, now: float, data: Data) -> None:
        """Set this module's problems again, in plain words."""
        problems = data.problems
        for key in KEYS:
            problems.pop(key, None)
        if (why := self.aside(now)) is not None:
            problems["aside"] = why
        if self._untested():
            problems["untested"] = UNTESTED
        message = self.curtail.message
        if message and message != HAND_NOTE:
            # A stop that did not work, or a value still being put back. The
            # owner's own change is not a problem: it is shown on the sensor.
            problems["curtail"] = message
        for name, minutes in self.stale_fast.items():
            problems[f"stale_{name}"] = (
                f"{FAST_NAMES[name]} has not reported for {minutes} minutes."
            )
        for name, hours in self.stale_slow.items():
            problems[f"stale_{name}"] = (
                f"{SLOW_NAMES[name]} has not reported for {hours} hours."
            )

    def _untested(self) -> bool:
        """Control is on, and the battery control has not passed a test."""
        hub = self.hub
        test = self.selftest
        return (
            hub.control
            and not self.quiet
            and hub.has_battery
            and hub.inverter.preset is not None
            and not test.active
            and test.passed is not True
        )

    # ------------------------------------------------------------ entities

    def test_state(self) -> str:
        """The test sensor's state."""
        test = self.selftest
        if test.active:
            return RUNNING
        if not test.results:
            return NOT_RUN
        verdict = test.passed
        if verdict is None:
            return UNCLEAR
        return PASSED if verdict else FAILED

    def test_attrs(self) -> dict[str, Any]:
        """The test sensor's attributes."""
        test = self.selftest
        return {
            "steps": [
                {"mode": s.mode, "result": s.result, "note": s.note}
                for s in test.results
            ],
            "summary": test.summary,
            "finished": _iso(test.finished_at),
        }

    def trial_ends(self) -> datetime | None:
        """When the trial ends, or None."""
        if self.trial_until is None:
            return None
        return dt_util.utc_from_timestamp(self.trial_until)

    def aside_attrs(self) -> dict[str, Any]:
        """The stepped aside sensor's attributes."""
        now = dt_util.utcnow().timestamp()
        return {
            "until": _iso(self.outside.until(now)),
            "reason": self.outside.reason(now),
        }

    def curtail_attrs(self) -> dict[str, Any]:
        """The selling stopped sensor's attributes."""
        return {
            "state": self.curtail.state,
            "note": self.curtail.note,
        }

    def storm_attrs(self) -> dict[str, Any]:
        """The storm watch sensor's attributes."""
        now = dt_util.utcnow().timestamp()
        on = self.storm_watch.on(now)
        return {
            "reason": self.storm_watch.reason(now),
            "source": self.storm_source if on else None,
        }
