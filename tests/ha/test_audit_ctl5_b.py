# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The battery does not sell while the price to sell is below zero."""

from __future__ import annotations

from typing import Any

from homeassistant.util import dt as dt_util

from custom_components.hecs.coordinator import Override
from custom_components.hecs.core.planner import EXPORT

from .common import CHARGING, FRONIUS, HOLDING, NORMAL, SELLING, House, at
from .test_audit_cbatt_a import allow_selling, modes
from .test_audit_cctl_a import grid_kw
from .test_curtail import FEED, LIVE, PRICE
from .test_prices import SHAPES
from .test_trial import press

BELOW_ZERO = "The price to sell is below zero now, so the battery runs the house"

# ------------------------------------------------------------------ haeo-core-i2


def feed_in(house: House, first: float | None) -> None:
    """Ten minutes at the price given, ten below zero, ten very dear, then nothing.

    HECS plans in half hours. By hand, with 1.00 first: (10 x 1.00 - 10 x 0.02 +
    10 x 10.00) / 30 = 3.66 per kWh, so the plan is to sell from 12:00 to 12:30.
    """
    times = [at(f"2026-06-10T{t}") for t in ("12:00", "12:10", "12:20", "12:30")]
    rows = list(zip(times, times[1:], (first, -0.02, 10.0), strict=False))
    rows.append((times[-1], at("2026-06-12T00:00"), 0.0))
    known = [row for row in rows if row[2] is not None]
    now = "unknown" if first is None else str(first)
    house.hass.states.async_set(PRICE, "0.10")
    house.hass.states.async_set(FEED, now, SHAPES["amber"](known))


async def noon(
    house: House, sky: Any, first: float | None, soc: float = 100.0, **more: Any
) -> None:
    """A battery at noon, no sun, and live prices to buy and to sell."""
    sky.peak = 0
    house.freezer.move_to(at("2026-06-10T12:00:10"))
    house.soc, house.load = soc, 1.0
    feed_in(house, first)
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": LIVE, **more})


async def test_haeo_core_i2_no_sale_while_the_sell_price_is_below_zero(
    house: House, sky: Any
) -> None:
    """A sale stops when the price to sell goes below zero, and starts again after."""
    await noon(house, sky, 1.0)
    await allow_selling(house)
    await house.jump(at("2026-06-10T12:08"))
    assert modes(house) == [SELLING]  # control: the price is above zero
    await house.jump(at("2026-06-10T12:12"))
    assert float(house.state("sensor", "sell_price")) == -0.02
    assert modes(house) == [SELLING, NORMAL]
    assert house.state("sensor", "why") == BELOW_ZERO
    assert house.state("sensor", "battery_action") == "self_use"
    # The battery runs the house: nothing is bought and nothing is sold.
    assert grid_kw(house) == 0.0
    await house.tick(12)  # 12:18:30
    assert modes(house) == [SELLING, NORMAL]
    await house.jump(at("2026-06-10T12:22"))
    assert modes(house) == [SELLING, NORMAL, SELLING]


async def test_haeo_core_i2_a_sale_does_not_start_below_zero(
    house: House, sky: Any
) -> None:
    """A planned sale waits until the price to sell is no longer below zero."""
    await noon(house, sky, -0.02)
    await allow_selling(house)
    await house.jump(at("2026-06-10T12:18"))
    assert house.sent() == []
    assert house.state("sensor", "why") == BELOW_ZERO
    await house.jump(at("2026-06-10T12:22"))
    assert modes(house) == [SELLING]


async def test_haeo_core_i2_control_an_unknown_sell_price_is_not_below_zero(
    house: House, sky: Any
) -> None:
    """Without a price for now, the plan goes on with the price the owner typed."""
    await noon(house, sky, None)
    await allow_selling(house)
    await house.jump(at("2026-06-10T12:08"))
    assert modes(house) == [SELLING]
    assert "below zero" not in house.state("sensor", "why")


async def test_haeo_core_i2_control_an_order_of_the_owner_still_sells(
    house: House, sky: Any
) -> None:
    """A person who asks for a sale gets it, also while the price is below zero."""
    await noon(house, sky, -0.02)
    await allow_selling(house)
    await house.tick(2)
    until = dt_util.utcnow().timestamp() + 600
    house.hub.override = Override(EXPORT, until, 5.0, 10.0)
    await house.tick(2)
    assert modes(house) == [SELLING]
    assert house.state("sensor", "why") == "Because you asked"


async def test_haeo_core_i2_control_the_battery_test_still_tries_a_sale(
    house: House, sky: Any
) -> None:
    """The battery test is the owner's order, so its short sale goes on."""
    await noon(house, sky, -0.02, soc=60.0)
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    await press(house, "test_control")
    await house.minutes(9)
    assert modes(house) == [HOLDING, NORMAL, CHARGING, NORMAL, SELLING, NORMAL]


async def test_haeo_core_i2_control_watch_only_sends_nothing(
    house: House, sky: Any
) -> None:
    """In Watch only the reason is shown and nothing is written."""
    await noon(house, sky, -0.02, watch_only=True)
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    await house.tick(4)
    assert house.state("sensor", "why") == BELOW_ZERO
    assert house.written() == []
