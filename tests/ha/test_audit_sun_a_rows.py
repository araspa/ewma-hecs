# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Sun that is held back while selling costs money, on the rows of the plan."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.hecs.core.planner import PlanSlot

from .common import FRONIUS, House, at
from .test_audit_plan6_b import GAP, between_losses
from .test_curtail import LIMIT, WATTS

# ------------------------------- lead-175: sun that is not made does not go to the grid


def costly(house: House) -> list[PlanSlot]:
    """The rows from 10:30 to 12:00, in which selling costs 0.10 per kWh."""
    first, end = at("2026-06-10T10:30"), at("2026-06-10T12:00")
    rows = [s for s in house.hub.data.plan.slots if first <= s.start < end]
    assert [s.sell for s in rows] == [-0.10] * 3
    return rows


def spare(rows: list[PlanSlot]) -> list[float]:
    """What the house leaves of the sun. The battery is full, so it takes nothing."""
    left = [s.pv - s.load - s.flex for s in rows]
    assert min(left) > 0.5
    return left


async def test_lead_175_the_rows_show_the_sun_that_is_held_back(
    hass: HomeAssistant, house: House
) -> None:
    """While HECS stops the selling, the plan shows nothing out and the sun as lost."""
    await between_losses(hass, house)
    await house.control()
    await house.minutes(12)
    assert house.state("binary_sensor", "selling_stopped") == "on"
    rows = costly(house)
    assert [s.grid_out for s in rows] == [0, 0, 0]
    assert [s.lost for s in rows] == pytest.approx(spare(rows))
    assert float(house.state("sensor", "sun_lost_today")) >= sum(spare(rows)) - 0.1


async def test_lead_175_a_home_without_a_battery_shows_the_same(
    hass: HomeAssistant, house: House
) -> None:
    """The plan of a home without a battery holds the same sun back."""
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.battery, house.pv = 0.0, 3.0
    limit = {"min": 0, "max": 10000, "initial": 5000}
    helpers = {"test_charge_power": WATTS, "test_discharge_power": WATTS}
    assert await async_setup_component(
        hass, "input_number", {"input_number": {"test_export_limit": limit, **helpers}}
    )

    def held_back() -> float:
        """At a limit of zero the panels make only what the house uses."""
        return 2.5 if hass.states.is_state(LIMIT, "0.0") else 0.0

    house.extra = held_back
    await house.add_inverter()
    chosen = {"has_battery": False, "export_control": LIMIT, "curtail": True}
    await house.start({**FRONIUS, "plan": GAP, **chosen})
    await house.control()
    await house.minutes(12)
    assert house.state("binary_sensor", "selling_stopped") == "on"
    rows = costly(house)
    assert [s.grid_out for s in rows] == [0, 0, 0]
    assert [s.lost for s in rows] == pytest.approx(spare(rows))


@pytest.mark.parametrize(
    ("options", "control"),
    [
        pytest.param({"watch_only": True}, False, id="control-watch-only"),
        pytest.param({}, False, id="control-hecs-off"),
        pytest.param({"curtail": False}, True, id="control-option-off"),
    ],
)
async def test_lead_175_the_rows_stay_when_nothing_stops_the_sales(
    hass: HomeAssistant, house: House, options: dict[str, Any], control: bool
) -> None:
    """Without a working stop the sun really goes out, and the plan shows that."""
    await between_losses(hass, house, **options)
    if control:
        await house.control()
    await house.minutes(12)
    rows = costly(house)
    assert [s.grid_out for s in rows] == pytest.approx(spare(rows))
    assert [s.lost for s in rows] == [0, 0, 0]


async def test_lead_175_the_rows_stay_after_a_stop_that_failed(
    hass: HomeAssistant, house: House
) -> None:
    """An inverter that keeps selling at a limit of zero still sends the sun out."""
    await between_losses(hass, house, stops=False)
    await house.control()
    await house.minutes(12)
    assert house.hub.guard.curtail.state == "failed"
    rows = costly(house)
    assert [s.grid_out for s in rows] == pytest.approx(spare(rows))
