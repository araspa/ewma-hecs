# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Fixes found when the Sigenergy, Victron and SunSpec drivers were checked against the
makers' own documents. Each test says which document proves it."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from custom_components.hecs.link import LinkError

from . import brands
from .conftest import Start
from .fake import near
from .helpers import connect, reading, say

NO_LIMIT = 0xFFFF  # -1 as a 16 bit number


# ---- Sigenergy ----------------------------------------------------------------------
# Sigenergy Modbus protocol V2.10, table 5-1, and TypQxQ/Sigenergy-Local-Modbus
# (plant_grid_sensor_status): 30004 is 0 when no meter is connected, and then the
# grid power at 30005 is not a measurement.


async def test_sigenergy_without_a_meter_does_not_say_zero_grid(start: Start) -> None:
    fake = brands.sigenergy()
    fake.units[247].input.put(30004, 0)
    link = await connect(await start(fake))
    # The house value of the system is still known, only the grid is not.
    assert await link.read() == reading(6.0, None, 3.0, 72.0, 3.4)
    await link.close()


async def test_sigenergy_without_a_meter_or_house_value_has_no_load(
    start: Start,
) -> None:
    fake = brands.sigenergy()
    fake.units[247].input.put(30004, 0).put(30284, 0x7FFF, 0xFFFF)
    link = await connect(await start(fake))
    # The load would have been worked out from the grid, so it must not be guessed.
    assert await link.read() == reading(6.0, None, 3.0, 72.0, None)
    await link.close()


async def test_sigenergy_with_a_meter_still_reads_the_grid(start: Start) -> None:
    link = await connect(await start(brands.sigenergy()))
    assert (await link.read()).grid == 0.4
    await link.close()


# ---- Victron ------------------------------------------------------------------------
# https://www.victronenergy.com/live/ess:ess_mode_2_and_3 says that register 2702 is
# deprecated, only works when DVCC is off, and that 2704 (maximum inverter power) is the
# one to use to control battery discharge. attributes.csv lists 2704 as MaxDischargePower.


async def test_victron_hold_also_limits_the_inverter_power(start: Start) -> None:
    fake = brands.victron()
    fake.units[100].holding.put(2704, NO_LIMIT)
    link = await connect(await start(fake))
    await say(link, HOLD)
    assert (2704, [0]) in fake.orders
    assert (2702, [0]) in fake.orders
    assert fake.units[100].holding[2704] == 0
    await link.close()


@pytest.mark.parametrize("after", [SELF_USE, CHARGE, EXPORT])
async def test_victron_gives_back_the_inverter_power_limit(
    start: Start, after: str
) -> None:
    fake = brands.victron()
    fake.units[100].holding.put(2704, NO_LIMIT)
    link = await connect(await start(fake))
    await say(link, HOLD)
    await say(link, HOLD)  # asking again must not forget the value to give back
    await say(link, after, 1)
    assert fake.units[100].holding[2704] == NO_LIMIT
    assert [v for a, v in fake.orders if a == 2704] == [[0], [NO_LIMIT]]
    await link.close()


async def test_victron_gives_back_the_owners_inverter_power_limit(
    start: Start,
) -> None:
    fake = brands.victron()
    fake.units[100].holding.put(2704, 3000)
    link = await connect(await start(fake))
    await say(link, HOLD)
    await say(link, SELF_USE)
    assert fake.units[100].holding[2704] == 3000
    await link.close()


async def test_victron_without_a_limit_reads_as_zero(start: Start) -> None:
    """The GX device rounds "no limit" to zero, and it still has to be held."""
    fake = brands.victron()
    fake.units[100].holding.put(2704, 0)
    link = await connect(await start(fake))
    await say(link, HOLD)
    assert (2704, [0]) in fake.orders
    await say(link, SELF_USE)
    assert [v for a, v in fake.orders if a == 2704] == [[0], [NO_LIMIT]]
    await link.close()


async def test_victron_clears_a_hold_from_before_a_crash(start: Start) -> None:
    fake = brands.victron()
    fake.units[100].holding.put(2704, 0)
    link = await connect(await start(fake))
    await say(link, SELF_USE)
    await say(link, SELF_USE)
    assert [v for a, v in fake.orders if a == 2704] == [[NO_LIMIT]]
    await link.close()


async def test_victron_leaves_the_power_limit_alone_when_not_held(
    start: Start,
) -> None:
    fake = brands.victron()
    fake.units[100].holding.put(2704, 3000)
    link = await connect(await start(fake))
    await say(link, SELF_USE)
    await say(link, CHARGE, 1)
    assert 2704 not in [a for a, _ in fake.orders]
    await link.close()


async def test_victron_hold_works_when_2704_is_refused(start: Start) -> None:
    fake = brands.victron()
    fake.units[100].holding.put(2704, NO_LIMIT)
    fake.units[100].no_write[2704] = 2
    link = await connect(await start(fake))
    await say(link, HOLD)
    assert (2702, [0]) in fake.orders
    await say(link, SELF_USE)
    assert fake.orders[-1] == (2702, [100])
    await link.close()


# ---- SunSpec (Fronius) -------------------------------------------------------------------
# SunSpec model 124: InWRte and OutWRte are signed 16 bit registers, and
# InOutWRte_SF scales them. 100 percent at scale -3 is 100000, which does not fit, so a
# write would wrap into a different rate (100000 and 0xFFFF is 34464, or -31072).


@pytest.mark.parametrize("scale", [-3, -4])
async def test_fronius_refuses_a_rate_scale_that_cannot_be_written(
    start: Start, scale: int
) -> None:
    fake = await start(brands.fronius())
    link = await connect(fake)
    at = brands.fronius_storage_at(fake)
    fake.units[1].holding.put(at + 25, near(scale))
    for mode in (CHARGE, EXPORT, HOLD):
        with pytest.raises(LinkError):
            await say(link, mode, 1)
    assert not fake.writes
    # The way back needs no rate: the switch alone ends both limits.
    await say(link, SELF_USE)
    assert fake.orders == [(at + 5, [0])]
    await link.close()


@pytest.mark.parametrize(("scale", "full"), [(0, 100), (-1, 1000), (-2, 10000)])
async def test_fronius_full_rate_fits_the_register(
    start: Start, scale: int, full: int
) -> None:
    fake = await start(brands.fronius())
    link = await connect(fake)
    at = brands.fronius_storage_at(fake)
    fake.units[1].holding.put(at + 25, near(scale))
    await say(link, SELF_USE)
    assert (at + 13, [full]) in fake.orders
    assert (at + 12, [full]) in fake.orders
    await link.close()
