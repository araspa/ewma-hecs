# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit of the live meters: a direction that nobody measures is unknown."""

from __future__ import annotations

from typing import Any

import pytest

from .common import BATTERY, SOC, SOLAR, House

BOUGHT = "sensor.test_bought"
SOLD = "sensor.test_sold"
OWN_METER = "sensor.test_house_meter"
KW = {"unit_of_measurement": "kW", "device_class": "power"}
SUN_ONLY: dict[str, Any] = {
    "solar_power": [SOLAR],
    "has_battery": False,
    "battery_power": [],
    "battery_soc": None,
}
BATTERY_ONLY: dict[str, Any] = {
    "has_solar": False,
    "solar_power": [],
    "arrays": [],
    "battery_power": [BATTERY],
    "battery_soc": SOC,
}


def split(export: bool) -> dict[str, Any]:
    """Two grid meters, or only the one for buying."""
    return {
        "grid_layout": "split",
        "grid_power": [],
        "grid_import": [BOUGHT],
        "grid_export": [SOLD] if export else [],
    }


@pytest.mark.parametrize("home", ["sun", "battery"])
@pytest.mark.parametrize("export", [True, False], ids=["control", "not_chosen"])
async def test_cardsflow_02_export_nobody_measures_is_unknown(
    house: House, home: str, export: bool
) -> None:
    """A home that can sell and has no export sensor does not count its export as zero."""
    # By hand, home = solar + bought + discharge - sold - charge:
    # sun 5.0 + 0 - 4.2 = 0.8 kW, and battery 2.0 + 0 - 1.2 = 0.8 kW.
    house.load = 0.8
    if home == "sun":
        house.pv, made, sold = 5.0, SUN_ONLY, "4.2"
    else:
        house.battery, made, sold = -2.0, BATTERY_ONLY, "1.2"
    house.hass.states.async_set(BOUGHT, "0", KW)
    house.hass.states.async_set(SOLD, sold, KW)
    await house.start({**made, **split(export)})
    await house.tick()
    meters = house.hub.data.meters
    if export:
        assert meters.grid_out == pytest.approx(float(sold))
        assert meters.load == pytest.approx(0.8)
        assert float(house.state("sensor", "house_power")) == pytest.approx(0.8)
        assert house.hub.data.ok
        return
    assert meters.grid_out is None
    assert meters.load is None
    assert meters.grid_in == 0.0  # this one does have a sensor
    assert not house.hub.data.ok
    assert house.state("sensor", "house_power") == "unknown"
    assert house.attributes("sensor", "house_power")["flow_power_valid"] is False
    problems = house.attributes("sensor", "health")["problems"]
    assert "No reading from: grid export" in problems


async def test_cardsflow_02_own_house_meter_keeps_its_figure(house: House) -> None:
    """A house meter still says what the house uses when the export is unknown."""
    house.load, house.pv = 0.8, 5.0
    house.hass.states.async_set(BOUGHT, "0", KW)
    house.hass.states.async_set(OWN_METER, "0.8", KW)
    await house.start({**SUN_ONLY, **split(False), "load_power": [OWN_METER]})
    meters = house.hub.data.meters
    assert meters.load == pytest.approx(0.8)
    assert meters.grid_out is None


async def test_cardsflow_02_a_home_that_cannot_sell_needs_no_export_sensor(
    house: House,
) -> None:
    """Without solar or a battery nothing can be sold, so buying alone is enough."""
    house.load = 1.25
    house.hass.states.async_set(BOUGHT, "1.25", KW)
    await house.start(
        {**SUN_ONLY, "has_solar": False, "solar_power": [], "arrays": []} | split(False)
    )
    await house.tick()
    meters = house.hub.data.meters
    assert (meters.grid_in, meters.grid_out) == (1.25, 0.0)
    assert meters.missing == ()
    # By hand: 1.25 kW bought and nothing else is a house of 1.25 kW.
    assert float(house.state("sensor", "house_power")) == pytest.approx(1.25)
