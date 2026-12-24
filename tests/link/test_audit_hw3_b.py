# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A Sungrow battery that gives a power without a direction."""

from __future__ import annotations

import pytest

from . import brands
from .conftest import Start
from .helpers import connect


# Register 13000 says what the power flows do: 0x01 solar gives power, 0x02 the battery
# charges, 0x04 it discharges, 0x08 the house uses power. 13021 is the battery power in W.
@pytest.mark.parametrize(
    ("flows", "watts", "power"),
    [
        pytest.param(0x01, 2000, None, id="2_kW_and_no_direction"),
        pytest.param(0x09, -2000, None, id="a_sign_is_no_direction"),
        pytest.param(0x0F, 2000, None, id="both_directions_at_once"),
        pytest.param(0x0B, 2000, 2.0, id="control_charging"),
        pytest.param(0x0D, 2000, -2.0, id="control_discharging"),
        pytest.param(0x01, 0, 0.0, id="control_at_rest"),
        pytest.param(0x01, 30, 0.0, id="control_standby_noise"),
    ],
)
async def test_gaplink_05_battery_power_without_a_direction_is_unknown(
    start: Start, flows: int, watts: int, power: float | None
) -> None:
    """Power that flows, nobody knows which way, is unknown and not zero."""
    fake = brands.sungrow()
    fake.units[1].input.put(13000, flows).put(13021, watts)
    link = await connect(await start(fake), "sungrow")
    now = await link.read()
    await link.close()
    assert now.battery == power
    # The rest of the reading does not depend on it: 45.5 % and a house of 1.2 kW.
    assert (now.soc, now.load) == (45.5, 1.2)
