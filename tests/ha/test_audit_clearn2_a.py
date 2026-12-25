# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: sun that a selling limit holds back, and how long unseen car power is marked."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.second_opinion import build_question

from .common import House, at
from .test_audit_coord_learn import DAY, morning, sun_day
from .test_curtail import LIMIT as CURTAIL
from .test_curtail import limits, prices, sunny
from .test_learning import saved_day

LIMIT = "sensor.test_flexible_export"
KW = {"unit_of_measurement": "kW"}


async def around_noon(house: House, minutes: int, options: dict[str, Any]) -> None:
    """Start just before noon, under a clear sky, and let some minutes pass."""
    house.freezer.move_to(at("2026-06-10T11:59:40"))
    await house.start(options)
    await house.tick(minutes, seconds=60)


def sun_ratio_after(house: House) -> float:
    """What the sun forecast is multiplied by after a day of such noons.

    The forecast says 3 kW in each of ten hours, and was right on the day before.
    """
    hub = house.hub
    noon = int(at("2026-06-10T12:00").timestamp())
    (real,) = [r for r in hub.ledger.between(noon, noon + 3600) if r.complete]
    hub.solar.skill("test").score_day(30.0, 30.0, throttled=False)
    assert hub.solar.skill("test").multiplier == pytest.approx(1.0)
    morning(house, 3.0)
    hub.learn_day(
        DAY, [replace(real, ts=r.ts) if r.pv else r for r in sun_day(3.0, soc=100.0)]
    )
    return hub.solar.skill("test").multiplier


# --------------------------------------------- lead-52: held back to almost nothing


async def test_lead_52_panels_held_to_a_tiny_house_use_are_not_weak_sun(
    house: House,
) -> None:
    """With no selling and a full battery, 0.08 kW is what the house asks for."""
    house.soc, house.battery = 100.0, 0.0
    house.pv = house.load = 0.08
    await around_noon(house, 62, {"export_limit": 0.0})
    # 10 x 0.08 = 0.8 kWh was made and 30 was forecast. The sun could have given it all.
    assert sun_ratio_after(house) == pytest.approx(1.0)
    assert list(house.hub.solar.recent) == []  # and the hours to come are not bent
    assert house.state("binary_sensor", "solar_limited") == "on"


async def test_lead_52_the_same_while_hecs_has_stopped_the_selling(
    hass: HomeAssistant, house: House
) -> None:
    """A tiny house use hides the sun just as well when HECS set the limit to zero."""
    await sunny(hass, house)
    house.load = 0.08

    def panels() -> float:
        state = hass.states.get(CURTAIL)
        stopped = state is not None and float(state.state) == 0
        house.pv = house.load if stopped else 3.0
        return 0.0

    house.extra = panels
    await house.control()
    prices(house, "-0.05")
    await house.minutes(5)
    assert limits(house) == [0.0]  # the one order, and it came from HECS
    assert house.pv == 0.08
    assert house.state("binary_sensor", "solar_limited") == "on"


@pytest.mark.parametrize(
    ("limit", "soc", "pv", "load"),
    [
        pytest.param(5.0, 100.0, 0.08, 0.08, id="may-sell-more"),
        pytest.param(0.0, 50.0, 0.08, 0.08, id="battery-has-room"),
        pytest.param(0.0, 100.0, 0.08, 0.5, id="house-wants-more"),
        pytest.param(0.0, 100.0, 0.04, 0.08, id="half-of-a-tiny-use"),
        pytest.param(0.0, 100.0, 0.0, 0.08, id="dark"),
    ],
)
async def test_lead_52_control_little_power_from_free_panels_is_little_sun(
    house: House, limit: float, soc: float, pv: float, load: float
) -> None:
    """Panels that could sell, charge or feed the house are not held back."""
    house.soc, house.battery, house.pv, house.load = soc, 0.0, pv, load
    await around_noon(house, 5, {"export_limit": limit})
    assert house.state("binary_sensor", "solar_limited") == "off"
    assert {made for _, made, _ in house.hub.solar.recent} == {pv}


# ------------------------------------------- lead-67: a selling limit nobody can read


async def test_lead_67_sun_under_a_limit_nobody_can_read_is_not_weak_sun(
    hass: HomeAssistant, house: House
) -> None:
    """The real limit is 1.5 kW, its sensor is gone, and the battery is full."""
    hass.states.async_set(LIMIT, "unavailable")
    house.soc, house.battery = 100.0, 0.0
    house.pv, house.load = 2.0, 0.5  # 1.5 kW goes out. The sun would give 3 kW.
    await around_noon(house, 62, {"export_limit_entity": LIMIT})
    # 10 x 2 = 20 kWh of the 30 in the forecast is only a minimum.
    assert sun_ratio_after(house) == pytest.approx(1.0)
    assert list(house.hub.solar.recent) == []


@pytest.mark.parametrize(
    ("state", "unit", "options", "soc", "load", "held"),
    [
        pytest.param("unavailable", KW, {}, 100.0, 0.5, "on", id="unavailable"),
        pytest.param(
            "50", {"unit_of_measurement": "%"}, {}, 100.0, 0.5, "on", id="percent"
        ),
        pytest.param("1.5", KW, {}, 100.0, 0.5, "on", id="control-at-the-limit"),
        pytest.param("5", KW, {}, 100.0, 0.5, "off", id="control-under-the-limit"),
        pytest.param(
            "unavailable",
            KW,
            {"export_limit": 5.0},
            100.0,
            0.5,
            "off",
            id="control-the-number-counts",
        ),
        pytest.param(
            "unavailable", KW, {}, 50.0, 0.5, "off", id="control-battery-has-room"
        ),
        pytest.param(
            "unavailable", KW, {}, 100.0, 3.0, "off", id="control-house-buys-power"
        ),
    ],
)
async def test_lead_67_an_unreadable_limit_is_not_no_limit(
    hass: HomeAssistant,
    house: House,
    state: str,
    unit: dict[str, str],
    options: dict[str, float],
    soc: float,
    load: float,
    held: str,
) -> None:
    """Sun that has nowhere certain to go may be held back. Sun that is used is not."""
    hass.states.async_set(LIMIT, state, unit)
    house.soc, house.battery, house.pv, house.load = soc, 0.0, 2.0, load
    await around_noon(house, 5, {"export_limit_entity": LIMIT, **options})
    assert house.state("binary_sensor", "solar_limited") == held
    seen = {made for _, made, _ in house.hub.solar.recent}
    assert seen == (set() if held == "on" else {2.0})


# ------------------------------------- lead-110: a week of hours with unseen car power


async def test_lead_110_unseen_car_power_is_remembered_as_long_as_the_ai_is_told(
    house: House,
) -> None:
    """The AI hears about seven days, so the marks of all seven must still be there."""
    house.freezer.move_to(at("2026-06-10T20:58:10"))
    await house.start()
    hub = house.hub
    marked = {}
    for back in range(1, 10):
        rows = saved_day(date(2026, 6, 10) - timedelta(days=back), load=0.5)
        if back != 3:  # Sunday 7 June had no car at all
            # The first hour of the day is the oldest one that is told.
            rows[0].load = 7.86
            hub.unclear_s[rows[0].ts] = 3600.0
            marked[back] = rows[0].ts
        hub.ledger.rows |= {r.ts: r for r in rows}
    hub.ledger.rows = dict(sorted(hub.ledger.rows.items()))
    await house.minutes(4)  # the hour from 20:00 closes, and old marks are cleared
    days = [
        line.split(", house ")
        for line in build_question(hub).splitlines()
        if "day: solar " in line
    ]
    # By hand: 24 x 0.5 = 12 kWh on Sunday. On the others nobody can say.
    assert [(day.split(":")[0], use) for day, use in days] == [
        ("Wednesday", "use not known"),
        ("Thursday", "use not known"),
        ("Friday", "use not known"),
        ("Saturday", "use not known"),
        ("Sunday", "12.0 kWh"),
        ("Monday", "use not known"),
        ("Tuesday", "use not known"),
    ]
    # Older marks still go, so the list stays short.
    assert marked[9] not in hub.unclear_s
