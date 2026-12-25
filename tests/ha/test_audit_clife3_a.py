# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What must be on the disk soon after an order."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.hecs import links
from custom_components.hecs.link import Reading

from .common import FLAT, House
from .test_audit_clife2_a import (  # noqa: F401 - one of them is a fixture
    FOUND,
    LIMIT,
    OWNERS,
    Registers,
    power_cut,
    registers,
)
from .test_audit_coord_life import OFF, crash, start_again
from .test_audit_ev2_b import Slow, fast_night, slow  # noqa: F401 - a fixture
from .test_cars import SWITCH, choose
from .test_links import direct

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
