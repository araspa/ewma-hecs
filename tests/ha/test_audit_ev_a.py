# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A car over a full restart of Home Assistant."""

from __future__ import annotations

import pytest

from .common import TOU, House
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
        box.plugged = True
        house.hass.states.async_set(SWITCH, "on")  # by hand, or in the car's app
    house.pv = 0.3
    await house.minutes(10)
    assert box.on
    assert box.said() == []
