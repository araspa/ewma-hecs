# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Chargers that say something new, answer late or not at all, and our own switch."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs import readings
from custom_components.hecs.core.ev import CarCommand
from custom_components.hecs.core.loads import LoadCommand
from custom_components.hecs.devices import Car

from .common import House, at
from .test_audit_cctl_b import STOP, charge_now
from .test_audit_coord_learn import an_hour_of_charging
from .test_audit_ev2_a import LOGGER, broken
from .test_audit_ev_b import PLACE, Wallbox, cheap_night
from .test_cars import AMPS, CAR, LEVEL, PLUG, SWITCH, TRACKER, begin
from .test_loads import CLIMATE, PUMP, Air, add_pump, air, pump

ON = "input_boolean.turn_on"


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


# ----------------------------------------------------------------------- lead-50


@pytest.mark.parametrize(
    "word",
    [
        "Charging",  # control: a word HECS knows, so the car's power is taken out
        "Charging (solar)",
    ],
)
async def test_lead_50_a_charge_under_an_unknown_word_is_not_house_use(
    hass: HomeAssistant, house: House, box: Wallbox, word: str
) -> None:
    """A status word HECS does not know is no proof that the car does not charge.

    The house used 0.5 kWh in the hour and the car 7.36. A new house assumes
    18 / 24 = 0.75, so anything over 1 means the car was learned as house use.
    It plays a whole hour, as HECS learns from nothing shorter, so it is slow.
    """

    def tell() -> None:
        hass.states.async_set(TRACKER, "home", force_update=True)
        hass.states.async_set(SWITCH, "on")
        hass.states.async_set(PLUG, word)

    hass.states.async_set(TRACKER, "home")
    kwh = await an_hour_of_charging(house, box, tell, tracker=TRACKER, power=None)
    assert kwh < 1.0


@pytest.mark.parametrize(
    ("word", "charging"),
    [
        ("Charging (solar)", None),
        ("Balancing", None),
        ("Charging", True),  # the rest are controls
        ("Paused", False),
        ("Not charging", False),
        ("Preparing", False),
        ("Available", False),
    ],
)
async def test_lead_50_only_a_known_word_says_whether_the_car_charges(
    hass: HomeAssistant, word: str, charging: bool | None
) -> None:
    """An unknown word is unknown. It confirms neither a charge nor a stop."""
    car = Car(hass, "car", {**CAR, "power": None, "switch": None, "current": None})
    hass.states.async_set(PLACE, "home")
    hass.states.async_set(PLUG, word)
    hass.states.async_set(LEVEL, "50", {"unit_of_measurement": "%"})
    assert readings.is_charging(hass, PLUG) is charging
    car.read(1000.0)
    car.sent_at = 0.0  # a stop was sent before this status came in
    assert car._stop_confirmed() is (word in ("Paused", "Preparing"))


# --------------------------------------------------------------------- gapcar-05


class LateLevel(Wallbox):
    """A car that shows its battery level ten minutes late."""

    more = 0.0

    def __init__(self, house: House) -> None:
        """Nothing shown yet."""
        super().__init__(house)
        self.levels: list[float] = []

    def _report(self, seconds: float = 0.0) -> None:
        super()._report(seconds)
        self.levels = [*self.levels, self.soc][-21:]  # 20 updates of 30 seconds
        shown = f"{self.levels[0] + self.more:.2f}"
        self.house.hass.states.async_set(LEVEL, shown, {"unit_of_measurement": "%"})


@pytest.mark.parametrize("leaves", [False, True])
async def test_gapcar_05_the_last_level_counts_only_while_the_car_is_here(
    house: House, leaves: bool
) -> None:
    """The size is measured with the last level, but not with one from elsewhere.

    By hand: 7.36 kW with a tenth lost is 6.62 kW into 60 kWh, 0.184 points a
    minute. Shown ten minutes late, the level is 1.84 points short at the stop.
    From 62 to 81.84 is 19.84 points, but it looks like 18: 60 x 19.84 / 18 = 66.
    Fifteen points take over an hour of updates to charge, so it is slow.
    """
    box = LateLevel(house)
    house.soc = 100
    await box.add()
    await cheap_night(house, box, soc=62)
    for _ in range(300):
        await house.tick()
        if not box.on:
            break
    await house.tick()
    size = house.hub.cars["car"].pack.size
    assert size.n == 1
    counted = size.value
    assert counted == pytest.approx(66, rel=0.02)
    if leaves:
        box.plugged, box.place, box.more = False, "not_home", 10.0
        await house.minutes(2)
        box.place = "home"
    await house.minutes(12)
    size = house.hub.cars["car"].pack.size
    assert size.n == 1
    assert size.value == pytest.approx(counted if leaves else 60, rel=0.01)
