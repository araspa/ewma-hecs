# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what two guides say about a lost load and the air conditioning form."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from custom_components.hecs.insight import ELSEWHERE_S

ROOT = Path(__file__).parents[2]
FORM = ROOT / "custom_components" / "hecs" / "translations" / "en.json"


def _guide(name: str) -> str:
    """A guide as one line, wherever its lines break."""
    return " ".join((ROOT / "docs" / name).read_text(encoding="utf-8").split())


def test_lead_287_the_guide_gives_a_load_that_runs_elsewhere_a_week() -> None:
    """The limit of one day is not true for a load that ran while its switch said off."""
    assert ELSEWHERE_S == 7 * 24 * 3600
    told = _guide("how-it-learns.md").partition("### Always-on use")[2]
    told = told.partition("## How it plans")[0]
    day = told.index("for one day at most")
    assert "until a week after the last such run" in told[day:]


def _labels(node: object) -> dict[str, str]:
    """The labels of the four comfort limits, wherever the form keeps them."""
    if not isinstance(node, dict):
        return {}
    if isinstance(node.get("cool_to"), str) and "heat_to" in node:
        return node
    for child in node.values():
        if found := _labels(child):
            return found
    return {}


@pytest.mark.parametrize("field", ["cool_to", "too_hot", "heat_to", "too_cold"])
def test_lead_268_the_guide_names_the_comfort_limits_as_the_form_does(
    field: str,
) -> None:
    """An owner finds each field of the form under its own name in the guide."""
    label = _labels(json.loads(FORM.read_text(encoding="utf-8")))[field]
    assert f"| **{label}** |" in _guide("loads.md")
