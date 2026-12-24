# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""An old battery level in the battery test, odd errors, and the export limit."""

from __future__ import annotations

from typing import Any

import pytest

from .common import CHARGING, HOLDING, NORMAL, SELLING, House
from .test_audit_cbatt_a import modes, tell_level, watch
from .test_trial import press

# ------------------------------------------------- the battery test, an old level


@pytest.mark.parametrize(
    ("reports", "sale"),
    [(False, []), (True, [SELLING, NORMAL])],
    ids=["old", "fresh"],
)
async def test_lead_64_the_battery_test_does_not_sell_on_an_old_level(
    house: House, sky: Any, reports: bool, sale: list[str]
) -> None:
    """The battery test never asks for a sale when the level is over six hours old."""
    sky.peak = 0
    await watch(house, "2026-06-10T18:00:10")
    # The sensor says 80% and then nothing. 7 hours at 0.7 kW is 4.9 of the 10 kWh:
    # the true level is 80 - 49 = 31%, and the owner's lowest level is 30%.
    house.load = 0.7
    await house.tick(14, seconds=1800)
    assert house.soc == pytest.approx(31, abs=1)
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    if reports:
        tell_level(house)
        await house.tick(2)
    assert house.sent() == []
    await press(house, "test_control")
    await house.minutes(10)
    assert modes(house) == [HOLDING, NORMAL, CHARGING, NORMAL, *sale]
    assert house.state("sensor", "control_test") != "running"
    # Health and the reason say why.
    old = house.hub.data.problems.get("stale_soc")
    why = house.state("sensor", "why")
    if reports:
        assert old is None
        assert "does not sell from the battery" not in why
    else:
        assert old == "The battery level has not reported for 7 hours."
        assert "does not sell from the battery" in why


async def test_lead_64_a_level_that_gets_old_ends_the_sale_of_the_test(
    house: House, sky: Any
) -> None:
    """The sale of a running battery test ends when the level gets six hours old."""
    sky.peak = 0
    await watch(house, "2026-06-10T18:00:10")
    house.load = 0.5
    # 11 x 1800 + 4 x 300 + 9 x 30 = 21270 s: six hours old 330 s from now.
    await house.tick(11, seconds=1800)
    await house.tick(4, seconds=300)
    await house.tick(9)
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    assert house.sent() == []
    # A battery that does not follow makes each step last its full two minutes: hold
    # from 30 to 150 s, charge from 180 to 300 s, sell from 330 to 450 s.
    house.obeys = False
    await press(house, "test_control")
    await house.tick(12)  # 360 s
    before = [HOLDING, NORMAL, CHARGING, NORMAL, SELLING]
    assert modes(house) == before
    await house.tick(2)  # 420 s: old on two updates in a row
    assert modes(house) == [*before, NORMAL]
    await house.minutes(5)
    assert modes(house) == [*before, NORMAL]
