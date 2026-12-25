# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: load meters that are quiet at rest.

The invented home uses 0.85 kW at rest. Its heater takes 3.5 kW when it heats.
"""

from __future__ import annotations

import pytest

from .common import House
from .test_audit_base_a import (
    SWITCHED,
    WATER_METER,
    WATER_SWITCH,
    Use,
    begin,
    night,
    until,
    water,
)

# --------------------------------------- lead-282: a meter that is quiet at rest


@pytest.mark.parametrize(
    ("rest", "silent"),
    [
        pytest.param(0.0, False, id="control-reports"),
        pytest.param(0.0, True, id="quiet"),
        pytest.param(0.02, True, id="quiet-with-a-small-lamp"),
    ],
)
async def test_lead_282_a_quiet_meter_at_rest_does_not_empty_the_house(
    house: House, rest: float, silent: bool
) -> None:
    """A load that rests takes nothing off, also when its meter reports only changes.

    The switch is on and the water is hot, so the meter said its last word at 01:30.
    By hand: all 0.85 kW is house use. With the 3.5 kW of the form off it is 0.
    """
    rests = Use(WATER_METER, 3.5, 400, 500, rest=rest, silent=silent)
    await begin(house, [rests], [SWITCHED], {WATER_SWITCH: lambda: "on"})
    data = house.hub.data
    assert data.load_kw == pytest.approx(0.85 + rest)
    assert data.base_kw == pytest.approx(0.85)
    await until(house, "03:02")
    assert night(house) == pytest.approx({2: 0.85}, abs=0.002)
    assert house.written() == []


async def test_lead_282_control_a_meter_that_froze_while_the_load_ran(
    house: House,
) -> None:
    """An old reading of a run proves nothing, so the power on the form comes off."""
    runs = water(silent=True)
    await begin(house, [runs], [SWITCHED], {WATER_SWITCH: lambda: "on"})
    runs.kw = 3.6  # and the meter does not follow
    house.hass.states.async_set(WATER_METER, "3400", {"unit_of_measurement": "W"})
    runs.shown = lambda: "3400"  # type: ignore[method-assign]
    await until(house, "02:20")
    # By hand: 0.85 + 3.6 = 4.45 kW less the typed 3.5 kW is 0.95 kW.
    assert house.hub.data.base_kw == pytest.approx(0.95)


async def test_lead_282_control_switching_still_doubts_a_quiet_meter(
    house: House,
) -> None:
    """The power limit of the site counts a quiet load that is on at full power."""
    rests = Use(WATER_METER, 3.5, 400, 500, silent=True)
    await begin(house, [rests], [SWITCHED], {WATER_SWITCH: lambda: "on"})
    load = house.hub.loads["water"]
    assert (load.is_on, load.kw) == (True, 3.5)
