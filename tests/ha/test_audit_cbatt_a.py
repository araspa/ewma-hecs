# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: selling from the battery on an old battery level."""

from __future__ import annotations

from typing import Any

import pytest

from .common import FRONIUS, MODE, NORMAL, SELLING, TOU, House, at

# The level as HECS reads it. The house itself keeps the true level in house.soc.
PANEL = "sensor.test_panel_level"
LOWEST = 30
SALE: dict[str, Any] = {
    **TOU,
    "windows": [
        *TOU["windows"],
        {
            "name": "Event",
            "rate": 2.0,
            "start": "17:00",
            "end": "19:00",
            "days": "all",
            "months": [],
            "direction": "export",
        },
    ],
}


def tell_level(house: House, level: float = 80) -> None:
    """The battery level reports, even when the number is the same."""
    house.hass.states.async_set(
        PANEL,
        str(level),
        {"unit_of_measurement": "%", "device_class": "battery"},
        force_update=True,
    )


def modes(house: House) -> list[str]:
    """Every mode sent to the inverter, in order."""
    return [
        data["option"]
        for _, data in house.sent("input_select.select_option")
        if data["entity_id"] in (MODE, [MODE])
    ]


async def watch(house: House, start: str) -> None:
    """A battery at 80% that HECS only watches, with a dear sale from 17:00."""
    house.freezer.move_to(at(start))
    house.soc = 80
    tell_level(house)
    await house.add_inverter()
    await house.start(
        {**FRONIUS, "plan": SALE, "battery_soc": PANEL, "min_soc": LOWEST}
    )


async def allow_selling(house: House) -> None:
    """Turn on control, and selling from the battery."""
    await house.control()
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))


async def test_energy_06_no_sale_starts_on_an_old_level(house: House, sky: Any) -> None:
    """A battery level that is over six hours old never starts a sale."""
    sky.peak = 0
    await watch(house, "2026-06-10T10:30:10")
    # The house takes 0.6 kW. The level sensor says nothing more.
    # 6.5 hours at 0.6 kW is 3.9 of the 10 kWh: the true level is then 80 - 39 = 41%.
    house.load = 0.6
    await house.tick(78, seconds=300)
    assert house.freezer().hour == 7  # 17:00 here is 07:00 UTC
    assert house.soc == pytest.approx(41, abs=1)
    assert house.sent() == []
    await allow_selling(house)
    await house.minutes(40)
    assert modes(house) == []
    assert house.sent() == []
    # Six tenths of a kW for 40 minutes is 4%: only the house used the battery.
    assert house.soc == pytest.approx(37, abs=1.5)
    assert house.soc >= LOWEST
    assert "has not reported for hours" in house.state("sensor", "why")
    # The level reports again, up to 19:00: selling is back, and ends in time.
    for _ in range(78):
        tell_level(house, round(house.soc, 1))
        await house.tick(seconds=60)
    assert SELLING in modes(house)
    assert house.soc >= LOWEST - 1  # a minute at 5 kW is 0.8%


async def test_energy_06_a_running_sale_stops_on_an_old_level(
    house: House, sky: Any
) -> None:
    """A sale stops when the battery level gets older than six hours."""
    sky.peak = 0
    # The last report is from 11:10, so it is six hours old at 17:10.
    await watch(house, "2026-06-10T11:10:10")
    house.load = 0.5
    # 5.75 hours at 0.5 kW is 2.9 kWh: the true level is about 51% at 16:55.
    await house.tick(69, seconds=300)
    assert house.soc == pytest.approx(51, abs=1)
    await allow_selling(house)
    await house.minutes(9)
    assert house.mode == SELLING
    # From 17:00 to 17:11 at 5 kW is 0.9 kWh, or 9%.
    await house.minutes(100)
    assert modes(house)[-2:] == [SELLING, NORMAL]
    assert modes(house).count(SELLING) == 1
    assert "has not reported for hours" in house.state("sensor", "why")


async def test_energy_06_a_steady_level_that_reports_still_sells(
    house: House, sky: Any
) -> None:
    """The same number, reported again and again, is not old: the sale goes on."""
    sky.peak = 0
    await watch(house, "2026-06-10T10:30:10")
    house.load = 0.0
    for _ in range(78):
        tell_level(house)
        await house.tick(seconds=300)
    await allow_selling(house)
    for _ in range(20):
        tell_level(house)
        await house.tick()
    assert modes(house) == [SELLING]
