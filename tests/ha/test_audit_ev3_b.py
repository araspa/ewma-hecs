# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The charger gets its own current back, however the slowed charge ended."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import readings

from .common import House
from .test_audit_ev2_a import Setting, slow_night
from .test_audit_ev_b import Wallbox
from .test_cars import AMPS, POWER, begin, choose

RANGE = {"min": 5, "max": 32, "step": 1}
BUSY = "Could not reach the charger: Busy"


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


# --------------------------------------------------------------------- lead-115


async def test_lead_115_a_refused_higher_current_is_asked_for_ever_less_often(
    house: House, box: Wallbox
) -> None:
    """Five tries a minute apart, then one every ten minutes, and the owner is told.

    By hand: tries at 0, 1, 2, 3 and 4 minutes, then at 14, 24, 34, 44 and 54. That is
    ten in an hour. The car charges on at the 10 A it has.
    """
    await slow_night(house, box)
    setting = Setting(house)
    setting.refusals = 1000
    house.load = 1.0  # room for 5 kW, 21.7 A at 230 V
    await house.minutes(60)
    assert box.said() == [("amps", 21.0)] * 10
    assert box.on
    assert box.amps == 10
    assert problem(house) == BUSY
    setting.refusals = 0
    await house.minutes(10)
    assert box.said() == [("amps", 21.0)] * 11
    assert box.amps == 21
    assert problem(house) is None


async def test_lead_115_a_lower_current_is_never_kept_waiting(
    house: House, box: Wallbox
) -> None:
    """While a higher current is refused, a lower one is sent at once.

    With 4.3 kW in use there is room for 1.7 kW, 7.4 A at 230 V.
    """
    await slow_night(house, box)
    setting = Setting(house)
    setting.refusals = 5
    house.load = 1.0
    await house.minutes(6)
    house.calls.clear()
    house.load = 4.3
    await house.tick()
    assert box.said() == [("amps", 7.0)]
    assert box.amps == 7
    assert box.on


async def test_lead_115_a_refused_lower_current_still_ends_the_charge(
    house: House, box: Wallbox
) -> None:
    """Control: a charge that must slow down but cannot is stopped at once."""
    await slow_night(house, box)
    Setting(house).refusals = 1000
    house.load = 1.0
    await house.minutes(6)
    house.calls.clear()
    house.load = 4.3
    await house.tick()
    assert box.said() == [("amps", 7.0), ("off", None)]
    assert not box.on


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
