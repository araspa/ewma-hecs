# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what the guides say about learning, the plan and loads, beside the code."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from custom_components.hecs.core.battery import Margin
from custom_components.hecs.core.load import LoadModel
from custom_components.hecs.core.loads import SOLAR, LoadController, LoadSpec
from custom_components.hecs.core.planner import Job, Slot, schedule

DOCS = Path(__file__).parents[2] / "docs"


def _missing(name: str, *words: str) -> list[str]:
    """The words that a guide does not say, wherever its lines break."""
    text = " ".join((DOCS / name).read_text(encoding="utf-8").split())
    return [word for word in words if word not in text]


def test_learn_09_the_guide_says_how_slowly_an_odd_first_day_fades() -> None:
    """After a week a fifth of an odd first day is left, so it has not worn off."""
    model = LoadModel()
    for kwh in (3.0, *[0.5] * 7):
        model.learn_day(dict.fromkeys(range(24), kwh), {}, False)
    # By hand: two days take off a fifth, which leaves 1.92 kWh. The next five go 1/4,
    # 1/5, 1/6, 1/7 and 1/7 of the way to 0.5, so 0.367 of the 1.42 above it is left.
    assert model.predict(12, False, None) == pytest.approx(1.022, abs=0.002)
    assert not _missing(
        "how-it-learns.md", "after a week about a fifth of the difference can still"
    )


def test_gapplan_03_a_car_is_booked_at_full_power() -> None:
    """A little sun does not make a dear half hour cheap, and the guide says so."""
    noon = datetime(2026, 6, 10, 2, tzinfo=UTC)
    slots = [
        Slot(noon + timedelta(hours=i / 2), 0.5, 1.0 - i, 0.0, buy, 0.05)
        for i, buy in enumerate((0.45, 0.30))
    ]
    # At 7 kW a half hour takes 3.5 kWh. By hand, with 1 kWh of sun in the first one:
    # (1 x 0.05 + 2.5 x 0.45) / 3.5 is 0.336 a kWh, above the 0.30 of the second.
    booked, _ = schedule([Job("car", 7.0, 1.0)], slots, [1.0, 0.0])
    assert booked[0].slots == {1: 1.0}
    assert not _missing("how-it-learns.md", "A car is booked at full power")


def test_cardsplan_05_the_guide_gives_both_lengths_of_the_plan() -> None:
    """The plan looks 36 hours ahead, or 48 as docs/automations.md says too."""
    assert not _missing("automations.md", "36 hours ahead, sometimes 48")  # control
    assert not _missing("how-it-learns.md", "the next 36 hours, sometimes 48")


def test_gapplan_04_the_margin_shrinks_as_slowly_as_the_guide_says() -> None:
    """The first easy nights after a bad one do not shrink the margin."""
    margin = Margin(10.0)
    margin.night(10.0, 10.0, True, [50.0])  # low on cheap power only
    assert margin.value == pytest.approx(0.5)  # the small surplus it starts with
    margin.night(10.0, 10.0, True)  # low on a plan with one price
    assert margin.value == pytest.approx(1.2)
    steps = [margin.night(60.0, 10.0, True) for _ in range(22)]
    # By hand: the first step comes on night 14, and the next a week later.
    assert [i for i, step in enumerate(steps, 1) if step] == [14, 21]
    assert not _missing(
        "how-it-learns.md",
        "close to its reserve while power was dear",
        "two weeks without growing, at most once a week",
        "On a plan with one price any low level counts",
    )


def test_planner_11_the_learning_guide_tells_three_days_apart_from_the_figure() -> None:
    """tests/core/test_audit_txt2_c.py shows that all three days get more or less sun."""
    assert not _missing(
        "how-it-learns.md",
        "HECS keeps a careful figure between the two",
        "all three get less sun when the careful figure is below where it started",
    )


def _running() -> LoadController:
    """A pump that HECS started on spare sun, two minutes after the sun came."""
    pump = LoadController(LoadSpec("pump", "Pump", 1.0))
    for ts in (0.0, 120.0):
        pump.observe(ts, False)
        order = pump.decide(SOLAR, ts, False, 3.0)
    assert order.on is True
    return pump


def test_lead_138_a_load_that_is_off_after_a_restart_stays_off() -> None:
    """HECS cannot tell a power cut from a person, and the guide says so."""
    pump = _running()
    pump.observe(130.0, True)
    after = LoadController(pump.spec)
    after.load(pump.dump())
    after.observe(5000.0, False)
    assert after.decide(SOLAR, 5000.0, False, 3.0).on is None
    assert after.hands_off
    after.run_for(5000.0, 60)  # Run now
    assert after.decide(SOLAR, 5000.0, False, 3.0).on is True
    assert not _missing(
        "loads.md",
        "off after a restart or a power cut also stays off for the rest of the day",
        "Press **Run now** or **Back to automatic** to let it run again",
    )


@pytest.mark.parametrize("late", [110, 130])
def test_control_05_a_switch_has_two_minutes_to_show_that_it_is_on(late: int) -> None:
    """A slower one passes for a switch that a person used, and the guide says so."""
    pump = _running()
    for ts in range(130, 120 + late, 10):
        pump.observe(ts, False)
    pump.observe(120 + late, True)
    assert pump.ours is (late < 120)
    assert not _missing("loads.md", "show that it is on within two minutes")


def test_gapcoord_07_the_guide_quotes_the_status_of_a_watched_load() -> None:
    """The words in the guide are the words on the sensor."""
    assert not _missing(
        "loads.md",
        "*There is enough spare solar power to run it now*",
        "*Off. No spare sun or cheap power right now*",
    )
    assert _missing("loads.md", "Spare sun can run it for free now")
