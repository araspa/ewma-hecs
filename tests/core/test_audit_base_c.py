# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: the guide for a home that keeps its own automations."""

from __future__ import annotations

from pathlib import Path

DOCS = Path(__file__).parents[2] / "docs"
HEADING = "## A home that keeps its own automations"


def _section(name: str, heading: str) -> str:
    """The text below a heading, on one line, up to the next heading."""
    text = (DOCS / name).read_text(encoding="utf-8")
    body = text.partition(f"\n{heading}\n")[2].partition("\n#")[0]
    return " ".join(body.split())


def test_lead_118_the_guide_tells_how_to_name_what_hecs_only_watches() -> None:
    """An owner who keeps other automations can read how HECS shows and never switches.

    What the guide says here is proven in tests/ha/test_audit_base_a.py and
    tests/ha/test_audit_base_c.py.
    """
    told = _section("loads.md", HEADING)
    missing = [
        words
        for words in (
            "**Watch only**",
            "**Control**",
            "leave **What to switch** empty",
            "**Power sensor**",
            "**Charging power**",
            "**Plugged in**",
            "**Where the car is**",
            "Leave **Charging switch**, both lists of actions and both timer fields",
            "never switches them",
            "leaves what they use out of [**Always-on use**]",
            "expected use of the house",
            "raises **Always-on use**",
        )
        if words not in told
    ]
    assert missing == []


def test_lead_118_watch_only_leads_to_that_guide() -> None:
    """Who reads about Watch only finds the way to the section."""
    told = _section("how-it-learns.md", "### Watch only (monitoring mode)")
    assert "(loads.md#a-home-that-keeps-its-own-automations)" in told
