# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Cars: a plug report that goes missing, a cable pulled out, standby power."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.devices import Car

from .common import TOU, House
from .test_cars import AMPS, CAR, LEVEL, PLUG, POWER, Charger, begin, choose

PLACE = CAR["tracker"]


class Wallbox(Charger):
    """A charger whose switch stays on without a car, and whose reports can fail."""

    place = "home"
    missing: tuple[str, ...] = ()
    standby_w = 0
    guest_kw = 0.0  # another car on the same charger
    last_amps = 32.0

    @property
    def amps(self) -> float:
        """What the charger is set to, also while nobody can read it."""
        state = self.house.hass.states.get(AMPS)
        if state and state.state != "unavailable":
            self.last_amps = float(state.state)
        return self.last_amps

    def _report(self, seconds: float = 0.0) -> None:
        super()._report(seconds)
        put = self.house.hass.states.async_set
        put(PLACE, self.place)
        watts = max(self.kw(), self.guest_kw) * 1000 or self.standby_w
        put(POWER, str(round(watts)), {"unit_of_measurement": "W"})
        put(AMPS, str(self.amps), {"min": 5, "max": 32, "step": 1})
        for entity in self.missing:
            put(entity, "unavailable")


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


async def cheap_night(house: House, box: Wallbox, soc: float = 75) -> None:
    """HECS charges the car at 32 A on cheap power, target 80 %."""
    box.soc = soc
    await begin(house, "2026-06-10T00:30", "cheap", plan=TOU)
    await house.minutes(3)
    assert box.said() == [("amps", 32.0), ("on", None)]
    house.calls.clear()


# ------------------------------------------------------------------------- ev-08


@pytest.mark.parametrize("standby_w", [0, 4, 290])
async def test_ev_08_standby_power_does_not_keep_the_low_current(
    house: House, box: Wallbox, standby_w: int
) -> None:
    """After the car stopped, the owner's 32 A comes back, with standby power too."""
    box.standby_w = standby_w
    house.pv, house.load = 4.0, 0.5
    await begin(house, "2026-06-10T11:00")
    await house.minutes(6)
    assert box.on
    assert box.amps == 15  # 3.5 kW at 230 V
    house.pv = 0.3
    await house.minutes(10)
    assert not box.on
    assert box.amps == 32


async def test_ev_08_a_slow_charge_is_not_a_stop(house: House, box: Wallbox) -> None:
    """While the car still draws charging power, the current is left as it is."""
    await begin(house, "2026-06-10T12:00", "now", options={"import_limit": 4})
    await house.minutes(2)
    before = box.amps
    assert before < 32
    box.standby_w = 400
    house.calls.clear()
    await choose(house, "off")
    await house.minutes(10)
    assert not box.on
    assert box.amps == before


# ------------------------------------------------------------------------- ev-11


@pytest.mark.parametrize(
    ("word", "cable"),
    [
        ("Preparing", True),
        ("Finishing", True),
        ("SuspendedEV", True),  # control
        ("awaiting_start", True),
        ("Ready to charge", True),
        ("completed", True),
        ("Paused", True),
        ("Not connected", False),
        ("Not plugged in", False),
        ("EV Disconnected", False),
        ("Disconnected", False),  # control
        ("Faulted", None),  # controls: these say nothing about the cable
        ("Reserved", None),
        ("unavailable", None),
    ],
)
async def test_ev_11_the_chargers_status_text_works_as_plug_sensor(
    hass: HomeAssistant, word: str, cable: bool | None
) -> None:
    """The status text says whether the cable is in, or that HECS cannot tell."""
    hass.states.async_set(PLACE, "home")
    hass.states.async_set(PLUG, word)
    hass.states.async_set(POWER, "0", {"unit_of_measurement": "W"})
    hass.states.async_set(LEVEL, "50", {"unit_of_measurement": "%"})
    car = Car(hass, "car", CAR)
    state = car.read(1000.0)
    assert state.plugged is cable
    assert car.can_start is (cable is True)
