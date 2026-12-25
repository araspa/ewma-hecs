# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Voice answers, money attributes and the note beside the cheapest plan."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import assist, sensor
from custom_components.hecs.core.hindsight import Hindsight

from .common import FLAT, House
from .test_audit_notify_b import plan
from .test_audit_plan6_b import between_losses
from .test_prices import remember

# ----------------------------- haeo-core-i1: sun that is not sold is free to use


@pytest.mark.parametrize(
    ("options", "control", "price"),
    [
        # HECS stops the selling below zero, so this sun earns nothing: it is free.
        pytest.param({}, True, 0.0, id="selling-stopped"),
        # Watch only stops nothing. Each kWh used saves the 0.10 that selling costs.
        pytest.param({"watch_only": True}, False, -0.10, id="control-watch-only"),
    ],
)
async def test_haeo_core_i1_cheapest_hours_counts_sun_that_is_not_sold_as_free(
    hass: HomeAssistant,
    house: House,
    options: dict[str, Any],
    control: bool,
    price: float,
) -> None:
    """A price below zero is not quoted for sun that HECS does not sell."""
    await between_losses(hass, house, **options)
    if control:
        await house.control()
    await house.minutes(12)
    found = assist.cheapest_hours(house.hub, 1.0)
    assert found["on_spare_sun"]
    assert str(found["price_then"]) == str(price)


# --------------------------------------- lead-186: no minus sign on a zero of money


async def test_lead_186_plan_costs_show_no_minus_zero(house: House) -> None:
    """A cost that rounds to nothing reads 0.0, and a real income keeps its sign."""
    await house.start({"plan": FLAT}, [plan("p1", "Other", 0.20)])
    remember(house, 10, None)
    house.hub.forget_bills()
    await house.tick()
    # A third of a cent of income on the own plan, 1.25 of income on the other.
    house.hub.data.plans = [("Other", -1.25), ("Test plan", -0.003)]
    house.hub.data.plans_retimed = {
        "Other": -1.3,
        "Test plan": -0.004,
    }
    house.hub.async_update_listeners()
    await house.hass.async_block_till_done()
    shown = house.attributes("sensor", "cheapest_plan")
    costs = {name: str(cost) for name, cost in shown["last_30_days"].items()}
    assert costs == {"Other": "-1.25", "Test plan": "0.0"}
    best = {n: str(c) for n, c in shown["battery_retimed_best_case"].items()}
    assert best == {"Other": "-1.3", "Test plan": "0.0"}
    # -0.003 less -1.25 is 1.247.
    assert str(shown["switch_would_save"]) == "1.25"


def _a_third_of_a_cent_back() -> Hindsight:
    paid = -0.003
    best = -0.004
    simple = -0.002
    return Hindsight("2026-06-09", paid, best, simple, 0.0, 0.0)


def _missed() -> dict[str, Any]:
    hub = SimpleNamespace(hindsight=[_a_third_of_a_cent_back()])
    found = sensor._missed(hub, None)
    return {k: found[k] for k in ("paid", "best_possible", "without_planning")}


def _test_run() -> dict[str, Any]:
    paid = -0.003
    hecs = -0.004
    day = SimpleNamespace(day="2026-06-09", hours=24, paid=paid, hecs=hecs)
    found = sensor._test_run(SimpleNamespace(shadow=SimpleNamespace(days=[day])), None)
    keys = ("paid", "hecs_would_have_paid", "paid_in_those_days", "hecs_in_those_days")
    return {k: found[k] for k in keys}


def _replay() -> dict[str, Any]:
    paid = -0.003
    planned = -0.004
    saving = -0.002
    done = SimpleNamespace(
        days=1,
        actual=paid,
        planned=planned,
        best_day=(SimpleNamespace(isoformat=lambda: "2026-06-09"), saving),
        note="",
    )
    found = sensor._replay(
        SimpleNamespace(insight=SimpleNamespace(replayed=done)), None
    )
    return {k: found[k] for k in ("actual", "planned", "best_day_saving")}


def _charge() -> dict[str, Any]:
    cost = -0.003
    price = -0.00004
    session = SimpleNamespace(
        start=1781049600.0,
        end=1781053200.0,
        sun_kwh=1.0,
        battery_kwh=0.0,
        grid_kwh=0.0,
        sun_share=1.0,
        cost=cost,
        price=price,
    )
    found = sensor._brief(session)
    return {k: found[k] for k in ("cost", "price_per_kwh")}


def _voice() -> dict[str, Any]:
    hass = SimpleNamespace(config=SimpleNamespace(currency="AUD"))
    hub = SimpleNamespace(hass=hass, hindsight=[_a_third_of_a_cent_back()], review={})
    with pytest.MonkeyPatch.context() as patch:
        day = SimpleNamespace(isoformat=lambda: "2026-06-09")
        today = SimpleNamespace(date=lambda: _Today(day))
        patch.setattr(assist.dt_util, "now", lambda: today)
        found = assist.yesterday(hub)
    keys = ("paid_for_energy", "best_possible", "with_no_planning")
    return {k: found[k] for k in keys}


class _Today:
    """A date whose day before is the one given."""

    def __init__(self, before: Any) -> None:
        self.before = before

    def __sub__(self, _other: Any) -> Any:
        return self.before


@pytest.mark.parametrize("told", [_missed, _test_run, _replay, _charge, _voice])
def test_lead_186_other_money_shows_no_minus_zero(
    told: Callable[[], dict[str, Any]],
) -> None:
    """Every money figure that rounds to nothing reads 0.0, not minus zero."""
    found = told()
    assert {k: str(v) for k, v in found.items()} == dict.fromkeys(found, "0.0")
