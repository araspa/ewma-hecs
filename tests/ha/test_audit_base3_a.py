# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: always-on use when a watched car or load cannot be read well.

The invented home uses 0.85 kW at rest. Its own automations heat water at 3.5 kW and
charge a car at night. HECS only watches, so it must send nothing.
"""

from __future__ import annotations

import pytest

from .common import House, part
from .test_audit_base2_a import off_the_house_meters
from .test_audit_base_a import (
    CAR_HOME,
    CAR_METER,
    CAR_PLUG,
    REST,
    SWITCHED,
    WATCHED_CAR,
    WATER,
    WATER_METER,
    WATER_SWITCH,
    WATTS,
    Use,
    begin,
    minute,
    night,
    until,
    water,
)

# ---------------------------------------------- lead-199: faster than the form allows


async def test_lead_199_a_fast_watched_car_is_not_always_on(house: House) -> None:
    """What the meter of a watched car reads comes off, also above the form's limit.

    The form has 1 phase and 32 A, so 32 x 230 x 1.1 is about 8.1 kW at most. The
    control at 3.3 kW is test_lead_116_a_watched_car_that_charges_all_hour.
    """
    await begin(
        house, [Use(CAR_METER, 11.0, 20, 340)], [WATCHED_CAR], {CAR_PLUG: lambda: "on"}
    )
    await until(house, "03:02")
    # By hand: 0.85 kW and the car are in the house, and its meter takes the car off.
    assert night(house) == pytest.approx({2: 0.85}, abs=0.002)
    assert house.written() == []


async def test_lead_199_control_a_reading_from_before_the_car_came_home(
    house: House,
) -> None:
    """The last reading of a charge elsewhere is not taken off the use of this house."""
    put = house.hass.states.async_set
    await begin(
        house,
        [],
        [WATCHED_CAR],
        {
            CAR_PLUG: lambda: "on",
            CAR_HOME: lambda: "home" if minute() >= 150 else "not_home",
        },
    )
    usual = house.report

    def report(seconds: float = 0.0) -> None:
        usual(seconds)
        if not 150 <= minute() < 157:  # the meter is a few minutes behind the tracker
            put(CAR_METER, "3300" if minute() < 150 else "0", WATTS)

    house.report = report  # type: ignore[method-assign]
    await until(house, "03:02")
    # The hour is right or left out. Taking 6 minutes of 0.85 kW off would give 0.765.
    assert night(house).get(2, REST) == pytest.approx(REST, abs=0.002)


# ------------------------------------- lead-200: a switch and a meter that both go away


@pytest.mark.parametrize(
    "power", [WATER_METER, None], ids=["switch_and_meter", "switch_alone"]
)
async def test_lead_200_a_plug_that_drops_out_is_unknown_not_zero(
    house: House, power: str | None
) -> None:
    """An hour in which a running load could not be read says nothing about rest."""
    load = part(
        "load", "water", "Hot water", {**WATER, "entity": WATER_SWITCH, "power": power}
    )
    await begin(
        house,
        [water(lost=(125, 170))],
        [load],
        {WATER_SWITCH: lambda: "unavailable" if 125 <= minute() < 170 else "on"},
    )
    await until(house, "03:02")
    # By hand: 02:05 to 02:50 would add about 0.75 x 3.5 = 2.6 kWh to the 0.85 kWh.
    assert night(house) == {}
    assert house.written() == []


async def test_lead_200_control_a_plug_that_is_gone_all_night(house: House) -> None:
    """A house that uses too little to hold the load is measured as before.

    Half of 3.5 kW is 1.75 kW, and the house uses 0.85 kW.
    """
    await begin(
        house,
        [water(lost=(0, 1440))],
        [SWITCHED],
        {WATER_SWITCH: lambda: "unavailable"},
    )
    await off_the_house_meters(house)
    await until(house, "03:02")
    assert night(house) == pytest.approx({2: 0.85}, abs=0.002)
