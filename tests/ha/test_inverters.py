# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What each brand's inverter is really told, for every mode it can do."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from custom_components.hecs.inverters import (
    PRESETS,
    Inverter,
    InverterError,
    Request,
    fit_number,
)

ORDER = Request(
    mode=CHARGE,
    kw=2.5,
    soc_target=80,
    soc_now=47,
    soc_min=10,
    max_charge=5,
    max_discharge=4,
    import_limit=7,
)
WATTS = {"unit_of_measurement": "W", "min": -10000, "max": 10000, "step": 1}
KILOWATTS = {"unit_of_measurement": "kW", "min": 0, "max": 10, "step": 0.01}
PERCENT = {"unit_of_measurement": "%", "min": 0, "max": 100, "step": 1}

TESLA = (
    {
        "reserve": ("number.reserve", "20", PERCENT),
        "grid_charging": ("switch.grid_charging", "", None),
        "operation_mode": (
            "select.operation",
            "autonomous",
            ["autonomous", "backup", "self_consumption"],
        ),
    },
    {
        CHARGE: [
            ("select.operation", "self_consumption"),
            ("switch.grid_charging", "on"),
            ("number.reserve", 80),
        ],
        HOLD: [("switch.grid_charging", "off"), ("number.reserve", 47)],
        SELF_USE: [
            ("number.reserve", 10),
            ("switch.grid_charging", "off"),
            ("select.operation", "self_consumption"),
        ],
    },
)

# For each preset: the entities it needs (id, state, options or number attributes),
# then the orders that have to reach them, in this order.
HOUSES: dict[str, tuple[dict[str, Any], dict[str, list[tuple[str, Any]]]]] = {
    "fronius_modbus": (
        {
            "mode": (
                "select.mode",
                "",
                [
                    "auto",
                    "pv_charge_limit",
                    "discharge_limit",
                    "charge_from_grid",
                    "discharge_to_grid",
                    "block_discharging",
                    "block_charging",
                ],
            ),
            "charge_power": ("number.charge", "0", {**WATTS, "min": 0, "step": 10}),
            "discharge_power": ("number.discharge", "0", {**WATTS, "min": 0}),
        },
        {
            CHARGE: [("select.mode", "charge_from_grid"), ("number.charge", 2500)],
            HOLD: [("select.mode", "block_discharging")],
            EXPORT: [("select.mode", "discharge_to_grid"), ("number.discharge", 2500)],
            SELF_USE: [("select.mode", "auto")],
        },
    ),
    "fronius": (
        {
            "discharge_limit": ("number.limit", "5000", {**WATTS, "min": 0}),
            "discharge_limit_on": ("switch.limit", "", None),
        },
        {
            HOLD: [("number.limit", 0), ("switch.limit", "on")],
            SELF_USE: [("switch.limit", "off")],
        },
    ),
    "sungrow": (
        {
            "ems_mode": (
                "input_select.ems",
                "",
                ["Self-consumption mode (default)", "Forced mode", "External EMS"],
            ),
            "command": (
                "input_select.command",
                "",
                ["Stop (default)", "Forced charge", "Forced discharge"],
            ),
            "power": ("input_number.power", "0", {**WATTS, "min": 0}),
        },
        {
            CHARGE: [
                ("input_number.power", 2500),
                ("input_select.command", "Forced charge"),
                ("input_select.ems", "Forced mode"),
            ],
            HOLD: [
                ("input_select.command", "Stop (default)"),
                ("input_select.ems", "Forced mode"),
            ],
            EXPORT: [
                ("input_number.power", 2500),
                ("input_select.command", "Forced discharge"),
                ("input_select.ems", "Forced mode"),
            ],
            SELF_USE: [
                ("input_select.ems", "Self-consumption mode (default)"),
                ("input_select.command", "Stop (default)"),
            ],
        },
    ),
    "sigen": (
        {
            "remote": ("switch.remote", "", None),
            "mode": (
                "select.mode",
                "",
                [
                    "PCS Remote Control",
                    "Standby",
                    "Maximum Self Consumption",
                    "Command Charging (Grid First)",
                    "Command Charging (PV First)",
                    "Command Discharging (PV First)",
                    "Command Discharging (ESS First)",
                ],
            ),
            "charge_limit": ("number.charge", "5", KILOWATTS),
            "discharge_limit": ("number.discharge", "5", KILOWATTS),
        },
        {
            CHARGE: [
                ("switch.remote", "on"),
                ("number.charge", 2.5),
                ("select.mode", "Command Charging (Grid First)"),
            ],
            HOLD: [("switch.remote", "on"), ("select.mode", "Standby")],
            EXPORT: [
                ("switch.remote", "on"),
                ("number.discharge", 2.5),
                ("select.mode", "Command Discharging (PV First)"),
            ],
            SELF_USE: [
                ("number.charge", 5),
                ("number.discharge", 4),
                ("select.mode", "Maximum Self Consumption"),
                ("switch.remote", "off"),
            ],
        },
    ),
    "solax": (
        {
            "mode": (
                "select.mode",
                "",
                [
                    "Disabled",
                    "Enabled Power Control",
                    "Enabled Battery Control",
                    "Enabled No Discharge",
                ],
            ),
            "power": ("number.power", "0", WATTS),
            "repeat": ("number.repeat", "0", {"min": 0, "max": 28800, "step": 60}),
            "trigger": ("button.trigger", "unknown", {}),
        },
        {
            CHARGE: [
                ("select.mode", "Enabled Battery Control"),
                ("number.power", 2500),
                ("number.repeat", 1800),
                ("button.trigger", None),
            ],
            HOLD: [
                ("select.mode", "Enabled No Discharge"),
                ("number.repeat", 1800),
                ("button.trigger", None),
            ],
            EXPORT: [
                ("select.mode", "Enabled Battery Control"),
                ("number.power", -2500),
                ("number.repeat", 1800),
                ("button.trigger", None),
            ],
            SELF_USE: [("select.mode", "Disabled"), ("button.trigger", None)],
        },
    ),
    "huawei_solar": (
        {
            "battery": ("device-1", None, None),
            "discharge_limit": ("number.limit", "5000", {**WATTS, "min": 0}),
        },
        {
            CHARGE: [
                ("number.limit", 4000),
                (
                    "huawei_solar.forcible_charge",
                    {"device_id": "device-1", "duration": 30, "power": 2500},
                ),
            ],
            HOLD: [
                ("huawei_solar.stop_forcible_charge", {"device_id": "device-1"}),
                ("number.limit", 0),
            ],
            EXPORT: [
                ("number.limit", 4000),
                (
                    "huawei_solar.forcible_discharge",
                    {"device_id": "device-1", "duration": 30, "power": 2500},
                ),
            ],
            SELF_USE: [
                ("huawei_solar.stop_forcible_charge", {"device_id": "device-1"}),
                ("number.limit", 4000),
            ],
        },
    ),
    "solaredge_modbus": (
        {
            "control": (
                "select.control",
                "",
                ["disabled", "maximize_self_consumption", "remote_control"],
            ),
            "command": (
                "select.command",
                "",
                [
                    "solar_power_only",
                    "charge_from_solar",
                    "charge_from_solar_and_grid",
                    "discharge_to_maximize_export",
                    "maximize_self_consumption",
                ],
            ),
            "charge_limit": ("number.charge", "0", {**WATTS, "min": 0}),
            "discharge_limit": ("number.discharge", "0", {**WATTS, "min": 0}),
        },
        {
            CHARGE: [
                ("select.control", "remote_control"),
                ("number.charge", 2500),
                ("select.command", "charge_from_solar_and_grid"),
            ],
            HOLD: [
                ("select.control", "remote_control"),
                ("select.command", "charge_from_solar"),
                ("number.charge", 5000),
            ],
            EXPORT: [
                ("select.control", "remote_control"),
                ("number.discharge", 2500),
                ("select.command", "discharge_to_maximize_export"),
            ],
            SELF_USE: [
                ("number.charge", 5000),
                ("number.discharge", 4000),
                ("select.command", "maximize_self_consumption"),
                ("select.control", "maximize_self_consumption"),
            ],
        },
    ),
    "teslemetry": TESLA,
    "tesla_fleet": TESLA,
    "enphase_envoy": (
        {
            "mode": ("select.mode", "", ["backup", "self_consumption", "savings"]),
            "grid_charging": ("switch.grid_charging", "", None),
            "reserve": ("number.reserve", "20", PERCENT),
        },
        {
            CHARGE: [("switch.grid_charging", "on"), ("select.mode", "backup")],
            HOLD: [
                ("switch.grid_charging", "off"),
                ("select.mode", "self_consumption"),
                ("number.reserve", 47),
            ],
            SELF_USE: [
                ("switch.grid_charging", "off"),
                ("select.mode", "self_consumption"),
                ("number.reserve", 10),
            ],
        },
    ),
    "goodwe": (
        {
            "mode": (
                "select.mode",
                "",
                ["general", "off_grid", "backup", "eco", "eco_charge", "eco_discharge"],
            ),
            "depth": ("number.depth", "80", PERCENT),
        },
        {
            CHARGE: [("select.mode", "eco_charge")],
            HOLD: [("select.mode", "general"), ("number.depth", 53)],
            EXPORT: [("number.depth", 90), ("select.mode", "eco_discharge")],
            SELF_USE: [("number.depth", 90), ("select.mode", "general")],
        },
    ),
    "foxess_modbus": (
        {
            "mode": ("select.mode", "", ["Disable", "Force Charge", "Force Discharge"]),
            "charge_power": ("number.charge", "0", KILOWATTS),
            "discharge_power": ("number.discharge", "0", KILOWATTS),
            "min_soc": ("number.min_soc", "10", PERCENT),
        },
        {
            CHARGE: [("number.charge", 2.5), ("select.mode", "Force Charge")],
            HOLD: [("select.mode", "Disable"), ("number.min_soc", 47)],
            EXPORT: [
                ("number.min_soc", 10),
                ("number.discharge", 2.5),
                ("select.mode", "Force Discharge"),
            ],
            SELF_USE: [("select.mode", "Disable"), ("number.min_soc", 10)],
        },
    ),
    "deye": (
        {
            "program_soc": (["number.p1", "number.p2"], "20", PERCENT),
            "program_charging": (
                ["select.c1", "select.c2"],
                "",
                ["Disabled", "Grid", "Generator", "Both"],
            ),
        },
        {
            CHARGE: [
                ("number.p1", 80),
                ("number.p2", 80),
                ("select.c1", "Grid"),
                ("select.c2", "Grid"),
            ],
            HOLD: [
                ("select.c1", "Disabled"),
                ("select.c2", "Disabled"),
                ("number.p1", 47),
                ("number.p2", 47),
            ],
            SELF_USE: [
                ("select.c1", "Disabled"),
                ("select.c2", "Disabled"),
                ("number.p1", 10),
                ("number.p2", 10),
            ],
        },
    ),
    "victron_gx": (
        {
            "setpoint": ("number.setpoint", "50", WATTS),
            "charge_limit": ("number.charge", "5000", {**WATTS, "min": 0}),
            "min_soc": ("number.min_soc", "10", PERCENT),
        },
        {
            CHARGE: [("number.charge", 2500), ("number.setpoint", 7000)],
            HOLD: [
                ("number.setpoint", 50),
                ("number.charge", 5000),
                ("number.min_soc", 47),
            ],
            SELF_USE: [
                ("number.setpoint", 50),
                ("number.charge", 5000),
                ("number.min_soc", 10),
            ],
        },
    ),
    "growatt_server": (
        {
            "inverter": ("device-1", None, None),
            "grid_charging": ("switch.ac_charge", "", None),
        },
        {
            CHARGE: [
                ("switch.ac_charge", "on"),
                ("growatt_server.update_time_segment", ("battery_first", True)),
            ],
            HOLD: [
                ("switch.ac_charge", "off"),
                ("growatt_server.update_time_segment", ("battery_first", True)),
            ],
            SELF_USE: [
                ("switch.ac_charge", "off"),
                ("growatt_server.update_time_segment", ("load_first", False)),
            ],
        },
    ),
}
CASES = [(key, mode) for key, (_, modes) in HOUSES.items() for mode in modes]


class Wires:
    """Entities and actions that write down what they are told."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Answer for every kind of entity a preset can use."""
        self.hass = hass
        self.heard: list[tuple[str, Any]] = []
        self.failing: set[str] = set()
        for domain, services in {
            "select": ("select_option",),
            "input_select": ("select_option",),
            "number": ("set_value",),
            "input_number": ("set_value",),
            "switch": ("turn_on", "turn_off"),
            "button": ("press",),
        }.items():
            for service in services:
                hass.services.async_register(domain, service, self._entity)
        for service in (
            "forcible_charge",
            "forcible_discharge",
            "stop_forcible_charge",
        ):
            hass.services.async_register("huawei_solar", service, self._action)
        hass.services.async_register(
            "growatt_server", "update_time_segment", self._action
        )

    async def _entity(self, call: ServiceCall) -> None:
        entity_id = call.data["entity_id"]
        if entity_id in self.failing:
            raise HomeAssistantError("Modbus timed out")
        value = {"turn_on": "on", "turn_off": "off"}.get(
            call.service, call.data.get("option", call.data.get("value"))
        )
        self.heard.append((entity_id, value))

    async def _action(self, call: ServiceCall) -> None:
        data: Any = dict(call.data)
        if call.domain == "growatt_server":
            assert data["device_id"] == "device-1"
            assert (data["start_time"], data["end_time"]) == ("00:00", "23:59")
            data = (data["batt_mode"], data["enabled"])
        self.heard.append((f"{call.domain}.{call.service}", data))

    def build(self, key: str, *without: str) -> Inverter:
        """An inverter of this brand, with its entities in the state machine."""
        roles: dict[str, Any] = {}
        for role, (ids, state, extra) in HOUSES[key][0].items():
            if role in without:
                continue
            roles[role] = ids
            if state is None:
                continue
            attributes = {"options": extra} if isinstance(extra, list) else extra or {}
            for entity_id in [ids] if isinstance(ids, str) else ids:
                self.hass.states.async_set(entity_id, state or "other", attributes)
        return Inverter(self.hass, key, roles, {})


@pytest.fixture
def wires(hass: HomeAssistant) -> Wires:
    """Somewhere to send orders."""
    return Wires(hass)


def test_every_brand_is_covered() -> None:
    """A new preset has to be added here too, with every mode it can do."""
    assert set(HOUSES) == set(PRESETS) - {"custom"}
    for key, (roles, modes) in HOUSES.items():
        assert set(modes) == set(PRESETS[key].modes), key
        assert set(roles) == {r.key for r in PRESETS[key].roles}, key


@pytest.mark.parametrize(("key", "mode"), CASES)
async def test_orders(wires: Wires, key: str, mode: str) -> None:
    inverter = wires.build(key)
    assert inverter.can(mode)
    await inverter.send(replace(ORDER, mode=mode))
    assert wires.heard == HOUSES[key][1][mode]


@pytest.mark.parametrize("key", list(HOUSES))
async def test_back_to_normal_undoes_every_other_mode(wires: Wires, key: str) -> None:
    """Whatever came before, the battery has to be free again afterwards."""
    inverter = wires.build(key)
    plain = {
        "number.reserve": 10,
        "number.min_soc": 10,
        "number.p1": 10,
        "number.depth": 90,
        "number.limit": 4000,
    }
    for mode in HOUSES[key][1]:
        if mode == SELF_USE:
            continue
        wires.heard.clear()
        await inverter.send(replace(ORDER, mode=mode))
        await inverter.send(replace(ORDER, mode=SELF_USE))
        last = dict(wires.heard)
        for entity_id, value in plain.items():
            if entity_id in last and key != "fronius":
                assert last[entity_id] == value, (mode, entity_id)
        for entity_id in ("switch.remote", "switch.grid_charging", "switch.ac_charge"):
            assert last.get(entity_id, "off") == "off", (mode, entity_id)


async def test_modes_that_cannot_be_undone_or_limited_are_off(wires: Wires) -> None:
    assert not wires.build("fronius").can(CHARGE)
    assert not wires.build("teslemetry").can(EXPORT)
    assert not wires.build("solax", "trigger").can(CHARGE)  # a needed part is missing
    assert wires.build("teslemetry", "operation_mode").can(CHARGE)  # an optional one
    fronius = wires.build("fronius_modbus", "discharge_power")
    assert fronius.can(CHARGE)
    assert not fronius.can(EXPORT)  # selling without a limit could empty the battery
    assert not Inverter(wires.hass, "none", {}, {}).can(SELF_USE)
    with pytest.raises(InverterError, match="No inverter"):
        await Inverter(wires.hass, "none", {}, {}).send(ORDER)


async def test_nothing_is_sent_twice_for_the_same_setting(wires: Wires) -> None:
    inverter = wires.build("enphase_envoy")
    wires.hass.states.async_set("switch.grid_charging", "on")
    wires.hass.states.async_set("select.mode", "backup", {"options": ["backup"]})
    await inverter.send(ORDER)
    assert wires.heard == []


async def test_an_option_that_is_missing(wires: Wires) -> None:
    inverter = wires.build("goodwe")
    wires.hass.states.async_set("select.mode", "general", {"options": ["general"]})
    with pytest.raises(InverterError, match="has no option called eco_charge"):
        await inverter.send(ORDER)


async def test_an_action_that_is_missing(wires: Wires) -> None:
    inverter = wires.build("huawei_solar")
    wires.hass.services.async_remove("huawei_solar", "forcible_charge")
    with pytest.raises(InverterError, match=r"huawei_solar.forcible_charge is not"):
        await inverter.send(ORDER)


@pytest.fixture
def no_wait(monkeypatch: pytest.MonkeyPatch) -> Callable[[], int]:
    """Waiting for an entity without really waiting."""
    count = 0

    async def sleep(_seconds: float) -> None:
        nonlocal count
        count += 1

    monkeypatch.setattr("custom_components.hecs.inverters.asyncio.sleep", sleep)
    return lambda: count


async def test_an_entity_that_is_away(wires: Wires, no_wait: Callable[[], int]) -> None:
    inverter = wires.build("goodwe")
    wires.hass.states.async_set("select.mode", "unavailable")
    with pytest.raises(InverterError, match=r"select.mode is not available"):
        await inverter.send(ORDER)
    assert 10 <= no_wait() <= 30
    assert wires.heard == []


async def test_back_to_normal_does_what_it_can(
    wires: Wires, no_wait: Callable[[], int]
) -> None:
    """One broken part must not leave the rest of the battery locked."""
    inverter = wires.build("sigen")
    wires.failing = {"number.charge"}
    with pytest.raises(InverterError, match="Modbus timed out"):
        await inverter.send(replace(ORDER, mode=SELF_USE))
    assert wires.heard == HOUSES["sigen"][1][SELF_USE][1:]


async def test_an_order_stops_at_the_first_fault(wires: Wires) -> None:
    """Better no charge than a charge with no limit."""
    inverter = wires.build("sungrow")
    wires.failing = {"input_number.power"}
    with pytest.raises(InverterError):
        await inverter.send(ORDER)
    assert wires.heard == []


@pytest.mark.parametrize(
    ("attributes", "value", "kind", "expected"),
    [
        (
            {"unit_of_measurement": "W", "min": 0, "max": 2000, "step": 1},
            2.5,
            "kw",
            2000,
        ),
        (
            {"unit_of_measurement": "kW", "min": 0, "max": 9, "step": 0.1},
            2.44,
            "kw",
            2.4,
        ),
        ({"unit_of_measurement": "%", "min": 0, "max": 100, "step": 1}, 2.5, "kw", 50),
        ({}, 2.5, "kw", 2500),  # no unit is watts
        ({"min": 20, "max": 100, "step": 5}, 10, "soc", 20),
        ({"min": 0, "max": 100, "step": 5}, 47, "soc", 45),
        ({"min": 0, "max": 98, "step": 5}, 100, "soc", 95),
        ({"min": 0, "max": 0}, 47, "soc", 47),  # a range that says nothing
    ],
)
def test_numbers_fit(
    attributes: dict[str, Any], value: float, kind: str, expected: float
) -> None:
    assert fit_number(attributes, value, kind, ORDER) == pytest.approx(expected)


def test_discharge_percent_uses_discharge_rating_and_rounds_down() -> None:
    request = replace(ORDER, mode=EXPORT, max_charge=3, max_discharge=5)
    assert fit_number(PERCENT, 2.54, "kw", request) == 50
    assert fit_number(KILOWATTS, 2.549, "kw", request) == 2.54
    assert fit_number(WATTS, -2.5499, "kw", request) == -2549


def test_a_power_in_amps_is_refused() -> None:
    with pytest.raises(InverterError, match="Cannot set a power in a"):
        fit_number({"unit_of_measurement": "A"}, 2.5, "kw", ORDER)


async def test_your_own_actions(wires: Wires) -> None:
    def step(value: str) -> list[dict[str, Any]]:
        return [
            {
                "action": "number.set_value",
                "target": {"entity_id": "number.mine"},
                "data": {"value": value},
            }
        ]

    heard: list[dict[str, Any]] = []

    async def listen(call: ServiceCall) -> None:
        heard.append(dict(call.data))

    wires.hass.services.async_register("number", "set_value", listen)
    actions = {
        CHARGE: step("{{ power_w }}{{ ',' }}{{ target_soc }}"),
        SELF_USE: step("{{ min_soc }}"),
        HOLD: [],
    }
    inverter = Inverter(wires.hass, "custom", {}, actions)
    assert inverter.can(CHARGE)
    assert not inverter.can(HOLD)
    await inverter.send(ORDER)
    await inverter.send(replace(ORDER, mode=SELF_USE))
    assert [str(h["value"]) for h in heard] == ["2500,80", "10"]
    with pytest.raises(InverterError, match="No actions are set"):
        await inverter.send(replace(ORDER, mode=HOLD))
    # Without a way back, nothing is allowed.
    assert not Inverter(wires.hass, "custom", {}, {CHARGE: step("1")}).can(CHARGE)


async def test_your_own_actions_with_a_mistake(wires: Wires) -> None:
    broken = [{"nonsense": True}]
    inverter = Inverter(wires.hass, "custom", {}, {CHARGE: broken, SELF_USE: broken})
    with pytest.raises(InverterError):
        await inverter.send(ORDER)
