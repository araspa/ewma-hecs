# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the morning top-up says about a charge that may be ours."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.hecs.const import DOMAIN

from .common import House
from .test_cars import AMPS, SWITCH, Charger
from .test_morning_transfer import parked, setup_hub

__all__ = ["parked"]  # the opted-out parked car, with sun to come

OTHERS = "Watching only: Somebody else started this charge"
NOT_SURE = (
    "Watching only: Running since before HECS restarted. "
    "Not sure it is ours, so leaving it"
)


@pytest.mark.parametrize(("ours", "said"), [(True, NOT_SURE), (False, OTHERS)])
async def test_judge_04_the_morning_top_up_says_when_it_is_not_sure(
    house: House,
    hass_storage: dict[str, Any],
    parked: Charger,
    ours: bool,
    said: str,
) -> None:
    """A charge that was ours before a restart is not blamed on somebody else.

    The file of before the restart says whose charge it was, and holds no proof
    that it is still the same one. The control is a charge that was never ours.
    """
    await setup_hub(house, watch=True)
    # 8 A at 230 V is 1.84 kW. The home battery covers it, so nothing is bought.
    await house.call("input_number.set_value", AMPS, value=8)
    await house.call("input_boolean.turn_on", SWITCH)
    await house.minutes(1)  # the meter shows the charge
    config = house.hass.config_entries
    assert house.entry
    assert await config.async_unload(house.entry.entry_id)
    row = hass_storage[f"{DOMAIN}.{house.entry.entry_id}"]["data"]["cars"]["car"]
    row["ours"], row["session"] = ours, None
    house.calls.clear()
    assert await config.async_setup(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(1)
    assert parked.on
    assert house.state("sensor", "car_car_status") == said
    assert parked.said() == []
    assert house.written() == []
