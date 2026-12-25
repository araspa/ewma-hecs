# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what the guide says about the use that HECS learns."""

from __future__ import annotations

from .test_audit_base_c import _section


def test_hafo_haro_a2_a_watched_car_is_learned_as_house_use() -> None:
    """The guide says that a car which HECS only watches stays in what it learns.

    tests/ha/test_audit_base3_a.py shows it: 4.15 kWh of house and car are learned.
    """
    told = _section("how-it-learns.md", "## What it learns")
    assert "Car charging, and pool pumps" in told  # the control: this is the section
    assert "A car or a load that HECS only watches stays in too." in told
