# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: appliance runs that were only partly seen, and loads in an empty house."""

from __future__ import annotations

from dataclasses import asdict

import pytest

from custom_components.hecs.core import loads
from custom_components.hecs.core.appliances import ApplianceTracker, Run
from custom_components.hecs.core.loads import LoadController, LoadSpec

EMPTY = "Not needed while the house is empty"
HOURS = "Outside its allowed hours"
TANK = LoadSpec("tank", "Tank", 2.0, min_on_s=900, min_off_s=600)

# --------------------------------------------------------------------- lead-32

Part = tuple[int, int, float | None]  # from, until, watts. None is no reading.


def _feed(tracker: ApplianceTracker, *parts: Part) -> list[Run]:
    """A reading every 30 seconds. Returns the runs that finished."""
    return [
        run
        for first, last, watts in parts
        for ts in range(first, last, 30)
        if (run := tracker.update(ts, watts, 0.30))
    ]


def _partly(run: Run) -> object:
    """The mark of a run. None when it has none."""
    return asdict(run).get("partly")


QUIET: Part = (0, 600, 0.0)
END: Part = (2400, 3000, 0.0)
# 1 kW from 600 s to 2370 s, and half of that in the last 30 s: 1785 s at 1 kW.
WHOLE = 1785 / 3600


@pytest.mark.parametrize(
    ("parts", "kwh"),
    [
        # It was already going at the first reading, so nobody knows since when.
        pytest.param([(600, 2400, 1000.0), END], WHOLE, id="start"),
        # Nothing from 1470 s to 2100 s: those 630 s at 1 kW are not in it.
        pytest.param(
            [QUIET, (600, 1500, 1000.0), (1500, 2100, None), (2100, 2400, 1000.0), END],
            WHOLE - 630 / 3600,
            id="middle",
        ),
        # Seen until 1470 s, and it was over at the next reading at 6000 s.
        pytest.param(
            [QUIET, (600, 1500, 1000.0), (1500, 6000, None), (6000, 6600, 0.0)],
            870 / 3600,
            id="end",
        ),
    ],
)
def test_lead_32_a_run_that_was_partly_seen_says_so(
    parts: list[Part], kwh: float
) -> None:
    """A run of which HECS missed the start, the middle or the end is marked."""
    tracker = ApplianceTracker()
    (run,) = _feed(tracker, *parts)
    assert run.kwh == pytest.approx(kwh, abs=0.001)
    assert _partly(run) is True
    assert tracker.last_run == run


def test_lead_32_a_run_that_a_restart_cut_says_so() -> None:
    """The rest of a run that was going at a restart is not shown as a whole run."""
    tracker = ApplianceTracker()
    assert _feed(tracker, QUIET, (600, 1500, 1000.0)) == []
    again = ApplianceTracker()
    again.load(tracker.dump())
    (run,) = _feed(again, (1500, 2400, 1000.0), END)
    # From 1500 s to 2370 s, and half of the last 30 s: 885 s at 1 kW.
    assert run.kwh == pytest.approx(885 / 3600, abs=0.001)
    assert _partly(run) is True


def test_lead_32_a_run_that_was_seen_whole_has_no_mark() -> None:
    """A whole run is not marked, also right after one that was partly seen."""
    tracker = ApplianceTracker()
    first, second = _feed(
        tracker,
        (600, 2400, 1000.0),
        END,
        (3000, 4800, 1000.0),
        (4800, 5400, 0.0),
    )
    assert _partly(first) is True
    assert second.kwh == pytest.approx(WHOLE, abs=0.001)
    assert _partly(second) is False


# --------------------------------------------------------------------- lead-69


def _heating() -> LoadController:
    """HECS started the tank at 120 s, on 3 kW of spare sun."""
    tank = LoadController(TANK)
    for ts in range(0, 150, 30):
        tank.observe(ts, False)
        order = tank.decide(loads.SOLAR, ts, False, 3.0)
    assert order.on is True
    tank.observe(150, True)
    return tank


@pytest.mark.parametrize("allowed", [True, False])
def test_lead_69_an_empty_house_is_named_as_the_reason(allowed: bool) -> None:
    """A load that waits because the house is empty does not blame its hours."""
    tank = _heating()
    order = tank.decide(loads.SOLAR, 150, True, 3.0, allowed=allowed, away=True)
    assert (order.on, order.reason) == (False, EMPTY)  # at once, as before
    tank.observe(180, False)
    order = tank.decide(loads.SOLAR, 180, False, 3.0, allowed=allowed, away=True)
    assert (order.on, order.reason) == (None, EMPTY)


def test_lead_69_an_empty_house_does_not_stop_what_a_person_started() -> None:
    """HECS only turns off what it turned on, also when nobody is at home."""
    tank = LoadController(TANK)
    tank.observe(0, True)
    order = tank.decide(loads.SOLAR, 0, True, 3.0, away=True)
    assert (order.on, order.reason) == (None, "Switched on by hand, so leaving it on")


def test_lead_69_control_the_hours_are_still_named() -> None:
    """Outside its hours, with people at home, the reason is the hours."""
    order = _heating().decide(loads.SOLAR, 150, True, 3.0, allowed=False)
    assert (order.on, order.reason) == (False, HOURS)
