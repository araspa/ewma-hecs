# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""An export limit that nobody can read."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from custom_components.hecs.const import DOMAIN

from .common import DISCHARGE_POWER, FLAT, FRONIUS, NORMAL, SELLING, House, at

LIMIT = "sensor.test_export_limit"
KW = {"unit_of_measurement": "kW"}
PERCENT = {"unit_of_measurement": "%"}


# ------------------------------------------------------------------- gapcoord-01


async def sell(house: House, **more: Any) -> None:
    """A full battery at noon, a good price for selling, and 1 kW of spare sun."""
    house.soc = 100
    house.pv, house.load = 2.0, 1.0
    house.freezer.move_to(at("2026-06-10T12:00:10"))
    house.hass.states.async_set(LIMIT, "2", KW)
    await house.add_inverter()
    plan = {**FLAT, "export_rate": 2.0, "base_rate": 0.1}
    await house.start({**FRONIUS, "plan": plan, "export_limit_entity": LIMIT, **more})
    await house.control()
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    await house.minutes(8)
    assert house.mode == SELLING
    house.calls.clear()


def sold(house: House) -> float:
    """What the inverter is told to sell from the battery, in W."""
    state = house.hass.states.get(DISCHARGE_POWER)
    assert state is not None
    return float(state.state)


@pytest.mark.parametrize(
    ("value", "marks"),
    [("unavailable", {}), ("unknown", {}), ("40", PERCENT), ("-1", KW)],
)
async def test_gapcoord_01_an_unreadable_limit_alone_stops_the_sale(
    hass: HomeAssistant, house: House, sky: Any, value: str, marks: dict[str, str]
) -> None:
    """With no limit anybody can read, the battery does not sell, and Repairs says so."""
    await sell(house)
    # The limit is 2 kW and the sun already sends 2 - 1 = 1 kW: 1 kW is left to sell.
    assert 500 <= sold(house) <= 1000
    hass.states.async_set(LIMIT, value, marks)
    await house.minutes(6)
    assert house.mode == NORMAL
    orders = [data for _, data in house.sent()]
    assert SELLING not in [data.get("option") for data in orders]
    # Only a sale sets this power. Nothing may raise it.
    raised = [
        data
        for data in orders
        if DISCHARGE_POWER in data["entity_id"] and float(data["value"]) > 1000
    ]
    assert raised == []
    assert not house.hub.limits().allow_export
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "export_limit")
    assert issue is not None
    assert issue.translation_placeholders is not None
    detail = issue.translation_placeholders["detail"]
    assert "does not sell from the battery" in detail
    assert "fixed export limit is used" not in detail
    # The sale goes on, under the limit, once the sensor reads again.
    hass.states.async_set(LIMIT, "2", KW)
    await house.minutes(12)
    assert house.mode == SELLING
    assert sold(house) <= 1000
    assert ir.async_get(hass).async_get_issue(DOMAIN, "export_limit") is None


async def test_gapcoord_01_the_reason_says_the_limit_cannot_be_read(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """The owner reads why the sale stopped, not that the sun fills the limit."""
    await sell(house)
    hass.states.async_set(LIMIT, "unavailable")
    await house.tick()
    assert house.mode == NORMAL
    assert house.hub.data.why == (
        "The export limit cannot be read, so the battery does not sell"
    )


async def test_gapcoord_01_the_fixed_limit_still_stands_in_for_the_sensor(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """With a fixed number too, the sale goes on under that number."""
    await sell(house, export_limit=3)
    hass.states.async_set(LIMIT, "unavailable")
    await house.minutes(6)
    assert house.mode == SELLING
    # 3 kW less the 1 kW of sun.
    assert 1500 <= sold(house) <= 2000
    assert "export_limit" not in house.hub.data.problems
