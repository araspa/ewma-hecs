# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A charge that is stopped by hand, or by the car itself."""

from __future__ import annotations

from typing import Any

import pytest

from .common import TOU, House
from .test_audit_ev_a import Wallbox
from .test_cars import SWITCH, begin, choose

LEAVES_IT = "The car keeps stopping itself; leaving it until replugged"
# The house may buy 6 kW and uses 1 kW, so there is room for 21 A (5 / 0.23 = 21.7).
TIGHT = {"import_limit": 6, "has_battery": False}


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


def status(house: House) -> str:
    """What the car's status sensor says."""
    return house.state("sensor", "car_car_status")


# --------------------------------------------------------------------- judge-03


async def charge(house: House, box: Wallbox, mode: str) -> None:
    """HECS starts the car in this mode, and it charges for more than ten minutes."""
    box.soc = 20
    if mode == "solar":
        house.pv, house.load = 4.0, 0.5
        await begin(house, "2026-06-10T11:00")
    else:
        plan: dict[str, Any] = {"plan": TOU}
        await begin(house, "2026-06-10T00:30", mode, **plan)
    await house.minutes(14)
    assert box.on
    assert box.soc > 20.5  # at least ten minutes at 15 A: 0.57 kWh, 0.9 points
    house.calls.clear()


async def stop(house: House, box: Wallbox, how: str) -> None:
    """The charge ends without HECS: by hand, or the car stops while switched on."""
    if how == "hand":
        await house.call("input_boolean.turn_off", SWITCH)
    else:
        box.obeys = False
    house.calls.clear()


@pytest.mark.parametrize(
    ("mode", "how"),
    [("now", "hand"), ("now", "car"), ("cheap", "hand"), ("smart", "hand")],
)
async def test_judge_03_a_charge_stopped_twice_is_left_alone(
    house: House, box: Wallbox, mode: str, how: str
) -> None:
    """When the charge is stopped twice, HECS leaves the car until it is replugged.

    docs/chargers.md, Manners. The first stop counts after two quiet minutes. Then
    HECS starts the car once more, at 32 A as before. After the second stop it is
    not started again.
    """
    await charge(house, box, mode)
    await stop(house, box, how)
    await house.tick(4)  # 1.5 quiet minutes since the first look: not sure yet
    assert box.said() == []
    await house.tick(2)
    assert box.said() == [("amps", 32.0), ("on", None)]
    box.obeys = True
    await house.minutes(12)
    assert box.kw() > 7
    await stop(house, box, how)
    await house.minutes(10)
    assert ("on", None) not in box.said()
    assert ("off", None) not in box.said()
    assert box.kw() == 0
    assert status(house) == LEAVES_IT
    box.obeys, box.plugged = True, False
    await house.minutes(1)
    box.plugged = True
    await house.tick()
    await choose(house, mode)  # Now ended when the car was unplugged
    await house.minutes(2)
    assert box.on  # replugged, so it may start again


async def test_judge_03_on_sun_a_stop_by_hand_is_not_undone_at_once(
    house: House, box: Wallbox
) -> None:
    """After a stop by hand, solar waits its ten minutes, and the second one stays.

    docs/chargers.md: HECS "waits ten minutes before it starts again".
    """
    await charge(house, box, "solar")
    await stop(house, box, "hand")
    await house.minutes(11)
    assert ("on", None) not in box.said()
    assert box.amps == 32  # as the owner had it, not the 15 A of HECS
    await house.minutes(3)
    assert box.on
    await house.minutes(3)
    await stop(house, box, "hand")
    await house.minutes(15)
    assert ("on", None) not in box.said()
    assert not box.on
    assert status(house) == LEAVES_IT


async def test_judge_03_the_owners_current_is_put_back_after_the_hint(
    house: House, box: Wallbox
) -> None:
    """HECS charged at 21 A. Once it leaves the car alone, the owner's 32 A is back."""
    box.soc, house.load, house.battery = 20, 1.0, 0.0
    await begin(house, "2026-06-10T20:00", "now", options=TIGHT)
    for _ in range(2):
        await house.minutes(12)
        assert box.on
        assert box.amps == 21
        await stop(house, box, "hand")
    await house.minutes(5)
    assert box.said() == [("amps", 32.0)]
    assert box.amps == 32
    assert not box.on


async def test_judge_03_a_short_pause_of_the_car_is_not_a_stop(
    house: House, box: Wallbox
) -> None:
    """A car that pauses for a minute goes on by itself, and nothing is counted."""
    await charge(house, box, "now")
    for _ in range(3):
        box.obeys = False
        await house.minutes(1)
        box.obeys = True
        await house.minutes(3)
    assert box.said() == []
    assert box.kw() > 7
    assert house.hub.cars["car"].control.outside_stops == 0


async def test_judge_03_charge_now_is_a_new_request(house: House, box: Wallbox) -> None:
    """Charge now starts the car at once, also after one stop or two.

    docs/chargers.md: "Charge now is an explicit request".
    """
    await charge(house, box, "now")
    for quiet in (0.5, 6):  # it still counts, and it has been counted twice
        if quiet > 1:
            await stop(house, box, "hand")
            await house.minutes(10)
            assert box.on
        await stop(house, box, "hand")
        await house.minutes(quiet)
        assert not box.on
        button = house.entity("button", "car_charge_now")
        await house.call("button.press", button)
        await house.tick(2)
        assert box.on
        await house.minutes(10)


async def test_judge_03_a_start_after_off_is_not_held_back(
    house: House, box: Wallbox
) -> None:
    """Off and then Now again is a new request, so the car starts at once."""
    await charge(house, box, "now")
    await stop(house, box, "hand")
    await house.tick()
    await choose(house, "off")
    await house.tick()
    await choose(house, "now")
    await house.tick(2)
    assert box.on
