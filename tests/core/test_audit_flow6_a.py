# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""An ordinary test run does not fail because the shipped prices grew old."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from scripts import build_release
from tests import test_spdx


class Later(date):
    """A calendar on which every shipped price is long out of date."""

    @classmethod
    def today(cls) -> date:
        """A day far past the last day of any price."""
        return date(2999, 7, 1)


def test_lead_246_the_licence_test_does_not_age_with_the_prices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Old prices stop a release, not the test of the licence files."""
    monkeypatch.setattr(build_release, "date", Later)
    # Control: on this day a real release is indeed refused.
    assert build_release.stale_prices(Later.today())
    test_spdx.test_release_includes_licence_attribution_and_policy(
        tmp_path, monkeypatch
    )
