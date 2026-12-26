# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: the guide on the maths and physics gives figures that the code gives."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from math import sqrt
from pathlib import Path

import pytest

from custom_components.hecs.const import (
    DEMAND_KEEP_UNDER,
    HORIZON_HOURS,
    PLAN_EVERY_S,
    SLOT_MINUTES,
)
from custom_components.hecs.core import ev
from custom_components.hecs.core.baseload import NIGHT_HOURS, YEAR_KWH_PER_W
from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ewma import Ewma
from custom_components.hecs.core.hindsight import Hindsight
from custom_components.hecs.core.ledger import MAX_GAP_S
from custom_components.hecs.core.load import COOL_FROM_C, HEAT_FROM_C, LoadModel
from custom_components.hecs.core.planner import (
    HURDLE,
    LEVELS,
    Limits,
    Slot,
    plan_battery,
    three_days,
)
from custom_components.hecs.core.solar import panel_power
from custom_components.hecs.core.thermal import Thermal, _factor

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "maths-and-physics.md"


def _parts(text: str) -> dict[str, str]:
    """The parts of a page by heading, each on one line."""
    pieces = re.split(r"^## (.+)$", text, flags=re.M)
    return {
        name: " ".join(body.split())
        for name, body in zip(pieces[1::2], pieces[2::2], strict=True)
    }


def _guide() -> dict[str, str]:
    assert GUIDE.is_file(), "no guide explains the maths and the physics"
    return _parts(GUIDE.read_text(encoding="utf-8"))


def _bought(later: float) -> float:
    """KWh bought for a 10 kWh battery at 10 cents, for use at this later price."""
    start = datetime(2026, 6, 1, tzinfo=UTC)
    slots = [
        Slot(
            start + timedelta(minutes=30 * i),
            0.5,
            pv=0.0,
            load=0.0 if i < 8 else 1.0,
            buy=0.1 if i < 8 else later,
            sell=0.0,
        )
        for i in range(12)
    ]
    spec = BatterySpec(10.0, 5.0, 5.0, round_trip=0.81)
    plan = plan_battery(slots, 10.0, spec, Limits(wear=0.05))
    return sum(s.grid_in for s in plan.slots[:8])


def test_lead_259_the_code_gives_the_figures_of_the_examples() -> None:
    """Each worked example, done by hand, is also what HECS works out."""
    # 700 + (1400 - 700) / 7 = 800 Wh
    hour = Ewma(alpha=1 / 7, value=0.7, n=20)
    hour.update(1.4)
    assert hour.value == pytest.approx(0.8)
    # 18 kWh / 24 hours = 750 Wh
    assert LoadModel().base(0, rest_day=False) == pytest.approx(0.75)
    # 34 - 24 = 10 degrees too hot, 10 x 0.05 (the start figure) = half a kWh
    assert LoadModel().weather_kw(34) == pytest.approx(0.5)
    assert YEAR_KWH_PER_W * 100 == pytest.approx(876)
    # 0.9 x 0.9 = 0.81, so 2 kWh in is 1.8 stored
    assert BatterySpec(10, 3, 3, round_trip=0.81).one_way * 2 == pytest.approx(1.8)
    car = ev.CarSpec("car", "Car")
    assert car.kw(10) == pytest.approx(2.3)
    assert car.amps(3.0) == 13  # 3000 / 230 = 13.04
    assert ev.energy_needed(60, 40, 85) == pytest.approx(30)  # 27 kWh / 0.9
    assert ev.handover(90, 80, 100) == pytest.approx(0.5)
    # 0.8 x 5 x 0.82 = 3.28 kW, and 25 degrees over 25 C takes a tenth off
    assert panel_power(5, 800, 25, 0) == pytest.approx(2.952)
    house = Thermal(k=0.05, g=0.3)
    assert house.drift(25, 35, 0) == pytest.approx(0.5)
    assert 0.9 < 0.5 * _factor(0.05, 2) < 1  # e^-0.1 leaves 0.95
    # 0.2 x 1.73 = 0.35 either way of 10 kWh, and the middle counts 4 times as much
    poor, middle, good = three_days(0.2, 0.0)
    assert [round(10 * day[1], 1) for day in (poor, middle, good)] == [6.5, 10.0, 13.5]
    assert middle[0] == pytest.approx(4 * poor[0])
    assert middle[0] == pytest.approx(4 * good[0])
    # (500 - 350) / (500 - 300) = 3 / 4
    assert Hindsight("2026-06-01", 350, 300, 500, 0, 0).score == pytest.approx(75)
    # 0.81 x (30 - 5) = 20.25 beats 11, and 0.81 x (18 - 5) = 10.53 does not
    assert _bought(0.30) > 1
    assert _bought(0.18) == pytest.approx(0)


# Heading, then what the part must say, with the figures worked by hand above.
EXAMPLES = (
    ("The average that learns", ("700 Wh", "1400 Wh", "800 Wh", "18 kWh", "750 Wh")),
    ("Power and energy", ("2 kW", "4 kW", "3 kW", "0.15 kWh")),
    ("What your house used", ("leaves 2 kW", "own use is 1 kWh")),
    ("Always-on use", ("100 W is 876 kWh",)),
    # The square root of 12 x 10 is 10.95, and 10 / 12 is 83%.
    ("The battery", ("81%", "1.8 kWh", "1.6 kWh", "about 11 kWh", "83%")),
    ("Charging a car", ("10 A is 2.3 kW", "3 kW is 13 A", "30 kWh", "half")),
    ("Sun", ("800 W/m2", "about 3 kW", "scaled by 0.8")),
    ("Heat", ("adds 1 kWh", "0.5 degrees an hour")),
    # 10 x 30 - 5 x 5 + 100 = 375, and 30 x 5 x 30 = 4500
    ("Money", ("375 cents", "4500 cents")),
    ("The plan", ("about 20 cents", "6.5 kWh", "13.5 kWh", "scores 75")),
)


def test_lead_259_a_guide_explains_the_maths_and_the_physics() -> None:
    """A guide covers every sum with a worked example and what the sum leaves out."""
    parts = _guide()
    assert list(parts) == [name for name, _ in EXAMPLES]
    for name, figures in EXAMPLES:
        assert "**Example.**" in parts[name], name
        assert "**What this leaves out.**" in parts[name], name
        for figure in figures:
            assert figure in parts[name], (name, figure)


def test_lead_259_the_guide_gives_the_limits_that_the_code_uses() -> None:
    """The fixed figures in the guide are the ones in the code."""
    parts = _guide()
    said = (
        ("Power and energy", f"longer than {MAX_GAP_S:.0f} seconds"),
        ("Always-on use", f"from {NIGHT_HOURS[0]} am to {NIGHT_HOURS[-1] + 1} am"),
        ("Charging a car", f"after {ev.START_HOLD_S:.0f} seconds of enough sun"),
        ("Charging a car", f"within {ev.RESTART_WAIT_S / 60:.0f} minutes of a stop"),
        ("Charging a car", f"every {ev.CHANGE_WAIT_S:.0f} seconds"),
        ("Charging a car", f"{ev.STEP_UP} A up or {ev.STEP_DOWN} A down"),
        ("Charging a car", f"{ev.IMPORT_STOP_S / 60:.0f} minutes short of sun"),
        ("Heat", f"above {COOL_FROM_C:.0f} C"),
        ("Heat", f"below {HEAT_FROM_C:.0f} C"),
        ("Money", f"blocks of {SLOT_MINUTES} minutes"),
        ("Money", f"{DEMAND_KEEP_UNDER:.0f} kW unless changed"),
        ("The plan", f"usually {HORIZON_HOURS} hours ahead"),
        ("The plan", f"every {PLAN_EVERY_S // 60} minutes"),
        ("The plan", f"each of {LEVELS + 1} battery levels"),
        ("The plan", f"margin is {HURDLE * 100:.0f} cent"),
    )
    for name, words in said:
        assert words in parts[name], (name, words)
    # The hours of the always-on figure can be changed, so they are not a fixed rule.
    assert "unless you choose other hours" in parts["Always-on use"]
    # Each way of a 90% round trip keeps the square root of it.
    assert BatterySpec(10, 3, 3).one_way == pytest.approx(sqrt(0.9))


def test_lead_259_the_homepage_explains_the_maths_and_the_physics() -> None:
    """The homepage gives the main sums in a part of its own and links to the guide."""
    parts = _parts((ROOT / "README.md").read_text(encoding="utf-8"))
    link = "](docs/maths-and-physics.md)"
    # Control: the homepage has a table of guides.
    assert "](docs/energy-model.md)" in parts["Documentation"]
    assert "The maths and physics" in parts, "the homepage does not explain the maths"
    part = parts["The maths and physics"]
    assert link in part
    assert link in parts["Documentation"]
    assert "](#the-maths-and-physics)" in parts["How HECS works"]
    # The same sums as in the guide, letter for letter.
    guide = " ".join(_guide().values())
    raw = (ROOT / "README.md").read_text(encoding="utf-8")
    own = raw.split("\n## The maths and physics\n")[1]
    sums = [
        line.split("  ")[0]
        for block in re.findall(r"^```\n(.*?)^```$", own, re.M | re.S)
        for line in block.splitlines()
    ]
    assert len(sums) >= 8
    assert [line for line in sums if line not in guide] == []
    # The limits are the ones in the code.
    assert f"above {COOL_FROM_C:.0f} °C outside" in part
    assert f"below {HEAT_FROM_C:.0f} °C outside" in part
    assert f"usually {HORIZON_HOURS} hours ahead" in part
    assert f"every {PLAN_EVERY_S // 60} minutes" in part
    assert "unless you choose other hours" in part
