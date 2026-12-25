# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS still owes a charger: a deadline, a stop, a note to its owner."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import Context
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockUser

from custom_components.hecs.coordinator import HecsCoordinator

from .common import FLAT, House, at, part
from .insight_helpers import notes
from .test_audit_clife2_b import breakable, charging_car
from .test_audit_clife3_b import drop_car
from .test_audit_clife_a import OTHER_TANK, edit
from .test_audit_coord_life import OFF, ON, start_again, stop
from .test_audit_ctl_b import change, delete
from .test_audit_ev2_b import Slow
from .test_audit_ev3_b import pull_out
from .test_audit_ev4_a import car_is_full, reload, show, sleepy
from .test_audit_ev_b import Wallbox
from .test_cars import AMPS, CAR, LEVEL, PLUG, POWER, SWITCH, Charger, choose
from .test_load_boost import TANK, setting, sunny, writes
from .test_morning_transfer import setup_hub

EVERYTHING = (PLUG, POWER, AMPS)
LEFT_ON = "hecs_left_on"


def left(name: str) -> str:
    """The whole text the owner reads about something HECS left behind."""
    return (
        f"You deleted or changed {name} in HECS, but HECS could not undo what it had "
        "started there. Please check that it is off, and that its temperature or "
        "charging current is set as you want it."
    )


def sure_sun(monkeypatch: pytest.MonkeyPatch) -> None:
    """A day whose sun is sure to fill the battery."""

    def forecast(_hub: HecsCoordinator) -> dict[int, float]:
        start = int(dt_util.now().timestamp()) // 1800 * 1800
        return {
            ts: 2.5
            if 6 <= dt_util.as_local(dt_util.utc_from_timestamp(ts)).hour < 17
            else 0.0
            for ts in range(start, start + 48 * 3600, 1800)
        }

    monkeypatch.setattr(HecsCoordinator, "solar_slots", forecast)
    monkeypatch.setattr(HecsCoordinator, "expected_load", lambda _hub, _when: 0.5)


@pytest.fixture
async def night(house: House, monkeypatch: pytest.MonkeyPatch) -> Wallbox:
    """A parked car at 04:53. The coming day fills the home battery."""
    house.freezer.move_to(at("2026-06-10T04:53"))
    house.soc = 85
    charger = Wallbox(house)
    await charger.add()
    sure_sun(monkeypatch)
    return charger


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


# ------------------------------------------------------------------ lead-277


@pytest.mark.parametrize("late", [(), (POWER,), (LEVEL,), (AMPS,)])
async def test_lead_277_a_late_reading_does_not_lose_the_deadline(
    house: House, night: Wallbox, late: tuple[str, ...]
) -> None:
    """A top-up from the battery still ends at 05:00 when a reading comes back late.

    The charger is away for one update at 04:58:30. At 04:59:00 its plug is back and
    one other reading is not. The control case has every reading back at once.
    """
    await setup_hub(house)
    await house.minutes(3)
    assert night.on
    assert house.hub._morning_active == "car"
    house.calls.clear()
    night.missing = EVERYTHING
    await house.tick()
    night.missing = late
    await house.tick()
    night.missing = ()
    await house.minutes(1)
    assert dt_util.now().hour == 5
    assert not night.on
    assert night.said() == [("off", None)]
    assert house.hub._morning_active is None


async def test_lead_277_control_a_pulled_cable_ends_the_top_up(
    house: House, night: Wallbox
) -> None:
    """A plug that is known to be out is no short break: the top-up is over."""
    await setup_hub(house)
    await house.minutes(3)
    house.calls.clear()
    night.missing = (POWER,)
    night.plugged = False
    await house.tick()
    night.missing = ()
    await house.tick()
    assert house.hub._morning_active is None
    assert night.said()[0] == ("off", None)
    assert not night.on


# ------------------------------------------------------------------ lead-272


async def refused_stop(house: House) -> tuple[Charger, list[bool]]:
    """HECS charges the car, the owner picks Off, and the charger does not answer."""
    charger = await charging_car(house)
    down = breakable(house)
    await choose(house, "off")
    await house.tick()
    assert charger.said() == [("off", None)]
    assert charger.on
    house.calls.clear()
    return charger, down


async def leave_charger(house: House, how: str) -> None:
    """The owner deletes the car, or gives it another charger."""
    if how == "deleted":
        await delete(house, "car")
    else:
        await change(house, "car", switch="switch.another_charger")


@pytest.mark.parametrize("how", ["deleted", "another_switch"])
async def test_lead_272_a_stop_still_owed_is_asked_for_before_hecs_lets_go(
    house: House, how: str
) -> None:
    """The charger answers again as the car is deleted, so HECS stops its charge."""
    charger, down = await refused_stop(house)
    down.clear()
    await leave_charger(house, how)
    await house.minutes(5)
    assert charger.said() == [("off", None)]
    assert not charger.on
    assert LEFT_ON not in notes(house.hass)


@pytest.mark.parametrize("how", ["deleted", "another_switch"])
async def test_lead_272_a_charge_that_cannot_be_stopped_is_told(
    house: House, how: str
) -> None:
    """The charger still does not answer: one last try, and the owner reads it."""
    charger, _ = await refused_stop(house)
    await leave_charger(house, how)
    await house.minutes(5)
    assert charger.said() == [("off", None)]
    assert charger.on
    assert notes(house.hass)[LEFT_ON] == left("Test car")


async def test_lead_272_control_a_new_charge_of_a_person_goes_on(
    house: House, hass_admin_user: MockUser
) -> None:
    """Somebody switched the charger off and on again: that charge is theirs."""
    charger, down = await refused_stop(house)
    down.clear()
    house.freezer.tick(5)
    person = Context(user_id=hass_admin_user.id)
    for name in (OFF, ON):
        domain, service = name.split(".")
        await house.hass.services.async_call(
            domain, service, {"entity_id": SWITCH}, blocking=True, context=person
        )
    house.calls.clear()
    await delete(house, "car")
    await house.minutes(5)
    assert charger.said() == []
    assert charger.on
    assert LEFT_ON not in notes(house.hass)


async def test_lead_272_control_a_stopped_charge_is_left(house: House) -> None:
    """The charger took the stop, so there is nothing left to send or to tell."""
    charger = await charging_car(house)
    await choose(house, "off")
    await house.minutes(2)
    assert not charger.on
    house.calls.clear()
    await delete(house, "car")
    await house.minutes(5)
    assert charger.said() == []
    assert LEFT_ON not in notes(house.hass)


# ------------------------------------------------------------------ lead-273


async def test_lead_273_a_refused_stop_is_asked_for_again_after_a_reload(
    house: House,
) -> None:
    """A changed setting starts HECS anew while the charger still owes the stop.

    The mode is Off, so nothing else would ever end this charge of HECS.
    """
    charger, down = await refused_stop(house)
    down.clear()
    await reload(house)
    await house.minutes(5)
    assert not charger.on
    assert charger.said()[0] == ("off", None)
    assert [name for name, _ in charger.said()].count("off") == 1


async def test_lead_273_it_asks_no_more_often_than_without_a_reload(
    house: House,
) -> None:
    """The charger never answers. HECS asks twice more, and then says so."""
    charger, _ = await refused_stop(house)
    await reload(house)
    await house.minutes(10)
    assert charger.said() == [("off", None)] * 2
    assert charger.on
    assert house.hub.cars["car"].problem


@pytest.mark.parametrize("case", ["person", "restart", "late", "old_data", "bad_data"])
async def test_lead_273_control_another_charge_is_left_alone(
    house: House, hass_storage: dict[str, Any], case: str
) -> None:
    """HECS stops nothing that it can not tell to be its own charge.

    A person used the switch, or every time of change is new after a full restart,
    or HECS was away for over an hour, or an older HECS saved nothing about this stop.
    """
    charger, down = await refused_stop(house)
    down.clear()
    await stop(house)
    assert house.entry
    saved = hass_storage[f"hecs.{house.entry.entry_id}"]["data"]["cars"]["car"]
    if case == "person":
        house.freezer.tick(20)
        await house.call(OFF, SWITCH)
        house.freezer.tick(20)
        await house.call(ON, SWITCH)
    elif case == "restart":
        house.freezer.tick(20)
        house.hass.states.async_set(SWITCH, "unavailable")
        house.hass.states.async_set(SWITCH, "on")
    elif case == "old_data":
        saved.pop("stopping", None)
        saved.pop("stop_session", None)
    elif case == "bad_data":
        saved["stopping"] = "many"
    house.calls.clear()
    await start_again(house, "2026-06-10T12:30" if case == "late" else None)
    await house.minutes(5)
    assert charger.said() == []
    assert charger.on


async def test_lead_273_control_watch_only_sends_nothing(house: House) -> None:
    """The owner turns on Watch only while the stop is still owed: no more orders."""
    charger, down = await refused_stop(house)
    down.clear()
    assert house.entry
    house.hass.config_entries.async_update_entry(
        house.entry, options={**house.entry.options, "watch_only": True}
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert house.hub.watch_only
    await house.minutes(5)
    assert charger.said() == []
    assert charger.on


# ------------------------------------------------------------------ lead-278


@pytest.fixture
async def slow(house: House) -> Slow:
    """A charger that can keep a current of its own."""
    charger = Slow(house)
    await charger.add()
    charger.listen()
    return charger


async def capped_top_up(
    house: House, slow: Slow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At 04:20 the home battery tops up the car, and the charger has said its limit.

    HECS asks for 18 A and the charger settles on 10 A. After six minutes HECS writes
    that down as a note to the owner.
    """
    slow.most = 10.0
    house.soc, slow.soc = 85, 50
    sure_sun(monkeypatch)
    house.freezer.move_to(at("2026-06-10T04:10"))
    await house.start(
        {"plan": {**FLAT, "export_rate": 0.0}, "capacity": 30.0},
        [part("car", "car", "Test car", CAR)],
    )
    await house.control()
    await house.call("switch.turn_on", house.entity("switch", "car_morning_solar"))
    await house.minutes(8)
    assert slow.said() == [("amps", 18.0), ("on", None)]
    await house.tick()
    assert house.hub.cars["car"].problem == "The charger does not go above 10 A"
    assert slow.on
    house.calls.clear()


async def test_lead_278_a_note_about_the_charger_does_not_end_its_top_up(
    house: House, slow: Slow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A charger that goes no higher than 10 A charges at 10 A until 05:00.

    HECS may ask for its higher current again every ten minutes: at most four times in
    the forty minutes left. It must not stop and start the car over its own note.
    """
    await capped_top_up(house, slow, monkeypatch)
    await house.minutes(41)
    assert dt_util.now().hour == 4
    assert slow.on
    assert slow.real == 10
    assert (slow.count("on"), slow.count("off")) == (0, 0)
    assert slow.count("amps") <= 4
    house.calls.clear()
    await house.minutes(1)
    assert dt_util.now().hour == 5
    assert not slow.on
    assert slow.said()[0] == ("off", None)


async def test_lead_278_control_a_real_fault_still_ends_the_top_up(
    house: House, slow: Slow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no new forecast for seven hours the home battery is kept, note or not."""
    await capped_top_up(house, slow, monkeypatch)
    house.hub.forecasts.good_at = house.freezer().timestamp() - 7 * 3600
    await house.tick(2)
    assert "forecast" in house.hub.data.problems
    assert not slow.on
    assert slow.said()[0] == ("off", None)


# ------------------------------------------------------------------ lead-276


@pytest.mark.parametrize("change", ["deleted", "another_charger"])
async def test_lead_276_a_lowered_current_is_told_after_the_charge_ended(
    house: House, box: Wallbox, change: str
) -> None:
    """HECS set 10 A, the owner had 32 A, and the car goes while HECS is off.

    The cable was out, so the 32 A could not be put back yet. HECS writes nothing to a
    charger that is no longer in its settings. The owner reads about it once.
    """
    await pull_out(house, box)
    await stop(house)
    if change == "deleted":
        drop_car(house)
    else:
        edit(house, "car", current="input_number.other_amps")
    await start_again(house)
    await house.minutes(3)
    assert box.said() == []
    assert box.amps == 10
    assert notes(house.hass)[LEFT_ON] == left(f"the car at {AMPS}")


@pytest.mark.parametrize("case", ["changed", "same_charger", "kept"])
async def test_lead_276_control_nothing_is_told_without_need(
    house: House, box: Wallbox, case: str
) -> None:
    """The owner chose 16 A, or the charger is still in the settings: no note."""
    await pull_out(house, box)
    await stop(house)
    if case == "changed":
        house.hass.states.async_set(AMPS, "16", {"min": 5, "max": 32, "step": 1})
        drop_car(house)
    elif case == "same_charger":
        edit(house, "car", plugged="binary_sensor.other_plug")
    await start_again(house)
    await house.minutes(3)
    assert box.said() == []
    assert LEFT_ON not in notes(house.hass)


async def test_lead_276_control_the_note_is_not_replaced_by_a_second_one(
    house: House, box: Wallbox
) -> None:
    """Deleted while HECS runs, the car is named by its own name, as before."""
    await pull_out(house, box)
    await delete(house, "car")
    await house.minutes(3)
    assert box.said() == []
    assert notes(house.hass)[LEFT_ON] == left("Test car")


# ------------------------------------------------------------------ lead-274


@pytest.mark.parametrize("how", ["deleted", "another_switch"])
async def test_lead_274_a_switch_left_on_by_hecs_is_told(
    house: House, box: Wallbox, how: str
) -> None:
    """The car stopped at its own 77 %, and the switch HECS turned on is still on."""
    await car_is_full(house, box)
    house.calls.clear()
    await leave_charger(house, how)
    await house.minutes(3)
    assert house.sent(ON) == house.sent(OFF) == []
    assert box.on
    assert notes(house.hass)[LEFT_ON] == left("Test car")


@pytest.mark.parametrize("case", ["by_hand", "same_switch"])
async def test_lead_274_control_another_switch_is_not_told(
    house: House, box: Wallbox, case: str
) -> None:
    """A switch that somebody used since, or that the car keeps, gives no note."""
    await car_is_full(house, box)
    if case == "by_hand":
        await house.call(OFF, SWITCH)
        house.freezer.tick(20)
        await house.call(ON, SWITCH)
        await house.minutes(1)
        house.calls.clear()
        await delete(house, "car")
    else:
        house.calls.clear()
        await change(house, "car", name="Other name")
    await house.minutes(3)
    assert house.sent(OFF) == []
    assert box.on
    assert LEFT_ON not in notes(house.hass)


# ------------------------------------------------------------------ lead-275


@pytest.mark.parametrize("how", ["deleted", "another_tank"])
async def test_lead_275_a_raise_that_shows_after_the_tank_is_gone_is_put_back(
    house: House, how: str
) -> None:
    """HECS asked for 70 degrees, and the tank shows them four minutes too late.

    Its owner had it at 60 and took it out of HECS in between. HECS goes on looking
    for ten minutes, as it does when the tank goes while HECS is off.
    """
    hass = house.hass
    await sunny(hass, house)
    sleepy(hass)
    await house.control()
    await house.minutes(5)
    assert set(writes(house)) == {70}  # asked for again after two minutes
    assert setting(hass) == 60
    house.pv = 0.0
    if how == "deleted":
        await delete(house, "tank")
    else:
        attrs = {"temperature": 60, "min_temp": 40, "max_temp": 80}
        hass.states.async_set(OTHER_TANK, "off", attrs)
        await change(house, "tank", entity=OTHER_TANK)
    await house.minutes(4)
    assert set(writes(house)) == {70}
    house.calls.clear()
    show(hass, 70)
    await house.tick()
    assert house.sent("water_heater.set_temperature") == [
        ("water_heater.set_temperature", {"entity_id": TANK, "temperature": 60})
    ]
    show(hass, 60)
    await house.minutes(10)
    assert LEFT_ON not in notes(hass)


async def test_lead_275_control_a_raise_that_shows_is_put_back_at_once(
    house: House,
) -> None:
    """A tank that shows its 70 degrees gets its 60 back as it is deleted."""
    hass = house.hass
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    await delete(house, "tank")
    assert writes(house) == [70, 60]
    await house.minutes(12)
    assert writes(house) == [70, 60]
    assert LEFT_ON not in notes(hass)
