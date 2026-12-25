# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: texts on always-on use, Find my plan, lost sun and Amber prices."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import SELF_USE, Limits, Slot, plan_battery

ROOT = Path(__file__).resolve().parents[2]


def _flat(text: str) -> str:
    """Text on one line."""
    return " ".join(text.split())


def _part(name: str, start: str, end: str) -> str:
    """The text of a guide between two marks, on one line."""
    text = (ROOT / name).read_text(encoding="utf-8")
    return _flat(text.split(start, 1)[1].split(end, 1)[0])


def test_lead_292_watched_use_is_taken_off_the_always_on_figure() -> None:
    """The maths guide says that metered watched use is taken off, not skipped."""
    part = _part("docs/maths-and-physics.md", "kWh a year = watts", "## The battery")
    # Control: the part is the one on the always-on figure.
    assert "An hour is skipped" in part
    assert "does not book" not in part
    assert "only watches" in part
    assert "taken off" in part
    assert "power meter" in part


def test_lead_293_setup_step_and_faq_name_regional_western_australia() -> None:
    """Where another company sells the power in WA, the owner types the prices."""
    step = _part("README.md", "3. **Answer the questions.**", "Once setup is complete")
    answer = _part("docs/faq.md", "**Can it find my plan for me?**", "**Can it start")
    for text in (step, answer):
        # Control: both still name the Northern Territory.
        assert re.search(r"Northern Territory|\bNT\b", text)
        assert re.search(r"regional (Western Australia|WA)\b", text)
        assert "another" in text


# No losses, so that every sum below can be done by hand.
STEADY = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=1.0)
NOON = datetime(2026, 7, 1, 11, tzinfo=UTC)


def test_lead_294_the_reason_does_not_blame_a_limit_that_is_not_set() -> None:
    """With no export limit and selling stopped, the reason names the stop.

    6 kWh of sun, 1 kWh for the house and a full battery: 5 kWh are not made.
    """
    slot = Slot(NOON, 1.0, 6.0, 1.0, 0.30, -0.10, stopped=True)
    plan = plan_battery([slot], 100, STEADY, Limits())
    assert plan.action == SELF_USE
    assert plan.slots[0].lost == pytest.approx(5.0)
    assert "export limit" not in plan.reason
    assert "stopped" in plan.reason
    assert "curtail" in plan.reason


def test_lead_294_control_a_real_limit_is_still_covered() -> None:
    """With an export limit of 0 kW the reason still speaks of limited selling."""
    slot = Slot(NOON, 1.0, 6.0, 1.0, 0.30, 0.05)
    plan = plan_battery([slot], 100, STEADY, Limits(export_kw=0.0))
    assert plan.slots[0].lost == pytest.approx(5.0)
    assert "limit" in plan.reason
    assert "curtail" in plan.reason


def test_lead_295_the_amber_guides_follow_the_rules_without_a_price() -> None:
    """No price means no planned hold; a silent sensor or sale price is explained."""
    amber = _part("docs/power-plans.md", "### Amber Electric", "## Demand charges")
    # Control: the part is the Amber list.
    assert "no planned charge from the grid" in amber
    assert "no planned hold" in amber
    assert "only the price to sell" in amber
    assert "Health names the sensor" in amber
    guide = (ROOT / "docs/troubleshooting.md").read_text(encoding="utf-8")
    heads = [line for line in guide.splitlines() if line.startswith("### ")]
    assert any("price is out of date" in head for head in heads)
    assert any("price to sell" in head for head in heads)
    assert any("demand window is on" in head for head in heads)
