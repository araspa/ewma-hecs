# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: always-on use when a watched car or load cannot be read well.

The invented home uses 0.85 kW at rest. Its own automations heat water at 3.5 kW and
charge a car at night. HECS only watches, so it must send nothing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from custom_components.hecs.const import DOMAIN

from .common import House, at, part
from .insight_helpers import reload
from .test_audit_base2_a import BARE, WEEK, kept, off_the_house_meters, old_save
from .test_audit_base_a import (
    CAR,
    CAR_HOME,
    CAR_METER,
    CAR_PLUG,
    CAR_WORD,
    DAY,
    REST,
    SWITCHED,
    WATCHED_CAR,
    WATER,
    WATER_METER,
    WATER_SWITCH,
    WATTS,
    Use,
    begin,
    car,
    minute,
    night,
    until,
    water,
)

GUIDE = Path(__file__).parents[2] / "docs" / "loads.md"
OLD_WEEK = [f"2026-06-0{day}" for day in range(3, 10)]


# ---------------------------------------------- lead-199: faster than the form allows


async def test_lead_199_a_fast_watched_car_is_not_always_on(house: House) -> None:
    """What the meter of a watched car reads comes off, also above the form's limit.

    The form has 1 phase and 32 A, so 32 x 230 x 1.1 is about 8.1 kW at most. The
    control at 3.3 kW is test_lead_116_a_watched_car_that_charges_all_hour.
    """
    await begin(
        house, [Use(CAR_METER, 11.0, 20, 340)], [WATCHED_CAR], {CAR_PLUG: lambda: "on"}
    )
    await until(house, "03:02")
    # By hand: 0.85 kW and the car are in the house, and its meter takes the car off.
    assert night(house) == pytest.approx({2: 0.85}, abs=0.002)
    assert house.written() == []


async def test_lead_199_control_a_reading_from_before_the_car_came_home(
    house: House,
) -> None:
    """The last reading of a charge elsewhere is not taken off the use of this house."""
    put = house.hass.states.async_set
    await begin(
        house,
        [],
        [WATCHED_CAR],
        {
            CAR_PLUG: lambda: "on",
            CAR_HOME: lambda: "home" if minute() >= 150 else "not_home",
        },
    )
    usual = house.report

    def report(seconds: float = 0.0) -> None:
        usual(seconds)
        if not 150 <= minute() < 157:  # the meter is a few minutes behind the tracker
            put(CAR_METER, "3300" if minute() < 150 else "0", WATTS)

    house.report = report  # type: ignore[method-assign]
    await until(house, "03:02")
    # The hour is right or left out. Taking 6 minutes of 0.85 kW off would give 0.765.
    assert night(house).get(2, REST) == pytest.approx(REST, abs=0.002)


# ------------------------------------- lead-200: a switch and a meter that both go away


@pytest.mark.parametrize(
    "power", [WATER_METER, None], ids=["switch_and_meter", "switch_alone"]
)
async def test_lead_200_a_plug_that_drops_out_is_unknown_not_zero(
    house: House, power: str | None
) -> None:
    """An hour in which a running load could not be read says nothing about rest."""
    load = part(
        "load", "water", "Hot water", {**WATER, "entity": WATER_SWITCH, "power": power}
    )
    await begin(
        house,
        [water(lost=(125, 170))],
        [load],
        {WATER_SWITCH: lambda: "unavailable" if 125 <= minute() < 170 else "on"},
    )
    await until(house, "03:02")
    # By hand: 02:05 to 02:50 would add about 0.75 x 3.5 = 2.6 kWh to the 0.85 kWh.
    assert night(house) == {}
    assert house.written() == []


async def test_lead_200_control_a_plug_that_is_gone_all_night(house: House) -> None:
    """A house that uses too little to hold the load is measured as before.

    Half of 3.5 kW is 1.75 kW, and the house uses 0.85 kW.
    """
    await begin(
        house,
        [water(lost=(0, 1440))],
        [SWITCHED],
        {WATER_SWITCH: lambda: "unavailable"},
    )
    await off_the_house_meters(house)
    await until(house, "03:02")
    assert night(house) == pytest.approx({2: 0.85}, abs=0.002)


# --------------------------------------- lead-201: a car without a meter or a clear word


def bare(plug: str) -> Any:
    """A watched car at home without a power meter."""
    data = {k: v for k, v in CAR.items() if k != "power"}
    return part("car", "car", "Test car", {**data, "plugged": plug})


@pytest.mark.parametrize(
    ("plug", "word", "charges"),
    [
        pytest.param(CAR_WORD, "unavailable", True, id="lost"),
        pytest.param(CAR_WORD, "Charging (solar)", True, id="unknown_word"),
        pytest.param(CAR_PLUG, "on", True, id="only_plugged_in"),
        pytest.param(CAR_WORD, "unavailable", False, id="control_lost_at_rest"),
        pytest.param(CAR_PLUG, "on", False, id="control_plugged_in_at_rest"),
    ],
)
async def test_lead_201_a_charge_nobody_reports_is_unknown_not_zero(
    house: House, plug: str, word: str, charges: bool
) -> None:
    """Without a meter or a clear word, only a house at rest shows that no car charges.

    A charge takes at least 6 A x 230 V = 1.38 kW. The house at rest uses 0.85 kW.
    """
    await begin(house, [car()], [bare(plug)], {plug: lambda: word})
    if not charges:
        await off_the_house_meters(house)
    await until(house, "03:02")
    # By hand: with the car left in, the hour would be 0.85 + 3.3 = 4.15 kW.
    assert night(house) == ({} if charges else {2: 0.85})


@pytest.mark.parametrize(
    ("plug", "word", "expected"),
    [
        pytest.param(CAR_WORD, "charging", {}, id="charging"),
        pytest.param(CAR_WORD, "connected", {2: 4.15}, id="control_connected"),
        pytest.param(CAR_PLUG, "off", {2: 4.15}, id="control_not_plugged_in"),
    ],
)
async def test_lead_201_a_status_that_is_reported_only_once(
    house: House, plug: str, word: str, expected: dict[int, float]
) -> None:
    """A status that never repeats itself still says whether the car charges.

    In the controls the 3.3 kW are of something that HECS was not told about.
    """
    house.freezer.move_to(at(f"{DAY}T00:20"))
    house.hass.states.async_set(plug, word)
    await begin(house, [car()], [bare(plug)])
    await until(house, "03:02")
    assert night(house) == expected


# ------------------------------------------------ lead-202: old nights of such a load


async def updated(house: House, storage: dict[str, Any], use: Use, switch: str) -> None:
    """The home a minute before 02:00, with the nights that 2.1.10 kept."""
    await begin(house, [use], [SWITCHED], {WATER_SWITCH: lambda: switch})
    entry = house.entry
    assert entry is not None
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    storage[f"{DOMAIN}.{entry.entry_id}"]["data"].update(old_save(*WEEK))
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize("restart", [False, True], ids=["at_once", "after_a_restart"])
async def test_lead_202_old_nights_of_a_load_that_runs_elsewhere_go(
    house: House, hass_storage: dict[str, Any], restart: bool
) -> None:
    """Old nights go once HECS sees a load run while its switch says off.

    2.1.10 counted that as always on. The run starts at 02:30, after the update and,
    in one case, after one more restart.
    """
    await updated(house, hass_storage, Use(WATER_METER, 3.5, 150, 250), "off")
    if restart:
        await reload(house)
    assert [str(day) for day in kept(house)] == OLD_WEEK  # nothing is known yet
    await until(house, "03:02")
    assert kept(house) == {}
    assert house.state("sensor", "always_on") == "unknown"

    # A night learned since then is good. It stays, also over a restart.
    house.hub.insight.baseload.nights[DAY] = 0.85
    await reload(house)
    await until(house, "03:32")
    assert kept(house) == {DAY: 0.85}


async def test_lead_202_control_a_load_that_its_switch_runs_keeps_them(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """2.1.10 took such a load off by itself, so its nights are good."""
    await updated(house, hass_storage, water(), "on")
    await until(house, "03:02")
    assert [str(day) for day in kept(house)] == OLD_WEEK


# ------------------------------------------------------------- lead-218: the guide


async def test_lead_218_the_guide_is_right_about_a_car_with_only_a_meter(
    house: House,
) -> None:
    """The guide says what HECS does with a car that has a power meter and no more."""
    only = {k: BARE[k] for k in ("name", "power")}
    await begin(house, [car()], [part("car", "car", "Test car", only)])
    await until(house, "03:02")
    start = int(at(f"{DAY}T02:00").timestamp())
    (row,) = house.hub.ledger.between(start, start + 3600)
    # By hand: 0.85 kWh of house and 3.3 kWh of car, all learned as house use.
    assert row.base_load == pytest.approx(4.15, abs=0.01)
    assert row.complete
    assert house.hub.use_known(row)
    text = " ".join(GUIDE.read_text(encoding="utf-8").split())
    assert "learns nothing from the hours in which the car charges" not in text
    assert (
        "Without **Plugged in** and **Where the car is**, HECS takes it that the car "
        "charges at home."
    ) in text
