# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A battery that HECS gives back while the plan already wants something else."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.battery_control import BatteryControl
from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE


def after_a_sale() -> BatteryControl:
    """A battery test sold at 3 kW, and its end is sent at second 0."""
    battery = BatteryControl()
    assert battery.want(-120, EXPORT, 3.0, 20, permitted=True, asked=True)
    end = battery.want(0, SELF_USE, 0.0, 100.0, permitted=True, asked=True)
    assert end is not None
    assert end.mode == SELF_USE
    return battery


def orders(
    battery: BatteryControl,
    *,
    selling: range,
    away: range = range(0),
    wish: str = CHARGE,
    permitted: bool = True,
    until: int = 330,
) -> list[tuple[int, str]]:
    """Look every 30 seconds, as HECS does. Returns when each order went out.

    `selling` says when the battery sells 3 kW, 2 kW of it to the grid. `away` says
    when the inverter takes no order.
    """
    sent = []
    for now in range(30, until + 1, 30):
        out, sold = (3.0, 2.0) if now in selling else (0.0, 0.0)
        battery.look(batt_in=0.0, batt_out=out, grid_in=0.0, grid_out=sold, pv=0.0)
        battery.check(now, 0.0, out, 50)
        order = battery.want(now, wish, 2.0, 90, permitted=permitted)
        if order is not None:
            sent.append((now, order.mode))
            if now in away:
                battery.failed("no answer")
    return sent


@pytest.mark.parametrize("wish", [CHARGE, HOLD, EXPORT])
def test_lead_285_a_release_that_failed_is_asked_again(wish: str) -> None:
    """The end of a test that did not arrive goes out again a minute later.

    The plan's own wish still waits its five minutes: 0 + 300 s.
    """
    battery = after_a_sale()
    battery.failed("no answer")
    sent = orders(battery, selling=range(61), wish=wish)
    assert sent == [(60, SELF_USE), (300, wish)]


def test_lead_285_an_inverter_that_stays_away_is_asked_once_a_minute() -> None:
    """Five tries a minute apart (0, 60, 120, 180, 240 s), never more, and it is told."""
    battery = after_a_sale()
    battery.failed("no answer")
    always = range(1000)
    sent = orders(battery, selling=always, away=always, until=270)
    assert sent == [(when, SELF_USE) for when in (60, 120, 180, 240)]
    assert battery.problem == "The inverter did not take the order: no answer"


def test_lead_285_a_release_that_did_nothing_is_asked_again() -> None:
    """The inverter said yes and sells on. After five tries the owner is told."""
    battery = after_a_sale()
    sent = orders(battery, selling=range(1000), until=270)
    assert sent == [(when, SELF_USE) for when in (60, 120, 180, 240)]
    assert battery.problem == "The battery did not return to normal when asked"


def test_lead_285_a_release_that_worked_is_not_repeated() -> None:
    """Back to normal at once: nothing more goes out until the plan's turn."""
    assert orders(after_a_sale(), selling=range(0)) == [(300, CHARGE)]


def test_lead_285_a_sale_that_a_person_starts_later_is_left_alone() -> None:
    """The release worked. A sale from second 90 on is not HECS's to end."""
    battery = after_a_sale()
    assert orders(battery, selling=range(90, 1000), until=270) == []


def test_lead_285_nothing_is_sent_without_permission() -> None:
    """With control off or in Watch only the plan's wish never brings an order."""
    battery = after_a_sale()
    sent = orders(battery, selling=range(90, 1000), permitted=False, until=900)
    assert sent == []
