# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""How often a direct connection writes to each register in a whole day."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable

import pytest

from custom_components.hecs.const import TICK_S
from custom_components.hecs.core.battery_control import BatteryControl
from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from custom_components.hecs.links import Links

from . import brands
from .conftest import Start
from .fake import Fake

# From this hour on: the mode, and what goes into and out of the battery.
DAY = [
    (0, HOLD, 0.0, 0.0),
    (6, SELF_USE, 1.0, 0.0),
    (10, CHARGE, 3.0, 0.0),
    (12, SELF_USE, 1.0, 0.0),
    (18, EXPORT, 0.0, 3.0),
    (19, SELF_USE, 0.0, 0.5),
]
# An order goes out at once and again every 10 minutes while it lasts:
#   hold 0:00 to 6:00     360 / 10 = 36
#   charge 10:00 to 12:00 120 / 10 = 12
#   sale 18:00 to 19:00    60 / 10 =  6
#   back to normal, once after each of them: 3
# Together 36 + 12 + 6 + 3 = 57. GoodWe is not asked to sell: 36 + 12 + 2 = 50.
ORDERS = {EXPORT: 57, SELF_USE: 50}

# The settings that stay in the inverter until somebody changes them. The hold changes
# each of them once, at midnight, and the way back changes it once, at 6:00.
LASTING = {
    "huawei": (47077, 47078),  # most discharge power, a pair of registers
    "sungrow": (33047,),  # most discharge power
    "victron": (2704,),  # most inverter power
}


@pytest.mark.parametrize(
    ("driver", "unit", "build"),
    [
        ("solax", 1, brands.solax),
        ("huawei", 1, brands.huawei),
        ("sunspec", 1, brands.fronius),
        ("sungrow", 1, brands.sungrow),
        ("sigenergy", 247, brands.sigenergy),
        ("victron", 100, brands.victron),
        ("goodwe", 247, brands.goodwe),
    ],
)
async def test_hardware_i10_writes_of_a_whole_day(
    start: Start, driver: str, unit: int, build: Callable[[], Fake]
) -> None:
    """A lasting setting is only written to change it, all else once for each order.

    The memory of an inverter wears out, and an order is repeated all day long.
    """
    fake = await start(build())
    place = {"driver": driver, "host": fake.host, "port": fake.port, "unit": unit}
    sale = SELF_USE if driver == "goodwe" else EXPORT
    modes = [SELF_USE, HOLD, CHARGE, sale]
    house = Links({"links": [{**place, "modes": modes, "reads": []}]})
    control, orders = BatteryControl(), 0
    for ts in range(0, 24 * 3600, TICK_S):
        _, mode, into, out = [row for row in DAY if row[0] * 3600 <= ts][-1]
        mode = sale if mode == EXPORT else mode
        control.check(ts, into, out, 50)
        # The wish wavers by 0.3 kW all the time. That is too little for a new order.
        kw = 3.0 + 0.3 * (ts // TICK_S % 2) if mode in (CHARGE, EXPORT) else 0.0
        order = control.want(ts, mode, kw, 100, permitted=True)
        if order:
            orders += 1
            await house.async_send(order.mode, order.kw, order.target_soc, 10, 20)
    await house.async_close()

    count = Counter(
        address + i for address, values in fake.orders for i in range(len(values))
    )
    lasting = LASTING.get(driver, ())
    assert orders == ORDERS[sale]
    assert {a: count[a] for a in lasting} == dict.fromkeys(lasting, 2)
    assert count
    assert {a: n for a, n in count.items() if n > orders} == {}
