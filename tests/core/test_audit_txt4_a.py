# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: hand changes to a held limit, the lost sun choice and a skipped page."""

from __future__ import annotations

import json
from pathlib import Path

from custom_components.hecs.core.curtail import FAILED, Curtail

ROOT = Path(__file__).resolve().parents[2]


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _held() -> Curtail:
    """HECS holds an export limit of 10 at 0: the meter shows no selling."""
    held = Curtail()
    for ts, current in ((0, 10.0), (60, 10.0), (70, 0.0), (80, 0.0), (90, 0.0)):
        held.decide(ts, enabled=True, sell=-0.1, grid_out=0.0, current=current)
    assert held.state == "on"
    return held


def _writes(held: Curtail, value: float) -> list[float]:
    """The owner leaves the limit at this value for ten minutes."""
    made = []
    for ts in range(200, 800, 10):
        write = held.decide(
            ts, enabled=True, sell=-0.1, grid_out=0.0, current=float(value)
        )
        if write:
            made.append(write.value)
    return made


def test_lead_266_the_guide_gives_both_exceptions_to_a_hand_change() -> None:
    """Setting your old value back by hand is written over, and the guide says so."""
    held = _held()
    # Three more zeros, then the owner's 10 is written and HECS gives up.
    assert _writes(held, 10) == [0.0, 0.0, 0.0, 10.0]
    assert held.state == FAILED
    # Control: any other value above 5 % of 10 is never written over.
    assert _writes(_held(), 5) == []

    part = _read("docs/safety.md").split("## Negative prices")[1].split("\n## ")[0]
    part = " ".join(part.split())
    assert "one exception" not in part
    assert "old value" in part
    assert "up to three times" in part


def test_lead_279_the_lost_sun_choice_names_both_causes() -> None:
    """The choice for the lost sun message names a limit and a stop of selling."""
    strings = json.loads(_read("custom_components/hecs/translations/en.json"))
    choice = strings["selector"]["alerts"]["options"]["sun_lost"]
    assert "limited" in choice
    assert "stopped" in choice


def test_lead_280_a_skipped_page_keeps_both_switches_on_or_off() -> None:
    """Skip keeps the two switches as they stand, not only when they are on."""
    page = _read("docs/wizard.md").split("| **Stop selling when the price")[1]
    row = next(r for r in page.splitlines() if r.startswith("| **Skip for now**"))
    assert "**Watch only**" in row  # control: the right row
    assert "if you turned them on" not in row
    assert "on or off" in row
