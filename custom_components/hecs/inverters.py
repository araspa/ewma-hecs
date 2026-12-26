# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""How each brand of inverter is told to charge, hold, sell or go back to normal.

A preset is a short list of steps for each mode. Steps act on entities that another
integration already provides. `links.py` is for the inverters HECS talks to itself. Option names
were read from the source of the integration named in each preset. `tested` is only
true for a preset that somebody has confirmed on real hardware.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine, Mapping, Sequence
from dataclasses import dataclass, field
from math import trunc
from typing import Any

from homeassistant.const import (
    ATTR_ASSUMED_STATE,
    ATTR_ENTITY_ID,
    STATE_UNAVAILABLE,
)
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script, async_validate_actions_config
from homeassistant.helpers.trace import StopReason, script_execution_cv
from homeassistant.util import dt as dt_util

from . import readings
from .const import DOMAIN
from .core.ewma import clamp
from .core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from .link import LinkError
from .links import Links

NONE = "none"
CUSTOM = "custom"
DIRECT = "direct"  # HECS talks to the inverter itself, see links.py
DIRECT_MINUTES = 20  # an order runs out by itself if HECS stops renewing it
WAIT_AVAILABLE_S = 20

# Values a step can ask for. Anything else is used as it is.
POWER = "@power"
MINUS_POWER = "@minus_power"
MAX_CHARGE = "@max_charge"
MAX_DISCHARGE = "@max_discharge"
IMPORT_LIMIT = "@import_limit"
SOC_TARGET = "@soc_target"
SOC_NOW = "@soc_now"
SOC_MIN = "@soc_min"
DEPTH_NOW = "@depth_now"
DEPTH_MAX = "@depth_max"
PRESS = "@press"


@dataclass(frozen=True)
class Role:
    """An entity (or device) the preset needs. `hint` finds a likely one."""

    key: str
    domains: tuple[str, ...]
    hint: tuple[str, ...] = ()
    optional: bool = False
    multiple: bool = False


@dataclass(frozen=True)
class Step:
    """Set one entity. A tuple is a list of option names to look for."""

    role: str
    value: str | float | bool | tuple[str, ...]


@dataclass(frozen=True)
class Call:
    """Run an action on the device chosen for a role."""

    role: str
    action: str
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Preset:
    """One supported way of controlling an inverter."""

    key: str
    name: str
    integration: str
    roles: tuple[Role, ...] = ()
    modes: Mapping[str, tuple[Step | Call, ...]] = field(default_factory=dict)
    tested: bool = False


def _select(key: str, *hint: str, optional: bool = False) -> Role:
    return Role(key, ("select", "input_select"), hint, optional)


def _number(key: str, *hint: str, optional: bool = False) -> Role:
    return Role(key, ("number", "input_number"), hint, optional)


def _switch(key: str, *hint: str, optional: bool = False) -> Role:
    return Role(key, ("switch", "input_boolean"), hint, optional)


def _powerwall(key: str, name: str, integration: str) -> Preset:
    return Preset(
        key,
        name,
        integration,
        (
            _number("reserve", "backup_reserve"),
            _switch("grid_charging", "charging_from_grid", "grid_charging"),
            _select("operation_mode", "operation_mode", optional=True),
        ),
        {
            CHARGE: (
                Step("operation_mode", ("self_consumption",)),
                Step("grid_charging", True),
                Step("reserve", SOC_TARGET),
            ),
            HOLD: (Step("grid_charging", False), Step("reserve", SOC_NOW)),
            SELF_USE: (
                Step("reserve", SOC_MIN),
                Step("grid_charging", False),
                Step("operation_mode", ("self_consumption",)),
            ),
        },
    )


PRESETS: dict[str, Preset] = {
    p.key: p
    for p in (
        Preset(
            "fronius_modbus",
            "Fronius GEN24 or Verto (Fronius Modbus)",
            "fronius_modbus",
            (
                _select("mode", "storage_control_mode", "ext_control_mode"),
                _number("charge_power", "grid_charge_power"),
                _number("discharge_power", "grid_discharge_power", optional=True),
            ),
            {
                # The power numbers only exist while their mode is selected.
                CHARGE: (
                    Step("mode", ("charge_from_grid", "Charge from Grid")),
                    Step("charge_power", POWER),
                ),
                HOLD: (Step("mode", ("block_discharging", "Block Discharging")),),
                EXPORT: (
                    Step("mode", ("discharge_to_grid", "Discharge to Grid")),
                    Step("discharge_power", POWER),
                ),
                SELF_USE: (Step("mode", ("auto",)),),
            },
        ),
        Preset(
            "fronius",
            "Fronius GEN24 (built-in Fronius integration, hold only)",
            "fronius",
            (
                _number("discharge_limit", "battery_discharge_power_limit"),
                _switch("discharge_limit_on", "battery_discharge_power_limiting"),
            ),
            {
                HOLD: (
                    Step("discharge_limit", 0.0),
                    Step("discharge_limit_on", True),
                ),
                SELF_USE: (Step("discharge_limit_on", False),),
            },
        ),
        Preset(
            "sungrow",
            "Sungrow SH (Sungrow SHx Modbus package)",
            "modbus",
            (
                _select("ems_mode", "ems_mode"),
                _select("command", "battery_forced_charge_discharge"),
                _number("power", "battery_forced_charge_discharge_power"),
            ),
            {
                CHARGE: (
                    Step("power", POWER),
                    Step("command", ("Forced charge",)),
                    Step("ems_mode", ("Forced mode", "Compulsory mode")),
                ),
                # The package calls this "Battery Bypass Mode".
                HOLD: (
                    Step("command", ("Stop (default)", "Stop")),
                    Step("ems_mode", ("Forced mode", "Compulsory mode")),
                ),
                EXPORT: (
                    Step("power", POWER),
                    Step("command", ("Forced discharge",)),
                    Step("ems_mode", ("Forced mode", "Compulsory mode")),
                ),
                SELF_USE: (
                    Step("ems_mode", ("Self-consumption mode (default)",)),
                    Step("command", ("Stop (default)", "Stop")),
                ),
            },
        ),
        Preset(
            "sigen",
            "Sigenergy (Sigenergy Local Modbus)",
            "sigen",
            (
                _switch("remote", "remote_ems"),
                _select("mode", "remote_ems_control_mode"),
                _number("charge_limit", "max_charging_limit", optional=True),
                _number("discharge_limit", "max_discharging_limit", optional=True),
            ),
            {
                CHARGE: (
                    Step("remote", True),
                    Step("charge_limit", POWER),
                    Step("mode", ("Command Charging (Grid First)",)),
                ),
                HOLD: (Step("remote", True), Step("mode", ("Standby",))),
                EXPORT: (
                    Step("remote", True),
                    Step("discharge_limit", POWER),
                    Step("mode", ("Command Discharging (PV First)",)),
                ),
                SELF_USE: (
                    Step("charge_limit", MAX_CHARGE),
                    Step("discharge_limit", MAX_DISCHARGE),
                    Step("mode", ("Maximum Self Consumption",)),
                    Step("remote", False),
                ),
            },
        ),
        Preset(
            "solax",
            "SolaX (SolaX Modbus, mode 1 remote control)",
            "solax_modbus",
            (
                _select("mode", "remotecontrol_power_control"),
                _number("power", "remotecontrol_active_power"),
                _number("repeat", "remotecontrol_autorepeat_duration"),
                Role("trigger", ("button",), ("remotecontrol_trigger",)),
            ),
            {
                CHARGE: (
                    Step("mode", ("Enabled Battery Control",)),
                    Step("power", POWER),
                    Step("repeat", 1800.0),
                    Step("trigger", PRESS),
                ),
                HOLD: (
                    Step("mode", ("Enabled No Discharge",)),
                    Step("repeat", 1800.0),
                    Step("trigger", PRESS),
                ),
                EXPORT: (
                    Step("mode", ("Enabled Battery Control",)),
                    Step("power", MINUS_POWER),
                    Step("repeat", 1800.0),
                    Step("trigger", PRESS),
                ),
                SELF_USE: (Step("mode", ("Disabled",)), Step("trigger", PRESS)),
            },
        ),
        Preset(
            "huawei_solar",
            "Huawei SUN2000 with LUNA2000 (Huawei Solar)",
            "huawei_solar",
            (
                Role("battery", ("device",)),
                _number("discharge_limit", "maximum_discharging_power"),
            ),
            {
                CHARGE: (
                    Step("discharge_limit", MAX_DISCHARGE),
                    Call(
                        "battery",
                        "huawei_solar.forcible_charge",
                        {"duration": 30, "power": POWER},
                    ),
                ),
                HOLD: (
                    Call("battery", "huawei_solar.stop_forcible_charge"),
                    Step("discharge_limit", 0.0),
                ),
                EXPORT: (
                    Step("discharge_limit", MAX_DISCHARGE),
                    Call(
                        "battery",
                        "huawei_solar.forcible_discharge",
                        {"duration": 30, "power": POWER},
                    ),
                ),
                SELF_USE: (
                    Call("battery", "huawei_solar.stop_forcible_charge"),
                    Step("discharge_limit", MAX_DISCHARGE),
                ),
            },
        ),
        Preset(
            "solaredge_modbus",
            "SolarEdge StorEdge (SolarEdge Modbus)",
            "solaredge_modbus",
            (
                _select("control", "storage_control_mode"),
                _select("command", "storage_command_mode"),
                _number("charge_limit", "storage_charge_limit", optional=True),
                _number("discharge_limit", "storage_discharge_limit", optional=True),
            ),
            {
                CHARGE: (
                    Step("control", ("remote_control",)),
                    Step("charge_limit", POWER),
                    Step("command", ("charge_from_solar_and_grid",)),
                ),
                HOLD: (
                    Step("control", ("remote_control",)),
                    Step("command", ("charge_from_solar",)),
                    Step("charge_limit", MAX_CHARGE),  # an earlier charge lowered it
                ),
                EXPORT: (
                    Step("control", ("remote_control",)),
                    Step("discharge_limit", POWER),
                    Step("command", ("discharge_to_maximize_export",)),
                ),
                SELF_USE: (
                    Step("charge_limit", MAX_CHARGE),
                    Step("discharge_limit", MAX_DISCHARGE),
                    Step("command", ("maximize_self_consumption",)),
                    Step("control", ("maximize_self_consumption",)),
                ),
            },
        ),
        _powerwall("teslemetry", "Tesla Powerwall (Teslemetry)", "teslemetry"),
        _powerwall("tesla_fleet", "Tesla Powerwall (Tesla Fleet)", "tesla_fleet"),
        Preset(
            "enphase_envoy",
            "Enphase IQ Battery (Enphase Envoy)",
            "enphase_envoy",
            (
                _select("mode", "storage_mode"),
                _switch("grid_charging", "charge_from_grid"),
                _number("reserve", "reserve_battery_level"),
            ),
            {
                CHARGE: (Step("grid_charging", True), Step("mode", ("backup",))),
                HOLD: (
                    Step("grid_charging", False),
                    Step("mode", ("self_consumption",)),
                    Step("reserve", SOC_NOW),
                ),
                SELF_USE: (
                    Step("grid_charging", False),
                    Step("mode", ("self_consumption",)),
                    Step("reserve", SOC_MIN),
                ),
            },
        ),
        Preset(
            "goodwe",
            "GoodWe ET, EH, ES (built-in GoodWe integration)",
            "goodwe",
            (
                _select("mode", "operation_mode"),
                _number("depth", "depth_of_discharge"),
            ),
            {
                CHARGE: (Step("mode", ("eco_charge",)),),
                HOLD: (Step("mode", ("general",)), Step("depth", DEPTH_NOW)),
                EXPORT: (
                    Step("depth", DEPTH_MAX),
                    Step("mode", ("eco_discharge",)),
                ),
                SELF_USE: (Step("depth", DEPTH_MAX), Step("mode", ("general",))),
            },
        ),
        Preset(
            "foxess_modbus",
            "FoxESS H1, H3, KH (FoxESS Modbus)",
            "foxess_modbus",
            (
                _select("mode", "remote_control", "force_charge_mode"),
                _number("charge_power", "force_charge_power"),
                _number("discharge_power", "force_discharge_power", optional=True),
                _number("min_soc", "min_soc_on_grid"),
            ),
            {
                CHARGE: (
                    Step("charge_power", POWER),
                    Step("mode", ("Force Charge",)),
                ),
                HOLD: (Step("mode", ("Disable",)), Step("min_soc", SOC_NOW)),
                EXPORT: (
                    Step("min_soc", SOC_MIN),  # a hold may have left it high
                    Step("discharge_power", POWER),
                    Step("mode", ("Force Discharge",)),
                ),
                SELF_USE: (Step("mode", ("Disable",)), Step("min_soc", SOC_MIN)),
            },
        ),
        Preset(
            "deye",
            "Deye, Sunsynk, Sol-Ark (Solarman or Sunsynk)",
            "solarman",
            (
                Role(
                    "program_soc",
                    ("number", "input_number"),
                    (r"program_\d_soc", r"prog\d_capacity"),
                    multiple=True,
                ),
                Role(
                    "program_charging",
                    ("select", "input_select"),
                    (r"program_\d_charging", r"prog\d_charge"),
                    multiple=True,
                ),
            ),
            {
                CHARGE: (
                    Step("program_soc", SOC_TARGET),
                    Step("program_charging", ("Grid", "Allow Grid")),
                ),
                HOLD: (
                    Step("program_charging", ("Disabled", "No Grid or Gen")),
                    Step("program_soc", SOC_NOW),
                ),
                SELF_USE: (
                    Step("program_charging", ("Disabled", "No Grid or Gen")),
                    Step("program_soc", SOC_MIN),
                ),
            },
        ),
        Preset(
            "victron_gx",
            "Victron ESS (built-in Victron GX integration)",
            "victron_gx",
            (
                _number("setpoint", "ac_grid_setpoint", "ac_power_setpoint"),
                _number("charge_limit", "max_charge_power"),
                _number("min_soc", "ess_min_soc"),
            ),
            {
                # A high grid setpoint asks for import; the charge limit sets how much.
                CHARGE: (
                    Step("charge_limit", POWER),
                    Step("setpoint", IMPORT_LIMIT),
                ),
                HOLD: (
                    Step("setpoint", 0.05),
                    Step("charge_limit", MAX_CHARGE),  # an earlier charge lowered it
                    Step("min_soc", SOC_NOW),
                ),
                SELF_USE: (
                    Step("setpoint", 0.05),
                    Step("charge_limit", MAX_CHARGE),
                    Step("min_soc", SOC_MIN),
                ),
            },
        ),
        Preset(
            "growatt_server",
            "Growatt MIN, MOD, MIC (built-in Growatt integration)",
            "growatt_server",
            (Role("inverter", ("device",)), _switch("grid_charging", "ac_charge")),
            {
                CHARGE: (
                    Step("grid_charging", True),
                    Call(
                        "inverter",
                        "growatt_server.update_time_segment",
                        {
                            "segment_id": 9,
                            "batt_mode": "battery_first",
                            "start_time": "00:00",
                            "end_time": "23:59",
                            "enabled": True,
                        },
                    ),
                ),
                HOLD: (
                    Step("grid_charging", False),
                    Call(
                        "inverter",
                        "growatt_server.update_time_segment",
                        {
                            "segment_id": 9,
                            "batt_mode": "battery_first",
                            "start_time": "00:00",
                            "end_time": "23:59",
                            "enabled": True,
                        },
                    ),
                ),
                SELF_USE: (
                    Step("grid_charging", False),
                    Call(
                        "inverter",
                        "growatt_server.update_time_segment",
                        {
                            "segment_id": 9,
                            "batt_mode": "load_first",
                            "start_time": "00:00",
                            "end_time": "23:59",
                            "enabled": False,
                        },
                    ),
                ),
            },
        ),
        Preset(
            CUSTOM,
            "Something else: I will choose the actions",
            "",
            modes={CHARGE: (), HOLD: (), EXPORT: (), SELF_USE: ()},
        ),
    )
}


class InverterError(HomeAssistantError):
    """The inverter could not be told what to do."""


@dataclass(frozen=True)
class Request:
    """The numbers behind one order."""

    mode: str
    kw: float
    soc_target: float
    soc_now: float
    soc_min: float
    max_charge: float
    max_discharge: float
    import_limit: float


class Inverter:
    """Sends orders using a preset or the owner's own actions."""

    def __init__(
        self,
        hass: HomeAssistant,
        preset: str,
        roles: Mapping[str, Any] | None,
        actions: Mapping[str, Sequence[dict[str, Any]]] | None,
        links: Links | None = None,
    ) -> None:
        """Pick the preset and check which modes it can really do."""
        self.links = links or None
        self.hass = hass
        self.preset = PRESETS.get(preset)
        if preset == DIRECT and self.links:
            self.preset = Preset(DIRECT, "Direct connection", "", (), {})
        self.roles = dict(roles or {})
        self.actions = {k: list(v) for k, v in (actions or {}).items() if v}
        # What each switch, option and battery level was last told, or None when that
        # may have failed.
        self._told: dict[str, str | None] = {}
        # When one of them was last told something new. Only later reports are proof.
        self._changed_at = dt_util.utcnow()
        self._try_again = False  # the last order was a way back that partly failed
        self._lock = asyncio.Lock()

    def can(self, mode: str) -> bool:
        """Whether this mode is available, and so is the way back from it."""
        if self.preset is None:
            return False
        if self.preset.key == CUSTOM:
            return bool(self.actions.get(mode) and self.actions.get(SELF_USE))
        if self.preset.key == DIRECT:
            return bool(self.links and self.links.can(mode))
        if mode not in self.preset.modes:
            return False
        missing = {
            r.key
            for r in self.preset.roles
            if not self.roles.get(r.key) and not r.optional
        }
        if missing:
            return False
        if mode == EXPORT:  # selling without a power setting could empty the battery
            wanted = {s.role for s in self.preset.modes[mode]}
            return all(self.roles.get(role) for role in wanted)
        return True

    async def send(self, request: Request, context: Context | None = None) -> None:
        """Send one order. Raises InverterError when any part of it fails."""
        if self.preset is None:
            raise InverterError("No inverter is set up")
        async with self._lock:
            if self.preset.key == CUSTOM:
                await self._guard(self._run_custom(request, context))
                return
            if self.preset.key == DIRECT and self.links:
                try:
                    await self.links.async_send(
                        request.mode,
                        request.kw,
                        request.soc_target,
                        request.soc_min,
                        DIRECT_MINUTES,
                    )
                except LinkError as err:
                    raise InverterError(str(err)) from err
                return
            failed: InverterError | None = None
            if request.mode != SELF_USE:
                self._try_again = False
            for step, target in self._steps(self.preset, request.mode):
                if failed and isinstance(step, Step) and step.value == PRESS:
                    continue  # the button would send the old order once more
                work = (
                    self._call(step, target, request, context)
                    if isinstance(step, Call)
                    else self._set(step, target, request, context)
                )
                try:
                    await self._guard(work)
                except InverterError as err:
                    if request.mode != SELF_USE:
                        raise
                    # Going back to normal must not stop at the first hurdle.
                    failed = failed or err
                except asyncio.CancelledError:
                    # The time is up. The next way back is a second try of this one.
                    self._try_again = request.mode == SELF_USE
                    raise
            self._try_again = failed is not None
            if failed:
                raise failed

    def _steps(self, preset: Preset, mode: str) -> list[tuple[Step | Call, str]]:
        """Every step of a mode with its entity or device, in the order to send them.

        Going back to normal starts with what answers now. Waiting for one entity must
        not use up the time in which the others could be set.
        """
        now: list[tuple[Step | Call, str]] = []
        later: list[tuple[Step | Call, str]] = []
        for step in preset.modes[mode]:
            targets = self.roles.get(step.role) or ()  # optional, and not set up
            for target in [targets] if isinstance(targets, str) else targets:
                # A button sends what was set before it, so it has to wait for that.
                away = isinstance(step, Step) and (
                    self._state(target) is None or (step.value == PRESS and bool(later))
                )
                row = later if away and mode == SELF_USE else now
                row.append((step, target))
        return now + later

    def _state(self, entity_id: str) -> State | None:
        """What an entity shows, or None while it is away."""
        state = self.hass.states.get(entity_id)
        return None if state is None or state.state == STATE_UNAVAILABLE else state

    @staticmethod
    async def _guard(work: Coroutine[Any, Any, None]) -> None:
        """Turn every way an action can fail into one kind of error."""
        try:
            await work
        except InverterError:
            raise
        except Exception as err:  # an integration can let its library's errors through
            raise InverterError(str(err) or type(err).__name__) from err

    async def _run_custom(self, request: Request, context: Context | None) -> None:
        sequence = self.actions.get(request.mode)
        if not sequence:
            raise InverterError(f"No actions are set for {request.mode}")
        steps = await async_validate_actions_config(
            self.hass, cv.SCRIPT_SCHEMA(sequence)
        )
        script = Script(self.hass, steps, f"HECS battery {request.mode}", DOMAIN)
        ended = StopReason()
        token = script_execution_cv.set(ended)
        try:
            await script.async_run(
                {
                    "mode": request.mode,
                    "power_w": round(request.kw * 1000),
                    "power_kw": round(request.kw, 2),
                    "target_soc": round(request.soc_target),
                    "soc": round(request.soc_now),
                    "min_soc": round(request.soc_min),
                    "duration_min": 30,
                },
                context,
            )
        finally:
            script_execution_cv.reset(token)
        # A stop with an error, a condition that is not met and a wait that runs out
        # of time end the actions early without raising anything.
        if ended.script_execution != "finished":
            raise InverterError(
                f"Your own actions for {request.mode} stopped before the end. Look for "
                "a condition, a wait or a stop in them"
            )

    @staticmethod
    def _amount(value: Any, request: Request) -> tuple[float, str] | None:
        """(amount, kind) for a token, where kind is 'kw' or 'soc'."""
        table: dict[str, tuple[float, str]] = {
            POWER: (request.kw, "kw"),
            MINUS_POWER: (-request.kw, "kw"),
            MAX_CHARGE: (request.max_charge, "kw"),
            MAX_DISCHARGE: (request.max_discharge, "kw"),
            IMPORT_LIMIT: (request.import_limit, "kw"),
            SOC_TARGET: (request.soc_target, "soc"),
            SOC_NOW: (max(request.soc_now, request.soc_min), "soc"),
            SOC_MIN: (request.soc_min, "soc"),
            DEPTH_NOW: (100 - max(request.soc_now, request.soc_min), "soc"),
            DEPTH_MAX: (100 - request.soc_min, "soc"),
        }
        return table.get(value) if isinstance(value, str) else None

    async def _call(
        self, step: Call, device_id: str, request: Request, context: Context | None
    ) -> None:
        domain, _, service = step.action.partition(".")
        if not self.hass.services.has_service(domain, service):
            raise InverterError(f"The action {step.action} is not available")
        data: dict[str, Any] = {"device_id": device_id}
        for key, value in step.data.items():
            amount = self._amount(value, request)
            if amount is None:
                data[key] = value
            else:
                data[key] = round(amount[0] * (1000 if amount[1] == "kw" else 1))
        await self.hass.services.async_call(
            domain, service, data, blocking=True, context=context
        )

    async def _set(
        self, step: Step, entity_id: str, request: Request, context: Context | None
    ) -> None:
        # Home Assistant only allows a few seconds for everything when it stops.
        for _ in range(1 if self.hass.is_stopping else WAIT_AVAILABLE_S):
            state = self._state(entity_id)
            if state is not None:
                break
            await asyncio.sleep(1)
        else:
            raise InverterError(f"{entity_id} is not available")
        domain = entity_id.partition(".")[0]
        data: dict[str, Any] = {ATTR_ENTITY_ID: entity_id}
        wanted: str | None = None
        level: float | None = None
        if step.value is PRESS or step.value == PRESS:
            service = "press"
        elif isinstance(step.value, bool):
            wanted = "on" if step.value else "off"
            service = "turn_on" if step.value else "turn_off"
        elif isinstance(step.value, tuple):
            option = match_option(state.attributes.get("options") or (), step.value)
            if option is None:
                raise InverterError(
                    f"{entity_id} has no option called {' or '.join(step.value)}"
                )
            wanted = option
            service, data["option"] = "select_option", option
        else:
            amount = self._amount(step.value, request)
            kind = amount[1] if amount else ("raw" if step.role == "repeat" else "kw")
            value = amount[0] if amount else float(step.value)
            service = "set_value"
            data["value"] = fit_number(
                state.attributes, value, kind, request, token=step.value
            )
            if kind == "soc":
                level = data["value"]
                wanted = str(level)
        # The state can still be the one from before the last order. It only proves
        # that there is nothing to do when that order asked for the same.
        if level is None:
            done = state.state == wanted and self._told.get(entity_id, wanted) == wanted
        else:
            # Inverters keep a battery level for good, in memory that wears out. A
            # power belongs to a mode that can run out, so that is always repeated.
            # The way back is always sent in full once. While a part of it fails it is
            # tried again all day, and then a level that holds is left alone too.
            again = request.mode != SELF_USE or self._try_again
            done = again and self._holds(state, level)
        if done:
            return
        new = self._told.get(entity_id) != wanted
        self._told[entity_id] = None
        await self.hass.services.async_call(
            domain, service, data, blocking=True, context=context
        )
        self._told[entity_id] = wanted
        if new:
            self._changed_at = dt_util.utcnow()

    def _holds(self, state: State, level: float) -> bool:
        """Whether the inverter itself has reported the level it was told."""
        return (
            self._told.get(state.entity_id) == str(level)
            and readings.number(self.hass, state.entity_id) == level
            and not state.attributes.get(ATTR_ASSUMED_STATE)
            and state.last_reported > self._changed_at
        )


def match_option(options: Sequence[str], wanted: Sequence[str]) -> str | None:
    """Find an option, ignoring case, spaces and punctuation."""

    def plain(text: str) -> str:
        return "".join(c for c in text.lower() if c.isalnum())

    table = {plain(o): o for o in options}
    return next((table[plain(w)] for w in wanted if plain(w) in table), None)


def fit_number(
    attributes: Mapping[str, Any],
    value: float,
    kind: str,
    request: Request,
    *,
    token: str | float | None = None,
) -> float:
    """Convert to the number entity's own unit, then keep it in range."""
    if kind == "kw":
        unit = str(attributes.get("unit_of_measurement") or "W").lower()
        if unit == "w":
            value *= 1000
        elif unit == "%":
            discharge = token == MAX_DISCHARGE or (
                token != MAX_CHARGE and request.mode == EXPORT
            )
            rating = request.max_discharge if discharge else request.max_charge
            value = 100 * value / max(rating, 0.1)
        elif unit != "kw":
            raise InverterError(f"Cannot set a power in {unit}")
    low, high = attributes.get("min"), attributes.get("max")
    if isinstance(low, int | float) and isinstance(high, int | float) and high > low:
        value = clamp(value, low, high)
    step = attributes.get("step")
    if isinstance(step, int | float) and step > 0:
        # Do not round a power order past the available headroom, including
        # negative power on inverters that use a signed number.
        steps = trunc(round(value / step, 9)) if kind == "kw" else round(value / step)
        value = round(steps * step, 4)
        if isinstance(high, int | float) and value > high:
            value = round(value - step, 4)
        if isinstance(low, int | float) and value < low:
            value = low
    return value
