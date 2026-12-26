# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Ready-made plans follow the home's time zone, under its old name too."""

from __future__ import annotations

import pytest

from custom_components.hecs.plans import company_plans

SYNERGY = ["Synergy EV Add-On", "Synergy Midday Saver", "Synergy Home Plan (A1)"]


@pytest.mark.parametrize(
    ("zone", "names"),
    [
        pytest.param("Australia/West", SYNERGY, id="old_name"),
        pytest.param("Australia/Perth", SYNERGY, id="control_new_name"),
        # Far from the Synergy network, so nothing is compared there.
        pytest.param("Australia/Eucla", [], id="control_eucla"),
    ],
)
def test_request_zone_synergy_plans_are_compared_under_the_old_name(
    zone: str, names: list[str]
) -> None:
    """A home on Perth time is compared on Synergy plans whatever its zone is called."""
    assert [plan["plan_name"] for plan in company_plans(zone, set())] == names
