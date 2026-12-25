# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: texts on always-on use, Find my plan, lost sun and Amber prices."""

from __future__ import annotations

import re
from pathlib import Path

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
