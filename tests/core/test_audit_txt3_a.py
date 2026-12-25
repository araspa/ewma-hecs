# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: which homes Find my plan leaves out, lost sun, and the current review."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEST = re.compile(r"Western Australia|\bWA\b")
NORTH = re.compile(r"Northern Territory|\bNT\b")


def _flat(name: str) -> str:
    """A file of the project on one line."""
    return " ".join((ROOT / name).read_text(encoding="utf-8").split())


def _points(name: str) -> list[str]:
    """The list points of a guide, each on one line."""
    text = (ROOT / name).read_text(encoding="utf-8")
    found = re.findall(r"^(?:-|\d+\.) .*(?:\n +\S.*)*", text, re.M)
    return [" ".join(point.split()) for point in found]


def test_lead_258_only_the_northern_territory_is_left_out() -> None:
    """The homepage does not say that Find my plan has nothing for a home in WA.

    On Perth time it shows the Synergy plans (tests/ha/test_audit_wa_b.py). Only in
    the Northern Territory is there no plan to pick.
    """
    limits = _flat("README.md").split("## What it will not do")[1]
    assert NORTH.search(limits)
    assert not WEST.search(limits)
    # No step or answer puts the two together as places without a plan to pick.
    together = re.compile(r"(?:not|outside) (?:in )?WA (?:or|and)(?: the)? NT")
    for name in ("README.md", "docs/faq.md"):
        assert not together.search(_flat(name)), name


def test_lead_258_the_homepage_says_what_a_home_in_wa_gets() -> None:
    """It names Synergy, how many plans, and that prices can be typed by hand."""
    plans = _flat("custom_components/hecs/plans.py")
    assert plans.count("price_pages=_SYNERGY_PAGES") == 3
    point = " ".join(p for p in _points("README.md") if "Synergy" in p)
    assert WEST.search(point), "the homepage does not name the Synergy plans for WA"
    assert "Find my plan" in point
    assert "three Synergy plans" in point
    assert "type your own prices" in point
    # coordinator.py days_of_use: every hour of one local day.
    assert "from midnight to midnight" in point


def test_lead_260_the_guides_give_both_causes_of_lost_sun() -> None:
    """Sun is lost to a selling limit, and also while HECS stops the selling."""
    points = _points("README.md")
    home = " ".join(p for p in points if p.startswith("- **Sun") and "kWh of sun" in p)
    rows = (ROOT / "docs/wizard.md").read_text(encoding="utf-8").splitlines()
    row = " ".join(r for r in rows if r.startswith("| **Sun will be thrown away**"))
    for text in (home, row):
        assert "limited" in text
        assert "stopped" in text


def test_lead_261_no_old_version_is_called_the_current_review() -> None:
    """The review page calls no version current that is not the version of HECS."""
    manifest = ROOT / "custom_components/hecs/manifest.json"
    version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
    page = _flat("docs/ux-review/progress.md")
    said = re.findall(r"[Cc]urrent [^.]*?(\d+\.\d+\.\d+)", page)
    assert [v for v in said if v != version] == []
