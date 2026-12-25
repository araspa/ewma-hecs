# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: always-on use when a watched car or load cannot be read well.

The invented home uses 0.85 kW at rest. Its own automations heat water at 3.5 kW and
charge a car at night. HECS only watches, so it must send nothing.
"""

from __future__ import annotations

import pytest

from .common import House
from .test_audit_base_a import (
    CAR_HOME,
    CAR_METER,
    CAR_PLUG,
    REST,
    WATCHED_CAR,
    WATTS,
    Use,
    begin,
    minute,
    night,
    until,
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
