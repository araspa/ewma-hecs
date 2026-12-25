# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what the guides promise about restarts, first starts and house use."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.hecs import bootstrap, coordinator
from custom_components.hecs.const import CONF_POWER, KIND_AC
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.insight import Insight

from .common import CHARGING, NORMAL, House
from .test_audit_coord_life import charging, start_again, stop
from .test_audit_cstop_a import ignores
from .test_outside import orders

ROOT = Path(__file__).parents[2]


def _flat(name: str) -> str:
    return " ".join((ROOT / name).read_text(encoding="utf-8").split())


# ==== 1
def test_lead_22_air_conditioning_stays_in_the_always_on_load() -> None:
    """The meter of an air conditioner is not taken out, and the README says so."""
    aircon = SimpleNamespace(data={CONF_POWER: "sensor.aircon"}, kind=KIND_AC)
    assert Insight._load_kw(None, aircon) == 0.0  # type: ignore[arg-type]
    text = _flat("README.md")
    start = text.index("**The always-on load.**")
    assert "Air conditioning" in text[start : text.index("**Sun lost", start)]


