# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What must be on the disk soon after an order, and what a new power plan forgets."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import links
from custom_components.hecs.const import DOMAIN
from custom_components.hecs.link import Reading

from .common import BASE, FLAT, House, at
from .test_audit_clife2_a import (  # noqa: F401 - one of them is a fixture
    FOUND,
    LIMIT,
    OWNERS,
    Registers,
    power_cut,
    registers,
)
from .test_audit_cmoney_a import measured
from .test_audit_coord_life import OFF, crash, start_again, stop
from .test_audit_ev2_b import Slow, fast_night, slow  # noqa: F401 - a fixture
from .test_cars import SWITCH, choose
from .test_links import direct
from .test_prices import LIVE, PRICE

# ------------------------------------------------------- lead-139 and hardware-03


async def hold_begins(house: House) -> None:
    """The battery is below its reserve, so HECS will hold it."""
    saved = links.to_option(FOUND, Reading(pv=0, grid=0.5, battery=0, soc=30, load=0.5))
    await house.start(direct(links=[saved], inverter="direct", plan=FLAT))
    await house.control()
    await house.call("number.set_value", house.entity("number", "reserve"), value=40)


@pytest.mark.parametrize(
    "held", [pytest.param(0, id="at_once"), pytest.param(16, id="after_a_save_control")]
)
async def test_lead_139_a_power_cut_soon_after_the_hold_began(
    house: House,
    hass_storage: dict[str, Any],
    registers: Registers,  # noqa: F811 - the fixture
    held: int,
) -> None:
    """The owner gets 3 kW back, however soon after the first order the power fails.

    The inverter counts in steps of 10 W: the 300 of the owner is 3 kW, and the 500 that
    the battery can do is 5 kW.
    """
    await hold_begins(house)
    for _ in range(20):  # HECS waits a moment after a start
        await house.tick()
        if registers.holding[LIMIT] == 1:
            break
    assert registers.limits == [1]
    await house.minutes(held)
    await power_cut(house, hass_storage, registers)
    await start_again(house)
    await house.minutes(3)
    assert registers.limits == []  # the hold goes on
    await house.control(on=False)
    await house.minutes(2)
    assert registers.limits == [OWNERS]
    assert registers.holding[LIMIT] == OWNERS


async def test_lead_139_a_hold_that_goes_on_is_written_once(
    house: House,
    registers: Registers,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only a new limit is worth another write, not each update and not each order."""
    await hold_begins(house)
    done: list[str] = []
    store, inverter = house.hub.store, house.hub.inverter
    save, send = store.async_save, inverter.send

    async def saved(data: Any) -> None:
        done.append("saved")
        await save(data)

    async def sent(*args: Any) -> None:
        done.append("sent")
        await send(*args)

    monkeypatch.setattr(store, "async_save", saved)
    monkeypatch.setattr(inverter, "send", sent)
    await house.minutes(14)  # the regular save comes after 15 minutes
    again = done.count("sent") - 1
    assert again >= 1  # the order was given once more
    # Each order is written down before it goes out. The first one found the limit.
    assert done == ["saved", "sent", "saved", *["saved", "sent"] * again]
    assert registers.limits == [1]


# ----------------------------------------------------------------- platform-01


@pytest.mark.parametrize(
    "shown",
    [pytest.param(False, id="on_its_way"), pytest.param(True, id="seen_control")],
)
async def test_platform_01_a_power_cut_just_after_a_lower_current(
    house: House,
    hass_storage: dict[str, Any],
    slow: Slow,  # noqa: F811 - the fixture
    shown: bool,
) -> None:
    """HECS still stops its charge when the new current was not shown yet.

    It went from 21 A to 10 A. After the power cut the charger shows 10 A, which HECS
    ordered, so the charge is its own and ends when the owner turns charging off.
    """
    await fast_night(house, slow, 12)
    slow.poll_s, slow.waited = 0 if shown else 3600, 0.0
    house.load = 3.5
    for _ in range(4):
        await house.tick()
        if slow.said():
            break
    assert slow.said() == [("amps", 10.0)]
    assert slow.shown == (10 if shown else 21)
    if shown:
        await house.tick()
    await crash(house, hass_storage)
    slow.leave()
    house.freezer.tick(60)
    slow.back()  # each entity is new and shows the 10 A by now
    assert slow.shown == 10
    await start_again(house)
    await house.minutes(2)
    house.calls.clear()
    await choose(house, "off")
    await house.minutes(1)
    assert house.sent(OFF) == [(OFF, {"entity_id": SWITCH})]
    assert not slow.on


# --------------------------------------------------------------------- lead-55

BARE = {"has_battery": False, "has_solar": False}
FEED = "sensor.test_feed_in"


async def three_live_hours(house: House, sold: str | None) -> None:
    """From 12:00 to 15:00 the house buys 1 kW at a live price of 0.05."""
    states = house.hass.states
    house.freezer.move_to(at("2026-06-10T12:00"))
    house.battery, house.load = 0.0, 1.0

    def prices() -> None:
        states.async_set(PRICE, "0.05", force_update=True)
        if sold is not None:
            states.async_set(FEED, sold, force_update=True)

    prices()
    await house.start({**BARE, "plan": {**LIVE, "live_export": FEED}})
    for _ in range(62):  # to 15:06
        prices()
        await house.tick(seconds=180)
    rows = [r for r in house.hub.ledger.rows.values() if r.complete]
    assert [r.cost for r in rows] == [pytest.approx(0.05)] * 3


async def move_to_fixed(house: House) -> None:
    """The owner picks a plan of 0.30 a kWh and 1.00 a day."""
    assert house.entry is not None
    house.hass.config_entries.async_update_entry(
        house.entry, options={**BASE, **BARE, "plan": FLAT}
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert not house.hub.tariff.live


def own_cost(house: House) -> float | None:
    """What the comparison says about the plan of the house."""
    return dict(house.hub.compare(7)[1])["Test plan"]


@pytest.mark.parametrize("sold", [None, "0.02"], ids=["no_reading", "control_read"])
async def test_lead_55_hours_of_the_live_plan_are_no_special_prices(
    hass: HomeAssistant, house: House, sold: str | None
) -> None:
    """A fixed plan is priced at its own price over the days before it began.

    Three hours of 1 kW at 0.30 and one daily charge of 1.00 are 1.90. At the live
    price of 0.05 they would be 1.15.
    """
    await three_live_hours(house, sold)
    await move_to_fixed(house)
    assert own_cost(house) == pytest.approx(1.90)
    await stop(house)  # and it still is after another restart
    await start_again(house)
    assert own_cost(house) == pytest.approx(1.90)


async def test_lead_55_a_special_price_after_the_move_still_counts(
    house: House,
) -> None:
    """A free hour on the new plan stays free.

    Three hours of 1 kW at 0.30, one hour of 5 kW at 0.00 and 1.00 for the day are 1.90.
    Without the special price the free hour would add 1.50.
    """
    await three_live_hours(house, None)
    await move_to_fixed(house)
    await house.jump(at("2026-06-10T19:00"))
    measured(house, at("2026-06-10T17:00"), 1, 0.0, kw=5.0, kept=True)
    assert own_cost(house) == pytest.approx(1.90)


@pytest.mark.parametrize("odd", ["missing", None, "noon"])
async def test_lead_55_a_file_without_the_time_still_loads(
    house: House, hass_storage: dict[str, Any], odd: str | None
) -> None:
    """With a file of an older version every special price counts, as it did there."""
    await house.start({**BARE, "plan": FLAT})
    assert house.entry
    await stop(house)
    data = hass_storage[f"{DOMAIN}.{house.entry.entry_id}"]["data"]
    data.pop("live_until", None)
    if odd != "missing":
        data["live_until"] = odd
    await start_again(house)
    await house.jump(at("2026-06-10T19:00"))
    measured(house, at("2026-06-10T17:00"), 1, 0.0, kw=5.0, kept=True)
    assert own_cost(house) == pytest.approx(1.00)  # the day alone, the hour was free
