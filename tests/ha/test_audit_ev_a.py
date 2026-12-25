# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A car over a full restart, a ready-by time per day, and a measured battery size."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.hecs.coordinator import HecsCoordinator
from custom_components.hecs.core.ev import PackLearner
from custom_components.hecs.devices import Car

from .common import TOU, House, at
from .test_cars import AMPS, CAR, LEVEL, PLUG, POWER, SWITCH, Charger, begin

PLACE = CAR["tracker"]
PARTS = (SWITCH, AMPS, PLACE, PLUG, LEVEL, POWER)


class Wallbox(Charger):
    """A charger that carries on by itself while Home Assistant is not there."""

    held: tuple[bool, float] | None = None

    @property
    def on(self) -> bool:
        """Whether it is switched on, known to Home Assistant or not."""
        return self.held[0] if self.held else super().on

    @property
    def amps(self) -> float:
        """What it is set to, known to Home Assistant or not."""
        return self.held[1] if self.held else super().amps

    def _report(self, seconds: float = 0.0) -> None:
        if self.held is None:
            super()._report(seconds)
            return
        self.report(seconds)  # only the house meters are back
        self.soc += self.kw() * seconds / 3600 / 60 * 90

    def leave(self) -> None:
        """Every entity goes, as when Home Assistant shuts down."""
        self.held = (self.on, self.amps)
        for entity in PARTS:
            self.house.hass.states.async_remove(entity)

    def back(self) -> None:
        """Every entity is made anew, with the charger as it is by now."""
        assert self.held is not None
        on, amps = self.held
        put = self.house.hass.states.async_set
        put(SWITCH, "on" if on else "off")
        put(AMPS, str(amps), {"min": 5, "max": 32, "step": 1})
        self.held = None
        self.house.report()


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


async def restart(house: House, box: Wallbox, down_s: int = 180, late: int = 0) -> None:
    """Shut Home Assistant down and start it. The car's entities may come late."""
    config = house.hass.config_entries
    assert house.entry
    assert await config.async_unload(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    box.leave()
    house.freezer.tick(down_s)
    box._report(down_s)
    house.calls.clear()
    if not late:
        box.back()
    assert await config.async_setup(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    if late:
        await house.tick(late)
        box.back()


async def on_sun(house: House, box: Wallbox) -> None:
    """HECS charges the car on spare sun."""
    house.pv, house.load = 4.0, 0.5
    await begin(house, "2026-06-10T11:00")
    await house.minutes(6)
    assert box.on
    assert box.amps == 15  # 3.5 kW at 230 V


# ------------------------------------------------------------- ev-01, control-07


@pytest.mark.parametrize("late", [0, 4])
async def test_ev_01_a_restart_does_not_lose_our_charge(
    house: House, box: Wallbox, late: int
) -> None:
    """HECS stops the charge it started when the sun goes, also after a restart."""
    await on_sun(house, box)
    await restart(house, box, late=late)
    await house.minutes(2)
    assert box.on
    house.pv = 0.3
    await house.minutes(10)
    assert not box.on
    # The stop, and then the 32 A the owner had before HECS came along.
    assert box.said()[-2:] == [("off", None), ("amps", 32.0)]
    assert ("on", None) not in box.said()


async def test_ev_01_a_restart_does_not_charge_past_the_target(
    house: House, box: Wallbox
) -> None:
    """A charge that HECS started ends at the target, also after a restart.

    From 75 % to 80 % is 3 kWh, or 3.33 kWh with a tenth lost. At 32 A and 230 V
    (7.36 kW) that is 27 minutes. Left alone for an hour the car reaches 86 %.
    """
    box.soc = 75
    await begin(house, "2026-06-10T00:30", "cheap", plan=TOU)
    await house.minutes(3)
    assert box.on
    await restart(house, box)
    await house.minutes(57)
    assert box.soc == pytest.approx(80, abs=0.3)
    assert not box.on


async def test_control_07_control_off_after_a_restart_stops_our_charge(
    house: House, box: Wallbox
) -> None:
    """Turning Control off stops the car HECS started, also after a restart."""
    await on_sun(house, box)
    await restart(house, box)
    await house.minutes(1)
    await house.control(False)
    await house.minutes(2)
    assert not box.on


async def test_ev_01_two_restarts_in_a_row_keep_our_charge(
    house: House, box: Wallbox
) -> None:
    """A second restart before the car could be read does not lose the charge."""
    await on_sun(house, box)
    config = house.hass.config_entries
    assert house.entry
    await config.async_unload(house.entry.entry_id)
    box.leave()
    for _ in range(2):
        house.freezer.tick(60)
        assert await config.async_setup(house.entry.entry_id)
        await house.tick(2)
        assert await config.async_unload(house.entry.entry_id)
    box.back()
    assert await config.async_setup(house.entry.entry_id)
    house.pv = 0.3
    await house.minutes(10)
    assert not box.on


@pytest.mark.parametrize(
    "case", ["current", "level", "too_long", "switched_off", "unplugged"]
)
async def test_ev_01_another_charge_is_left_alone_after_a_restart(
    house: House, box: Wallbox, case: str
) -> None:
    """HECS never stops a charge that somebody may have started meanwhile."""
    await on_sun(house, box)
    # An idle charger gets the owner's 32 A back, before somebody uses it.
    back = [("amps", 32.0)] if case == "switched_off" else []
    if case == "too_long":
        await restart(house, box, down_s=3600)
    else:
        config = house.hass.config_entries
        assert house.entry
        assert await config.async_unload(house.entry.entry_id)
        box.leave()
        house.freezer.tick(600)
        box.held = (case != "switched_off", 20.0 if case == "current" else 15.0)
        box.plugged = case != "unplugged"
        if case == "level":
            box.soc -= 6  # it went for a drive
        house.calls.clear()
        box.back()
        assert await config.async_setup(house.entry.entry_id)
        await house.tick(2)
        assert box.said() == back
        box.plugged = True
        house.hass.states.async_set(SWITCH, "on")  # by hand, or in the car's app
    house.pv = 0.3
    await house.minutes(10)
    assert box.on
    assert box.said() == back


# ------------------------------------------------------------------------- ev-05

# The car leaves at 13:45 on Wednesdays (2). No other day has a habit yet.
WEDNESDAYS = {"days": {"2": [825, 825, 825]}}
MIDDAY: dict[str, Any] = {
    **TOU,
    "windows": [
        {
            "name": "Midday",
            "rate": 0.05,
            "start": "10:00",
            "end": "14:00",
            "days": "all",
            "months": [],
            "direction": "import",
        }
    ],
}


@pytest.mark.parametrize("habits", [{}, WEDNESDAYS])
async def test_ev_05_a_day_without_a_habit_uses_ready_by(
    house: House, box: Wallbox, habits: dict[str, Any]
) -> None:
    """On Tuesday, a day HECS does not know, the car is ready by 07:00.

    From 50 % to 80 % is 20 kWh with a tenth lost: 2.7 hours at 7.36 kW, so it
    fits before 07:00. The cheap hours at midday come too late for that.
    """
    await begin(house, "2026-06-08T23:50", "smart", plan=MIDDAY, learn_ready=True)
    house.hub.cars["car"].depart.load(habits)
    house.hub.replan()
    await house.jump(at("2026-06-09T00:01"))
    await house.tick(209, seconds=120)  # to 06:59
    assert box.soc >= 79.5


@pytest.mark.parametrize(
    ("here", "ready"),
    [
        ("2026-06-08T20:00", "2026-06-09T07:00"),  # Monday evening: Tuesday
        ("2026-06-09T00:01", "2026-06-09T07:00"),  # Tuesday, not known: Ready by
        ("2026-06-09T06:59", "2026-06-09T07:00"),
        ("2026-06-09T07:01", "2026-06-10T13:30"),  # over, so Wednesday's habit
        ("2026-06-10T00:01", "2026-06-10T13:30"),  # Wednesday is known
        ("2026-06-10T13:31", "2026-06-11T07:00"),  # Thursday is not
    ],
)
async def test_ev_05_the_next_ready_time_goes_day_by_day(
    hass: HomeAssistant, place: str, here: str, ready: str
) -> None:
    """Each day uses its own habit, or Ready by while it has none."""
    car = Car(hass, "car", {**CAR, "learn_ready": True})
    car.depart.load(WEDNESDAYS)
    # As the planner asks for it: with no answer it takes the next Ready by.
    moment = car.learned_ready(at(here)) or HecsCoordinator._deadline(
        at(here), car.ready_by
    )
    assert moment == at(ready)
    assert car.ready_by_used(at(here)) == ready[-5:]


# ------------------------------------------------------------------------- ev-09


async def charges(house: House, data: dict[str, Any]) -> Car:
    """Three charges of a real 60 kWh car that takes 16 A from a 32 A charger.

    16 A at 230 V is 3.68 kW. A tenth is lost, so five minutes put 0.276 kWh in,
    and that is 0.46 points of 60 kWh. 66 of those lift the level by 30.36 points.
    """
    car, put = Car(house.hass, "car", data), house.hass.states.async_set
    put(AMPS, "32")

    def look(level: float, on: bool) -> None:
        put(PLACE, "home")
        put(PLUG, "on")
        put(SWITCH, "on" if on else "off")
        put(POWER, "3680" if on else "0", {"unit_of_measurement": "W"})
        put(LEVEL, f"{level:.2f}", {"unit_of_measurement": "%"})
        ts = dt_util.utcnow().timestamp()
        car.read(ts)
        assert car.state.charging is on
        car.learn(ts, None)
        house.freezer.tick(300)

    for _ in range(3):
        look(50, on=False)
        for step in range(67):
            look(50 + 0.46 * step, on=True)
        look(80.36, on=False)
    return car


async def test_ev_09_only_a_power_sensor_measures_the_car_battery(house: House) -> None:
    """Without a power sensor the size the owner typed stays in use."""
    guessed = {k: v for k, v in CAR.items() if k != "power"}
    car = await charges(house, guessed)
    assert car.pack_kwh == 60  # as typed; the 32 A setting would make it 120
    assert car.pack.estimate(60) == (60, False)


async def test_ev_09_a_power_sensor_still_measures_it(house: House) -> None:
    """With a power sensor the size is measured: 60 kWh, whatever was typed."""
    car = await charges(house, {**CAR, "car_kwh": 75})
    assert car.pack_kwh == pytest.approx(60, rel=0.01)


async def test_ev_09_a_size_learnt_from_estimates_is_dropped(
    hass: HomeAssistant,
) -> None:
    """A size saved for a car without a power sensor never came from a meter."""
    learner = PackLearner()
    for _ in range(3):
        learner.size.update(120.0)
    assert learner.estimate(60) == (120, True)
    guessed = {k: v for k, v in CAR.items() if k != "power"}
    without, metered = Car(hass, "a", guessed), Car(hass, "b", CAR)
    for car in (without, metered):
        car.restore({"pack": learner.dump()})
    assert without.pack_kwh == 60
    assert metered.pack_kwh == 120
