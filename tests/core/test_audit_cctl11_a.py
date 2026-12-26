# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A hold that has to end a grid charge or a sale, and did not. All made up."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.battery_control import BatteryControl
from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE

# Into and out of the battery, from and to the grid, and from the panels, in kW.
type Powers = tuple[float, float, float | None, float, float]
BUYS: Powers = (5.0, 0.0, 6.0, 0.0, 0.0)
SELLS: Powers = (0.0, 3.0, 0.0, 2.0, 0.0)
RESTS: Powers = (0.0, 0.0, 1.0, 0.0, 0.0)
SUN: Powers = (3.0, 0.0, 0.0, 0.0, 4.0)
NO_GRID_METER: Powers = (5.0, 0.0, None, 0.0, 0.0)

REFUSED = "The inverter did not take the order: no answer"


def held_after(before: str, kw: float, meters: Powers) -> BatteryControl:
    """HECS charged or sold for ten minutes. At second 0 it asks for a hold."""
    battery = BatteryControl()
    if before != SELF_USE:
        target = 90 if before == CHARGE else 20
        assert battery.want(-600, before, kw, target, permitted=True)
    see(battery, -30, meters)
    order = battery.want(0, HOLD, 0.0, 100.0, permitted=True)
    assert order is not None
    assert order.mode == HOLD
    return battery


def see(battery: BatteryControl, now: int, meters: Powers) -> None:
    """One look at the meters, as HECS does it."""
    into, out, bought, sold, sun = meters
    battery.look(batt_in=into, batt_out=out, grid_in=bought, grid_out=sold, pv=sun)
    battery.check(now, into, out, 50)


def orders(
    battery: BatteryControl,
    first: Powers,
    then: Powers = RESTS,
    *,
    change: int = 10_000,
    away: int = 0,
    wish: str = HOLD,
    permitted: bool = True,
    until: int = 690,
) -> list[tuple[int, str]]:
    """Look every 30 seconds, as HECS does. Returns when each order went out.

    The meters show `first`, and `then` from second `change` on. The inverter takes
    no order before second `away`.
    """
    sent = []
    for now in range(30, until + 1, 30):
        see(battery, now, first if now < change else then)
        kw = 0.0 if wish == HOLD else 2.0
        order = battery.want(now, wish, kw, 100.0, permitted=permitted)
        if order is not None:
            sent.append((now, order.mode))
            if now < away:
                battery.failed("no answer")
    return sent


# ------------------------------------------- lead-311: the hold is still wanted


def test_lead_311_a_refused_hold_does_not_count_as_done() -> None:
    """The battery still charges from the grid, so the hold is asked again.

    Refused at 0 and 60 s, taken at 120 s. The next repeat is ten minutes later.
    """
    battery = held_after(CHARGE, 5.0, BUYS)
    battery.failed("no answer")
    assert orders(battery, BUYS, change=150, away=120) == [(60, HOLD), (120, HOLD)]
    assert battery.problem is None


def test_lead_311_an_inverter_that_stays_away_is_asked_with_an_end() -> None:
    """Five tries a minute apart (0 to 240 s), then every ten minutes, and it is told."""
    battery = held_after(CHARGE, 5.0, BUYS)
    battery.failed("no answer")
    sent = orders(battery, BUYS, away=10_000, until=900)
    assert sent == [(when, HOLD) for when in (60, 120, 180, 240, 840)]
    assert battery.problem == REFUSED


def test_lead_311_a_hold_that_did_not_end_the_charge_is_asked_again() -> None:
    """The inverter said yes and charges on. After five tries the owner is told."""
    battery = held_after(CHARGE, 5.0, BUYS)
    sent = orders(battery, BUYS, until=900)
    assert sent == [(when, HOLD) for when in (60, 120, 180, 240, 840)]
    assert battery.problem == "The battery did not hold when asked"


@pytest.mark.parametrize(
    ("kw", "before", "first", "then"),
    [
        pytest.param(5.0, BUYS, RESTS, RESTS, id="it_rests"),
        pytest.param(5.0, BUYS, SUN, SUN, id="spare_sun_goes_in"),
        pytest.param(5.0, BUYS, NO_GRID_METER, NO_GRID_METER, id="grid_unknown"),
        pytest.param(5.0, BUYS, RESTS, BUYS, id="a_person_charges_later"),
        # Too little to tell from meters that do not quite agree.
        pytest.param(
            0.8, (0.8, 0.0, 1.8, 0.0, 0.0), RESTS, BUYS, id="after_a_slow_one"
        ),
    ],
)
def test_lead_311_a_hold_that_worked_is_not_asked_again(
    kw: float, before: Powers, first: Powers, then: Powers
) -> None:
    """Only the normal repeat after ten minutes, also when a charge starts later."""
    battery = held_after(CHARGE, kw, before)
    assert orders(battery, first, then, change=120) == [(600, HOLD)]
    assert battery.problem is None


def test_lead_311_a_hold_with_nothing_to_end_believes_the_meter() -> None:
    """The battery ran the house. A refused hold while it rests is not hurried.

    It rests as asked, so only the repeat after ten minutes follows, and the one that
    the inverter then refuses brings no quick orders either: 0 + 600, 600 + 600.
    """
    battery = held_after(SELF_USE, 0.0, RESTS)
    battery.failed("no answer")
    sent = orders(battery, RESTS, away=10_000, until=1290)
    assert sent == [(600, HOLD), (1200, HOLD)]


def test_lead_311_without_permission_the_hold_is_not_asked_again() -> None:
    """Control goes off after the refused hold: the battery is given back, once."""
    battery = held_after(CHARGE, 5.0, BUYS)
    battery.failed("no answer")
    sent = orders(battery, BUYS, change=60, permitted=False)
    assert sent == [(30, SELF_USE)]


# ------------------------------------------ lead-312: a new plan waits its turn


@pytest.mark.parametrize(
    ("before", "kw", "meters", "wish"),
    [
        (EXPORT, 3.0, SELLS, CHARGE),
        (CHARGE, 5.0, BUYS, EXPORT),
        (CHARGE, 5.0, BUYS, CHARGE),
    ],
)
def test_lead_312_a_refused_hold_does_not_wait_with_the_new_plan(
    before: str, kw: float, meters: Powers, wish: str
) -> None:
    """What the hold had to end goes on, so it is asked again a minute later.

    The plan's own wish still waits its five minutes: 0 + 300 s.
    """
    battery = held_after(before, kw, meters)
    battery.failed("no answer")
    sent = orders(battery, meters, change=90, wish=wish, until=330)
    assert sent == [(60, HOLD), (300, wish)]


def test_lead_312_an_inverter_that_stays_away_is_asked_once_a_minute() -> None:
    """Five tries a minute apart (0, 60, 120, 180, 240 s), never more, and it is told."""
    battery = held_after(EXPORT, 3.0, SELLS)
    battery.failed("no answer")
    sent = orders(battery, SELLS, away=10_000, wish=CHARGE, until=270)
    assert sent == [(when, HOLD) for when in (60, 120, 180, 240)]
    assert battery.problem == REFUSED


@pytest.mark.parametrize(
    ("before", "meters", "refused"),
    [
        pytest.param(EXPORT, SELLS, False, id="the_hold_arrived"),
        pytest.param(SELF_USE, RESTS, True, id="there_was_nothing_to_end"),
    ],
)
def test_lead_312_no_other_hold_is_repeated(
    before: str, meters: Powers, refused: bool
) -> None:
    """Nothing more goes out until the plan's turn."""
    battery = held_after(before, 3.0, meters)
    if refused:
        battery.failed("no answer")
    assert orders(battery, RESTS, wish=CHARGE, until=330) == [(300, CHARGE)]


def test_lead_312_without_permission_the_battery_is_given_back() -> None:
    """With control off or in Watch only no hold follows, whatever the plan wants."""
    battery = held_after(EXPORT, 3.0, SELLS)
    battery.failed("no answer")
    sent = orders(battery, SELLS, change=60, wish=CHARGE, permitted=False)
    assert sent == [(30, SELF_USE)]
