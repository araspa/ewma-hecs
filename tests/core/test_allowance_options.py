# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Reading a daily limit from the saved plan."""

import pytest

from custom_components.hecs.prices import build_windows

ITEM = {"name": "free", "rate": 0.0, "start": "11:00", "end": "14:00"}


def test_limit_and_after_price_are_read():
    (window,) = build_windows([{**ITEM, "limit": 24, "after": 0.1}], "import")
    assert (window.limit, window.after) == (24.0, 0.1)


@pytest.mark.parametrize(
    "bad", [None, 0, -1, 1001, "24", True, float("inf"), float("nan")]
)
def test_a_damaged_limit_is_no_limit(bad):
    (window,) = build_windows([{**ITEM, "limit": bad, "after": 0.1}], "import")
    assert (window.limit, window.after) == (None, None)


def test_selling_periods_have_no_limit():
    item = {**ITEM, "direction": "export", "limit": 5}
    assert build_windows([item], "export")[0].limit is None
