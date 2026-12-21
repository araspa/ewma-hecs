# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Reads and switches the cars and flexible loads."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

import probatio as vol
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script, async_validate_actions_config
from homeassistant.util.unit_conversion import TemperatureConverter

from . import readings
from .const import (
    CONF_BOOST,
    CONF_CAR_KWH,
    CONF_COOL_TO,
    CONF_CURRENT,
    CONF_DAILY_MINUTES,
    CONF_DONE,
    CONF_EMPTY_SUN,
    CONF_ENTITY,
    CONF_FROM,
    CONF_FROM_BATTERY,
    CONF_GRID_SOC,
    CONF_HEAT_TO,
    CONF_KIND,
    CONF_KW,
    CONF_LEARN_READY,
    CONF_LIMIT_ENTITY,
    CONF_MAX_AMPS,
    CONF_MIN_AMPS,
    CONF_MIN_OFF,
    CONF_MIN_ON,
    CONF_NAME,
    CONF_PHASES,
    CONF_PLUGGED,
    CONF_POWER,
    CONF_SOC,
    CONF_START,
    CONF_STOP,
    CONF_SUN_SHARE,
    CONF_SWITCH,
    CONF_TIMER_END,
    CONF_TIMER_START,
    CONF_TO,
    CONF_TOO_COLD,
    CONF_TOO_HOT,
    CONF_TRACKER,
    CONF_VOLTS,
    CONF_WAKE,
    CONF_WATER_TEMP,
    DOMAIN,
    KIND_AC,
    KIND_OTHER,
    KIND_POOL,
)
from .core.carcare import MARGIN, DepartLearner, SocCarry, TimerWriter
from .core.ev import (
    NOW,
    CarCommand,
    CarController,
    CarSpec,
    CarState,
    MeterMatch,
    PackLearner,
)
from .core.hygiene import JumpGuard
from .core.loads import LoadCommand, LoadController, LoadSpec
from .core.pool import PoolNeed
from .core.raised import Raised
from .core.session import Sessions
from .core.tariff import parse_time

_LOGGER = logging.getLogger(__name__)

CHARGING_KW = 0.3
CARRY_KW = 1.0  # with no word from the car, less than this may be it heating itself
RESEND_S = 90.0
MAX_TRIES = 3
# v2 W: the charger still shows no power after every try to start it
NOT_STARTING = "The car did not start charging when asked"
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def tracker_home(hass: HomeAssistant, tracker: str | None) -> bool | None:
    """Read the current location, keeping an unavailable tracker unknown."""
    value = readings.text(hass, tracker)
    if not tracker or value is None:
        return None
    return value.lower() == ("on" if tracker.startswith("binary_sensor.") else "home")


async def run_actions(
    hass: HomeAssistant,
    sequence: list[dict[str, Any]],
    name: str,
    variables: dict[str, Any],
    context: Context | None,
    *,
    tracker: str | None = None,
) -> None:
    """Run actions the owner chose in the settings."""
    steps = await async_validate_actions_config(hass, cv.SCRIPT_SCHEMA(sequence))
    if tracker and tracker_home(hass, tracker) is not True:
        return
    script = Script(hass, steps, name, DOMAIN)
    await script.async_run(variables, context)


async def switch(
    hass: HomeAssistant, entity_id: str, on: bool, context: Context | None
) -> None:
    """Turn a switch-like entity on or off."""
    domain = entity_id.partition(".")[0]
    service = "press" if domain in ("button", "input_button") else None
    service = service or ("turn_on" if on else "turn_off")
    await hass.services.async_call(
        domain, service, {ATTR_ENTITY_ID: entity_id}, blocking=True, context=context
    )


@dataclass
class Car:
    """One car and its charger."""

    hass: HomeAssistant
    key: str
    data: Mapping[str, Any]
    control: CarController = field(init=False)
    mode: str = "solar"
    target_soc: float = 80.0
    ready_by: time = field(default_factory=lambda: time(7, 0))
    state: CarState = field(default_factory=lambda: CarState(None, None))
    command: CarCommand = field(
        default_factory=lambda: CarCommand(None, 0, "Starting up")
    )
    next_start: Any = None
    short_kwh: float = 0.0
    tries: int = 0
    sent_at: float = float("-inf")
    sent_amps: int = 0
    stopping: int = 0
    problem: str | None = None
    before: str | None = None  # the mode to go back to after "charge now"
    pack: PackLearner = field(default_factory=PackLearner)
    match: MeterMatch = field(default_factory=MeterMatch)
    grid_soc: float = 100.0  # bought power fills it no higher than this
    raw_soc: float | None = None  # the car's own reading, before it is carried on
    guard: JumpGuard = field(default_factory=JumpGuard)
    carry: SocCarry = field(default_factory=SocCarry)
    depart: DepartLearner = field(default_factory=DepartLearner)
    limit: Raised = field(default_factory=Raised)
    timer: TimerWriter = field(default_factory=TimerWriter)
    sessions: Sessions = field(default_factory=Sessions)

    def __post_init__(self) -> None:
        """Build the controller from the settings."""
        data = self.data
        self.grid_soc = self.set_grid_soc
        self.control = CarController(
            CarSpec(
                key=self.key,
                name=data[CONF_NAME],
                volts=float(data.get(CONF_VOLTS) or 230),
                phases=int(data.get(CONF_PHASES) or 1),
                min_amps=int(data.get(CONF_MIN_AMPS) or 6),
                max_amps=int(data.get(CONF_MAX_AMPS) or 32),
                battery_kwh=float(data.get(CONF_CAR_KWH) or 60),
                adjustable=bool(data.get(CONF_CURRENT)) or bool(data.get(CONF_START)),
            )
        )

    @property
    def name(self) -> str:
        """The name the owner gave it."""
        return self.control.spec.name

    @property
    def controllable(self) -> bool:
        """Whether there is a way to start and stop it."""
        data = self.data
        return bool(
            data.get(CONF_SWITCH) or (data.get(CONF_START) and data.get(CONF_STOP))
        )

    @property
    def pack_kwh(self) -> float:
        """Battery size: measured once three real charges agree, else as typed."""
        return self.pack.estimate(self.control.spec.battery_kwh)[0]

    @property
    def from_battery(self) -> bool:
        """Whether the owner lets the home battery charge this car."""
        return bool(self.data.get(CONF_FROM_BATTERY))

    @property
    def set_grid_soc(self) -> float:
        """The grid limit chosen in the car's settings, 100 when not set."""
        value = self.data.get(CONF_GRID_SOC)
        return (
            float(min(max(value, 20), 100)) if isinstance(value, int | float) else 100.0
        )

    @property
    def sun_share(self) -> float:
        """Share of its lowest charge speed the spare sun must cover, 0.25 to 1."""
        value = self.data.get(CONF_SUN_SHARE)
        return (
            float(min(max(value, 25), 100)) / 100
            if isinstance(value, int | float)
            else 1.0
        )

    @property
    def learn_ready(self) -> bool:
        """Whether to have the car ready for when it usually leaves."""
        return self.data.get(CONF_LEARN_READY) is True

    @property
    def limit_entity(self) -> str | None:
        """The car's own charge limit, if the owner chose it."""
        return self.data.get(CONF_LIMIT_ENTITY) or None

    @property
    def tracker(self) -> str | None:
        """The owner's location entity, if configured."""
        return self.data.get(CONF_TRACKER) or None

    @property
    def location_ok(self) -> bool:
        """Check both the decision and the latest location before each write."""
        return self.state.location_ok and (
            not self.tracker or tracker_home(self.hass, self.tracker) is True
        )

    @property
    def has_timer(self) -> bool:
        """Whether HECS may write its booked time into the car's own timer."""
        data = self.data
        return bool(data.get(CONF_TIMER_START) and data.get(CONF_TIMER_END))

    def learned_ready(self, here: datetime) -> datetime | None:
        """The next usual time to be ready by, when that is wanted and known."""
        if not self.learn_ready:
            return None
        for days in (0, 1):
            day: date = here.date() + timedelta(days=days)
            usual = self.depart.usual(day.weekday())
            if usual is None:
                continue
            moment = datetime.combine(day, usual, here.tzinfo)
            if moment > here:
                return moment
        return None

    def ready_by_used(self, here: datetime) -> str:
        """The ready-by time a plan made now would use, as HH:MM."""
        learned = self.learned_ready(here)
        return (learned.time() if learned else self.ready_by).strftime("%H:%M")

    def usual_leave(self) -> dict[str, str]:
        """When the car usually drives off, for each day there is a habit for."""
        found = {}
        for weekday, name in enumerate(DAYS):
            usual = self.depart.usual(weekday)
            if usual is not None:
                moment = datetime.combine(date.min, usual) + timedelta(minutes=MARGIN)
                found[name] = moment.strftime("%H:%M")
        return found

    def learn(self, ts: float, house_kw: float | None) -> None:
        """Measure the car's battery and check its power against the house meters."""
        state = self.state
        # The car's own reading, not a carried one, or it would learn from itself.
        self.pack.update(ts, self.raw_soc, state.kw, bool(state.charging))
        self.match.update(ts, house_kw, state.home_kw)

    def read(self, ts: float | None = None) -> CarState:
        """Read the car. Unknown stays unknown.

        With the time, a jump in the level is doubted for a while, and a level
        that is stuck or missing is carried on from the energy put in.
        """
        hass, data, spec = self.hass, self.data, self.control.spec
        plug = data.get(CONF_PLUGGED)
        kw = readings.power(hass, [data[CONF_POWER]] if data.get(CONF_POWER) else None)
        switch_id = data.get(CONF_SWITCH) or ""
        if kw is not None:
            charging: bool | None = kw >= CHARGING_KW
        else:
            charging = readings.is_charging(hass, plug)
            if charging is None and switch_id.startswith(("switch.", "input_boolean.")):
                charging = readings.on(hass, switch_id)
        if kw is None:
            amps = readings.number(hass, data.get(CONF_CURRENT)) or self.control.amps
            kw = spec.kw(amps or spec.max_amps) if charging else 0.0
        plugged = readings.plugged(hass, plug)
        if charging:
            plugged = True  # some cars report the plug late
        home = tracker_home(hass, self.tracker)
        soc = readings.number(hass, data.get(CONF_SOC))
        self.raw_soc = soc = soc if soc is not None and 0 <= soc <= 100 else None
        if ts is not None:
            # Only a charge adds to the level, never a car warming or cooling itself.
            told = readings.is_charging(hass, plug)
            filling = told if told is not None else kw > CARRY_KW
            filling = charging is True and filling
            soc = self.carry.update(
                ts,
                soc=self.guard.read(ts, soc),
                kw=kw,
                charging=filling,
                pack_kwh=self.pack_kwh,
            )
        self.state = CarState(
            plugged=plugged,
            charging=charging,
            kw=max(kw, 0.0),
            soc=soc,
            target_soc=self.target_soc,
            home=home,
            tracked=bool(self.tracker),
            grid_soc=self.grid_soc,
        )
        return self.state

    def charge_now(self) -> None:
        """A person wants this car charged right away."""
        if not self.location_ok:
            raise HomeAssistantError(f"Cannot confirm {self.name} is at home")
        if self.mode != NOW:
            self.before, self.mode = self.mode, NOW

    def end_now(self) -> None:
        """Go back to the mode from before "charge now"."""
        if self.mode == NOW and self.before:
            self.mode, self.before = self.before, None

    def restore(self, data: Any) -> None:
        """Pick up a charge HECS started before a restart."""
        if not isinstance(data, dict):
            return
        self.pack.load(data.get("pack"))
        self.match.load(data.get("match"))
        self.carry.load(data.get("carry"))
        self.depart.load(data.get("depart"))
        self.limit.load(data.get("limit"))
        self.timer.load(data.get("timer"))
        self.sessions.load(data.get("sessions"))
        if data.get("ours"):
            self.control.ours = self.control.seen_charging = True
            self.control.amps = int(data.get("amps") or 0)

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        return {
            "ours": self.control.ours,
            "amps": self.control.amps,
            "pack": self.pack.dump(),
            "match": self.match.dump(),
            "carry": self.carry.dump(),
            "depart": self.depart.dump(),
            "limit": self.limit.dump(),
            "limit_entity": self.limit_entity,  # v2: put back if it changes
            "tracker": self.tracker,  # still required when restoring a removed limit
            "timer": self.timer.dump(),
            "sessions": self.sessions.dump(),
        }

    async def apply(self, ts: float, context: Context | None) -> None:
        """Carry out the last command, and try again if the car did not react."""
        if not self.location_ok:
            self.tries = self.stopping = 0
            self.problem = None
            return
        command = self.command
        charging = self.state.charging
        if command.on is None:
            self.tries = 0
            if not charging:
                self.stopping = 0
            elif self.stopping and ts - self.sent_at >= RESEND_S / 2:
                self.stopping -= 1
                await self._send(
                    ts, CarCommand(False, 0, "Stopping"), context, start=False
                )
            return
        if command.on:
            self.stopping = 0
            same = charging and command.amps == self.sent_amps
            if same:
                self.tries, self.problem = 0, None
                return
            if not charging and ts - self.sent_at < RESEND_S:
                return
            if not charging and self.tries >= MAX_TRIES:
                self.problem = NOT_STARTING
                return
            await self._send(ts, command, context, start=not charging)
            return
        self.stopping = 2  # ask again if it carries on
        await self._send(ts, command, context, start=False)

    async def _send(
        self, ts: float, command: CarCommand, context: Context | None, *, start: bool
    ) -> None:
        data, hass = self.data, self.hass
        self.sent_at, self.sent_amps = ts, command.amps
        if start:
            self.tries += 1
        variables = {
            "amps": command.amps,
            "power_w": round(self.control.spec.kw(command.amps) * 1000),
            "reason": command.reason,
        }
        try:
            if command.on:
                if start and self.tries > 1 and data.get(CONF_WAKE):
                    await switch(hass, data[CONF_WAKE], True, context)
                await self._set_amps(command.amps, context)
                if not self.location_ok:
                    return
                if data.get(CONF_START):
                    await run_actions(
                        hass,
                        data[CONF_START],
                        f"HECS start {self.name}",
                        variables,
                        context,
                        tracker=self.tracker,
                    )
                elif start and data.get(CONF_SWITCH):
                    await switch(hass, data[CONF_SWITCH], True, context)
            else:
                if data.get(CONF_STOP):
                    await run_actions(
                        hass,
                        data[CONF_STOP],
                        f"HECS stop {self.name}",
                        variables,
                        context,
                        tracker=self.tracker,
                    )
                elif data.get(CONF_SWITCH):
                    await switch(hass, data[CONF_SWITCH], False, context)
                # A later charge started by hand should not crawl.
                await self._set_amps(self.control.spec.max_amps, context)
        except (HomeAssistantError, vol.Invalid, ValueError, TypeError) as err:
            self.sent_amps = -1  # not what the car was told, so ask again
            self.problem = f"Could not reach the charger: {err}"
            _LOGGER.warning("%s: %s", self.name, self.problem)

    async def _set_amps(self, amps: int, context: Context | None) -> None:
        entity_id = self.data.get(CONF_CURRENT)
        if not entity_id or not self.location_ok:
            return
        state = self.hass.states.get(entity_id)
        if state is None:
            raise HomeAssistantError(f"{entity_id} does not exist")
        low, high = state.attributes.get("min"), state.attributes.get("max")
        value = float(amps)
        if isinstance(low, int | float) and isinstance(high, int | float):
            value = min(max(value, low), high)
        domain = entity_id.partition(".")[0]
        await self.hass.services.async_call(
            domain,
            "set_value",
            {ATTR_ENTITY_ID: entity_id, "value": value},
            blocking=True,
            context=context,
        )


@dataclass
class Load:
    """One flexible load: a pool pump, hot water, air-con or anything switchable."""

    hass: HomeAssistant
    key: str
    data: Mapping[str, Any]
    control: LoadController = field(init=False)
    mode: str = "solar"
    is_on: bool | None = None
    kw: float = 0.0
    command: LoadCommand = field(
        default_factory=lambda: LoadCommand(None, "Starting up")
    )
    advice: Any = None  # ClimateAdvice for air-con
    cooling: bool | None = None  # None: nobody can tell which way yet
    next_start: Any = None
    problem: str | None = None
    boosted: Raised = field(default_factory=Raised)
    pool: PoolNeed = field(default_factory=PoolNeed)

    def __post_init__(self) -> None:
        """Build the controller from the settings."""
        data = self.data
        self.control = LoadController(
            LoadSpec(
                key=self.key,
                name=data[CONF_NAME],
                kw=max(float(data.get(CONF_KW) or 1), 0.05),
                daily_minutes=float(data.get(CONF_DAILY_MINUTES) or 0),
                min_on_s=float(data.get(CONF_MIN_ON) or 15) * 60,
                min_off_s=float(data.get(CONF_MIN_OFF) or 10) * 60,
            )
        )
        if not self.controllable:
            self.mode = "off"

    @property
    def name(self) -> str:
        """The name the owner gave it."""
        return self.control.spec.name

    @property
    def controllable(self) -> bool:
        """False for a load HECS can only watch through its power meter."""
        return bool(self.data.get(CONF_ENTITY))

    @property
    def boost(self) -> float:
        """Degrees to raise the set temperature by on spare sun. 0 is off."""
        value = self.data.get(CONF_BOOST)
        return float(min(max(value, 0), 15)) if isinstance(value, int | float) else 0.0

    @property
    def water_probe(self) -> str | None:
        """The pool water thermometer, for a pool pump that has one."""
        if self.kind != KIND_POOL:
            return None
        return self.data.get(CONF_WATER_TEMP) or None

    @property
    def base_minutes(self) -> float:
        """The daily run time the owner chose."""
        return float(self.data.get(CONF_DAILY_MINUTES) or 0)

    def restore_care(self, data: Any) -> None:
        """Pick up a raised setting and the pool water from before a restart."""
        if isinstance(data, dict):
            self.boosted.load(data.get("boost"))
            self.pool.load(data.get("pool"))

    def dump_care(self) -> dict[str, Any]:
        """State worth keeping on any day, not only the same one."""
        return {"boost": self.boosted.dump(), "pool": self.pool.dump()}

    @property
    def empty_sun(self) -> bool:
        """Whether an empty house may still be cooled or warmed, on spare sun only."""
        return bool(self.data.get(CONF_EMPTY_SUN))

    @property
    def kind(self) -> str:
        """Pool, hot water, air-con or other."""
        return str(self.data.get(CONF_KIND, KIND_OTHER))

    @property
    def comfort(self) -> tuple[float, float, float, float]:
        """(cool to, too hot, heat to, too cold) in Celsius."""
        data = self.data
        return (
            float(data.get(CONF_COOL_TO) or 22),
            float(data.get(CONF_TOO_HOT) or 26),
            float(data.get(CONF_HEAT_TO) or 21),
            float(data.get(CONF_TOO_COLD) or 18),
        )

    def read(self) -> None:
        """Read whether it is on and what it uses."""
        meter = self.data.get(CONF_POWER)
        kw = readings.power(self.hass, [meter]) if meter else None
        if self.controllable:
            self.is_on = readings.on(self.hass, self.data[CONF_ENTITY])
        else:
            # Only a meter: it is on when it draws a real share of its usual power.
            running = max(0.05, 0.1 * self.control.spec.kw)
            self.is_on = None if kw is None else kw >= running
        if kw is None:
            kw = self.control.spec.kw if self.is_on else 0.0
        self.kw = max(kw, 0.0)

    def allowed(self, minute: int) -> bool:
        """Whether this minute of the day is inside its allowed hours."""
        start, end = self.window
        if start == end:
            return True
        if start < end:
            return start <= minute < end
        return minute >= start or minute < end

    @property
    def window(self) -> tuple[int, int]:
        """Allowed hours as minutes after midnight."""
        return (
            parse_time(self.data.get(CONF_FROM) or "00:00"),
            parse_time(self.data.get(CONF_TO) or "00:00"),
        )

    @property
    def done(self) -> bool:
        """Whether its own 'finished' sensor says there is nothing left to do."""
        return bool(readings.on(self.hass, self.data.get(CONF_DONE)))

    async def apply(self, context: Context | None) -> None:
        """Carry out the last command."""
        on = self.command.on
        if on is None or not self.controllable:
            return
        entity_id = self.data[CONF_ENTITY]
        try:
            if self.kind == KIND_AC and entity_id.startswith("climate."):
                await self._climate(entity_id, on, context)
            else:
                await switch(self.hass, entity_id, on, context)
            self.problem = None
        except (HomeAssistantError, vol.Invalid, ValueError, TypeError) as err:
            self.problem = f"Could not switch it: {err}"
            _LOGGER.warning("%s: %s", self.name, self.problem)

    def choose_direction(self, t_in: float | None, t_out: float | None) -> None:
        """Pick cooling or heating from what is measured, without a forecast."""
        if t_in is None:
            entity_id = self.data.get(CONF_ENTITY)
            state = self.hass.states.get(entity_id) if entity_id else None
            reading = state.attributes.get("current_temperature") if state else None
            if isinstance(reading, int | float):
                unit = self.hass.config.units.temperature_unit
                t_in = TemperatureConverter.convert(reading, unit, "°C")
        known = t_out if t_in is None else t_in
        cool_to, _, heat_to, _ = self.comfort
        self.cooling = None if known is None else known > (cool_to + heat_to) / 2

    async def _climate(self, entity_id: str, on: bool, context: Context | None) -> None:
        mode = ("cool" if self.cooling else "heat") if on else "off"
        call = self.hass.services.async_call
        if on and self.cooling is None:
            # Better the mode its owner last used than a guess.
            await call(
                "climate",
                "turn_on",
                {ATTR_ENTITY_ID: entity_id},
                blocking=True,
                context=context,
            )
            return
        await call(
            "climate",
            "set_hvac_mode",
            {ATTR_ENTITY_ID: entity_id, "hvac_mode": mode},
            blocking=True,
            context=context,
        )
        if not on:
            return
        target = self.comfort[0] if self.cooling else self.comfort[2]
        unit = self.hass.config.units
        await call(
            "climate",
            "set_temperature",
            {
                ATTR_ENTITY_ID: entity_id,
                "temperature": round(unit.temperature(target, "°C"), 1),
            },
            blocking=True,
            context=context,
        )
