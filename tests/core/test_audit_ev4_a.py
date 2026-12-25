# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Whose charge it is long after a trip, when our switch stayed on all the while."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.ev import (
    CHEAP,
    NOW,
    CarController,
    CarSpec,
    CarState,
    SiteState,
)

WALLBOX = CarSpec("car", "Test car", volts=230, phases=1, min_amps=6, max_amps=32)
QUIET = CarState(True, False, soc=40.0, home=True, left_on=True)
AWAY = CarState(False, False, soc=40.0, home=False, left_on=True)
RUNS = CarState(True, True, 7.36, soc=40.0, home=True, left_on=True)


class Night:
    """One update every half minute at night, with no sun."""

    def __init__(self) -> None:
        """A car that HECS has not looked at yet."""
        self.controller = CarController(WALLBOX)
        self.ts = 0.0

    def look(
        self, car: CarState, times: int = 1, *, cheap: bool = False, mode: str = CHEAP
    ) -> list[bool | None]:
        """What HECS orders in each of the next updates."""
        orders = []
        for _ in range(times):
            site = SiteState(ts=self.ts, export_kw=0.0, import_kw=0.5)
            decided = self.controller.decide(mode, car, site, 0.0, cheap=cheap)
            orders.append(decided.on)
            self.ts += 30.0
        return orders


@pytest.mark.parametrize("away_once", [False, True], ids=["control", "away_once"])
def test_lead_194_a_charge_a_person_starts_hours_later_is_left_alone(
    away_once: bool,
) -> None:
    """Our switch starts a charge as the car comes home, not one two hours later.

    HECS charged the car and the car stopped by itself, so the switch is still on.
    The tracker says away for one update. Then the car is at home and quiet.
    """
    night = Night()
    assert night.look(QUIET, cheap=True) == [True]
    assert night.look(RUNS, cheap=True) == [True]
    assert night.look(QUIET, 18) == [None] * 18  # it stopped, and HECS lets go
    assert not night.controller.ours
    assert night.look(AWAY if away_once else QUIET) == [None]
    assert night.look(QUIET, 220) == [None] * 220  # almost two hours
    assert night.look(RUNS, 20) == [None] * 20
    assert not night.controller.ours


def test_lead_194_a_charge_of_our_own_ends_the_old_claim() -> None:
    """After a charge that HECS started itself, a later one is not from the trip.

    The car comes home and Charge now starts it at once. A stop that arrives late
    leaves the switch on, so without this the next charge would count as ours.
    """
    night = Night()
    assert night.look(AWAY) == [None]
    assert night.look(QUIET, mode=NOW) == [True]
    assert night.look(RUNS, 4, mode=NOW) == [True] * 4
    assert night.controller.ours
    assert not night.controller.left_behind


def test_lead_194_a_start_the_charger_refused_does_not_end_the_claim() -> None:
    """The order failed, and then the car starts on our old switch: ours to stop."""
    night = Night()
    assert night.look(AWAY) == [None]
    assert night.look(QUIET, cheap=True) == [True]
    night.controller.ours = False  # what the car does when its order fails
    assert night.look(RUNS) == [False]


@pytest.mark.parametrize(
    ("quiet", "ours"),
    [(1, True), (4, True), (5, False)],  # the first look at 0 s, the fifth at 120 s
)
def test_lead_194_a_charge_that_starts_soon_after_coming_home_is_ours(
    quiet: int, ours: bool
) -> None:
    """The car may take a moment to start on our switch. After two minutes it did not.

    By hand: with no spare sun a charge that our switch started ends at once.
    """
    night = Night()
    assert night.look(AWAY, 3) == [None] * 3
    assert night.look(QUIET, quiet) == [None] * quiet
    assert night.look(RUNS) == [False if ours else None]


def test_lead_194_a_second_trip_counts_anew() -> None:
    """Quiet time before the car left again says nothing about how it came home."""
    night = Night()
    night.look(AWAY)
    night.look(QUIET, 4)
    night.look(AWAY, 3)
    assert night.look(QUIET, 2) == [None, None]
    assert night.look(RUNS) == [False]


def test_lead_194_an_unknown_report_is_no_quiet_time() -> None:
    """A car whose charging nobody can see has not been seen quiet."""
    unknown = CarState(True, None, soc=40.0, home=True, left_on=True)
    night = Night()
    night.look(AWAY)
    assert night.look(unknown, 10) == [None] * 10
    assert night.look(RUNS) == [False]
