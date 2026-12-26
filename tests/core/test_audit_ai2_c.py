# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit batch ai2_c: the outside temperature kept with each hour."""

import pytest

from custom_components.hecs.core.ledger import Ledger, Snapshot

HOUR = 1_780_272_000  # a whole UTC hour


def feed(ledger: Ledger, temps: dict[int, float | None]) -> None:
    """Add one reading for each minute of the hour, with that outside temperature."""
    for minute, t_out in temps.items():
        ledger.add(
            Snapshot(
                ts=HOUR + 60 * minute,
                pv=0.0,
                load=1.0,
                grid_in=1.0,
                grid_out=0.0,
                t_out=t_out,
            )
        )


@pytest.mark.parametrize(
    ("first", "middle", "last", "mean"),
    [
        # 5 minutes at 30 and 5 at 20: (5 x 30 + 5 x 20) / 10 = 25.
        pytest.param(None, 30.0, 20.0, 25.0, id="unknown_first"),
        # 50 minutes at 30 and 5 at 24: (50 x 30 + 5 x 24) / 55 = 29.4545...
        pytest.param(30.0, None, 24.0, 1620 / 55, id="unknown_in_the_middle"),
        # Control, all known: (50 x 30 + 5 x 24 + 5 x 18) / 60 = 28.5.
        pytest.param(30.0, 24.0, 18.0, 28.5, id="all_known"),
        # Control, never known: it stays unknown.
        pytest.param(None, None, None, None, id="never_known"),
    ],
)
def test_gaplearn_05_time_without_a_temperature_has_no_weight(
    first: float | None, middle: float | None, last: float | None, mean: float | None
) -> None:
    """An hour's outside temperature is the average of the time it was known."""
    ledger = Ledger()
    feed(ledger, dict.fromkeys(range(51), first))
    feed(ledger, dict.fromkeys(range(51, 56), middle))
    feed(ledger, dict.fromkeys(range(56, 61), last))
    row = ledger.rows[HOUR]
    assert row.seconds == pytest.approx(3600)
    assert row.t_out == (None if mean is None else pytest.approx(mean))


def test_gaplearn_05_a_restart_keeps_the_temperature_of_the_hour() -> None:
    """The part of the hour from before a restart still counts in the average."""
    before = Ledger()
    feed(before, dict.fromkeys(range(31), 30.0))
    after = Ledger()
    after.load(before.dump())
    feed(after, dict.fromkeys(range(30, 61), 20.0))
    # 30 minutes at 30 and 30 at 20.
    assert after.rows[HOUR].t_out == pytest.approx(25.0)
