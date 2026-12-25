# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: the lost sun message gives no cause that the home does not have."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from .common import FLAT, FRONIUS, House, at
from .test_audit_plan6_b import loss
from .test_curtail import LIMIT, WATTS
from .test_x2_sun_lost import PHONE, Phone


async def bright_morning(house: House, sky: Any, **options: Any) -> None:
    """07:30 with a nearly full battery. A kWh sold from 10:00 to 15:00 costs money.

    HECS is in control, and may set the home's export limit unless told otherwise.
    """
    sky.peak = 1100.0
    house.freezer.move_to(at("2026-06-10T07:30"))
    house.soc = 95
    limit = {**WATTS, "initial": 5000}
    numbers = {
        "test_export_limit": limit,
        "test_charge_power": WATTS,
        "test_discharge_power": WATTS,
    }
    assert await async_setup_component(
        house.hass, "input_number", {"input_number": numbers}
    )
    await house.add_inverter()
    chosen = {
        "export_control": LIMIT,
        "curtail": True,
        "notify": [PHONE],
        "alerts": ["sun_lost"],
        **options,
    }
    plan = {**FLAT, "windows": [loss("10:00", "15:00")]}
    await house.start({**FRONIUS, "plan": plan, **chosen})
    await house.control()
    await house.minutes(10)


async def test_lead_260_no_selling_limit_is_blamed_when_a_price_stops_the_sale(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """A home without a selling limit is not told that one throws its sun away."""
    phone = Phone(hass)
    await bright_morning(house, sky)
    assert house.hub.export_limit == 100.0  # nothing is set: there is no limit
    attrs = house.attributes("sensor", "sun_lost_today")
    # All of the loss is in the hours in which HECS stops the selling.
    assert "10:00" <= attrs["from"] < attrs["until"] <= "15:00"
    (text,) = phone.got
    assert "kWh of sun will be thrown away today" in text
    assert "selling limit" not in text
    assert "stopped" in text
    assert f"between {attrs['from']} and {attrs['until']}" in text


@pytest.mark.parametrize(
    ("options", "messages"),
    [
        pytest.param({"curtail": False}, 0, id="control-nothing-stops-the-sale"),
        pytest.param({"curtail": False, "export_limit": 0.5}, 1, id="control-limited"),
    ],
)
async def test_lead_260_control_the_message_comes_with_a_real_loss_only(
    hass: HomeAssistant,
    house: House,
    sky: Any,
    options: dict[str, Any],
    messages: int,
) -> None:
    """Sold sun is not lost, and a home with a selling limit still hears of it."""
    phone = Phone(hass)
    await bright_morning(house, sky, **options)
    assert len(phone.got) == messages
    assert all("limit" in text for text in phone.got)
