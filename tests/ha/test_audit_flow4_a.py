# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Set-up fills in only whole answers, and a plan cost of zero has no minus sign."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from .common import GRID, SOLAR, House
from .test_audit_detect2_a import (
    NORMAL_ONE,
    NORMAL_TWO,
    ONE,
    PAIR,
    SPLIT_TWO,
    THREE,
    TWO,
    _battery_page,
    _dashboard,
    _sensors,
    _source,
    _to_grid,
)
from .test_audit_wa_a import EV, MIDDAY, begin, bought
from .test_audit_wa_b import PERTH, TYPED, costs, look, perth  # noqa: F401

SOLAR_TWO = "sensor.test_solar_two"
MISSING = {"stat_rate": "sensor.test_removed"}


# ------------------------------------------------------------------- lead-187


@pytest.mark.usefixtures("perth")
@pytest.mark.parametrize(
    ("cost", "shown"),
    [
        pytest.param(-0.003, "0.00", id="below_zero_by_nothing"),
        pytest.param(-0.2, "-0.20", id="control_credit"),
    ],
)
async def test_lead_187_a_plan_cost_of_zero_has_no_minus_sign(
    hass: HomeAssistant,
    house: House,
    aioclient_mock: AiohttpClientMocker,
    cost: float,
    shown: str,
) -> None:
    """A cost that rounds to nothing is written 0.00, and a real credit keeps its sign."""
    await begin(hass, house, dict(TYPED), PERTH)
    await bought(house, "midday", 24)
    house.hub.data.plans = [(MIDDAY, cost), ("My power plan", 26.06), (EV, 30.0)]
    walk = await look(hass, house)
    assert costs(walk)[0] == [
        f"- {MIDDAY}: {shown} AUD",
        "- My power plan: 26.06 AUD (your plan now)",
        f"- {EV}: 30.00 AUD",
    ]
    assert house.written() == []


# ------------------------------------------------------------------- lead-222


@pytest.mark.parametrize(
    ("first", "second", "filled"),
    [
        pytest.param(NORMAL_ONE, {}, {}, id="second_has_none"),
        pytest.param({}, NORMAL_TWO, {}, id="first_has_none"),
        pytest.param(NORMAL_ONE, MISSING, {}, id="second_is_gone"),
        pytest.param(SPLIT_TWO, {}, {}, id="two_sensors_and_none"),
        pytest.param(
            SPLIT_TWO,
            {"stat_rate_from": ONE, "stat_rate_to": "sensor.test_removed"},
            {},
            id="one_of_the_two_sensors_is_gone",
        ),
        pytest.param(
            NORMAL_ONE,
            NORMAL_TWO,
            {"battery_power": [ONE, TWO]},
            id="control_both",
        ),
        pytest.param(
            SPLIT_TWO,
            {"stat_rate_from": ONE, "stat_rate_to": ONE},
            {"battery_discharge": [TWO, ONE], "battery_charge": [THREE, ONE]},
            id="control_both_split",
        ),
    ],
)
async def test_lead_222_one_batterys_power_is_not_the_power_of_two(
    hass: HomeAssistant,
    place: str,
    monkeypatch: pytest.MonkeyPatch,
    first: dict[str, str],
    second: dict[str, str],
    filled: dict[str, list[str]],
) -> None:
    """Power is filled in only when every battery in the Energy dashboard gives one."""
    _sensors(hass)
    _dashboard(
        monkeypatch,
        _source("battery", **first) | {"capacity": 10},
        _source("battery", **second) | {"capacity": 5},
    )
    offered = await _battery_page(hass)
    assert {key: offered[key] for key in PAIR if key in offered} == filled
    assert offered.get("capacity") == 15


# ------------------------------------------------------------------- lead-223


@pytest.mark.parametrize(
    ("sensors", "filled"),
    [
        pytest.param((SOLAR, None), None, id="second_has_none"),
        pytest.param((None, SOLAR), None, id="first_has_none"),
        pytest.param((SOLAR, "sensor.test_removed"), None, id="second_is_gone"),
        pytest.param((SOLAR, SOLAR_TWO), [SOLAR, SOLAR_TWO], id="control_both"),
        pytest.param((SOLAR,), [SOLAR], id="control_one_array"),
    ],
)
async def test_lead_223_one_arrays_power_is_not_all_the_solar(
    hass: HomeAssistant,
    place: str,
    monkeypatch: pytest.MonkeyPatch,
    sensors: tuple[str | None, ...],
    filled: list[str] | None,
) -> None:
    """Solar power is filled in only when every array in the dashboard gives one."""
    _sensors(hass)
    hass.states.async_set(
        SOLAR_TWO, "1", {"unit_of_measurement": "kW", "device_class": "power"}
    )
    _dashboard(
        monkeypatch,
        *({"type": "solar"} | ({"stat_rate": s} if s else {}) for s in sensors),
    )
    walk = await _to_grid(hass)
    await walk.answer("grid", grid_power=[GRID])
    assert walk.step == "solar"
    assert walk.offered().get("solar_power") == filled
