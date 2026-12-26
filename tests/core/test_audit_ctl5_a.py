# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Giving the battery back: how often HECS asks, and when it leaves it alone."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from custom_components.hecs.core.battery_control import BatteryControl
from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE

Meters = dict[str, float | None]
# The house uses 2 kW. NORMAL runs it on the battery.
NORMAL: Meters = {
    "batt_in": 0.0,
    "batt_out": 2.0,
    "grid_in": 0.0,
    "grid_out": 0.0,
    "pv": None,
}
CHARGES: Meters = {**NORMAL, "batt_in": 3.0, "batt_out": 0.0, "grid_in": 5.0}
SELLS: Meters = {**NORMAL, "batt_out": 5.0, "grid_out": 3.0}

START = 600  # when HECS lets go
# Five tries a minute apart, then every ten minutes.
FIRST = [0, 60, 120, 180, 240]
SLOW = [840, 1440, 2040, 2640, 3240, 3840, 4440, 5040]


def let_go(
    before: str,
    meters: Callable[[int], Meters],
    *,
    permitted: bool = False,
    away: Callable[[int], bool] = lambda _s: False,
    until: int = 5400,
    **more: Any,
) -> tuple[BatteryControl, list[int]]:
    """HECS ran `before` for ten minutes and lets go. Returns when it sent, in seconds.

    `meters` and `away` get the seconds since then. An order sent while the inverter is
    `away` fails.
    """
    battery = BatteryControl()
    assert battery.want(0, before, 3.0, 90, permitted=True)
    battery.look(**meters(0))
    battery.confirmed = True
    sent = []
    for after in range(0, until, 30):
        now, seen = START + after, meters(after)
        battery.look(**seen)
        battery.check(now, seen["batt_in"] or 0.0, seen["batt_out"] or 0.0, 50)
        if battery.want(now, SELF_USE, 0.0, 100.0, permitted=permitted, **more):
            sent.append(after)
            if away(after):
                battery.failed("The inverter is away")
    return battery, sent


# --------------------------------------------------------------- lead-130
#
# Road to the release            What the meters show after it      HECS sends
# mode change or Control off     its charge ends                    once
# mode change or Control off     its charge ends, another begins    once
# a hold ends                    somebody else starts a charge      once
# a charge ends                  somebody else starts to sell       once
# Control on, not followed       its charge goes on                 5 tries, then
#                                                                   every ten minutes
# Control off, not followed      its charge goes on                 the same, 10 at most
# Watch only, not followed       its charge goes on                 once
# the inverter is away           anything                           until it arrives
# start after a stop             see the tests with Home Assistant


@pytest.mark.parametrize("permitted", [True, False], ids=["control_on", "control_off"])
@pytest.mark.parametrize(
    ("before", "meters"),
    [
        pytest.param(CHARGE, lambda s: NORMAL if s else CHARGES, id="obeys"),
        pytest.param(CHARGE, lambda s: NORMAL if s == 30 else CHARGES, id="charge"),
        pytest.param(EXPORT, lambda s: NORMAL if s == 30 else SELLS, id="sale"),
        pytest.param(HOLD, lambda s: CHARGES if s else NORMAL, id="after_a_hold"),
        pytest.param(CHARGE, lambda s: SELLS if s else CHARGES, id="other_way"),
    ],
)
def test_lead_130_what_hecs_did_not_start_is_left_alone(
    before: str, meters: Callable[[int], Meters], permitted: bool
) -> None:
    """Once the battery let go, a later charge or sale belongs to somebody else."""
    battery, sent = let_go(before, meters, permitted=permitted)
    assert sent == [0]
    assert (battery.owned, battery.problem) == (False, None)


@pytest.mark.parametrize(
    ("before", "meters"), [(CHARGE, CHARGES), (EXPORT, SELLS), (HOLD, CHARGES)]
)
def test_lead_130_its_own_charge_is_ended_for_an_hour_with_control_off(
    before: str, meters: Meters
) -> None:
    """With Control off HECS ends its own charge ten times at most, then only tells."""
    battery, sent = let_go(before, lambda _s: meters)
    assert sent == [*FIRST, *SLOW[:5]]
    assert battery.owned
    assert battery.problem == "The battery did not return to normal when asked"


def test_lead_130_its_own_charge_is_ended_without_a_limit_with_control_on() -> None:
    """While Control is on HECS steers the battery, so it keeps trying."""
    battery, sent = let_go(CHARGE, lambda _s: CHARGES, permitted=True)
    assert sent == [*FIRST, *SLOW]
    assert battery.owned


def test_lead_130_an_order_that_did_not_arrive_is_still_owed() -> None:
    """An inverter that is away gets the order until it takes it, and then no more."""
    # A hold cannot be seen on the meters, so only the send can tell.
    battery, sent = let_go(HOLD, lambda _s: NORMAL, away=lambda _s: True, once=True)
    assert sent == [*FIRST, *SLOW]
    assert battery.owned
    # It is back after 200 seconds: the next try, at 240, arrives.
    battery, sent = let_go(HOLD, lambda _s: NORMAL, away=lambda s: s < 200, once=True)
    assert sent == FIRST
    assert (battery.owned, battery.problem) == (False, None)


def test_lead_130_watch_only_sends_one_release_and_tells() -> None:
    """In Watch only a release that arrived is not repeated. Health tells instead."""
    battery, sent = let_go(CHARGE, lambda _s: CHARGES, once=True)
    assert sent == [0]
    assert battery.owned
    assert battery.problem == (
        "HECS gave the battery back, but it still charges from the grid or sells. If "
        "nothing else asked for that, set the inverter to self-use in its own app"
    )
    # An hour later the charge ends, and the message with it.
    battery, sent = let_go(CHARGE, lambda s: CHARGES if s < 3600 else NORMAL, once=True)
    assert sent == [0]
    assert (battery.owned, battery.problem) == (False, None)


def test_lead_130_a_meter_that_goes_away_does_not_prove_the_release() -> None:
    """Only readings can show that a charge ended. A lost meter shows nothing."""
    blind: Meters = {**CHARGES, "grid_in": None, "grid_out": None}
    battery, sent = let_go(
        CHARGE, lambda s: blind if s == 30 else CHARGES, permitted=True, until=120
    )
    assert sent == [0, 60]
    assert battery.owned


# --------------------------------------------------------------- lead-131


def after_a_restart(saved: dict[str, Any]) -> list[int]:
    """When HECS sends the release in the first five minutes after a start.

    The meters are quiet, as they are during a hold.
    """
    battery = BatteryControl()
    battery.load(saved)
    sent = []
    for now in range(900, 1200, 30):
        battery.look(batt_in=0.0, batt_out=0.0, grid_in=0.5, grid_out=0.0, pv=0.0)
        battery.check(now, 0.0, 0.0, 50)
        if order := battery.want(now, SELF_USE, 0.0, 100.0, permitted=False):
            assert order.mode == SELF_USE
            sent.append(now)
    return sent


def test_lead_131_a_give_back_that_never_arrived_is_sent_after_a_restart() -> None:
    """What did not reach the inverter before a restart is still owed after it."""
    battery = BatteryControl()
    assert battery.want(0, HOLD, 0.0, 100.0, permitted=True)
    assert battery.want(600, SELF_USE, 0.0, 100.0, permitted=False)
    battery.failed("The inverter is away")
    assert after_a_restart(battery.dump()) == [900]


def test_lead_131_a_give_back_that_arrived_is_not_sent_again() -> None:
    """A release that the inverter took is trusted, also by the next start."""
    battery = BatteryControl()
    assert battery.want(0, HOLD, 0.0, 100.0, permitted=True)
    assert battery.want(600, SELF_USE, 0.0, 100.0, permitted=False)
    assert after_a_restart(battery.dump()) == []


@pytest.mark.parametrize("more", [{}, {"unsent": None}, {"unsent": "no"}])
def test_lead_131_a_release_without_word_of_its_arrival_is_owed(
    more: dict[str, Any],
) -> None:
    """A file of an older version cannot tell, so HECS sends its release once more."""
    saved = {"mode": SELF_USE, "kw": 0.0, "target_soc": 100.0, "owned": True}
    assert after_a_restart({**saved, **more}) == [900]
    # Nothing owed: nothing sent, whatever the rest says.
    assert after_a_restart({**saved, **more, "owned": False}) == []


# --------------------------------------------------------------- lead-159


def given_up() -> tuple[BatteryControl, int]:
    """A charge that the battery did not follow, let go after ten minutes."""
    battery = BatteryControl()
    for now in range(0, 630, 30):
        battery.check(now, 0.0, 0.0, 40)
        battery.want(now, CHARGE, 3.0, 90, permitted=True)
    assert battery.problem == "The battery did not charge when asked"
    assert not battery.confirmed
    assert battery.want(630, SELF_USE, 0.0, 100.0, permitted=True)
    battery.check(690, 0.0, 0.0, 40)
    return battery, 690


def test_lead_159_letting_go_does_not_make_good_a_failed_charge() -> None:
    """A release is trusted without a reading, so it proves nothing about a charge."""
    battery, now = given_up()
    assert (battery.owned, battery.problem) == (False, None)
    assert not battery.confirmed
    # Also after a restart.
    again = BatteryControl()
    again.load(battery.dump())
    assert (again.owned, again.confirmed) == (False, False)
    # A battery that does nothing also looks like one on hold.
    battery.want(now + 300, HOLD, 0.0, 100.0, permitted=True)
    battery.check(now + 360, 0.0, 0.0, 40)
    battery.want(now + 700, SELF_USE, 0.0, 100.0, permitted=True)
    battery.check(now + 760, 0.0, 0.0, 40)
    assert not battery.confirmed


@pytest.mark.parametrize(
    ("mode", "batt_in", "batt_out"), [(CHARGE, 3.0, 0.0), (EXPORT, 0.0, 3.0)]
)
def test_lead_159_an_order_that_is_followed_makes_it_good(
    mode: str, batt_in: float, batt_out: float
) -> None:
    """A charge or sale on the meters shows that the battery listens again."""
    battery, now = given_up()
    assert battery.want(
        now + 300, mode, 3.0, 20 if mode == EXPORT else 90, permitted=True
    )
    battery.check(now + 360, batt_in, batt_out, 40)
    assert battery.confirmed
    battery.want(now + 700, SELF_USE, 0.0, 100.0, permitted=True)
    battery.check(now + 760, 0.0, 0.0, 40)
    assert battery.confirmed


def test_lead_159_letting_go_of_a_charge_that_worked_is_no_news() -> None:
    """After a charge that was followed, or one that was too short to tell, all is well."""
    for seconds, batt_in in ((600, 3.0), (30, 0.0)):
        battery = BatteryControl()
        battery.want(0, CHARGE, 3.0, 90, permitted=True)
        battery.check(seconds, batt_in, 0.0, 40)
        battery.want(seconds, SELF_USE, 0.0, 100.0, permitted=True)
        battery.check(seconds + 60, 0.0, 0.0, 40)
        assert battery.confirmed
