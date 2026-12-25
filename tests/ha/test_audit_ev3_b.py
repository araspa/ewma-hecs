# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The charger gets its own current back, however the slowed charge ended."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import readings

from .common import House
from .test_audit_ev_b import Wallbox
from .test_cars import AMPS, POWER, begin, choose

RANGE = {"min": 5, "max": 32, "step": 1}


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


def problem(house: House) -> str | None:
    """What HECS says is wrong with the car."""
    return house.hub.cars["car"].problem


# ---------------------------------------------------------------------- lead-98


async def test_lead_98_a_current_below_our_own_lowest_goes_back(
    house: House, box: Wallbox
) -> None:
    """The owner had 5 A. HECS never picks less than 6 A, but gives the 5 A back."""
    house.hass.states.async_set(AMPS, "5", RANGE)
    box.soc = 30
    await begin(house, "2026-06-10T20:00", "now")
    await house.minutes(3)
    assert box.said() == [("amps", 32.0), ("on", None)]
    await choose(house, "off")
    await house.minutes(3)
    assert box.said()[2:] == [("off", None), ("amps", 5.0)]
    assert box.amps == 5
    assert problem(house) is None


# ---------------------------------------------------------------------- lead-78


@pytest.mark.parametrize(
    ("unit", "kw"),
    [
        ("A", None),
        ("kWh", None),
        ("VA", None),
        # Controls: the units of power, and no unit at all, which is W on purpose.
        ("W", 0.012),
        ("kW", 12.0),
        (None, 0.012),
        ("", 0.012),
    ],
)
def test_lead_78_a_value_that_is_no_power_is_unknown(
    hass: HomeAssistant, unit: str | None, kw: float | None
) -> None:
    """12 A is not 12 W. A value that cannot be turned into kW is unknown."""
    attributes = {} if unit is None else {"unit_of_measurement": unit}
    hass.states.async_set(POWER, "12", attributes)
    assert readings.power(hass, [POWER]) == (None if kw is None else pytest.approx(kw))
    hass.states.async_set("sensor.test_second", "5", {"unit_of_measurement": "W"})
    both = readings.power(hass, ["sensor.test_second", POWER])
    assert (both is None) is (kw is None)  # one unknown meter, so no sum
