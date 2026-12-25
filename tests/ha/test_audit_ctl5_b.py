# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Selling below zero, a car above the import limit, and Run now on a shared switch."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.hecs.coordinator import Override
from custom_components.hecs.core.planner import EXPORT

from .common import CHARGING, FLAT, FRONIUS, HOLDING, NORMAL, SELLING, House, at, part
from .test_audit_cbatt_a import allow_selling, modes
from .test_audit_cctl_a import grid_kw
from .test_cars import Charger, begin
from .test_curtail import FEED, LIVE, PRICE
from .test_loads import PUMP, add_pump, device, pump
from .test_prices import SHAPES
from .test_trial import press

BELOW_ZERO = "The price to sell is below zero now, so the battery runs the house"
OVER_LIMIT = "The house is above its import limit, so the battery helps"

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


# ---------------------------------------------------------------------- lead-163


class Deaf(Charger):
    """A charger that shows the current it was told, and goes on at 32 A."""

    def kw(self) -> float:
        """What the car draws."""
        return 7.36 if self.on and self.plugged else 0.0


async def bought(house: House, sky: Any, charger: Charger) -> None:
    """A car that charges on bought power, so the full battery is kept."""
    sky.peak = 0
    house.soc, house.load = 100.0, 1.0
    await charger.add()
    await house.add_inverter()
    options = {**FRONIUS, "import_limit": 10}
    await begin(house, "2026-06-10T20:00:10", "now", options=options)
    await house.minutes(6)
    assert charger.amps == 32
    assert modes(house) == [HOLDING]
    assert grid_kw(house) == pytest.approx(8.36)


async def test_lead_163_the_battery_helps_when_the_car_does_not_slow_down(
    house: House, sky: Any
) -> None:
    """A car that keeps its power must not keep the house above its import limit."""
    car = Deaf(house)
    await bought(house, sky, car)
    # 6 kW of house and 7.36 kW of car is 13.36 kW from the grid, above 10 kW. The
    # car is told (10 - 6) / 0.23 = 17 A and draws 7.36 kW all the same. The battery
    # can give 5 kW, which leaves 8.36 kW for the grid.
    house.load = 6.0
    await house.minutes(4)
    assert car.amps == 17
    assert modes(house) == [HOLDING, NORMAL]
    assert grid_kw(house) == pytest.approx(8.36)
    assert house.state("sensor", "why") == OVER_LIMIT
    await house.minutes(6)
    assert modes(house) == [HOLDING, NORMAL]
    # Below the limit again, the battery is kept for the house again.
    house.load = 1.0
    await house.minutes(6)
    assert modes(house) == [HOLDING, NORMAL, HOLDING]


async def test_lead_163_short_peaks_do_not_send_order_after_order(
    house: House, sky: Any
) -> None:
    """A house that goes over and under its limit gets one order, not one a time."""
    await bought(house, sky, Deaf(house))
    # With the car: 3.5 + 7.36 = 10.86 kW is over the 10 kW, 2.0 + 7.36 = 9.36 is not.
    for load in (3.5, 3.5, 2.0, 3.5, 2.0, 3.5, 2.0, 3.5):
        house.load = load
        await house.tick()
    assert modes(house) == [HOLDING, NORMAL]


async def test_lead_163_control_a_car_that_slows_down_leaves_the_battery_alone(
    house: House, sky: Any
) -> None:
    """The car makes the room, so the battery gets no order at all."""
    car = Charger(house)
    await bought(house, sky, car)
    house.load = 6.0
    await house.minutes(10)
    assert car.amps == 17
    assert modes(house) == [HOLDING]
    # 6 kW and 17 A x 0.23 = 3.91 kW, inside the 10 kW.
    assert grid_kw(house) == pytest.approx(9.91)


# ---------------------------------------------------------------------- setup-05


async def test_setup_05_run_now_is_refused_on_a_switch_used_twice(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """Run now says why it does not run, instead of doing nothing."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    data = {"name": "Second", "kind": "other", "entity": PUMP, "kw": 1.0}
    await house.start({"plan": FLAT}, [pump(), part("load", "second", "Second", data)])
    await house.control()
    await house.tick()
    text = "HECS does not control Test pump. Another car or load uses the same switch."
    with pytest.raises(HomeAssistantError) as refused:
        await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=60)
    assert str(refused.value) == text
    with pytest.raises(HomeAssistantError) as refused:
        await press(house, "pump_run_now")
    assert str(refused.value) == text
    await house.minutes(3)
    assert house.hub.loads["pump"].control.run_until is None
    assert house.sent() == []


async def test_setup_05_control_run_now_on_its_own_switch_runs(
    house: House, sky: Any
) -> None:
    """A load with a switch of its own runs when asked."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    await house.start({"plan": FLAT}, [pump()])
    await house.control()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=60)
    await house.minutes(3)
    assert house.sent() == [("input_boolean.turn_on", {"entity_id": PUMP})]
