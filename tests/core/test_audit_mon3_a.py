# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: ready-made buyback prices."""

from __future__ import annotations

from datetime import datetime

import pytest

from custom_components.hecs.plans import TEMPLATES
from custom_components.hecs.prices import build_tariff


@pytest.mark.parametrize("key", ["synergy_ev", "synergy_midday", "synergy_a1"])
def test_lead_14_synergy_templates_pay_the_published_buyback(key: str) -> None:
    """A template with checked prices pays what the company publishes for sold solar.

    Synergy's public buyback page: 10 cents a unit from 3pm to 9pm, and 2 cents
    before 3pm or after 9pm, effective 1 July 2025.
    """
    tariff = build_tariff(TEMPLATES[key].options())

    def pays(hour: int, minute: int = 0) -> float:
        return tariff.export_price(datetime(2026, 12, 9, hour, minute))

    # Control: the evening price was right already, to the minute.
    assert [pays(15), pays(20, 59)] == [0.10, 0.10]
    assert [pays(0), pays(12), pays(14, 59), pays(21)] == [0.02] * 4
