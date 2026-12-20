# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A short report on how HECS is doing in one house, with nothing that tells whose.

It holds counts, yes and no answers, percentages and the kinds of equipment. It
never holds a name, an entity, an address, a place, a price or an amount of money,
so it can be pasted into a public discussion as it is.
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from homeassistant.const import __version__ as ha_version
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AI_VOTE,
    CONF_DRIVER,
    CONF_INVERTER,
    CONF_KIND,
    CONF_LINKS,
    CONF_PLAN,
    CONF_WINDOWS,
    KIND_OTHER,
    KINDS,
)
from .core.hindsight import totals
from .inverters import NONE

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator

SIZES = (5, 10, 15, 20, 30, 50)


def _percent(value: float | None) -> float | None:
    return None if value is None else round(value * 100, 1)


def _size(kwh: float) -> str:
    """A battery size as a range, so the exact battery cannot be looked up."""
    if kwh <= 0:
        return "none"
    low = 0
    for high in SIZES:
        if kwh <= high:
            return f"{low} to {high} kWh"
        low = high
    return f"over {SIZES[-1]} kWh"


def _problems(hub: HecsCoordinator) -> list[str]:
    """What is wrong, by kind. The words can hold names, so only the kind is kept."""
    named = ("carmeter_", "car_", "load_")
    kinds = {
        next((n[:-1] for n in named if key.startswith(n)), key)
        for key in hub.data.problems
    }
    return sorted(kinds)


def build(hub: HecsCoordinator, version: str) -> dict[str, Any]:
    """The report."""
    options = hub.options
    plan = options.get(CONF_PLAN) or {}
    loads = Counter(
        kind if (kind := load.data.get(CONF_KIND)) in KINDS else KIND_OTHER
        for load in hub.loads.values()
    )
    drivers = sorted(
        {
            str(link[CONF_DRIVER])
            for link in options.get(CONF_LINKS) or ()
            if link.get(CONF_DRIVER)
        }
    )
    _lost, score = totals(hub.hindsight)
    share, _sun, _use = hub.ai_vote()
    days = (
        None
        if hub.since is None
        else int((dt_util.utcnow().timestamp() - hub.since) // 86400)
    )
    solar = hub.solar.day_error if hub.has_solar else None
    return {
        "version": version,
        "home_assistant": ha_version,
        "house": {
            "solar": hub.has_solar,
            "battery": hub.has_battery,
            "battery_size": _size(hub.rated),
            "cars": len(hub.cars),
            "loads": dict(sorted(loads.items())),
            "inverter_control": options.get(CONF_INVERTER) or NONE,
            "direct_links": drivers,
        },
        "plan": {
            "live_price": bool(hub.tariff.live),
            "priced_periods": len(plan.get(CONF_WINDOWS) or ()),
            "sells_to_grid": hub.allow_export,
            "buys_to_charge": hub.allow_grid_charge,
        },
        "running": {
            "in_control": hub.control,
            "days_installed": days,
            "hours_of_history": len(hub.ledger.rows),
            "days_learned": hub.load_model.days_learned,
            "forecast_sources": len(hub.forecasts.solar),
            "problems": _problems(hub),
        },
        "forecast_error_percent": {
            "solar": _percent(solar.value) if solar is not None and solar.n else None,
            "house": _percent(hub.load_model.day_error.value)
            if hub.load_model.day_error.n
            else None,
        },
        "hindsight": {
            "days_judged": len(hub.hindsight),
            "score_percent": None if score is None else round(score),
            "days_with_a_gap": sum(1 for look in hub.hindsight if look.lost > 0.005),
            "ran_short_days": sum(
                1 for look in hub.hindsight if look.short > look.spare
            ),
            "lean": round(hub.trim.value, 2),
            "safety_margin_kwh": round(hub.margin.value, 2),
        },
        "ai": {
            "set_up": bool(hub.ai_entity),
            "reads_a_calendar": bool(hub.ai_calendar),
            "may_vote": bool(hub.ai_entity and options.get(CONF_AI_VOTE)),
            "say_percent": round(share * 100),
            "days_scored": hub.ai_error.n,
            "typical_error_percent": _percent(hub.ai_error.value)
            if hub.ai_error.n
            else None,
            "hecs_typical_error_percent": _percent(hub.own_error.value)
            if hub.own_error.n
            else None,
        },
    }
