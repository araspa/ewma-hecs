# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Which charger current is ours: an order without an answer, or not shown yet."""

from __future__ import annotations

import pytest
from homeassistant.core import ServiceCall

from .common import TOU, House
from .test_audit_clife2_b import leave
from .test_audit_coord_life import start_again, stop
from .test_audit_ctl4_a import not_put_back, owed
from .test_audit_ev2_a import Setting, slow_night
from .test_audit_ev_b import Wallbox
from .test_cars import AMPS, begin, choose

RANGE = {"min": 5, "max": 32, "step": 1}


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


# --------------------------------------------------------------------- lead-288


class Lost:
    """The way to the charger's current setting. The first answer gets lost."""

    def __init__(self, house: House, *, taken: bool) -> None:
        """Take over the action that sets it. Taken: the charger obeyed all the same."""
        self.house, self.taken = house, taken
        self.real = 10.0  # what the charger is truly set to
        self.lost = False
        house.hass.services.async_register("input_number", "set_value", self._set)

    async def _set(self, call: ServiceCall) -> None:
        if not self.taken:
            raise ConnectionError("lost")
        self.real = float(call.data["value"])
        if not self.lost:
            self.lost = True
            raise ConnectionError("lost")
        self.house.hass.states.async_set(AMPS, str(self.real), RANGE)


@pytest.mark.parametrize(
    ("load", "amps"),
    [(2.9, 13), (4.0, 8)],  # 8 A is the control: that is also below the 10 A shown
)
async def test_lead_288_less_than_an_unanswered_order_is_sent_at_once(
    house: House, box: Wallbox, caplog: pytest.LogCaptureFixture, load: float, amps: int
) -> None:
    """Going down protects the breaker, so it never waits for an order that failed.

    The house may buy 6 kW. With 1 kW in use there is room for 21 A (5 / 0.23 = 21.7).
    The charger takes the 21 A, but the answer is lost and it still shows 10 A. Then
    2.9 kW in use leaves 3.1 kW, or 13 A, and 4 kW leaves 2 kW, or 8 A.
    """
    await slow_night(house, box)  # at 10 A
    way = Lost(house, taken=True)
    house.load = 1.0
    for _ in range(10):
        await house.tick()
        if box.said():
            break
    assert box.said() == [("amps", 21.0)]
    assert (way.real, box.amps) == (21, 10)  # what it does, and what it shows
    house.load = load
    await house.tick()
    caplog.clear()
    assert box.said() == [("amps", 21.0), ("amps", float(amps))]
    assert way.real == amps
    assert box.on


async def test_lead_288_control_a_refused_order_is_not_repeated_at_once(
    house: House, box: Wallbox, caplog: pytest.LogCaptureFixture
) -> None:
    """A charger that takes nothing hears a lower wish once, not at every update."""
    await slow_night(house, box)  # at 10 A
    Lost(house, taken=False)
    house.load = 1.0
    for _ in range(10):
        await house.tick()
        if box.said():
            break
    house.load = 2.9  # room for 13 A
    await house.tick(2)
    caplog.clear()
    assert box.said() == [("amps", 21.0), ("amps", 13.0)]
    assert box.amps == 10
    assert box.on


# --------------------------------------------------------------------- lead-289


async def order_unseen(house: House, box: Wallbox) -> Setting:
    """HECS charges at the owner's 32 A and orders 10 A, which is not shown yet.

    The house may buy 10 kW. With 7.5 kW in use 2.5 kW is left, which is 10 A
    (2.5 / 0.23 = 10.9).
    """
    house.load, house.battery, box.soc = 1.0, 0.0, 30
    limits = {"import_limit": 10, "has_battery": False}
    await begin(house, "2026-06-10T20:00", "now", options=limits)
    await house.minutes(3)
    assert box.said() == [("amps", 32.0), ("on", None)]
    setting = Setting(house)
    setting.show_late = True
    house.load = 7.5
    await house.tick()
    assert setting.late == 10  # taken by the charger
    assert box.amps == 32  # and not shown yet
    return setting


@pytest.mark.parametrize("shown_before", [True, False])  # True is the control
async def test_lead_289_an_order_shown_after_the_unplug_is_still_ours(
    house: House, box: Wallbox, shown_before: bool
) -> None:
    """HECS ordered 10 A, so the owner's 32 A goes back at the next plug-in."""
    setting = await order_unseen(house, box)
    if shown_before:
        setting.put(10)
    box.plugged = False
    await house.tick()
    setting.put(10)  # the charger is asked for its current, and shows it
    setting.show_late = False
    await choose(house, "off")
    await house.minutes(2)
    assert not box.on
    assert box.amps == 10
    house.calls.clear()
    box.plugged = True
    await house.minutes(5)
    assert box.said() == [("amps", 32.0)]
    assert box.amps == 32


async def test_lead_289_the_owner_reads_it_when_hecs_goes_first(
    house: House, box: Wallbox
) -> None:
    """HECS cannot tell whether its 10 A was taken, so it names the owner's 32 A."""
    await order_unseen(house, box)
    box.plugged = False
    await house.tick()
    house.calls.clear()
    await leave(house, "disabled")
    assert box.said() == []
    assert owed(house) == [not_put_back("the charger current of Test car (32 A)")]


async def test_lead_289_control_a_current_the_owner_chose_since_then_stays(
    house: House, box: Wallbox
) -> None:
    """The charger never showed our 10 A, and the owner set 20 A: nothing is owed."""
    setting = await order_unseen(house, box)
    box.plugged = False
    await house.tick()
    setting.put(20)
    setting.show_late = False
    await choose(house, "off")
    await house.minutes(2)
    house.calls.clear()
    box.plugged = True
    await house.minutes(5)
    assert box.said() == []
    assert box.amps == 20


async def test_lead_289_control_an_order_of_the_owners_own_current_owes_nothing(
    house: House, box: Wallbox
) -> None:
    """HECS was at 10 A and ordered the owner's 32 A, which is shown at the unplug."""
    setting = await order_unseen(house, box)
    setting.put(10)
    house.load = 1.0
    for _ in range(10):
        await house.tick()
        if setting.late == 32:
            break
    assert (setting.late, box.amps) == (32, 10)
    setting.put(32)
    box.plugged = False
    await house.tick()
    setting.show_late = False
    await choose(house, "off")
    await house.minutes(2)
    house.calls.clear()
    box.plugged = True
    await house.minutes(5)
    assert box.said() == []
    assert box.amps == 32


# --------------------------------------------------------------------- lead-290


@pytest.mark.parametrize("highest", [32, 16])  # 32 is the control
async def test_lead_290_a_current_above_our_own_highest_goes_back(
    house: House, box: Wallbox, highest: int
) -> None:
    """The owner had 32 A. HECS may charge at 16 A at most, and gives the 32 A back."""
    box.soc = 30
    await begin(house, "2026-06-10T20:00", "now", max_amps=highest)
    await house.minutes(3)
    assert box.said() == [("amps", float(highest)), ("on", None)]
    await choose(house, "off")
    await house.minutes(3)
    assert not box.on
    assert box.said()[2:] == [("off", None), ("amps", 32.0)]
    assert box.amps == 32


# --------------------------------------------------------------------- lead-291


@pytest.mark.parametrize("own", [32, 20])  # 32 is the control
async def test_lead_291_a_charge_right_after_a_restart_keeps_the_owners_new_current(
    house: House, box: Wallbox, own: int
) -> None:
    """HECS owed 32 A, but the owner has set 20 A since, so 20 A goes back.

    The house may buy 6 kW and uses 3.5 kW, which leaves 10 A (2.5 / 0.23 = 10.9).
    The car is plugged in again before HECS is back, in the cheap hours, so HECS
    charges it from its first update on.
    """
    house.load, house.battery, box.soc = 3.5, 0.0, 30
    limits = {"import_limit": 6, "has_battery": False}
    await begin(house, "2026-06-10T00:30", "cheap", plan=TOU, options=limits)
    await house.minutes(3)
    assert box.said() == [("amps", 10.0), ("on", None)]
    box.plugged = False
    await house.minutes(2)
    assert not box.on
    assert box.amps == 10
    await stop(house)
    house.hass.states.async_set(AMPS, str(float(own)), RANGE)
    box.plugged = True
    await start_again(house)
    await house.minutes(3)
    assert box.on
    assert box.amps == 10
    house.calls.clear()
    await choose(house, "off")
    await house.minutes(3)
    assert box.said() == [("off", None), ("amps", float(own))]
    assert box.amps == own


async def test_lead_291_control_a_restart_alone_still_owes_the_owners_current(
    house: House, box: Wallbox
) -> None:
    """The charger still shows our 10 A after the restart, so the 32 A goes back."""
    house.load, house.battery, box.soc = 3.5, 0.0, 30
    limits = {"import_limit": 6, "has_battery": False}
    await begin(house, "2026-06-10T00:30", "cheap", plan=TOU, options=limits)
    await house.minutes(3)
    box.plugged = False
    await house.minutes(2)
    await stop(house)
    box.plugged = True
    await start_again(house)
    await house.minutes(3)
    assert box.on
    assert box.amps == 10
    house.calls.clear()
    await choose(house, "off")
    await house.minutes(3)
    assert box.said() == [("off", None), ("amps", 32.0)]
