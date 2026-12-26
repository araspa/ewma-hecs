# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: the privacy and safety guides must say what the program does."""

from __future__ import annotations

import json
from pathlib import Path

from custom_components.hecs.core.battery_control import (
    RENEW_EVERY_S,
    RETRY_EVERY_S,
    BatteryControl,
)
from custom_components.hecs.core.planner import CHARGE

ROOT = Path(__file__).parents[2]
HECS = ROOT / "custom_components/hecs"
STEPS = json.loads((HECS / "translations/en.json").read_text(encoding="utf-8"))[
    "config"
]["step"]


def _between(name: str, start: str, end: str) -> str:
    flat = " ".join((ROOT / name).read_text(encoding="utf-8").split())
    return flat.split(start, 1)[1].split(end, 1)[0]


def test_lead_217_the_night_row_names_the_loads_the_review_sends() -> None:
    """The review sends the energy of switched loads, so the privacy row says so."""
    sent = "loads HECS can switch"
    assert sent in (HECS / "second_opinion.py").read_text(encoding="utf-8")
    night = _between("docs/privacy.md", "| Each night,", "| Each evening,")
    assert "energy bought and sold" in night
    assert sent in night


def test_lead_216_the_guides_say_where_the_built_in_forecast_is_turned_on() -> None:
    """Every guide on the built-in forecast names the switch and its pages."""
    label = STEPS["house"]["data"]["open_meteo"]
    assert label == STEPS["forecast"]["data"]["open_meteo"]
    pages = (STEPS["forecast"]["title"], STEPS["house"]["title"])
    readme = _between("README.md", "### Privacy", "## What it will not do")
    forecasts = _between(
        "docs/forecasts.md", "## The built-in forecast", "## What the plan uses"
    )
    privacy = _between("docs/privacy.md", "**The weather and solar forecast.**", "**AI")
    wizard = _between("docs/wizard.md", "## 11. Your house", "## 12.")
    for text in (readme, forecasts):
        for page in pages:
            assert f"**{page}**" in text, page
    for text in (forecasts, privacy, wizard):
        assert f"**{label}**" in text
    assert "rounded" in privacy


def test_lead_74_the_safety_page_counts_the_tries_hecs_makes() -> None:
    """The guide counts the sends before HECS reports a battery that does nothing."""
    control = BatteryControl()
    sent = 0
    for ts in range(0, 800, 30):
        sent += control.want(ts, CHARGE, 5, 80, permitted=True) is not None
        control.check(ts, 0, 0.5, 40)
        if control.problem:
            break
    assert (sent, RETRY_EVERY_S, RENEW_EVERY_S) == (5, 60, 600)
    believes = _between(
        "docs/safety.md", "It believes the meter, not the order.", "## "
    )
    assert "every ten minutes" in believes
    assert "every minute" in believes
    assert "five tries in all" in believes
