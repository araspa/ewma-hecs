# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the owner had set in the inverter comes back, whatever happens in between."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from custom_components.hecs.link import LinkError

from . import brands
from .conftest import Start
from .helpers import connect, say

NO_LIMIT = [0xFFFF]


# ---- lead-30: a refused step back is told, and tried again ----------------------------


@pytest.mark.parametrize("mode", [SELF_USE, EXPORT])
async def test_lead_30_victron_tells_that_the_battery_is_still_held(
    start: Start, mode: str
) -> None:
    """A power limit that does not come back is a fault, and the next try undoes it."""
    fake = brands.victron()
    fake.units[100].holding.put(2704, 300)
    link = await connect(await start(fake))
    await say(link, HOLD)
    fake.writes.clear()
    fake.units[100].no_write[2704] = 4
    with pytest.raises(LinkError, match="refused"):
        await say(link, mode, 1)
    assert fake.units[100].holding[2704] == 0
    fake.units[100].no_write.clear()
    await say(link, mode, 1)
    assert (2704, [300]) in fake.orders
    assert fake.units[100].holding[2704] == 300
    # Given back once: what the owner sets later stays.
    fake.units[100].holding.put(2704, 700)
    await say(link, SELF_USE)
    assert fake.units[100].holding[2704] == 700
    await link.close()


async def test_lead_30_victron_without_a_limit_to_write(start: Start) -> None:
    """A system that never takes this limit has nothing to undo and works as before."""
    fake = brands.victron()
    fake.units[100].holding.put(2704, 0)  # "no limit" reads as zero
    fake.units[100].no_write[2704] = 4
    link = await connect(await start(fake))
    await say(link, CHARGE, 3)
    await say(link, HOLD)
    await say(link, SELF_USE)
    # Charge: 1.2 kW for the house + 3 kW. Hold: the meter back, no discharge. Normal.
    assert fake.orders == [
        (2702, [100]),
        (2700, [4200]),
        (2700, [50]),
        (2702, [0]),
        (2702, [100]),
    ]
    # An earlier run may have left the zero, so it is cleared once the system lets us.
    fake.units[100].no_write.clear()
    fake.writes.clear()
    await say(link, SELF_USE)
    assert fake.orders == [(2704, NO_LIMIT), (2702, [100])]
    await link.close()
