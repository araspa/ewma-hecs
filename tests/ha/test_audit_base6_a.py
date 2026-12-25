# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a load meter that stopped before the run, and small loads out of sight.

The invented home uses 0.85 kW at rest. HECS only watches, so it must send nothing.
"""

from __future__ import annotations

from typing import Any

import pytest

from .common import House, at, part
from .insight_helpers import reload
from .test_audit_base4_a import hours_of
from .test_audit_base_a import (
    CAR,
    CAR_PLUG,
    DAY,
    REST,
    SWITCHED,
    WATER_METER,
    WATER_SWITCH,
    Use,
    begin,
    car,
    minute,
    night,
    until,
)

DRY_METER = "sensor.test_dryer_power"
DRY_SWITCH = "switch.test_dryer"
NIGHT = "2026-06-11"


def small(kw: float, **more: Any) -> Any:
    """A load with its own switch and its own power meter."""
    data = {"name": "Dryer", "kind": "other", "kw": kw, "power": DRY_METER, **more}
    return part("load", "dry", "Dryer", data)


# ------------------------- lead-300: a zero from before the load was switched on


def stuck() -> Use:
    """A heater that runs from 01:58 to 04:10. Its meter stopped at 01:30, at 0 W."""
    heater = Use(WATER_METER, 3.5, 118, 250, silent=True)
    heater.shown = lambda: "0"  # type: ignore[method-assign]
    return heater


def timer() -> str:
    """The owner's own timer: on from 01:58 to 04:10."""
    return "on" if 118 <= minute() < 250 else "off"


@pytest.mark.parametrize("again", [False, True], ids=["one_run", "with_a_restart"])
async def test_lead_300_a_meter_that_stopped_before_the_run_is_no_load_at_rest(
    house: House, again: bool
) -> None:
    """What a meter said before the load was switched on says nothing about its run.

    By hand: 0.85 kW for the house and 3.5 kW for the heater are 4.35 kW, and none of
    the heater is house use. On the first day nobody knows. After it the 3.5 kW of the
    form comes off, as for a load without a meter: 4.35 - 3.5 = 0.85.
    """
    await begin(house, [stuck()], [SWITCHED], {WATER_SWITCH: timer})
    if again:
        await reload(house)
    await until(house, "03:02")
    assert house.hub.data.load_kw == pytest.approx(4.35, abs=0.01)
    assert house.hub.data.base_kw is None
    assert night(house) == {}
    await house.jump(at(f"{NIGHT}T01:55:30"))
    await until(house, "03:02")
    assert house.hub.data.load_kw == pytest.approx(4.35, abs=0.01)
    assert house.hub.data.base_kw == pytest.approx(REST, abs=0.01)
    assert hours_of(house, NIGHT) == pytest.approx({2: REST}, abs=0.002)
    assert house.written() == []


@pytest.mark.parametrize("silent", [False, True], ids=["control_reports", "quiet"])
async def test_lead_300_a_small_load_at_rest_does_not_hide_every_night(
    house: House, silent: bool
) -> None:
    """A quiet meter that speaks again was not broken, so its load rests.

    A dryer of 0.6 kW runs in the day and is switched on at 01:58. The air is dry, so it
    rests all night. By hand: all 0.85 kW is house use. The form would leave 0.25.
    """
    runs = Use(DRY_METER, 0.6, 600, 660, silent=silent)  # 10:00 to 11:00
    await begin(house, [runs], [small(0.6, entity=DRY_SWITCH)], {DRY_SWITCH: timer})
    await until(house, "03:02")
    assert night(house) == ({} if silent else pytest.approx({2: REST}))
    await house.jump(at(f"{DAY}T10:30"))
    await house.jump(at(f"{DAY}T11:30"))
    await house.jump(at(f"{NIGHT}T01:55:30"))
    await until(house, "03:02")
    assert house.hub.data.base_kw == pytest.approx(REST)
    assert hours_of(house, NIGHT) == pytest.approx({2: REST}, abs=0.002)
    assert house.written() == []


async def test_lead_300_a_car_does_not_make_a_load_at_rest_unknown(
    house: House,
) -> None:
    """What the meter of a car shows is not the heater, so the house rules a run out.

    By hand: 0.85 + 3.3 kW of the car is 4.15 kW. Without the car 0.85 is left, which
    is too little for a heater of 3.5 kW.
    """
    rests = Use(WATER_METER, 3.5, 400, 500, silent=True)
    await begin(
        house,
        [rests, car()],
        [SWITCHED, part("car", "car", "Test car", CAR)],
        {WATER_SWITCH: timer, CAR_PLUG: lambda: "on"},
    )
    await until(house, "03:02")
    assert house.hub.data.base_kw == pytest.approx(4.15, abs=0.001)
    assert night(house) == pytest.approx({2: REST}, abs=0.002)
    assert house.written() == []


async def test_lead_300_a_learned_figure_rules_out_that_a_small_load_runs(
    house: House,
) -> None:
    """What runs comes on top of the always-on use, so 0.85 kW holds no 0.6 kW more."""
    rests = Use(DRY_METER, 0.6, 600, 660, silent=True)
    await begin(
        house,
        [rests],
        [small(0.6, entity=DRY_SWITCH)],
        {DRY_SWITCH: lambda: "on" if minute() >= 130 else "off"},  # from 02:10
    )
    nights = house.hub.insight.baseload.nights
    nights.update({at(f"2026-06-0{d}T00:00").date(): 0.85 for d in (7, 8, 9)})
    await until(house, "03:02")
    assert night(house) == pytest.approx({2: REST}, abs=0.002)


# ------------------------- lead-308: what the status says of a load at rest


@pytest.mark.parametrize("silent", [False, True], ids=["control_reports", "quiet"])
async def test_lead_308_a_load_at_rest_is_not_shown_at_full_power(
    house: House, silent: bool
) -> None:
    """The status of a load at rest is the same with a quiet meter as with a fresh one.

    The water is hot and the meter last said 0 W at 01:30. The power limit of the site
    still counts the 3.5 kW of the form.
    """
    rests = Use(WATER_METER, 3.5, 400, 500, silent=silent)
    await begin(house, [rests], [SWITCHED], {WATER_SWITCH: lambda: "on"})
    status = house.state("sensor", "water_load_status")
    assert status == "Watching only: running, 0.0 kW"
    assert house.hub.loads["water"].kw == (3.5 if silent else 0.0)
    assert house.written() == []


async def test_lead_308_control_an_old_reading_of_a_run_shows_the_form(
    house: House,
) -> None:
    """A meter that froze while the heater ran does not say that it rests."""
    runs = Use(WATER_METER, 3.5, 0, 250, silent=True)
    await begin(house, [runs], [SWITCHED], {WATER_SWITCH: lambda: "on"})
    status = house.state("sensor", "water_load_status")
    assert status == "Watching only: running, 3.5 kW"


# ------------------------------ lead-309: a small plug that drops out every night


def always(kw: float, meter: str = DRY_METER, **more: Any) -> Use:
    """A load that runs all the time. Its plug drops out from 01:58 to 05:30."""
    return Use(meter, kw, 0, 1440, **{"lost": (118, 330), **more})


def plug() -> str:
    """The switch of that plug, which drops out with the meter."""
    return "unavailable" if 118 <= minute() < 330 else "on"


@pytest.mark.parametrize(
    ("use", "load", "switch", "expected"),
    [
        # Its switch says on, so the 0.05 kW of the form comes off.
        pytest.param(
            always(0.05), small(0.05, entity=DRY_SWITCH), lambda: "on", 0.85, id="meter"
        ),
        # Nobody reads it, so its 0.05 kW stays in: 0.85 + 0.05.
        pytest.param(
            always(0.05), small(0.05, entity=DRY_SWITCH), plug, 0.90, id="plug"
        ),
        pytest.param(always(0.05), small(0.05), lambda: "on", 0.90, id="watched"),
        # A meter that reports only changes last said 50 W, and that comes off.
        pytest.param(
            always(0.05, lost=(0, 0), silent=True),
            small(0.05),
            lambda: "on",
            0.85,
            id="watched_and_quiet",
        ),
    ],
)
async def test_lead_309_a_small_plug_that_drops_out_does_not_hide_the_house(
    house: House, use: Use, load: Any, switch: Any, expected: float
) -> None:
    """A load of 0.05 kW cannot change the figure much, so its hours count."""
    await begin(house, [use], [load], {DRY_SWITCH: switch})
    await until(house, "03:02")
    assert night(house) == pytest.approx({2: expected}, abs=0.002)
    await house.jump(at(f"{NIGHT}T01:55:30"))
    await until(house, "03:02")
    assert hours_of(house, NIGHT) == pytest.approx({2: expected}, abs=0.002)
    assert house.hub.data.base_kw is not None
    assert house.written() == []


@pytest.mark.parametrize("sizes", [(0.6,), (0.15, 0.15)], ids=["one", "two_together"])
async def test_lead_309_control_a_load_that_matters_still_hides_the_hour(
    house: House, sizes: tuple[float, ...]
) -> None:
    """Loads that make up a fifth of the house or more are not guessed.

    By hand: a fifth of 0.85 kW is 0.17 kW. One load of 0.15 kW is less, two are not.
    """
    meters = (DRY_METER, WATER_METER)
    uses = [always(kw, meter) for kw, meter in zip(sizes, meters, strict=False)]
    parts = [
        part("load", f"l{i}", "Load", {**small(u.kw)["data"], "power": u.meter})
        for i, u in enumerate(uses)
    ]
    await begin(house, uses, parts)
    await until(house, "03:02")
    assert night(house) == {}
