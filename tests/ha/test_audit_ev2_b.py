# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Chargers that show a new current late, or keep a current of their own."""

from __future__ import annotations

from math import sin

import pytest
from homeassistant.core import ServiceCall

from .common import House
from .test_audit_ev_a import Wallbox, restart
from .test_cars import AMPS, begin, choose

LATE = (
    "Could not reach the charger: Waiting for the charger to confirm its current limit"
)
# The house may buy 6 kW. With 1 kW in use there is room for 21 A (5 / 0.23 = 21.7),
# with 3.5 kW in use for 10 A (2.5 / 0.23 = 10.9).
TIGHT = {"import_limit": 6, "has_battery": False}


class Slow(Wallbox):
    """A charger that acts at once, but shows its current only when it is asked."""

    real = 32.0  # the current it is truly set to
    poll_s = 0  # how often it is asked. At 0 it shows a change at once
    most = 99.0  # it sets itself no higher than this
    more = 0.0  # it sets itself this much higher than it was told
    deaf = False  # it takes no new current
    hopeful = False  # shows what it was told, until it is asked again
    waited = 0.0

    @property
    def amps(self) -> float:
        """What it is truly set to."""
        return self.real

    def listen(self, shown: float = 32.0) -> None:
        """Take over the action that sets the current."""
        services = self.house.hass.services
        services.async_register("input_number", "set_value", self._set)
        self.real = shown
        self.show(shown)

    async def _set(self, call: ServiceCall) -> None:
        if not self.deaf:
            self.real = min(call.data["value"] + self.more, self.most)
        if self.hopeful:
            self.show(call.data["value"])
        elif not self.poll_s:
            self.show(self.real)

    def show(self, amps: float) -> None:
        """Put this current in its number entity."""
        limits = {"min": 5, "max": 32, "step": 1}
        self.house.hass.states.async_set(AMPS, str(float(amps)), limits)

    @property
    def shown(self) -> float:
        """What its number entity shows."""
        state = self.house.hass.states.get(AMPS)
        assert state
        return float(state.state)

    def _report(self, seconds: float = 0.0) -> None:
        self.waited += seconds
        if self.poll_s and self.waited >= self.poll_s and self.held is None:
            self.waited = 0.0
            self.show(self.real)
        super()._report(seconds)

    def count(self, word: str) -> int:
        """How often HECS told it this."""
        return [name for name, _ in self.said()].count(word)


@pytest.fixture
async def slow(house: House) -> Slow:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Slow(house)
    house.soc, charger.soc = 100, 30
    await charger.add()
    charger.listen()
    return charger


async def fast_night(house: House, slow: Slow, minutes: float = 4) -> None:
    """HECS charges at 21 A, and the charger shows it."""
    house.load, house.battery = 1.0, 0.0
    await begin(house, "2026-06-10T20:00", "now", options=TIGHT)
    await house.minutes(minutes)
    assert slow.on
    assert slow.real == slow.shown == 21
    house.calls.clear()


def problem(house: House) -> str | None:
    """What HECS says is wrong with the car."""
    return house.hub.cars["car"].problem


# --------------------------------------------------------- platform-01 and tests-02


@pytest.mark.parametrize("poll_s", [0, 60, 300])
async def test_platform_01_a_lower_current_shown_late_does_not_stop_the_car(
    house: House, slow: Slow, poll_s: int
) -> None:
    """The house takes more, the car goes down to 10 A once, and charges on."""
    slow.poll_s = poll_s
    await fast_night(house, slow, 12)
    house.load = 3.5
    await house.minutes(8)
    assert slow.said() == [("amps", 10.0)]
    assert slow.on
    assert slow.real == slow.shown == 10
    assert problem(house) is None


@pytest.mark.parametrize(
    ("poll_s", "most"), [(0, 99.0), (60, 99.0), (300, 99.0), (60, 18.0)]
)
async def test_platform_01_a_late_charger_follows_the_sun(
    house: House, slow: Slow, poll_s: int, most: float
) -> None:
    """In an hour of slowly changing sun the car is started once and never stopped.

    The sun leaves 3 to 6 kW, always above the 1.38 kW that 6 A needs. HECS changes
    the current at most every 45 seconds, which is every other update of 30 seconds:
    no more than 60 orders in the hour.
    """
    slow.poll_s, slow.most = poll_s, most
    house.pv, house.load = 5.0, 0.5
    await begin(house, "2026-06-10T11:00")
    for n in range(120):
        house.pv = 5.0 + 1.5 * sin(n / 12)
        await house.tick()
    assert (slow.count("on"), slow.count("off")) == (1, 0)
    assert slow.on
    assert slow.count("amps") <= 60


async def test_platform_01_a_start_waits_until_the_current_is_shown(
    house: House, slow: Slow
) -> None:
    """A charger that still shows 32 A is not started when only 10 A fits."""
    slow.poll_s = 60
    house.load, house.battery = 3.5, 0.0
    await begin(house, "2026-06-10T20:00", "now", options=TIGHT)
    for _ in range(8):
        assert not slow.on or slow.shown == 10
        await house.tick()
    assert slow.said() == [("amps", 10.0), ("on", None)]
    assert problem(house) is None


@pytest.mark.parametrize("hopeful", [False, True])
async def test_platform_01_a_refused_lower_current_still_ends_the_charge(
    house: House, slow: Slow, hopeful: bool
) -> None:
    """Two minutes of 21 A where 10 A was ordered is a failed command: stop, and say so.

    Then up to three tries, each given two minutes, and one every 12 minutes: at most
    3 + 60 / 12 = 8 orders in the hour. The car never starts at 21 A again.
    """
    await fast_night(house, slow)
    slow.deaf, slow.hopeful = True, hopeful
    slow.poll_s = 60 if hopeful else 0
    house.load = 3.5
    await house.tick(2)
    assert slow.count("off") == 0
    await house.tick(4)
    assert slow.count("off") == 1
    assert not slow.on
    assert problem(house) == LATE
    assert house.state("binary_sensor", "problem") == "on"
    if hopeful:
        return  # it shows 10 A for a moment, so there it is started again
    house.calls.clear()
    await house.minutes(60)
    assert slow.said() == [("amps", 10.0)] * slow.count("amps")
    assert 1 <= slow.count("amps") <= 8


async def test_platform_01_a_refusal_is_seen_while_the_current_goes_down(
    house: House, slow: Slow
) -> None:
    """Ever lower orders give a charger that takes none of them no more time.

    The house takes 1 A (0.23 kW) more every 30 seconds. Two minutes after the first
    order, which is 5 updates, the car still charges at 21 A and is stopped.
    """
    await fast_night(house, slow)
    slow.deaf = True
    for _ in range(6):
        house.load += 0.23
        await house.tick()
    assert slow.count("off") == 1
    assert not slow.on
    assert problem(house) == LATE


async def test_platform_01_a_hopeful_charger_is_not_switched_all_night(
    house: House, slow: Slow
) -> None:
    """A charger that shows 10 A and then its old 21 A is started ever less often."""
    await fast_night(house, slow)
    slow.deaf = slow.hopeful = True
    slow.poll_s = 60
    house.load = 3.5
    await house.minutes(60)
    assert problem(house) == LATE
    # Three failures close together, then at most one in ten minutes: 3 + 6.
    assert slow.count("on") <= 9
    assert slow.count("amps") <= 2 * 9


async def test_platform_01_a_charger_that_sets_more_than_ordered(
    house: House, slow: Slow
) -> None:
    """Asked for 10 A it takes 12 A, which does not fit, so it is never started."""
    slow.more = 2.0
    house.load, house.battery = 3.5, 0.0
    await begin(house, "2026-06-10T20:00", "now", options=TIGHT)
    await house.minutes(60)
    assert problem(house) == LATE
    assert slow.said() == [("amps", 10.0)] * slow.count("amps")
    assert 1 <= slow.count("amps") <= 8  # as in the test above


async def test_platform_01_a_start_that_is_called_off_gives_the_current_back(
    house: House, slow: Slow
) -> None:
    """HECS set 10 A for a start that never came, so the owner gets the 32 A back."""
    slow.poll_s = 300
    house.load, house.battery = 3.5, 0.0
    await begin(house, "2026-06-10T20:00", "now", options=TIGHT)
    await house.tick()
    assert slow.said() == [("amps", 10.0)]
    assert slow.real == 10
    await choose(house, "off")
    await house.minutes(6)
    assert slow.said() == [("amps", 10.0), ("amps", 32.0)]
    assert slow.real == slow.shown == 32


async def test_platform_01_a_stop_before_the_current_is_shown(
    house: House, slow: Slow
) -> None:
    """The 10 A that shows up after the stop is ours, not the owner's: 32 A goes back."""
    slow.poll_s = 60
    await fast_night(house, slow)
    house.load = 3.5
    await house.tick()
    assert slow.said() == [("amps", 10.0)]
    await choose(house, "off")
    for _ in range(12):
        await house.tick()
        assert problem(house) is None  # late is no fault here either
    assert slow.said() == [("amps", 10.0), ("off", None), ("amps", 32.0)]
    assert slow.real == slow.shown == 32
    assert problem(house) is None


async def test_platform_01_a_restart_before_the_current_is_shown(
    house: House, slow: Slow
) -> None:
    """After a restart the charger shows the 10 A that HECS ordered: still our charge."""
    slow.poll_s = 300
    await fast_night(house, slow, 12)
    house.load = 3.5
    await house.tick()
    assert slow.said() == [("amps", 10.0)]
    assert slow.shown == 21
    await restart(house, slow)
    assert slow.shown == 10
    await house.minutes(2)
    assert house.hub.cars["car"].control.ours
    assert slow.on
    slow.poll_s = 0
    await choose(house, "off")
    await house.minutes(2)
    assert not slow.on
    assert slow.real == 32


# ------------------------------------------------------------------- platform-03


@pytest.mark.parametrize(
    ("shown", "hopeful"), [(16.0, False), (32.0, False), (16.0, True)]
)
async def test_platform_03_a_lower_limit_of_the_charger_is_used(
    house: House, slow: Slow, shown: float, hopeful: bool
) -> None:
    """Asked for 32 A the charger settles on 16 A: charge at that, and ask rarely.

    It is asked at the start and then every ten minutes: at most 1 + 6 = 7 times in
    the hour. One that shows 32 A at first, and 16 A later, is asked twice each time.
    """
    slow.listen(shown)
    slow.most, slow.hopeful = 16.0, hopeful
    slow.poll_s = 60 if hopeful else 0
    await begin(house, "2026-06-10T20:00", "now")
    await house.minutes(2)
    assert slow.on
    await house.minutes(58)
    assert slow.on
    assert slow.real == 16
    assert (slow.count("on"), slow.count("off")) == (1, 0)
    assert 1 <= slow.count("amps") <= (14 if hopeful else 7)
    assert problem(house) == "The charger does not go above 16 A"
    house.calls.clear()
    await choose(house, "off")
    await house.minutes(15)
    # The owner's own current is asked for once more, unless it is there already: the
    # limit may be gone by now. Here it is not, so the charger stays at its 16 A.
    again = [("amps", shown)] if hopeful or shown != 16 else []
    assert slow.said() == [("off", None), *again]
    assert not slow.on
    assert slow.real == slow.shown == 16


async def test_platform_03_a_charger_that_obeys_is_told_once(
    house: House, slow: Slow
) -> None:
    """The same hour with a charger that takes the 32 A: one order and one start."""
    await begin(house, "2026-06-10T20:00", "now")
    await house.minutes(60)
    assert slow.said() == [("amps", 32.0), ("on", None)]
    assert problem(house) is None


async def test_platform_03_the_house_limit_still_comes_first(
    house: House, slow: Slow
) -> None:
    """A charger that keeps to 16 A goes to 10 A at once when no more fits."""
    slow.most = 16.0
    house.load, house.battery = 1.0, 0.0
    await begin(house, "2026-06-10T20:00", "now", options=TIGHT)
    await house.minutes(10)
    assert slow.on
    assert slow.real == 16
    house.calls.clear()
    house.load = 3.5
    await house.tick(2)
    assert slow.said() == [("amps", 10.0)]
    assert slow.on
    assert slow.real == 10
