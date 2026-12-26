# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The charger gets its own current back, however the slowed charge ended."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import readings
from custom_components.hecs.devices import Car

from . import test_audit_ev_a as whole_restart
from .common import House
from .insight_helpers import notes
from .test_audit_clife_a import edit, enable
from .test_audit_coord_life import start_again, stop
from .test_audit_ctl4_a import not_put_back, owed
from .test_audit_ev2_a import Setting, slow_night
from .test_audit_ev_b import Wallbox
from .test_cars import AMPS, CAR, POWER, SWITCH, begin, choose

RANGE = {"min": 5, "max": 32, "step": 1}
BUSY = "Could not reach the charger: Busy"


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


@pytest.fixture
async def lasting(house: House) -> whole_restart.Wallbox:
    """A charger that carries on by itself while Home Assistant is not there."""
    charger = whole_restart.Wallbox(house)
    house.soc, charger.soc = 100, 30
    await charger.add()
    return charger


def problem(house: House) -> str | None:
    """What HECS says is wrong with the car."""
    return house.hub.cars["car"].problem


async def pull_out(house: House, box: Any) -> None:
    """The cable comes out while HECS charges at 10 A. The owner had 32 A."""
    await slow_night(house, box)
    box.plugged = False
    await house.minutes(2)
    assert box.said() == [("off", None)]  # an empty charger is told nothing more
    assert box.amps == 10
    house.calls.clear()


# ---------------------------------------------------------------------- lead-95


async def test_lead_95_the_owners_current_is_back_at_the_next_plug_in(
    house: House, box: Wallbox
) -> None:
    """HECS slowed the charge to 10 A, so the owner's 32 A goes back, once."""
    await pull_out(house, box)
    box.plugged = True
    await house.minutes(5)
    assert box.said() == [("amps", 32.0)]
    assert box.amps == 32
    assert problem(house) is None


async def test_lead_95_the_next_charge_does_not_take_our_current_for_the_owners(
    house: House, box: Wallbox
) -> None:
    """A new charge at once, again at 10 A, ends with the owner's 32 A as well."""
    await pull_out(house, box)
    box.plugged = True
    house.report()
    house.hub.cars["car"].read()  # so that "now" is not refused
    await choose(house, "now")
    await house.minutes(3)
    assert box.on
    assert box.amps == 10
    house.calls.clear()
    await choose(house, "off")
    await house.minutes(3)
    assert box.said() == [("off", None), ("amps", 32.0)]
    assert box.amps == 32


async def test_lead_95_a_current_the_owner_chose_since_then_stays(
    house: House, box: Wallbox
) -> None:
    """Control: the owner set 20 A while the cable was out, and keeps it."""
    await pull_out(house, box)
    house.hass.states.async_set(AMPS, "20", RANGE)
    await house.tick()
    house.hass.states.async_set(AMPS, "10", RANGE)  # by hand too, so not ours now
    box.plugged = True
    await house.minutes(5)
    assert box.said() == []
    assert box.amps == 10


async def test_lead_95_nothing_is_sent_while_somebody_else_charges(
    house: House, box: Wallbox
) -> None:
    """A charge that the owner starts is left alone. The current goes back after it."""
    await pull_out(house, box)
    await house.call("input_boolean.turn_on", SWITCH)
    house.calls.clear()
    box.plugged = True
    await house.minutes(5)
    assert box.kw() > 2
    assert box.said() == []
    assert problem(house) is None
    await house.call("input_boolean.turn_off", SWITCH)
    house.calls.clear()
    await house.minutes(3)
    assert box.said() == [("amps", 32.0)]


async def test_lead_95_nothing_is_sent_away_from_home(
    house: House, box: Wallbox
) -> None:
    """Plugged in somewhere else, the car gets no order. Back at home it does."""
    await pull_out(house, box)
    box.place, box.plugged = "not_home", True
    await house.minutes(5)
    assert box.said() == []
    box.place = "home"
    await house.minutes(5)
    assert box.said() == [("amps", 32.0)]


async def test_lead_95_the_owner_reads_it_when_hecs_goes_first(
    house: House, box: Wallbox
) -> None:
    """Disabled while the cable is out, HECS names the value it could not put back."""
    await pull_out(house, box)
    await enable(house, False)
    assert box.said() == []
    assert owed(house) == [not_put_back("the charger current of Test car (32 A)")]


async def test_lead_95_the_owner_reads_it_when_the_charger_is_replaced(
    house: House, box: Wallbox
) -> None:
    """With another charger chosen, nothing is sent, and the owner is told."""
    await pull_out(house, box)
    assert house.entry
    sub = house.entry.subentries["car"]
    other = {**sub.data, "current": "input_number.other_amps"}
    house.hass.states.async_set("input_number.other_amps", "10", RANGE)
    house.hass.config_entries.async_update_subentry(house.entry, sub, data=other)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    box.plugged = True
    await house.minutes(5)
    assert box.said() == []
    assert "charging current is set as you want it" in notes(house.hass)["hecs_left_on"]


# ---------------------------------------------------------------------- lead-96


async def refused(house: House, box: Any) -> None:
    """The slowed charge was stopped, and the first write of the 32 A failed."""
    await slow_night(house, box)
    Setting(house).refusals = 1
    await choose(house, "off")
    await house.tick(3)
    assert box.said() == [("off", None), ("amps", 32.0)]
    assert box.amps == 10
    house.calls.clear()


@pytest.mark.parametrize("watch", [False, True])
async def test_lead_96_the_owners_current_is_put_back_after_a_restart(
    house: House, box: Wallbox, watch: bool
) -> None:
    """What HECS owes the charger survives a restart, also one into Watch only."""
    await refused(house, box)
    await stop(house)
    assert house.entry
    house.hass.config_entries.async_update_entry(
        house.entry, options={**house.entry.options, "watch_only": watch}
    )
    await start_again(house)
    await house.minutes(5)
    assert house.hub.watch_only is watch
    assert box.said() == [("amps", 32.0)]
    assert box.amps == 32


async def test_lead_96_the_owners_current_is_put_back_after_a_plugless_restart(
    house: House, box: Wallbox
) -> None:
    """A restart while the cable is out changes nothing about what is owed."""
    await pull_out(house, box)
    await stop(house)
    await start_again(house)
    await house.minutes(2)
    assert box.said() == []
    box.plugged = True
    await house.minutes(5)
    assert box.said() == [("amps", 32.0)]


async def test_lead_96_the_owners_current_is_put_back_once_hecs_is_enabled_again(
    house: House, box: Wallbox
) -> None:
    """Disabled while the cable was out, HECS still knows the 32 A afterwards."""
    await pull_out(house, box)
    await enable(house, False)
    assert box.said() == []
    house.report()
    await enable(house, True)
    box.plugged = True
    await house.minutes(5)
    assert box.said() == [("amps", 32.0)]


async def test_lead_96_a_charge_that_ended_during_the_restart(
    house: House, lasting: whole_restart.Wallbox
) -> None:
    """The slowed charge ends while Home Assistant is away: 32 A goes back all the same.

    The car is full before HECS is there again, so nobody stops anything. While the
    switch is still on from our start, the car may go on by itself, so 32 A waits.
    """
    await slow_night(house, lasting)
    lasting.full_at = lasting.soc
    await whole_restart.restart(house, lasting)
    await house.minutes(3)
    assert lasting.on
    assert lasting.kw() == 0
    assert lasting.said() == []
    await house.call("input_boolean.turn_off", SWITCH)
    house.calls.clear()
    await house.minutes(5)
    assert lasting.said() == [("amps", 32.0)]
    assert lasting.amps == 32


@pytest.mark.parametrize("case", ["owner_changed_it", "other_charger", "never_ours"])
async def test_lead_96_a_restart_writes_no_current_that_is_not_owed(
    house: House, box: Wallbox, case: str
) -> None:
    """Control: nothing is sent for another value, another charger or another charge."""
    if case == "never_ours":
        house.hass.states.async_set(AMPS, "10", RANGE)
        await begin(house, "2026-06-10T20:00")
        await house.call("input_boolean.turn_on", SWITCH)
        await house.minutes(3)
        assert box.kw() > 2
        house.calls.clear()
    else:
        await refused(house, box)
    await stop(house)
    if case == "owner_changed_it":
        house.hass.states.async_set(AMPS, "20", RANGE)
    if case == "other_charger":
        house.hass.states.async_set("input_number.other_amps", "10", RANGE)
        edit(house, "car", current="input_number.other_amps")
    await start_again(house)
    await house.minutes(5)
    assert box.said() == []


def test_lead_96_an_older_saved_state_still_loads(hass: HomeAssistant) -> None:
    """A state saved before this field existed loads, and nothing is owed."""
    hass.states.async_set(AMPS, "10", RANGE)
    car = Car(hass, "car", CAR)
    car.restore({"ours": False, "applied_amps": 10.0, "original_amps": 32.0})
    assert car.original_amps is None


# ---------------------------------------------------------------------- lead-98


async def test_lead_98_a_current_below_our_own_lowest_goes_back(
    house: House, box: Wallbox
) -> None:
    """The owner had 5 A. HECS never picks less than 6 A, but gives the 5 A back."""
    house.hass.states.async_set(AMPS, "5", RANGE)
    box.soc = 30
    await begin(house, "2026-06-10T20:00", "now")
    await house.minutes(3)
    assert box.said() == [("amps", 32.0), ("on", None)]
    await choose(house, "off")
    await house.minutes(3)
    assert box.said()[2:] == [("off", None), ("amps", 5.0)]
    assert box.amps == 5
    assert problem(house) is None


# --------------------------------------------------------------------- lead-115


async def test_lead_115_a_refused_higher_current_is_asked_for_ever_less_often(
    house: House, box: Wallbox
) -> None:
    """Five tries a minute apart, then one every ten minutes, and the owner is told.

    By hand: tries at 0, 1, 2, 3 and 4 minutes, then at 14, 24, 34, 44 and 54. That is
    ten in an hour. The car charges on at the 10 A it has.
    """
    await slow_night(house, box)
    setting = Setting(house)
    setting.refusals = 1000
    house.load = 1.0  # room for 5 kW, 21.7 A at 230 V
    await house.minutes(60)
    assert box.said() == [("amps", 21.0)] * 10
    assert box.on
    assert box.amps == 10
    assert problem(house) == BUSY
    setting.refusals = 0
    await house.minutes(10)
    assert box.said() == [("amps", 21.0)] * 11
    assert box.amps == 21
    assert problem(house) is None


async def test_lead_115_a_lower_current_is_never_kept_waiting(
    house: House, box: Wallbox
) -> None:
    """While a higher current is refused, a lower one is sent at once.

    With 4.3 kW in use there is room for 1.7 kW, 7.4 A at 230 V.
    """
    await slow_night(house, box)
    setting = Setting(house)
    setting.refusals = 5
    house.load = 1.0
    await house.minutes(6)
    house.calls.clear()
    house.load = 4.3
    await house.tick()
    assert box.said() == [("amps", 7.0)]
    assert box.amps == 7
    assert box.on


async def test_lead_115_a_refused_lower_current_still_ends_the_charge(
    house: House, box: Wallbox
) -> None:
    """Control: a charge that must slow down but cannot is stopped at once."""
    await slow_night(house, box)
    Setting(house).refusals = 1000
    house.load = 1.0
    await house.minutes(6)
    house.calls.clear()
    house.load = 4.3
    await house.tick()
    assert box.said() == [("amps", 7.0), ("off", None)]
    assert not box.on


# ---------------------------------------------------------------------- lead-78


@pytest.mark.parametrize(
    ("unit", "kw"),
    [
        ("A", None),
        ("kWh", None),
        ("VA", None),
        # Controls: the units of power, and no unit at all, which is W on purpose.
        ("W", 0.012),
        ("kW", 12.0),
        (None, 0.012),
        ("", 0.012),
    ],
)
def test_lead_78_a_value_that_is_no_power_is_unknown(
    hass: HomeAssistant, unit: str | None, kw: float | None
) -> None:
    """12 A is not 12 W. A value that cannot be turned into kW is unknown."""
    attributes = {} if unit is None else {"unit_of_measurement": unit}
    hass.states.async_set(POWER, "12", attributes)
    assert readings.power(hass, [POWER]) == (None if kw is None else pytest.approx(kw))
    hass.states.async_set("sensor.test_second", "5", {"unit_of_measurement": "W"})
    both = readings.power(hass, ["sensor.test_second", POWER])
    assert (both is None) is (kw is None)  # one unknown meter, so no sum
