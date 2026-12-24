# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Selling after a power cut in the export limit check, and when a low price ends."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.const import DOMAIN, PUSH_NEGATIVE_PRICE

from .common import House, at, hours
from .test_curtail import FEED, LIMIT, LIVE, PRICE, limits, sunny
from .test_push import Mobile, chosen
from .test_push_wiring import told

# ----------------------------------------------- a power cut during the check


@pytest.mark.parametrize(
    ("obeys", "written", "note"),
    [
        # 3 kW of sun, 0.5 kW used, a full battery: 2.5 kW still goes out.
        (False, [5000.0], "The export limit did not stop the selling"),
        (True, [], "Not selling while the price is below zero"),
    ],
)
async def test_gapcoord_04_a_power_cut_in_the_check_claims_nothing(
    hass: HomeAssistant,
    house: House,
    hass_storage: dict[str, Any],
    obeys: bool,
    written: list[float],
    note: str,
) -> None:
    """After a power cut HECS looks at the meter again before it says it worked."""
    await sunny(hass, house)
    inverter, house.extra = house.extra, None
    await house.control()
    for _ in range(10):
        if limits(house):
            break
        await house.tick()
    assert limits(house) == [0.0]
    await house.tick()  # the save comes 5 seconds after the write
    entry = house.entry
    assert entry is not None
    key = f"{DOMAIN}.{entry.entry_id}"
    disk = deepcopy(hass_storage[key])
    assert disk["data"]["guard"]["curtail"]["state"] == "testing"
    # The power goes: nothing is put back, and the disk stays as it was.
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    hass_storage[key] = disk
    await house.call("input_number.set_value", LIMIT, value=0)
    house.calls.clear()
    if obeys:
        house.extra = inverter
    house.report()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await house.minutes(4)
    assert limits(house) == written
    said = house.attributes("binary_sensor", "selling_stopped")["note"]
    assert said.startswith(note)


# ------------------------------------------------ the end of a price below zero


@pytest.fixture
def phone(hass: HomeAssistant) -> Mobile:
    """A phone."""
    return Mobile(hass)


def half_hours(rates: list[float]) -> dict[str, Any]:
    """A price list that starts at 12:00, one price for each half hour."""
    noon = at("2026-06-10T12:00")
    return {
        "prices": [
            {
                "start": (noon + hours(i / 2)).isoformat(),
                "end": (noon + hours(i / 2 + 0.5)).isoformat(),
                "price": rate,
            }
            for i, rate in enumerate(rates)
        ]
    }


@pytest.mark.parametrize(
    ("rates", "until"),
    [
        # Only the price now. The one after it is the plan's fallback of 0.30.
        ([], "the price changes"),
        # Below zero to the end of the list at 13:00. Nobody knows what comes next.
        ([-0.05, -0.02], "the price changes"),
        # The list says 0.10 from 13:00.
        ([-0.05, -0.02, 0.10], "13:00"),
    ],
)
async def test_gapcoord_06_only_a_known_price_ends_the_price_below_zero(
    house: House, phone: Mobile, rates: list[float], until: str
) -> None:
    """The message names a time only when the price from that time on is known."""
    house.freezer.move_to(at("2026-06-10T12:05:10"))
    house.hass.states.async_set(PRICE, "-0.05", half_hours(rates))
    house.hass.states.async_set(FEED, "0.05")
    await house.start({"plan": LIVE, **chosen("money")})
    await house.minutes(2)
    (below,) = told(phone, PUSH_NEGATIVE_PRICE)
    assert below["message"] == (
        f"Buying power costs -$0.05 per kWh until {until}. "
        "A good time to run big things."
    )
