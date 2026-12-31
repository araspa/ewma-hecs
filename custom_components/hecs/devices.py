# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Reads and switches the cars and flexible loads."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from math import floor, isclose, isfinite
from typing import Any

import probatio as vol
from aiohttp import ClientError
from homeassistant.components import persistent_notification
from homeassistant.components.climate.const import ClimateEntityFeature
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    Event,
    EventStateChangedData,
    EventStateReportedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.helpers.script import Script, async_validate_actions_config
from homeassistant.util import dt as dt_util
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
    CONF_HOME_TEMP,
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
    CONF_START_FAN,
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
    SOURCE_STALE_S,
)
from .core.carcare import MARGIN, DepartLearner, SocCarry, TimerWriter
from .core.ev import (
    NOW,
    OFF,
    CarCommand,
    CarController,
    CarSpec,
    CarState,
    MeterMatch,
    PackLearner,
)
from .core.grid import GRID_OFF
from .core.hygiene import JumpGuard
from .core.loads import LoadCommand, LoadController, LoadSpec
from .core.pool import PoolNeed
from .core.raised import Raised
from .core.session import Sessions
from .core.tariff import parse_time
from .core.timed import Ask

_LOGGER = logging.getLogger(__name__)

CHARGING_KW = 0.3
CARRY_KW = 1.0  # with no word from the car, less than this may be it heating itself
RESEND_S = 90.0
LATE_METER_S = 10.0  # a meter may show a charge for this long after it has ended
MAX_TRIES = 3
MORE_TRIES = 5  # for a higher current that fails, this far apart
MORE_AGAIN_S = 60.0  # and then only every RESET_AGAIN_S
RESET_AGAIN_S = 600.0  # after those, to put the owner's own current back
CONFIRM_S = 120.0  # a charger may show a new current only when it is next asked
SLOW_CONFIRM_S = 360.0  # some are asked every five minutes. Only while it is safe
# After a restart a charge is taken back only this soon after it was last saved.
# Later than that somebody may have unplugged the car and started it again.
RESUME_WITHIN_S = 1800.0
CHARGE_KEYS = (
    "ours",
    "session",
    "saved_at",
    "soc",
    "amps",
    "applied_amps",
    "ordered_amps",
    "original_amps",
    "current",
    "left_on",
)
# A note, not a fault: the car charges on at the lower current.
OWN_LIMIT = "The charger does not go above"
# Any other error is not a refusal: the device may have done what it was asked.
REFUSED = (HomeAssistantError, vol.Invalid, ValueError, TypeError)
NO_ANSWER = (OSError, ClientError)  # a time-out is an OSError too
# No device may hold up the others for longer. A sleeping car needs time to wake.
ANSWER_WITHIN_S = 60.0
# v2 W: the charger still shows no power after every try to start it
NOT_STARTING = "The car did not start charging when asked"
UNCONFIRMED = "Waiting for the charger to confirm its current limit"
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _fresh(
    hass: HomeAssistant, entity_id: str | None, since: datetime | None = None
) -> bool:
    """Check the report itself. An unchanged value may still be freshly reported."""
    state = hass.states.get(entity_id) if entity_id else None
    if state is None or state.attributes.get("restored"):
        return False
    age = readings.age(hass, [state.entity_id])
    return (
        age is not None
        and 0 <= age <= SOURCE_STALE_S
        and (since is None or state.last_reported >= since)
    )


def tracker_home(hass: HomeAssistant, tracker: str | None) -> bool | None:
    """Require a recent vehicle report. A person or restored state is no proof."""
    if not isinstance(tracker, str) or not tracker.startswith(
        ("device_tracker.", "binary_sensor.")
    ):
        return None
    if not _fresh(hass, tracker):
        return None
    value = readings.text(hass, tracker)
    if value is None:
        return None
    if tracker.startswith("binary_sensor."):
        return {"on": True, "off": False}.get(value.lower())
    return value.lower() == "home"


def _plugged(
    hass: HomeAssistant, entity_id: str | None, since: datetime | None = None
) -> bool | None:
    """Unrecognised charger states do not confirm a plugged-in car."""
    if not _fresh(hass, entity_id, since):
        return None
    value = readings.text(hass, entity_id)
    if not value or readings.plugged(hass, entity_id) is not True:
        return False if value else None
    known = value.strip().lower().replace("-", "_").replace(" ", "_")
    if known in readings.NOT_PLUGGED or known == "ev_disconnected":
        return False  # the same words, written with spaces
    if known == "on" or known in readings.CHARGING | readings.WAITING:
        return True
    return None


def _sets_rate(actions: Any) -> bool:
    """An action selecting a fixed mode cannot honour a smaller current."""
    if not isinstance(actions, list):
        return False
    for step in actions:
        data = step.get("data") if isinstance(step, Mapping) else None
        if not isinstance(data, Mapping):
            continue
        for value in data.values():
            if isinstance(value, str) and "".join(value.split()) in {
                "{{amps}}",
                "{{power_w}}",
            }:
                return True
    return False


async def run_actions(
    hass: HomeAssistant,
    sequence: list[dict[str, Any]],
    name: str,
    variables: dict[str, Any],
    context: Context | None,
    *,
    allowed: Callable[[], bool],
) -> None:
    """Run actions the owner chose in the settings."""
    steps = await async_validate_actions_config(hass, cv.SCRIPT_SCHEMA(sequence))
    # A nested sequence could keep writing after departure. Only direct,
    # independently guarded service calls can safely target a vehicle.
    for action in sequence:
        service = action.get("action", action.get("service"))
        if (
            not isinstance(service, str)
            or not service.replace("_", "").replace(".", "").isalnum()
            or service.startswith(("script.", "automation."))
        ):
            raise HomeAssistantError(
                "Use direct charger actions without delays or nested scripts"
            )
    for step in steps:
        if not allowed():
            return
        script = Script(hass, [step], name, DOMAIN)
        async with asyncio.timeout(ANSWER_WITHIN_S):
            await script.async_run(variables, context)


async def switch(
    hass: HomeAssistant, entity_id: str, on: bool, context: Context | None
) -> None:
    """Turn a switch-like entity on or off."""
    domain = entity_id.partition(".")[0]
    service = "press" if domain in ("button", "input_button") else None
    service = service or ("turn_on" if on else "turn_off")
    data = {ATTR_ENTITY_ID: entity_id}
    async with asyncio.timeout(ANSWER_WITHIN_S):
        await hass.services.async_call(
            domain, service, data, blocking=True, context=context
        )


def _failed(device: Car | Load, what: str, err: Exception) -> None:
    """Show a failed command as the problem of its device, and log it.

    An integration can raise anything. An error nobody foresaw may be a mistake in
    the code, so it goes to the log in full. The same problem is logged once.
    """
    known = isinstance(err, (*REFUSED, *NO_ANSWER))
    why = str(err) or ("no answer" if known else type(err).__name__)
    problem = f"{what}: {why}"
    if problem == device.problem:
        return
    device.problem = problem
    if known:
        _LOGGER.warning("%s: %s", device.name, problem)
    else:
        _LOGGER.error("%s: %s", device.name, problem, exc_info=err)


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
    stop_at: float | None = None  # when HECS last sent an order to stop
    # When switches told to stop were last seen off, as the coordinator follows them.
    seen_off: Mapping[str, float] = field(default_factory=dict)
    # When the switch last went on again while its meter showed the same charge.
    same_on: datetime | None = None
    unwatch: CALLBACK_TYPE | None = None  # ends the watch for that
    switched_at: float = float("-inf")  # when HECS last turned the switch on
    on_since: datetime | None = None  # and when the switch then went on
    switch_lost: bool = False  # it was on from our start when its report went missing
    was_on: bool = False  # it was on from our start before HECS itself restarted
    left_tries: int = 0  # tries to turn it off again for a car that is unplugged
    applied_amps: float | None = None  # our current, as the charger shows it
    ordered_amps: list[float] = field(default_factory=list)  # and not shown yet
    ordered_at: float = float("-inf")  # since when nothing new was shown
    asked: bool = False  # a current was sent, and the start waits for it
    refused: int = 0  # orders in a row for a current that never came
    again_at: float = float("-inf")  # no new start before this, after those
    slips: int = 0  # times the charger soon went back to a current of its own
    denied: int = 0  # orders in a row that failed during a charge
    denied_until: float = float("-inf")  # no higher current is sent before this
    kept: float | None = None  # the charger does not go higher than this
    kept_until: float = float("-inf")  # and is not asked to before this
    original_amps: float | None = None
    plug_changed: datetime | None = None
    gap: bool = False  # the plug or the location went missing a moment ago
    reset_pending: bool = False
    reset_tries: int = 0  # writes of the owner's own current that failed
    reset_at: float = float("-inf")  # not again before this
    problem: str | None = None
    before: str | None = None  # the mode to go back to after "charge now"
    ask: Ask | None = None  # a "charge now" with an end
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
    returning: dict[str, Any] | None = None  # our charge, not seen since a restart
    known: dict[str, float] | None = None  # the last full _session of ours

    # In-memory identity only. Never carry a visit across a reload.
    _home_report: State | None = field(
        default=None, init=False, repr=False, compare=False
    )
    _home_since: datetime | None = field(
        default=None, init=False, repr=False, compare=False
    )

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
                adjustable=bool(data.get(CONF_CURRENT))
                or _sets_rate(data.get(CONF_START)),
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
    def reference_amps(self) -> int:
        """Display the configured minimum unless HECS can only switch full power."""
        spec = self.control.spec
        return (
            spec.max_amps
            if self.controllable and not spec.adjustable
            else spec.min_amps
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
        """A plug sensor follows the car to other chargers and proves no location."""
        entity_id = self.data.get(CONF_TRACKER)
        if not isinstance(entity_id, str) or entity_id == self.data.get(CONF_PLUGGED):
            return None
        return entity_id or None

    @property
    def location_ok(self) -> bool:
        """Check both the decision and the latest location before each write."""
        return self.state.location_ok and tracker_home(self.hass, self.tracker) is True

    def watch_arrival(self) -> CALLBACK_TYPE | None:
        """Observe each location transition, even a trip between two coordinator ticks."""
        tracker = self.tracker
        if not tracker or not tracker.startswith(("device_tracker.", "binary_sensor.")):
            return None
        initial = self.hass.states.get(tracker)
        if initial is not None and tracker_home(self.hass, tracker) is True:
            self._home_report = initial
            self._home_since = initial.last_changed

        @callback
        def changed(event: Event[EventStateChangedData]) -> None:
            old, new = event.data["old_state"], event.data["new_state"]
            # A forced update can reset last_changed even for identical states.
            # Continue only a chain of fresh, consecutive home reports.
            if (
                new is None
                or tracker_home(self.hass, tracker) is not True
                or new is not self.hass.states.get(tracker)
            ):
                self._home_report = self._home_since = None
                return
            if (
                old is None
                or old is not self._home_report
                or old.state != new.state
                or old.attributes.get("restored")
                or not 0
                <= (new.last_reported - old.last_reported).total_seconds()
                <= SOURCE_STALE_S
            ):
                self._home_since = new.last_reported
            self._home_report = new

        @callback
        def repeated(event: Event[EventStateReportedData]) -> None:
            # A normal identical report mutates the existing State in place.
            data = event.data
            gap = (data["last_reported"] - data["old_last_reported"]).total_seconds()
            if 0 <= gap <= SOURCE_STALE_S and data["new_state"] is self._home_report:
                return
            if tracker_home(self.hass, tracker) is True:
                self._home_report = data["new_state"]
                self._home_since = data["last_reported"]
            else:
                self._home_report = self._home_since = None

        stop_changes = async_track_state_change_event(self.hass, tracker, changed)
        stop_reports = async_track_state_report_event(self.hass, tracker, repeated)

        @callback
        def stop() -> None:
            stop_changes()
            stop_reports()
            self._home_report = self._home_since = None

        return stop

    def _arrival(self) -> datetime | None:
        tracker = self.tracker
        state = self.hass.states.get(tracker) if tracker else None
        if state is None or tracker_home(self.hass, tracker) is not True:
            return None
        if state is self._home_report and self._home_since is not None:
            return self._home_since
        return state.last_changed

    def _level(self, since: datetime | None) -> float | None:
        entity = self.data.get(CONF_SOC)
        if not _fresh(self.hass, entity, since):
            return None
        level = readings.number(self.hass, entity)
        return level if level is not None and 0 <= level <= 100 else None

    def _power(self, since: datetime | None) -> float | None:
        entity = self.data.get(CONF_POWER)
        if not entity or not _fresh(self.hass, entity, since):
            return None
        power = readings.power(self.hass, [entity])
        spec = self.control.spec
        # Allow modest voltage variation. A public DC reading must never
        # become plausible AC charging merely because the tracker moved first.
        if power is None or not 0 <= power <= spec.kw(spec.max_amps) * 1.1:
            return None
        return power

    def _unmetered_charging(self) -> bool | None:
        """A cable sensor alone does not identify a running or idle charger."""
        charging = readings.is_charging(self.hass, self.data.get(CONF_PLUGGED))
        if charging is not None:
            return charging
        switch_id = self.data.get(CONF_SWITCH) or ""
        if not switch_id.startswith(("switch.", "input_boolean.")):
            return None
        state = self.hass.states.get(switch_id)
        if not state or state.attributes.get("restored"):
            return None
        return {"on": True, "off": False}.get(state.state)

    def home_charge_power(self) -> float | None:
        """Return only confirmed home metering, using the same limits as read()."""
        if not self.location_ok:
            return None
        since = self._arrival()
        power = self._power(since)
        if power and (
            self.state.plugged is not True
            or _plugged(self.hass, self.data.get(CONF_PLUGGED), since) is not True
        ):
            return None
        return power

    @property
    def can_start(self) -> bool:
        """Recheck every configured input before sending a start or current change."""
        since = self._arrival()
        return (
            self.location_ok
            and not self.control.power_fault
            and self.state.plugged is True
            and self.state.ready
            and _plugged(self.hass, self.data.get(CONF_PLUGGED), since) is True
            and (not self.data.get(CONF_SOC) or self._level(since) is not None)
            and (
                self._power(since) is not None
                if self.data.get(CONF_POWER)
                else self._unmetered_charging() is not None
            )
        )

    @property
    def has_timer(self) -> bool:
        """Whether HECS may write its booked time into the car's own timer."""
        data = self.data
        return bool(data.get(CONF_TIMER_START) and data.get(CONF_TIMER_END))

    def learned_ready(self, here: datetime) -> datetime | None:
        """The next time to be ready by, when usual times are wanted.

        A day without a habit keeps the ready-by time that was typed. Skipping that
        day would hand its place to tomorrow's habit and leave the car empty today.
        """
        if not self.learn_ready:
            return None
        for days in (0, 1):
            day: date = here.date() + timedelta(days=days)
            ready = self.depart.usual(day.weekday()) or self.ready_by
            moment = datetime.combine(day, ready, here.tzinfo)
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
        # Nor power worked out from the current setting: a car that takes less than
        # the setting would seem to have a far bigger battery.
        if self.data.get(CONF_POWER):
            if not state.home or not state.plugged or state.charging is None:
                self.pack.settle()  # a level from now on may be of another charge
            self.pack.update(
                ts, self.raw_soc, state.home_kw, bool(state.home_kw and state.charging)
            )
        # A missing or remote vehicle has no confirmed idle reading. Estimated
        # power from a requested current cannot independently check the meter.
        valid = (
            state.location_ok
            and state.plugged is True
            and state.ready
            and state.charging is not None
            and self.data.get(CONF_POWER)
        )
        self.match.update(
            ts,
            house_kw if valid else None,
            state.home_kw,
            sent_at=self.sent_at if self.control.ours else None,
        )

    def read(self, ts: float | None = None) -> CarState:
        """Read the car. Unknown stays unknown.

        With the time, a jump in the level is doubted for a while, and a level
        that is stuck or missing is carried on from the energy put in.
        """
        hass, data, spec = self.hass, self.data, self.control.spec
        plug = data.get(CONF_PLUGGED)
        home = tracker_home(hass, self.tracker)
        since = self._arrival()
        plugged = _plugged(hass, plug, since)
        kw = self._power(since)
        switch_id = data.get(CONF_SWITCH) or ""
        current = data.get(CONF_CURRENT)
        amps = readings.number(hass, current)
        charging: bool | None = None
        if kw is not None:
            charging = kw >= CHARGING_KW
        elif not data.get(CONF_POWER) and plugged is True:
            charging = self._unmetered_charging()
            estimate = amps or self.control.amps or spec.max_amps
            if charging is not None and 0 < estimate <= spec.max_amps:
                kw = spec.kw(estimate) if charging else 0.0
        self.raw_soc = soc = self._level(since)
        ready = kw is not None and (not data.get(CONF_SOC) or soc is not None)
        # Without a plug report, no power still shows that our charge has ended.
        ended = plugged is None and self.control.seen_charging
        if kw is not None:
            ended = ended and kw < CHARGING_KW
        else:
            ended = ended and switch_id.startswith(("switch.", "input_boolean."))
            ended = ended and readings.on(hass, switch_id) is False
        if kw is None or plugged is not True:
            kw = 0.0
            charging = False if plugged is False else None
        if ts is not None:
            self._resume(ts, home, charging)
            self.known = self._own_session()
        connection = hass.states.get(plug) if plug else None
        changed = connection.last_changed if connection else None
        # A plug report that goes missing or comes back is no change of the plug.
        lost = plugged is None or self.state.plugged is None
        continuing = (
            changed is not None
            and self.plug_changed is not None
            and (changed == self.plug_changed or lost)
            and not ended
            and (
                not current
                or (amps is None and (plugged is None or self.control.interrupted))
                or (amps is not None and self._our_amps(amps))
            )
        )
        self.plug_changed = changed
        if ts is not None:
            # Only a charge adds to the level, never a car warming or cooling itself.
            told = readings.is_charging(hass, plug)
            filling = told if told is not None else kw > CARRY_KW
            filling = home is True and charging is True and filling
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
            ready=ready,
            continuing=continuing,
            grid_soc=self.grid_soc,
            left_on=self._left_on(),
            current_known=not current or amps is not None,
        )
        self.gap = ts is not None and self.control.gap(self.state, ts)
        return self.state

    def charge_now(self) -> None:
        """A person wants this car charged right away."""
        if not self.location_ok:
            raise HomeAssistantError(f"Cannot confirm {self.name} is at home")
        if self.control.power_fault:
            raise HomeAssistantError("Check charger power and reconnect the car")
        if not self.can_start:
            raise HomeAssistantError(
                f"Cannot confirm {self.name} is plugged in with fresh readings"
            )
        self.control.asked_again()
        self.ask, self.control.ended = None, False  # open ended, until told
        if self.mode != NOW:
            self.before, self.mode = self.mode, NOW

    def end_now(self) -> None:
        """Go back to the mode from before "charge now".

        Not for a report that went missing a moment ago. Nobody took the ask back.
        """
        if self.mode == NOW and self.before and not self.gap:
            self.mode, self.before = self.before, None

    def follow_ask(self, ts: float) -> bool:
        """Count a charge with an end, and end it when its time has come.

        True when it has just gone, whichever way it went.
        """
        ask = self.ask
        if ask is None:
            return False
        if self.mode != NOW:  # unplugged, away, or somebody chose something else
            self.ask = None
            return True
        ask.add(ts, self.home_charge_power())
        soc = self.state.soc
        idle = self.state.charging is False and (
            self.command.on is True or self.control.outside_stops >= 2
        )
        # A charger that lost power in a grid outage says nothing about the car.
        full = ask.full(ts, idle and self.command.reason != GRID_OFF)
        # With its power sensor taken away, an amount could never be counted.
        lost = ask.kwh is not None and not self.data.get(CONF_POWER)
        if full or lost or ask.done(ts) or (soc is not None and soc >= self.target_soc):
            self.end_ask()
            return True
        return False

    def end_ask(self) -> None:
        """Finish a charge with an end now, and go back to the mode from before."""
        if self.ask is None:
            return
        self.ask = None
        if self.mode == NOW:
            self.mode, self.before = self.before or OFF, None
            self.control.ended = True
            # A car that stopped by itself leaves our switch on. Still ours to end.
            if self._left_on() or self.control.outside_stops:
                self.control.ours = True

    def ask_note(self) -> str | None:
        """When a charge with an end will end, in a few words."""
        if self.ask is None:
            return None
        if self.ask.until is None:
            return f"{self.ask.left_kwh:.1f} kWh to go"
        moment = dt_util.as_local(dt_util.utc_from_timestamp(self.ask.until))
        return f"until {moment.strftime('%H:%M')}"

    def status_line(self) -> str:
        """The reason for the status, with the end of a charge that has one.

        The command keeps its own words: the battery rules compare them.
        """
        note = self.ask_note()
        reason = self.command.reason
        return f"{reason[: 253 - len(note)]}, {note}" if note else reason[:255]

    def _session(self) -> dict[str, float] | None:
        """Identity and change times of the live charging controls on reload."""
        since = self._arrival()
        if (
            since is None
            or _plugged(self.hass, self.data.get(CONF_PLUGGED), since) is not True
        ):
            return None
        session: dict[str, float] = {}
        for key in (CONF_TRACKER, CONF_PLUGGED, CONF_SWITCH, CONF_CURRENT):
            if not (entity := self.data.get(key)):
                continue
            state = self.hass.states.get(entity)
            if not state or state.attributes.get("restored"):
                return None
            session[f"{key}:{entity}"] = state.last_changed.timestamp()
        return session

    def _own_session(self) -> dict[str, float] | None:
        """Our session. While an entity is missing, as it was last seen.

        Home Assistant may stop in just that moment. The start after it still
        checks that nothing has changed. A car seen unplugged or away is
        not missing: it has no session.
        """
        plugged = _plugged(self.hass, self.data.get(CONF_PLUGGED))
        gone = tracker_home(self.hass, self.tracker) is False
        if not self.control.ours or plugged is False or gone:
            return None
        return self._session() or self.known

    def restore(self, data: Any) -> None:
        """Retain ownership only for an uninterrupted, unchanged home charge."""
        if not isinstance(data, dict):
            return
        if self.data.get(CONF_POWER):  # else it was learnt from estimates
            self.pack.load(data.get("pack"))
        self.match.load(data.get("match"))
        self.carry.load(data.get("carry"))
        self.depart.load(data.get("depart"))
        self.limit.load(data.get("limit"))
        self.timer.load(data.get("timer"))
        self.sessions.load(data.get("sessions"))
        self.control.power_fault = data.get("power_fault") is True
        self.ask = Ask.restore(data.get("ask"), dt_util.utcnow().timestamp())
        if self.ask and self.mode != NOW:  # saved as the mode from before
            self.before, self.mode = self.mode, NOW
        self._owe(data)
        # Not touched since our start, as its time of change shows. A full restart
        # gives every switch a new time. Nobody knows then, so it is left alone.
        switch_id = self.data.get(CONF_SWITCH) or ""
        state = self.hass.states.get(switch_id)
        if state and data.get("switched_on") == {
            switch_id: state.last_changed.timestamp()
        }:
            self.on_since = state.last_changed
        if data.get("ours") is not True:
            owed, saved_at = data.get("stopping"), data.get("saved_at")
            if (
                isinstance(owed, int)
                and isinstance(saved_at, int | float)
                and 0 <= dt_util.utcnow().timestamp() - saved_at <= RESUME_WITHIN_S
                and isinstance(data.get("stop_session"), dict)
                and data["stop_session"] == self._session()
            ):
                # The very charge that was told to stop. Any other is left alone.
                self.stopping = min(max(owed, 0), 2)
            return
        self.control.unsure = True  # until it is taken back or has ended
        if not isinstance(data.get("session"), dict):
            return
        if data["session"] == self._session():
            self._take_back(data)
        else:  # its entities may only be on their way, see _resume
            self.returning = {key: data.get(key) for key in CHARGE_KEYS}
            if self.ask and self.ask.until is not None:
                self.returning["end"] = self.ask.until  # to speak up if it is left

    def _owe(self, data: Mapping[str, Any]) -> None:
        """Remember the owner's own current, if this charger still lacks it."""
        entity, original = data.get("current"), data.get("original_amps")
        if not entity or entity != self.data.get(CONF_CURRENT):
            return  # another charger, or saved before this was kept
        if not isinstance(original, int | float) or not isfinite(original):
            return
        applied, ordered = data.get("applied_amps"), data.get("ordered_amps")
        self.original_amps = original
        self.applied_amps = applied if isinstance(applied, int | float) else None
        self.ordered_amps = [
            amps
            for amps in (ordered if isinstance(ordered, list) else [])
            if isinstance(amps, int | float)
        ]
        on = data.get("left_on") is True
        self.was_on = on and bool(self.data.get(CONF_SWITCH))

    def _take_back(self, data: Mapping[str, Any]) -> None:
        """Own a saved charge again, unless somebody changed its current."""
        amps = data.get("amps")
        applied = data.get("applied_amps")
        # One that was only ordered may be shown by now.
        ordered = data.get("ordered_amps")
        known = [applied, *(ordered if isinstance(ordered, list) else [])]
        current = self.data.get(CONF_CURRENT)
        shown = readings.number(self.hass, current)
        if (
            isinstance(amps, int)
            and self.control.spec.min_amps <= amps <= self.control.spec.max_amps
            and (not current or (shown is not None and shown in known))
        ):
            self.control.ours = self.control.seen_charging = True
            self.control.amps = amps
            # Not the last one yet, so ask for it again.
            self.sent_amps = amps if not current or shown == known[-1] else -1
            self.applied_amps = shown if current else applied
            self.ordered_amps.clear()
            self.was_on = False
            original = data.get("original_amps")
            if isinstance(original, int | float) and isfinite(original):
                self.original_amps = original
            # Every switch has a new time of change after a full restart.
            self.switch_lost = data.get("left_on") is True

    def _resume(self, ts: float, home: bool | None, charging: bool | None) -> None:
        """Take back our charge once the car can be read after a full restart.

        Home Assistant then makes every state anew, so no time of change can match
        the saved one, and the car's entities may come later than HECS. The charge
        is ours if all of them are new, the car never stopped, its current is still
        the one we set, and its level did not drop as it would on a drive.
        """
        data = self.returning
        if data is None:
            return
        saved_at, level = data["saved_at"], data["soc"]
        switch_id = self.data.get(CONF_SWITCH) or ""
        off = charging is False
        if charging is False and switch_id.startswith(("switch.", "input_boolean.")):
            # Asked just before the restart, it may still have to start.
            off = readings.on(self.hass, switch_id) is False
        end = data.get("end")
        if (
            not self.control.ours
            and isinstance(end, int | float)
            and isinstance(saved_at, int | float)
            and ts >= end
            and ts - saved_at > RESUME_WITHIN_S
            and home is not False
            and _plugged(self.hass, self.data.get(CONF_PLUGGED)) is not False
            and not off
        ):
            persistent_notification.async_create(
                self.hass,
                f"The charge you asked for on {self.name} ended while Home Assistant "
                "was off. It was off too long for HECS to be sure the charge is still "
                "its own, so HECS did not stop it. Please check the car.",
                "Check whether the car is still charging",
                f"hecs_charge_past_end_{self.key}",
            )
        if (
            self.control.ours
            or not isinstance(saved_at, int | float)
            or not 0 <= ts - saved_at <= RESUME_WITHIN_S
            or home is False
            or _plugged(self.hass, self.data.get(CONF_PLUGGED)) is False
            or off
        ):
            self.returning = None
            return
        session, current = self._session(), self.data.get(CONF_CURRENT)
        if (
            not charging
            or session is None
            or (current and readings.number(self.hass, current) is None)
            or (self.data.get(CONF_SOC) and self.raw_soc is None)
        ):
            return  # not all of it can be read yet
        self.returning = None
        same = session == data["session"] or (
            session.keys() == data["session"].keys()
            and all(changed >= saved_at for changed in session.values())
        )
        drove = (
            isinstance(level, int | float)
            and self.raw_soc is not None
            and self.raw_soc < level - 1  # a point for rounding
        )
        if same and not drove:
            self._take_back(data)

    def _stop_owed(self) -> dict[str, Any]:
        """A stop that did not work yet, and the charge that it was for."""
        if not self.stopping or self._restarted() is not False:
            return {}
        return {"stopping": self.stopping, "stop_session": self._session()}

    def _restarted(self) -> bool | None:
        """Whether somebody else switched it on after the order to stop.

        One that was only away for a moment has a new time of change too. So it was
        seen off since that order, or a person stands behind the change. None when it
        did change, and nobody watched it since such an order. The car's own meter may
        show that the old charge never ended, see _watch_charge.
        """
        switch_id = self.data.get(CONF_SWITCH) or ""
        state = self.hass.states.get(switch_id)
        if (
            state is None
            or readings.on(self.hass, switch_id) is not True
            or state.last_changed.timestamp() <= self.sent_at
        ):
            return False
        if self.stop_at != self.sent_at:  # the last order was not to stop
            return None
        if state.context.user_id is not None:
            return True
        if state.last_changed == self.same_on:
            return False
        off = self.seen_off.get(switch_id)
        return None if off is None else off >= self.sent_at

    def _watch_charge(self) -> None:
        """After an order to stop, see whether the same charge goes on.

        A switch may show off because it was told to, and on again when a charger that
        never got the order is next asked. Then the car's own meter showed the charge
        all the time. Any gap in that, or a user behind the start, is no such proof.
        """
        switch_id, meter = self.data.get(CONF_SWITCH), self.data.get(CONF_POWER)
        if self.unwatch or not switch_id or not meter:
            return
        self.same_on = None
        kept = True
        off_at: float | None = None

        @callback
        def look(event: Event[EventStateChangedData]) -> None:
            nonlocal kept, off_at
            now = dt_util.utcnow().timestamp()
            if not self.stopping or now - self.sent_at > RESUME_WITHIN_S:
                self._end_watch()
                return
            power = self._power(self._arrival())
            if power is None or power < CHARGING_KW:
                kept = False
                if power is not None:
                    self.same_on = None  # that charge has ended by now
            old, new = event.data["old_state"], event.data["new_state"]
            if event.data["entity_id"] != switch_id or new is None:
                return
            if old is not None and old.state == new.state:
                return
            on = readings.on(self.hass, switch_id)
            if on is False:
                off_at = now
            elif on and new.context.user_id is not None:
                kept = False
            elif on and off_at is not None:
                shown = self.hass.states.get(meter)
                told = shown.last_reported.timestamp() if shown else 0.0
                kept = kept and told >= off_at + LATE_METER_S
                if kept:
                    self.same_on = new.last_changed

        self.unwatch = async_track_state_change_event(
            self.hass, [switch_id, meter], look
        )

    def _end_watch(self) -> None:
        if self.unwatch:
            self.unwatch()
            self.unwatch = None

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        charge = self.returning  # not taken back yet, so still as it was saved
        if charge is None or self.control.ours:
            charge = {
                "ours": self.control.ours,
                "session": self._own_session(),
                "saved_at": dt_util.utcnow().timestamp(),
                # Missing, it is the last one plus the energy put in since.
                "soc": self.raw_soc if self.raw_soc is not None else self.state.soc,
                "amps": self.control.amps,
                "applied_amps": self.applied_amps,
                "ordered_amps": list(self.ordered_amps),
                "original_amps": self.original_amps,
                "current": self.data.get(CONF_CURRENT),
                "left_on": self._left_on() or self.switch_lost or self.was_on,
            }
        since = self.on_since
        return {
            **charge,
            **({"ask": self.ask.dump()} if self.ask else {}),
            **self._stop_owed(),
            "switched_on": since and {self.data.get(CONF_SWITCH): since.timestamp()},
            "power_fault": self.control.power_fault,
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
        if not self._connected():
            if self._plug_gap(ts):
                self._hold()
                return
            self.tries = self.stopping = self.reset_tries = 0
            self.reset_pending = False
            if self.state.plugged is False:
                self.was_on = False  # the next charge is another one
            if not self.control.ours:
                self._forget_original()
                self.kept = None
                self.asked, self.refused, self.slips = False, 0, 0
                self.again_at = float("-inf")
            self.problem = None
            await self._switch_off(context)
            return
        self.left_tries = 0
        if self.was_on and readings.on(self.hass, self.data[CONF_SWITCH]) is False:
            self.was_on = False
        command = self.command
        charging = self.state.charging
        if command.on is None:
            self.tries = 0
            control = self.control
            if not (control.ours or control.outside_stops or self.reset_pending):
                self._forget_original()
            if charging is False:
                self.stopping = 0
                if (
                    not control.ours
                    and self.original_amps is not None
                    and self.returning is None
                    and not self._left_on()
                    and not self.was_on
                ):
                    # Stopped, but not by HECS, or unplugged before it was back.
                    self.reset_pending = True
                if self.reset_pending and self._stop_confirmed():
                    await self._reset_current(ts, context)
            elif charging and self.stopping and self._restarted():
                # Somebody else's charge. The owner's current goes back after it.
                self.stopping, self.reset_pending, self.problem = 0, False, None
            elif charging and self.stopping and ts - self.sent_at >= RESEND_S / 2:
                self.stopping -= 1
                await self._send(
                    ts, CarCommand(False, 0, "Stopping"), context, start=False
                )
            elif (
                charging and self.reset_pending and not self.stopping and not self.asked
            ):
                self.problem = "Charger still drawing power after stop requests"
            return
        if command.on:
            if not self.can_start:
                self.tries = self.stopping = 0
                if not charging:
                    self.control.ours = False
                return
            self.stopping = self.reset_tries = 0
            self.asked = self.asked and not charging
            self.reset_pending = self.asked
            await self._follow(ts, context)
            return
        self.stopping = 2  # ask again if it carries on
        await self._send(ts, command, context, start=False)

    async def _follow(self, ts: float, context: Context | None) -> None:
        """Start the car, or keep its current at what was decided."""
        command, current = self.command, self.data.get(CONF_CURRENT)
        shown = readings.number(self.hass, current)
        if current:
            self._arrived(shown, ts)
            if self.kept is not None:
                if shown is not None and shown > self.kept:
                    self.kept = None
                elif ts < self.kept_until and command.amps > self.kept:
                    command = replace(command, amps=int(self.kept))
        if not self.state.charging:
            await self._begin(ts, command, shown, context)
            return
        same = command.amps == self.sent_amps
        if self.ordered_amps and self.sent_amps > 0:
            allowed = max(self.sent_amps, command.amps)
            fits = self._fits(shown, allowed) or self._obeys(allowed)
            if ts - self.ordered_at >= (SLOW_CONFIRM_S if fits else CONFIRM_S):
                await self._not_taken(ts, command, shown, context)
                return
            if self.sent_amps <= command.amps:  # less is never kept waiting
                return
        elif same and (not current or (shown is not None and self._our_amps(shown))):
            self.tries, self.problem = 0, None
            if self.kept is not None:
                self.problem = f"{OWN_LIMIT} {self.kept:g} A"
            if ts - self.ordered_at >= CONFIRM_S:
                self.refused = self.slips = 0
            return
        elif same and shown is not None:
            # It showed our current and then another one, all by itself.
            soon = ts - self.ordered_at < CONFIRM_S
            self.slips = self.slips + 1 if soon else 0
            if self.slips > 1:
                await self._not_taken(ts, command, shown, context)
                return
        if self.sent_amps < 0 and ts < self.denied_until:
            known = self.applied_amps if shown is None else shown
            if known is not None and self.ordered_amps:
                known = max(known, self.ordered_amps[-1])  # it may have been taken
            if known is not None and command.amps >= known:
                return  # it failed just now, and only less is urgent
        await self._send(ts, command, context, start=False)

    async def _begin(
        self,
        ts: float,
        command: CarCommand,
        shown: float | None,
        context: Context | None,
    ) -> None:
        """Start, but only once the charger shows no more than was ordered."""
        if self.control.went_quiet and not self.tries:
            return  # stopped by hand or by the car, which has to count first
        fits = not self.data.get(CONF_CURRENT) or self._fits(shown, command.amps)
        waiting = self.asked and self.sent_amps > 0
        if waiting and not fits and command.amps >= self.sent_amps:
            self.control.ours = False
            if ts - self.ordered_at >= CONFIRM_S:
                await self._not_taken(ts, command, shown, context)
            return
        if not fits and ts < self.again_at:
            self.control.ours = False
            return
        # A rejected current limit has not started the charger. Recheck
        # it sooner than a sent start, without claiming a manual session.
        retry_after = RESEND_S / 2 if self.sent_amps < 0 else RESEND_S
        if not waiting and ts - self.sent_at < retry_after:
            if self.sent_amps <= 0:
                self.control.ours = False
            return
        if self.tries >= MAX_TRIES:
            self.control.ours = False
            self.problem = NOT_STARTING
            return
        await self._send(ts, command, context, start=True)

    def _our_amps(self, shown: float) -> bool:
        """Whether this current is one that HECS set."""
        return shown == self.applied_amps or shown in self.ordered_amps

    def _fits(self, shown: float | None, amps: float) -> bool:
        """Whether the charger is set to a current of no more than this."""
        least = self.control.spec.min_amps
        return shown is not None and least <= shown <= amps + 1e-6

    def _obeys(self, amps: float) -> bool:
        """Whether the power, measured after the last order, is within this current."""
        meter = self.data.get(CONF_POWER)
        state = self.hass.states.get(meter) if meter else None
        if state is None or state.last_reported.timestamp() <= self.sent_at:
            return False
        power = self.home_charge_power()
        # The voltage may be a little higher than the one in the settings.
        return power is not None and power <= self.control.spec.kw(amps) * 1.1

    def _arrived(self, shown: float | None, ts: float) -> None:
        """Note that the charger now shows a current that was ordered."""
        for index, value in enumerate(self.ordered_amps):
            if shown is not None and isclose(shown, value, abs_tol=1e-6):
                self.applied_amps, self.ordered_at = shown, ts
                self.again_at = float("-inf")
                del self.ordered_amps[: index + 1]
                return

    async def _not_taken(
        self,
        ts: float,
        command: CarCommand,
        shown: float | None,
        context: Context | None,
    ) -> None:
        """The charger had its time, and does not show what was ordered."""
        ordered = self.ordered_amps[-1] if self.ordered_amps else self.applied_amps
        lower = shown is not None and ordered is not None and shown < ordered
        if shown is not None and lower and self._fits(shown, command.amps):
            # A lower limit of its own is safe. Go on with it, and ask again later.
            self.kept, self.kept_until = shown, ts + RESET_AGAIN_S
            self.applied_amps, self.sent_amps = shown, int(shown)
            self.ordered_amps.clear()
            return
        _failed(self, "Could not reach the charger", HomeAssistantError(UNCONFIRMED))
        self.refused += 1
        soon = self.refused < MAX_TRIES
        self.again_at = ts + (RESEND_S / 2 if soon else RESET_AGAIN_S)
        await self._stop_above(ts, command, context)
        self.sent_at, self.sent_amps = ts, -1

    async def _stop_above(
        self, ts: float, command: CarCommand, context: Context | None
    ) -> None:
        """Stop our charge when the charger still shows more than the command.

        A current reduction that cannot be applied must never turn into an
        increase, or leave an owned charge above its budget.
        """
        if not self.control.ours or not self._connected():
            return
        actual = readings.number(self.hass, self.data.get(CONF_CURRENT))
        if actual is not None and actual > command.amps:
            self.control.ours = False
            self.stopping = 2
            await self._send(
                ts,
                CarCommand(False, 0, "Current limit unavailable"),
                context,
                start=False,
            )

    def _connected(self) -> bool:
        return (
            self.location_ok
            and self.state.plugged is True
            and _plugged(self.hass, self.data.get(CONF_PLUGGED), self._arrival())
            is True
        )

    def _left_on(self) -> bool:
        """Whether the switch is on from our start and nobody touched it since."""
        entity_id = self.data.get(CONF_SWITCH) or ""
        if not entity_id.startswith(("switch.", "input_boolean.")):
            return False
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            if self.control.ours and self.state.left_on:
                self.switch_lost = True
            return False
        lost, self.switch_lost = self.switch_lost, False
        if state.state != "on":
            return False
        if lost and self.control.ours:
            self.on_since = state.last_changed  # only its report came back
        waited = state.last_changed.timestamp() - self.switched_at
        if self.on_since is None and 0 <= waited <= RESEND_S:
            self.on_since = state.last_changed
        return state.last_changed == self.on_since

    async def _switch_off(self, context: Context | None) -> None:
        """Turn off the switch HECS left on for a car that was unplugged at home."""
        since = self._arrival()
        power = self._power(since)
        if (
            self.command.on is not False
            or self.left_tries >= MAX_TRIES
            or not self.location_ok
            or _plugged(self.hass, self.data.get(CONF_PLUGGED), since) is not False
            or not self._left_on()
            # Another car may be charging here, or the meter cannot tell.
            or (self.data.get(CONF_POWER) and (power is None or power >= CHARGING_KW))
        ):
            return
        self.left_tries += 1
        try:
            await switch(self.hass, self.data[CONF_SWITCH], False, context)
        except Exception as err:
            _failed(self, "Could not reach the charger", err)

    def _plug_gap(self, ts: float) -> bool:
        """Whether the plug report is missing right now, and only for a moment."""
        since = self._arrival()
        if _plugged(self.hass, self.data.get(CONF_PLUGGED), since) is not None:
            return False
        home = tracker_home(self.hass, self.tracker)
        return self.control.gap(replace(self.state, plugged=None, home=home), ts)

    def _hold(self) -> None:
        """Send nothing during a plug gap, but remember what is still to do."""
        power = self._power(self._arrival())
        if self.command.on is False:  # could not be sent, so ask after the gap
            self.stopping, self.reset_pending = 2, True
        elif power is not None and power < CHARGING_KW:
            self.stopping = 0  # the last stop has worked
        if self.command.on and not self.tries and not self.state.charging:
            self.control.ours = False  # never asked to start

    def _stop_confirmed(self) -> bool:
        """A command acknowledgement is not evidence that current has stopped."""
        meter = self.data.get(CONF_POWER)
        source = meter or self.data.get(CONF_SWITCH) or self.data.get(CONF_PLUGGED)
        state = self.hass.states.get(source) if source else None
        if (
            not state
            or state.last_reported.timestamp() <= self.sent_at
            or not self.can_start
        ):
            return False
        if meter:
            # A charger may use a few watts itself. That is no car charging.
            power = self.home_charge_power()
            return power is not None and power < CHARGING_KW
        return (
            readings.on(self.hass, source) is False
            or readings.is_charging(self.hass, source) is False
        )

    @property
    def owes_current(self) -> bool:
        """Whether the charger may still be set to a current that HECS chose."""
        own = self.original_amps
        ours = {self.applied_amps, *self.ordered_amps} - {None, own}
        shown = readings.number(self.hass, self.data.get(CONF_CURRENT))
        # The owner's may still be shown after ours was sent.
        late = shown == own and self.ordered_amps[-1:] not in ([], [own])
        seen = shown is None or shown in ours or late
        return own is not None and bool(ours) and seen

    def _forget_original(self) -> None:
        """Forget the owner's own current, unless the charger still lacks it."""
        if not self.owes_current:
            self.original_amps = None
            self.ordered_amps.clear()

    async def _reset_current(self, ts: float, context: Context | None) -> None:
        """Put the owner's own current back after a verified stop, until it is there."""
        current, original = self.data.get(CONF_CURRENT), self.original_amps
        ordered = bool(self.ordered_amps)
        if current and original is not None and (ordered or self.applied_amps):
            actual = readings.number(self.hass, current)
            if actual is None:
                return  # unknown is not changed, so look again later
            # A limit of the charger may be gone by now, so the owner's own current is
            # asked for once. With the limit still there, the charger stays at that.
            limit = self.kept
            there = limit is not None and actual == limit == original
            # Anything but our own value is the owner's: it is back, or was changed.
            # But the owner's may still be shown after ours was sent.
            ours = self._our_amps(actual) or (ordered and actual == original)
            back = actual == original and self.reset_tries
            if ours and not back and not there:
                if self.reset_tries and ts < self.reset_at:
                    return
                error: Exception | None = None
                try:
                    value = self._fitted(original, own=True)
                    await self._write(value, context)
                except Exception as err:
                    error = err
                else:
                    actual = readings.number(self.hass, current)
                    limited = limit is not None and actual == limit < value
                    if limited or (
                        actual is not None and isclose(actual, value, abs_tol=1e-6)
                    ):
                        self.applied_amps, self.problem = actual, None
                    elif self.reset_tries:
                        error = HomeAssistantError(UNCONFIRMED)
                    else:  # it may show it a little later, so look again first
                        self.reset_tries, self.reset_at = 1, ts + RESEND_S
                        return
                if error:
                    _failed(self, "Could not reset the charger current", error)
                    self.reset_tries += 1
                    soon = self.reset_tries < MAX_TRIES
                    self.reset_at = ts + (RESEND_S if soon else RESET_AGAIN_S)
                    return
            elif self.reset_tries or limit is not None:
                self.problem = None
        self.original_amps = None
        self.ordered_amps.clear()
        self.reset_pending, self.asked, self.reset_tries = False, False, 0

    async def _send(
        self, ts: float, command: CarCommand, context: Context | None, *, start: bool
    ) -> None:
        data, hass = self.data, self.hass
        if command.on and (self.sent_amps <= 0 or not self.ordered_amps):
            self.ordered_at = ts  # further orders do not give it more time
        if command.on and self.sent_at == float("-inf") and not self.sent_amps:
            # The first order since a restart, for a charge that was not taken back.
            # The owner may have chosen another current while HECS was off.
            self._forget_original()
        self.sent_at, self.sent_amps = ts, command.amps
        if command.on:
            self._end_watch()
        if start:
            self.tries += 1
        if command.on and self.original_amps is None:
            self.original_amps = readings.number(hass, data.get(CONF_CURRENT))
        current_set = False
        variables = {
            "amps": command.amps,
            "power_w": round(self.control.spec.kw(command.amps) * 1000),
            "reason": command.reason,
        }
        try:
            if command.on:
                if start and self.tries > 1 and data.get(CONF_WAKE):
                    await switch(hass, data[CONF_WAKE], True, context)
                    if not self.can_start:
                        self.control.ours = False
                        return
                if not (start and self._is_set(command.amps)):
                    await self._set_amps(command.amps, context)
                current_set, self.denied = True, 0
                if not self.can_start:
                    if start:
                        self.control.ours = False
                    return
                if data.get(CONF_CURRENT):
                    shown = readings.number(hass, data[CONF_CURRENT])
                    self._arrived(shown, ts)
                    if start and not self._fits(shown, command.amps):
                        # It may still be set to more, so do not start it yet.
                        self.asked = self.reset_pending = True
                        self.control.ours = False
                        self.tries -= 1
                        return
                    if start:
                        self.applied_amps = shown
                        self.asked = self.reset_pending = False
                    amps = [self.applied_amps, *self.ordered_amps][-1]
                    if amps is not None:
                        variables["amps"] = amps
                        variables["power_w"] = round(self.control.spec.kw(amps) * 1000)
                if data.get(CONF_START):
                    await run_actions(
                        hass,
                        data[CONF_START],
                        f"HECS start {self.name}",
                        variables,
                        context,
                        allowed=lambda: self.can_start,
                    )
                elif start and data.get(CONF_SWITCH):
                    if readings.on(hass, data[CONF_SWITCH]) is not True:
                        self.switched_at, self.on_since = ts, None
                        self.switch_lost = False
                    await switch(hass, data[CONF_SWITCH], True, context)
            else:
                self.reset_pending, self.stop_at = True, ts
                self._watch_charge()
                if data.get(CONF_STOP):
                    await run_actions(
                        hass,
                        data[CONF_STOP],
                        f"HECS stop {self.name}",
                        variables,
                        context,
                        allowed=self._connected,
                    )
                elif data.get(CONF_SWITCH):
                    await switch(hass, data[CONF_SWITCH], False, context)
                # Leave the existing limit in place until the meter confirms the stop.
        except Exception as err:
            _failed(self, "Could not reach the charger", err)
            if start and current_set and not isinstance(err, REFUSED):
                return  # it may still start, and then the charge is ours to stop
            if start:
                self.control.ours = False
                if not current_set:
                    self.tries -= 1  # the charger has not been asked to start
            elif command.on:
                self.denied += 1
                soon = self.denied < MORE_TRIES
                self.denied_until = ts + (MORE_AGAIN_S if soon else RESET_AGAIN_S)
                await self._stop_above(ts, command, context)
            self.sent_amps = -1  # not what the car was told, so ask again

    def _is_set(self, amps: float) -> bool:
        """Whether the current sent for this start has just been shown."""
        if not self.asked or self.ordered_amps:
            return False
        shown = readings.number(self.hass, self.data.get(CONF_CURRENT))
        return (
            shown is not None
            and shown == self.applied_amps
            and self._fits(shown, amps)
            and amps - shown < 1
        )

    async def _set_amps(self, amps: float, context: Context | None) -> None:
        """Order a current. The charger may show it only a while later."""
        if not self.data.get(CONF_CURRENT) or not self.can_start:
            return
        value = self._fitted(amps)
        # Noted first: without an answer it may have been set all the same.
        self.ordered_amps = [v for v in self.ordered_amps if v != value] + [value]
        await self._write(value, context)

    def _fitted(self, amps: float, *, own: bool = False) -> float:
        """The highest current the charger can be set to within this one.

        The owner's own may be outside the range that HECS charges in.
        """
        state = self.hass.states.get(self.data[CONF_CURRENT])
        if state is None or state.attributes.get("restored"):
            raise HomeAssistantError("Charger current settings unavailable")
        attrs, spec = state.attributes, self.control.spec
        low = float(attrs.get("min", spec.min_amps))
        high = float(attrs.get("max", spec.max_amps))
        step = float(attrs.get("step", 1))
        if not all(isfinite(v) for v in (low, high, step)) or step <= 0 or high < low:
            raise HomeAssistantError("Invalid charger current settings")
        # Snap down, never up. Even when the hardware minimum exceeds our
        # configured minimum, the requested amps remain a hard upper bound.
        limit = min(amps, high) if own else min(amps, high, spec.max_amps)
        value = round(low + floor((limit - low) / step + 1e-9) * step, 6)
        if not (low if own else max(low, spec.min_amps)) <= value <= limit:
            raise HomeAssistantError(
                "No supported charger current fits the available power"
            )
        return value

    async def _write(self, amps: float, context: Context | None) -> None:
        entity_id = self.data[CONF_CURRENT]
        async with asyncio.timeout(ANSWER_WITHIN_S):
            await self.hass.services.async_call(
                entity_id.partition(".")[0],
                "set_value",
                {ATTR_ENTITY_ID: entity_id, "value": amps},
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
    powered: bool | None = None
    short_kwh: float = 0.0
    # Whether a start that failed reached the device all the same. None: no answer.
    started: bool | None = False
    # Whether somebody is home. Unknown counts as home.
    occupied: bool = True
    # What `occupied` was when HECS last set up its own run of the air conditioner.
    set_for_home: bool | None = None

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
            if isinstance(data.get("set_for_home"), bool):
                self.set_for_home = data["set_for_home"]

    def dump_care(self) -> dict[str, Any]:
        """State worth keeping on any day, not only the same one."""
        kept: dict[str, Any] = {
            "boost": self.boosted.dump(),
            "pool": self.pool.dump(),
        }
        if self.set_for_home is not None:
            kept["set_for_home"] = self.set_for_home
        return kept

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

    @property
    def cool_target(self) -> float:
        """The temperature to cool to, in Celsius.

        The one for when people are home counts only while somebody is, and only on a
        climate entity, within its own limits and steps.
        """
        picked = self.data.get(CONF_HOME_TEMP)
        entity_id = str(self.data.get(CONF_ENTITY) or "")
        if picked is None or not self.occupied or not entity_id.startswith("climate."):
            return self.comfort[0]
        unit = self.hass.config.units.temperature_unit
        value = TemperatureConverter.convert(float(picked), "°C", unit)
        state = self.hass.states.get(entity_id)
        limits = state.attributes if state else {}
        if step := limits.get("target_temp_step"):
            value = round(value / step) * step
        value = max(value, limits.get("min_temp", value))
        value = min(value, limits.get("max_temp", value))
        return float(TemperatureConverter.convert(value, unit, "°C"))

    async def follow_home(self, context: Context | None) -> None:
        """Set HECS's own run again, once, when people come home or leave.

        Never a run that a person started. Nothing is waited for: an order that
        fails is logged by Home Assistant and holds nothing up.
        """
        if not (self.control.ours and self.is_on) or self.command.on is not None:
            return
        if self.set_for_home in (None, self.occupied):
            return
        self.set_for_home = self.occupied
        entity_id = str(self.data.get(CONF_ENTITY) or "")
        state = self.hass.states.get(entity_id)
        if state is None:
            return
        if state.state == "cool" and self.data.get(CONF_HOME_TEMP) is not None:
            await self._set_temperature(entity_id, self.cool_target, context, False)
        await self._set_fan(entity_id, context)

    async def _set_temperature(
        self, entity_id: str, celsius: float, context: Context | None, wait: bool
    ) -> None:
        unit = self.hass.config.units
        await self.hass.services.async_call(
            "climate",
            "set_temperature",
            {
                ATTR_ENTITY_ID: entity_id,
                "temperature": round(unit.temperature(celsius, "°C"), 1),
            },
            blocking=wait,
            context=context,
        )

    async def _set_fan(self, entity_id: str, context: Context | None) -> None:
        """Ask once for the chosen fan speed while people are home, if offered.

        Not waited for, so a fan that fails or stays silent never holds up cooling.
        """
        speed = self.data.get(CONF_START_FAN)
        state = self.hass.states.get(entity_id)
        if not speed or not self.occupied or state is None:
            return
        features = state.attributes.get("supported_features") or 0
        if not features & ClimateEntityFeature.FAN_MODE:
            return
        if speed not in (state.attributes.get("fan_modes") or ()):
            return
        await self.hass.services.async_call(
            "climate",
            "set_fan_mode",
            {ATTR_ENTITY_ID: entity_id, "fan_mode": speed},
            blocking=False,
            context=context,
        )

    def read(self) -> None:
        """Read whether it is on and what it uses."""
        meter = self.data.get(CONF_POWER)
        kw = readings.power(self.hass, [meter]) if meter else None
        if meter:
            age = readings.age(self.hass, [meter])
            state = self.hass.states.get(meter)
            if (
                state is None
                or state.attributes.get("restored")
                or age is None
                or not 0 <= age <= SOURCE_STALE_S
            ):
                kw = None
        if self.controllable:
            self.is_on = readings.on(self.hass, self.data[CONF_ENTITY])
        else:
            # Only a meter: it is on when it draws a real share of its usual power.
            running = max(0.05, 0.1 * self.control.spec.kw)
            self.is_on = None if kw is None else kw >= running
        if self.started is not False:
            # It may run because of us, and then it is ours to end. The controller
            # lets go again when it does not come on.
            self.control.ours = True
            self.control.awaiting_on = self.control.switched_at
            if self.started is None and self.is_on:
                self.problem = None  # the start worked
            self.started = False
        self.powered = self.is_on
        if self.kind == KIND_POOL and meter and self.is_on:
            # Switch state proves ownership. Only the meter confirms motor work.
            self.powered = (
                None if kw is None else kw >= max(0.05, 0.1 * self.control.spec.kw)
            )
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
        self.started = None if on else False
        try:
            if self.kind == KIND_AC and entity_id.startswith("climate."):
                async with asyncio.timeout(ANSWER_WITHIN_S):
                    await self._climate(entity_id, on, context)
            else:
                await switch(self.hass, entity_id, on, context)
            self.problem, self.started = None, False
        except Exception as err:
            what = "set its temperature" if self.started else "switch it"
            _failed(self, f"Could not {what}", err)
            if not self.started and isinstance(err, REFUSED):
                self.started = False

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
            await self._set_fan(entity_id, context)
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
        self.started = True  # it runs now, whatever becomes of its temperature
        if self.data.get(CONF_HOME_TEMP) is not None or self.data.get(CONF_START_FAN):
            self.set_for_home = self.occupied
        target = self.cool_target if self.cooling else self.comfort[2]
        await self._set_temperature(entity_id, target, context, True)
        await self._set_fan(entity_id, context)
