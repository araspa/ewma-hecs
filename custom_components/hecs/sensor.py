# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Sensors."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from math import isfinite
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import CONF_POWER, KIND_AC, KIND_POOL
from .coordinator import Data, HecsConfigEntry, HecsCoordinator, days_of_use, local
from .core.flows import Flows
from .core.health import LEARN_DAYS, STAGES, WATCH_DAYS
from .core.hindsight import HECS_RAN, OTHERS_RAN, Hindsight, by_runner, totals
from .core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from .core.session import Session
from .core.shadow import tally
from .devices import Car
from .energy import meter_sensors
from .entity import HecsEntity, parts
from .foresight import Foresight  # v2 X2
from .guard import TEST_STATES

PARALLEL_UPDATES = 0
MONEY = "money"
PRICE = "price"


@dataclass(frozen=True, kw_only=True)
class HecsSensor(SensorEntityDescription):
    """A sensor and how to fill it."""

    value: Callable[[HecsCoordinator, Data], Any]
    attrs: Callable[[HecsCoordinator, Data], Mapping[str, Any]] | None = None
    when: Callable[[HecsCoordinator], bool] = lambda _hub: True


@dataclass(frozen=True, kw_only=True)
class PartSensor(SensorEntityDescription):
    """A sensor of one car, load or appliance."""

    value: Callable[[Any], Any]
    attrs: Callable[[Any], Mapping[str, Any]] | None = None
    when: Callable[[Any], bool] = field(default=lambda _part: True)


# Another plan is only named as cheapest when it would save more than both of
# these over the 30 days. A smaller gap is within what a month can change.
SWITCH_SHARE = 0.02  # of the cost on the house's own plan
SWITCH_LEAST = 1.0  # in the house's currency


def _power_snapshot(hub: HecsCoordinator, data: Data) -> dict[str, Any]:
    """Expose the guarded meter totals, before the seven paths are allocated."""
    meters = data.meters
    sample = hub.ledger.last
    power = {"grid_in": meters.grid_in, "grid_out": meters.grid_out}
    if hub.has_solar:
        power["solar"] = meters.pv
    if hub.has_battery:
        power["battery_in"] = meters.batt_in
        power["battery_out"] = meters.batt_out
    valid = (
        data.ok
        and meters.ok
        and sample is not None
        and sample.ts <= dt_util.utcnow().timestamp()
        and all(
            kw is not None and isfinite(kw) and kw >= 0
            for kw in (data.load_kw, *power.values())
        )
    )
    return {
        "flow_power_valid": valid,
        "flow_power_kw": power if valid else {},
        "flow_sample_time": local(sample.ts).isoformat() if valid and sample else None,
    }


def _spare(hub: HecsCoordinator, data: Data) -> dict[str, Any]:
    """Who gets the spare sun, and how far the home battery has handed over."""
    share = data.spare_share
    return {
        "order": hub.spare_names(),
        "battery_hands_over": None if share is None else round(share * 100),
    }


def _compared_days(hub: HecsCoordinator) -> int:
    """Days of use behind the plan costs, counted as the compare action counts them."""
    at = hub._plans_at  # when the costs were worked out, and 0 before that
    first, last = at - 30 * 86400, at - 3600
    rows = [r for r in hub.priced_rows(31) if first <= r.ts <= last]
    if len(rows) < 24:  # too few live prices: the other plans use every hour
        rows = [r for r in hub.ledger.between(first, last + 1) if r.complete]
    return days_of_use(rows)


def _switch_saving(hub: HecsCoordinator, data: Data) -> float | None:
    """What the cheapest other plan would have saved over the house's own plan."""
    name = hub.tariff.name
    own = [c for n, c in data.plans if n == name]
    others = [c for n, c in data.plans if n != name and c is not None]
    # Plan names are unique. Without one cost under the house's own name there
    # is nothing to compare with.
    if len(own) != 1 or own[0] is None or not others:
        return None
    return max(own[0] - min(others), 0.0)


def _cheapest_plan(hub: HecsCoordinator, data: Data) -> str | None:
    """The house's own plan, unless another would clearly have cost less."""
    priced = [n for n, c in data.plans if c is not None]
    if len(priced) < 2:
        return None  # with only one plan that can be priced, nothing to compare
    if not _compared_days(hub):
        return None  # use that was not recorded is unknown, it did not cost nothing
    saving = _switch_saving(hub, data)
    if saving is None:
        return None  # without the house's own cost, nothing is known to be cheaper
    own = dict(data.plans)[hub.tariff.name] or 0.0
    if saving > SWITCH_SHARE * abs(own) and saving > SWITCH_LEAST:
        return priced[0]
    return hub.tariff.name


def _own_plan_note(hub: HecsCoordinator, data: Data) -> str | None:
    """Why the house's own plan has no cost, when a demand charge is the reason."""
    name = hub.tariff.name
    if [c for n, c in data.plans if n == name] != [None]:
        return None
    foresight = hub.foresight
    if not (foresight.demand_problem or (foresight.demand and not hub.tariff.live)):
        return None  # with live prices, a missing price can be the reason too
    return "The demand charge of your own plan is not known for all of these days"


def _switch_note(hub: HecsCoordinator, data: Data) -> str | None:
    """A plan is not open to every home, so a switch starts with a question."""
    if _cheapest_plan(hub, data) in (None, hub.tariff.name):
        return None
    return "Ask the power company whether your home can have this plan"


def _plan_costs(hub: HecsCoordinator, data: Data) -> dict[str, Any]:
    """What each plan would have cost, and the days of use this rests on."""
    days = _compared_days(hub)
    saving = _switch_saving(hub, data) if days else None
    plans = data.plans if days else []
    retimed = data.plans_retimed if days else {}
    return {
        "switch_would_save": None if saving is None else _plain(saving, 2),
        "last_30_days": {
            n: "not comparable" if c is None else _plain(c, 2) for n, c in plans
        },
        "days_compared": days,
        "waiting_note": None
        if days
        else "HECS needs one full day of recorded use before it can compare plans",
        "own_plan_note": _own_plan_note(hub, data),
        "switch_note": _switch_note(hub, data),
        "battery_retimed_best_case": {
            n: _plain(c, 2) for n, c in retimed.items() if c is not None
        },
        "added_by_hecs": data.plans_added,
        "complete_periods": hub.seasons,
    }


def _control_test(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    attrs = hub.guard.test_attrs()
    return {
        "steps": attrs["steps"],
        "summary": attrs["summary"],
        "finished": attrs["finished"],
        "pending_trial": hub.guard.trial_pending,
    }


def _plain(value: float, digits: int) -> float:
    """Round. A rounding rest below zero is nothing, not minus nothing."""
    return round(value, digits) + 0.0


def _plan(hub: HecsCoordinator, data: Data) -> dict[str, Any]:
    # A plan made without a battery level started from a guess: its levels and
    # the money that follows from them are not known.
    blind = hub._planned_blind
    return {
        "action": data.action,
        "planned_action": data.plan.action,
        "weather_risk": data.weather_risk,
        "energy_cost": None if blind else _plain(data.plan.energy_cost, 4),
        "wear_cost": None if blind else round(data.plan.wear_cost, 4),
        "discharged_kwh": None if blind else round(data.plan.discharged_kwh, 3),
        "target_soc": None if blind else data.plan.target_soc,
        "peak_protection": (
            {
                "target_soc": round(target.target_soc, 1),
                "by": local(
                    data.plan.slots[target.slot].start.timestamp()
                    + data.plan.slots[target.slot].hours * 3600
                ).isoformat(timespec="minutes"),
                "sample_days": target.days,
                "percentile": round(target.percentile * 100, 1),
                "history_kwh": round(target.risk_kwh, 2),
                "forecast_kwh": round(target.forecast_kwh, 2),
                "extra_overnight_kwh": round(target.overnight.extra_kwh, 2),
                "recent_peak_buffer_kwh": round(target.recent_kwh, 2),
                "overnight_test_days": target.overnight.tested,
                "overnight_test_value": round(target.overnight.gain, 4),
                "overnight_until": target.overnight.until.isoformat(timespec="minutes")
                if target.overnight.until
                else None,
                "projected_soc": round(data.plan.slots[target.slot].soc, 1),
            }
            if (target := data.peak_target) is not None
            and target.slot < len(data.plan.slots)
            else None
        ),
        "plan": [
            {
                "start": s.start.isoformat(timespec="minutes"),
                "end": local(s.start.timestamp() + s.hours * 3600).isoformat(
                    timespec="minutes"
                ),
                "action": s.action,
                "battery": None if blind else round(s.soc),
                "solar": _plain(s.pv / s.hours, 2),
                "house": _plain(s.load / s.hours, 2),
                "cars_and_loads": _plain(s.flex / s.hours, 2),
                "grid_in": _plain(s.grid_in / s.hours, 2),
                "grid_out": _plain(s.grid_out / s.hours, 2),
                "price": _plain(s.buy, 4),
            }
            for s in data.plan.slots
        ],
    }


def _daily_limits(data: Data) -> Mapping[str, Any]:
    """Today's use of each daily limit on a price period; nothing without one."""
    if not data.allowance:
        return {}
    return {
        "daily_limits": [
            {
                "period": use.name,
                "limit_kwh": use.limit,
                "used_kwh": round(use.used, 2),
                "left_kwh": round(use.left, 2),
                # False when part of the period was not measured today.
                "all_measured": use.complete,
            }
            for use in data.allowance.values()
        ]
    }


def _providers(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    return {
        "providers": {
            name: {
                "correction": round(skill.multiplier, 2),
                "say": round(skill.weight, 2),
                "days_scored": skill.ratio.n,
            }
            for name, skill in hub.solar.skills.items()
        }
    }


def _solar_error(hub: HecsCoordinator, _data: Data) -> float | None:
    error = hub.solar.day_error.value
    return None if error is None else error * 100


def _load_error(hub: HecsCoordinator, _data: Data) -> float | None:
    error = hub.load_model.day_error.value
    return None if error is None else error * 100


def _round_trip(hub: HecsCoordinator, _data: Data) -> float | None:
    value = hub.measured_round_trip()
    return None if value is None else value * 100


def _ai(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    def percent(value: float | None) -> float | None:
        return None if value is None else round(value * 100, 1)

    ai = hub.ai
    share, sun, use = hub.ai_vote()
    return {
        **hub.comparison.status(),
        "for_day": ai.get("day"),
        "ai_solar": ai.get("solar"),
        "ai_house": ai.get("load"),
        "hecs_solar": ai.get("own_solar"),
        "hecs_house": ai.get("own_load"),
        "ai_typical_error": percent(hub.ai_error.value),
        "hecs_typical_error": percent(hub.own_error.value),
        "days_scored": hub.ai_error.n,
        "say_in_the_forecast": percent(share),
        "solar_moved_by": percent(sun - 1),
        "house_moved_by": percent(use - 1),
    }


def _look(hub: HecsCoordinator) -> Hindsight | None:
    return hub.hindsight[-1] if hub.hindsight else None


def _missed(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    look = _look(hub)
    if look is None:
        return {}
    lost, _ = totals(hub.hindsight)
    return {
        "day": look.day,
        "paid": _plain(look.paid, 2),
        "best_possible": _plain(look.perfect, 2),
        "without_planning": _plain(look.simple, 2),
        "from_running_short": round(look.short, 2),
        "from_buying_too_much": round(look.spare, 2),
        "from_other_causes": round(max(look.lost - look.short - look.spare, 0.0), 2),
        "days_judged": len(hub.hindsight),
        "missed_in_those_days": round(lost, 2),
    }


def _score(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    _, score = totals(hub.hindsight)
    split = by_runner(hub.hindsight)
    hecs_days, hecs_score = split[HECS_RAN]
    other_days, other_score = split[OTHERS_RAN]
    return {
        "day": look.day if (look := _look(hub)) else None,
        "score_over_days_judged": None if score is None else round(score),
        "days_judged": len(hub.hindsight),
        "score_when_hecs_ran": None if hecs_score is None else round(hecs_score),
        "days_hecs_ran": hecs_days,
        "score_when_others_ran": None if other_score is None else round(other_score),
        "days_others_ran": other_days,
        "caution": round(hub.trim.value, 2),
        "days_caution_learned_from": hub.trim.days,
    }


def _review(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    def percent(value: Any) -> float | None:
        return round(value * 100) if isinstance(value, int | float) else None

    review = hub.review
    return {
        "day": review.get("day"),
        "sun_against_forecast": percent(review.get("sun_miss")),
        "use_against_forecast": percent(review.get("use_miss")),
        "ai_note": review.get("ai_note"),
        "ai_tip": review.get("ai_tip"),
    }


def _solar(hub: HecsCoordinator) -> bool:
    return hub.has_solar


def _battery(hub: HecsCoordinator) -> bool:
    return hub.has_battery


def _indoor(hub: HecsCoordinator) -> bool:
    return bool(hub.options.get("indoor_temp"))


def _saves(hub: HecsCoordinator) -> bool:
    return hub.has_solar or hub.has_battery


def _year_value(hub: HecsCoordinator, _data: Data) -> float | None:
    """What energy cost this year, less the same days last year."""
    year = hub.year
    if year is None or not year.days:
        return None
    return _plain(year.this_year["paid"] - year.last_year["paid"], 2)


def _year_attrs(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    if (year := hub.year) is None:
        return {}
    names = {
        "bought": "bought_kwh",
        "sold": "sold_kwh",
        "used": "used_kwh",
        "solar": "solar_kwh",
        "paid": "energy_cost",
        "saved": "saved",
    }
    if not hub.has_solar:
        del names["solar"]
    if not _saves(hub):
        del names["saved"]

    def totals(found: Mapping[str, float]) -> dict[str, float]:
        return {label: _plain(found[name], 2) for name, label in names.items()}

    return {
        "currency": hub.hass.config.currency,
        "year": year.year,
        "days_compared": year.days,
        "this_year": totals(year.this_year) if year.days else None,
        "last_year": totals(year.last_year) if year.days else None,
        "days_left": year.days_left,
        "rest_of_year": {
            names[name]: {
                "low": _plain(found.low, 1),
                "as_last_year": _plain(found.as_last_year, 1),
                "high": _plain(found.high, 1),
            }
            for name, found in year.rest.items()
            if name in names
        }
        or None,
        "why_no_range": year.why_no_range,
        "months_missing": list(year.months_missing),
        "months_compared": year.months_compared,
    }


def _payback(key: str, name: str) -> HecsSensor:
    """How far one sum is paid off. Only for a sum the owner typed in."""

    def value(hub: HecsCoordinator, _data: Data) -> float | None:
        found = hub.payback.get(key)
        return None if found is None or found.share is None else round(found.share, 1)

    def attrs(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
        if (found := hub.payback.get(key)) is None:
            return {}
        item = next(i for i in hub.payback_items if i.key == key)
        return {
            "currency": hub.hass.config.currency,
            "cost": found.cost,
            "saved": None if found.saved is None else _plain(found.saved, 2),
            "left": None if found.left is None else _plain(found.left, 2),
            "saved_before": found.saved_before,
            "paid_off": found.paid_off,
            "paid_off_month": found.month,
            "why_no_month": found.why_no_month,
            "months_measured": found.months_measured,
            "days_needed": found.days_needed,
            "days_measured": found.days_measured,
            "days_not_measured": found.days_not_measured,
            "counted_since": item.since.isoformat(),
        }

    return HecsSensor(
        key=name,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value=value,
        attrs=attrs,
        when=lambda hub: any(item.key == key for item in hub.payback_items),
    )


def _both(hub: HecsCoordinator) -> bool:
    return hub.has_solar and hub.has_battery


def _stage(hub: HecsCoordinator, data: Data) -> dict[str, Any]:
    return {
        "days_to_go": data.days_to_go,
        "days_learned": hub.load_model.days_learned,
        "days_needed": LEARN_DAYS,
        "not_learned_yesterday": hub.not_learned(),
        "days_watching_needed": WATCH_DAYS,
        "would_do_now": data.action,
    }


def _flow(
    key: str, value: Callable[[Flows], float], when: Callable[[HecsCoordinator], bool]
) -> HecsSensor:
    """One of the seven flows: who feeds whom right now."""
    return HecsSensor(
        key=f"flow_{key}",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value=lambda _h, d: None if d.flows is None else round(value(d.flows), 3),
        when=when,
    )


FLOWS: tuple[HecsSensor, ...] = (
    _flow("solar_house", lambda f: f.solar_house, _solar),
    _flow("solar_battery", lambda f: f.solar_battery, _both),
    _flow("solar_grid", lambda f: f.solar_grid, _solar),
    _flow("battery_house", lambda f: f.battery_house, _battery),
    _flow("battery_grid", lambda f: f.battery_grid, _battery),
    _flow("grid_house", lambda f: f.grid_house, lambda _hub: True),
    _flow("grid_battery", lambda f: f.grid_battery, _battery),
)


# ------------------------------------------------------------------- v2 Y2


def _always_on(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    """What the always-on use costs in a year, and whether it is going up."""
    base = hub.insight.baseload
    kwh = base.yearly_kwh()
    return {
        "yearly_kwh": None if kwh is None else round(kwh),
        "yearly_cost": hub.insight.yearly_cost(),
        "change_w": hub.insight.rise_w(),
        "weather_w": base.weather_w,
        "rising": hub.insight.rising(),
    }


def _top_saving(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    """The few changes worth the most, with the money written in."""
    return {"insights": hub.insight.listed(), "days": hub.insight.days}


def _field(hub: HecsCoordinator, data: Data) -> dict[str, Any]:
    """Matched metered energy and counterfactual decisions over the same minutes."""
    trial = hub.field_trial
    r = trial.total()
    spec = hub.battery_spec()
    return {
        "measured_cost": _plain(r.paid, 4) if r.matched else None,
        "modelled_cost": _plain(r.simulated - r.credit + r.wear, 4)
        if r.matched
        else None,
        "raw_modelled_cost": _plain(r.simulated, 4) if r.matched else None,
        "stock_credit": _plain(r.credit, 4) if r.matched else None,
        "wear_difference": _plain(r.wear, 4) if r.matched else None,
        "matched_intervals": r.matched,
        "rejected_intervals": r.rejected,
        "hours": round(r.matched / 12, 2),
        "first": local(r.first).isoformat() if r.first else None,
        "last": local(r.last).isoformat() if r.last else None,
        "status": trial.status,
        "last_action": data.action,
        "last_reason": data.why,
        "balance_error_kwh": round(r.balance_error, 4)
        if r.independent == r.matched and r.matched
        else None,
        "independent_intervals": r.independent,
        "battery_error_kwh": round(r.battery_error, 4) if r.matched else None,
        "solar_headroom_kwh": round(r.overlap, 4) if r.matched else None,
        "modelled_spill_kwh": round(r.lost_solar, 4) if r.matched else None,
        "measured_import_kwh": round(r.bought, 4) if r.matched else None,
        "measured_export_kwh": round(r.sold, 4) if r.matched else None,
        "modelled_import_kwh": round(r.model_import, 4) if r.matched else None,
        "modelled_export_kwh": round(r.model_export, 4) if r.matched else None,
        "capacity_kwh": round(spec.capacity, 3),
        "round_trip_pct": round(spec.round_trip * 100, 2),
        "wear_per_kwh": hub.limits().wear,
        "calibration": hub.calibration().confidence,
        "measured_by": "energy counters"
        if all(c.used for c in hub.counters.values())
        else "power readings",
        "note": "Positive means lower modelled cost. Same loads, measured power, no fixed charges. No bill saving is guaranteed.",
    }


def _backup(hub: HecsCoordinator, data: Data) -> dict[str, Any]:
    """Separate physical discharge floor from a discretionary backup reserve."""
    spec = hub.battery_spec()
    soc = data.meters.soc if data.ok else None
    floor = max(spec.min_soc, hub.reserve_soc, hub.storm_soc if hub.storm else 0.0)
    protected = (
        max(0.0, min(soc, floor) - spec.min_soc) * spec.capacity * spec.one_way / 100
        if soc is not None
        else None
    )
    spare = (
        max(0.0, soc - floor) * spec.capacity * spec.one_way / 100
        if soc is not None
        else None
    )
    return {
        "reserve_soc": floor,
        "protected_ac_kwh": protected,
        "above_reserve_ac_kwh": spare,
        "assumed_load_kw": max(data.base_kw, 0.2) if data.base_kw is not None else None,
        "minimum_soc": spec.min_soc,
        "note": "Constant base load, no solar. Island operation and protected circuits are not verified.",
    }


def _test_run(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    """The test run: HECS's own decisions against the days as really run."""
    days = hub.shadow.days
    if not days:
        return {}
    last, total = days[-1], tally(days)
    return {
        "day": last.day,
        "hours": last.hours,
        "paid": _plain(last.paid, 2),
        "hecs_would_have_paid": _plain(last.hecs, 2),
        "days_compared": total.days,
        "paid_in_those_days": _plain(total.paid, 2),
        "hecs_in_those_days": _plain(total.hecs, 2),
        "saved_in_those_days": _plain(total.saved, 2),
        "days_hecs_cheaper": total.hecs_cheaper,
    }


def _replay(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    """The replay's figures. The note goes wherever they go."""
    done = hub.insight.replayed
    best = done.best_day if done else None
    return {
        "days": done.days if done else None,
        "actual": _plain(done.actual, 2) if done else None,
        "planned": _plain(done.planned, 2) if done else None,
        "best_day": best[0].isoformat() if best else None,
        "best_day_saving": _plain(best[1], 2) if best else None,
        "note": done.note if done else None,
    }


SENSORS: tuple[HecsSensor, ...] = (
    HecsSensor(
        key="phase_monitor",
        value=lambda h, _d: h.phase_monitor.label,
        attrs=lambda h, _d: h.phase_monitor.attrs,
        when=lambda h: h.phase_monitor.enabled,
    ),
    HecsSensor(key="why", value=lambda _h, d: d.why[:255], attrs=_plan),
    HecsSensor(
        key="stage",
        device_class=SensorDeviceClass.ENUM,
        options=STAGES,
        value=lambda _h, d: d.stage,
        attrs=_stage,
    ),
    *FLOWS,
    HecsSensor(
        key="battery_spare",
        device_class=SensorDeviceClass.ENERGY_STORAGE,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda _h, d: d.stored_spare,
        when=_battery,
    ),
    HecsSensor(
        key="battery_action",
        device_class=SensorDeviceClass.ENUM,
        options=[SELF_USE, HOLD, CHARGE, EXPORT],
        value=lambda h, _d: h.battery.mode,
        when=_battery,
    ),
    HecsSensor(
        key="runs_low_at",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda _h, d: d.runs_low_at,
        when=_battery,
    ),
    HecsSensor(
        key="plan_cost",
        native_unit_of_measurement=MONEY,
        value=lambda h, d: (
            d.plan.cost if d.plan.slots and not h._planned_blind else None
        ),
    ),
    HecsSensor(
        key="price",
        native_unit_of_measurement=PRICE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=3,
        value=lambda _h, d: d.price,
        attrs=lambda _h, d: _daily_limits(d),
    ),
    HecsSensor(
        key="sell_price",
        native_unit_of_measurement=PRICE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=3,
        value=lambda _h, d: d.sell,
        when=_solar,
    ),
    HecsSensor(key="price_period", value=lambda _h, d: d.period),
    HecsSensor(
        key="next_price_change",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda _h, d: d.next_change,
    ),
    HecsSensor(
        key="solar_today",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda _h, d: d.solar_today,
        attrs=_providers,
        when=_solar,
    ),
    HecsSensor(
        key="solar_left",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda _h, d: d.solar_left,
        when=_solar,
    ),
    HecsSensor(
        key="solar_tomorrow",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda _h, d: d.solar_tomorrow,
        when=_solar,
    ),
    HecsSensor(
        key="load_tomorrow",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda _h, d: d.load_tomorrow,
    ),
    HecsSensor(
        key="house_power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value=lambda _h, d: d.load_kw,
        attrs=_power_snapshot,
    ),
    HecsSensor(
        key="spare_power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value=lambda _h, d: d.spare_kw,
        attrs=_spare,
        when=_solar,
    ),
    HecsSensor(
        key="cost_today",
        native_unit_of_measurement=MONEY,
        # A bill with no day has no measured hour: its zeros are not a cost.
        value=lambda _h, d: d.today.actual if d.today and d.today.days else None,
        attrs=lambda _h, d: (
            {
                "supply_charge": d.today.supply,
                "hours_missing": round(d.today.missing_hours, 1),
            }
            if d.today and d.today.days
            else {}
        ),
    ),
    HecsSensor(
        key="saved_today",
        native_unit_of_measurement=MONEY,
        value=lambda _h, d: d.today.saved_total if d.today and d.today.days else None,
        attrs=lambda _h, d: (
            {"by_battery": _plain(d.today.saved_battery, 2)}
            if d.today and d.today.days
            else {}
        ),
        when=_saves,
    ),
    HecsSensor(
        key="cost_month",
        native_unit_of_measurement=MONEY,
        value=lambda _h, d: d.month.actual if d.month and d.month.days else None,
        attrs=lambda _h, d: (
            {
                "supply_charge": round(d.month.supply, 2),
                "days": d.month.days,
                "hours_missing": round(d.month.missing_hours, 1),
            }
            if d.month and d.month.days
            else {}
        ),
    ),
    HecsSensor(
        key="saved_month",
        native_unit_of_measurement=MONEY,
        value=lambda _h, d: d.month.saved_total if d.month and d.month.days else None,
        attrs=lambda _h, d: (
            {"by_battery": _plain(d.month.saved_battery, 2)}
            if d.month and d.month.days
            else {}
        ),
        when=_saves,
    ),
    HecsSensor(
        key="cost_gap",
        native_unit_of_measurement=MONEY,
        value=lambda _h, d: d.gap_month if d.month and d.month.days else None,
    ),
    HecsSensor(
        key="cheapest_plan",
        value=_cheapest_plan,
        attrs=_plan_costs,
        when=lambda h: bool(h.other_plans or h.company_plans),
    ),
    HecsSensor(
        key="backup_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=1,
        value=lambda h, _d: h.backup_hours(),
        attrs=_backup,
        when=_battery,
    ),
    HecsSensor(
        key="capacity",
        device_class=SensorDeviceClass.ENERGY_STORAGE,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda h, _d: h.calibration().capacity,
        attrs=lambda h, _d: {
            "confirmed": (c := h.calibration()).confirmed,
            "paired": c.paired,
            "confidence": c.confidence,
            "reason": c.reason,
            "planning_efficiency_pct": round(c.planning_round_trip * 100, 3),
            "paired_efficiency_pct": round(c.round_trip * 100, 3) if c.paired else None,
            "qualified_charges": c.charges,
            "qualified_discharges": c.discharges,
            "days_each_way": c.days,
            "spread_pct": c.spread_pct,
            "rejected": c.rejected,
            "label_size": h.rated,
            "planning_size": h.battery_spec().capacity,
            "discharges_measured": len(h.capacity.drops),
            "deep_discharges_measured": sum(fall >= 55 for fall, _ in h.capacity.drops),
        },
        when=_battery,
    ),
    HecsSensor(
        key="round_trip",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=_round_trip,
        when=_battery,
    ),
    HecsSensor(
        key="margin",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda h, _d: h.margin.value,
        when=_battery,
    ),
    HecsSensor(
        key="trust",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value=lambda _h, d: d.trust,
        attrs=lambda h, _d: {
            "days_learned": h.load_model.days_learned,
            "days_by_weekday": h.load_model.days_by_weekday,
            "not_learned_yesterday": h.not_learned(),
            "load_vs_simple_guess": h.load_skill.value,
            "today_so_far_on": h.in_day.on,
            "today_so_far_ratio": round(h.today_ratio, 3),
        },
    ),
    HecsSensor(
        key="solar_error",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=_solar_error,
        when=_solar,
    ),
    HecsSensor(
        key="load_error",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=_load_error,
    ),
    HecsSensor(
        key="price_forecast_error",
        native_unit_of_measurement=PRICE,
        suggested_display_precision=3,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value=lambda h, _d: h.price_record.shown("buy", 3) if h.price_record else None,
        attrs=lambda h, _d: h.price_record.figures() if h.price_record else {},
        when=lambda h: h.price_record is not None,
    ),
    HecsSensor(
        key="house_holds",
        native_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda h, _d: h.thermal.time_constant if h.thermal.ready else None,
        attrs=lambda h, _d: {
            "passive_checks": h.thermal.skill.n,
            "improvement_over_last_reading_c": h.thermal.skill.value,
            "forecast_ready": h.thermal.ready,
        },
        when=_indoor,
    ),
    HecsSensor(
        key="coast_time",
        native_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=1,
        value=lambda h, d: d.coast_hours if h.thermal.ready else None,
        when=_indoor,
    ),
    HecsSensor(
        key="health",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda _h, d: (
            "; ".join(d.problems.values())[:255] if d.problems else "All good"
        ),
        attrs=lambda _h, d: {"problems": list(d.problems.values())},
    ),
    HecsSensor(
        key="missed_saving",
        native_unit_of_measurement=MONEY,
        value=lambda h, _d: look.lost if (look := _look(h)) else None,
        attrs=_missed,
        when=_battery,
    ),
    HecsSensor(
        key="plan_score",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value=lambda h, _d: look.score if (look := _look(h)) else None,
        attrs=_score,
        when=_battery,
    ),
    HecsSensor(
        key="review",
        value=lambda h, _d: (h.review.get("text") or "")[:255] or None,
        attrs=_review,
        when=_battery,
    ),
    HecsSensor(
        key="second_opinion",
        value=lambda h, _d: h.ai.get("note") or "Waiting for a forecast",
        attrs=_ai,
        when=lambda h: bool(h.ai_entity),
    ),
    # v2 X1
    HecsSensor(
        key="control_test",
        device_class=SensorDeviceClass.ENUM,
        options=TEST_STATES,
        value=lambda h, _d: h.guard.test_state(),
        attrs=_control_test,
        when=_battery,
    ),
    HecsSensor(
        key="trial_ends",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda h, _d: h.guard.trial_ends(),
        when=_battery,
    ),
    # v2 Y2: always-on use, money insights, the replay
    HecsSensor(
        key="always_on",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        value=lambda h, _d: h.insight.baseload.watts,
        attrs=_always_on,
    ),
    HecsSensor(
        key="top_saving",
        value=lambda h, _d: (top := h.insight.top()) and top[:255],
        attrs=_top_saving,
    ),
    HecsSensor(
        key="field_comparison",
        native_unit_of_measurement=MONEY,
        value=lambda h, _d: (
            round(x, 4) if (x := h.field_trial.total().advantage) is not None else None
        ),
        attrs=_field,
        when=_battery,
    ),
    HecsSensor(
        key="room_forecasts",
        value=lambda h, _d: sum(
            v["forecast"] is not None for v in h.rooms.report().values()
        ),
        attrs=lambda h, _d: {"rooms": h.rooms.report(), "forecast_minutes": 30},
        when=lambda h: bool(h.rooms.ids),
    ),
    HecsSensor(
        key="test_run_saving",
        native_unit_of_measurement=MONEY,
        # A saving is the difference of the two costs as they are shown.
        value=lambda h, _d: (
            _plain(round(last.paid, 2) - round(last.hecs, 2), 2)
            if (last := h.shadow.days[-1] if h.shadow.days else None)
            else None
        ),
        attrs=_test_run,
        when=_battery,
    ),
    HecsSensor(
        key="replay_saving",
        native_unit_of_measurement=MONEY,
        value=lambda h, _d: (
            _plain(round(r.actual, 2) - round(r.planned, 2), 2)
            if (r := h.insight.replayed)
            else None
        ),
        attrs=_replay,
        when=_battery,
    ),
    HecsSensor(
        key="year_comparison",
        native_unit_of_measurement=MONEY,
        value=_year_value,
        attrs=_year_attrs,
    ),
    _payback("both", "payback"),
    _payback("solar", "solar_payback"),
    _payback("battery", "battery_payback"),
)


def _home_charge_power(car: Car) -> float | None:
    """Only report metered power at this house, never guessed amps or a public charger."""
    return car.home_charge_power()


def _charge_kwh(car: Car) -> float | None:
    """How much went into the car in its last finished charge."""
    session = car.sessions.last
    return None if session is None else round(session.kwh, 2)


def _when(ts: float) -> str:
    return dt_util.as_local(dt_util.utc_from_timestamp(ts)).isoformat()


def _brief(session: Session | None) -> dict[str, Any]:
    """One charge: when, where the energy came from and what it cost."""
    if session is None:
        return dict.fromkeys(SESSION_FIELDS)
    return {
        "start": _when(session.start),
        "end": _when(session.end),
        "from_sun_kwh": round(session.sun_kwh, 2),
        "from_battery_kwh": round(session.battery_kwh, 2),
        "from_grid_kwh": round(session.grid_kwh, 2),
        "sun_share": round(session.sun_share * 100),
        "cost": _plain(session.cost, 2),
        "price_per_kwh": _plain(session.price, 3),
    }


SESSION_FIELDS = (
    "start",
    "end",
    "from_sun_kwh",
    "from_battery_kwh",
    "from_grid_kwh",
    "sun_share",
    "cost",
    "price_per_kwh",
)


def _last_charge(car: Car) -> dict[str, Any]:
    """The last finished charge, the one going on now, and the ones before."""
    last = _brief(car.sessions.last)
    now = car.sessions.current
    return {
        "start": last["start"],
        "end": last["end"],
        "from_sun_kwh": last["from_sun_kwh"],
        "from_battery_kwh": last["from_battery_kwh"],
        "from_grid_kwh": last["from_grid_kwh"],
        "sun_share": last["sun_share"],
        "cost": last["cost"],
        "price_per_kwh": last["price_per_kwh"],
        "charging_now": None if now is None else round(now.kwh, 2),
        "recent": [_brief(s) for s in car.sessions.recent[:5]],
    }


# ------------------------------------------------------------------ v2 X2
# Smarter planning: how charging slows, battery goals, the value of a stored
# kWh, lost sun, a demand charge and the solar caution.


def _now() -> float:
    return dt_util.utcnow().timestamp()


def _slowdown(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    """The slices of the battery level the learner knows."""
    return {
        "curve": hub.foresight.curve_points(),
        "slices_known": hub.foresight.taper.known,
    }


def _goal(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    """The next battery goal and the level the plan reaches by then."""
    status = hub.foresight.goal_status(_now())
    return {
        "level": status["level"],
        "by": status["by"],
        "planned_level": status["planned"],
    }


def _sun_lost(hub: HecsCoordinator, data: Data) -> dict[str, Any]:
    """Tomorrow's lost sun, and when today's starts and ends."""
    if hub._planned_blind:  # room in the battery is a guess, so the loss is too
        return {"tomorrow_kwh": None, "from": None, "until": None}
    lost = Foresight.sun_lost(data.plan, _now())
    return {
        "tomorrow_kwh": lost["tomorrow"],
        "from": lost["from"],
        "until": lost["until"],
    }


def _demand(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    """The running half hour against the month's highest."""
    view = hub.foresight.demand_view(_now())
    return {
        "this_block_kw": view.get("block"),
        "heading_for_kw": view.get("projected"),
        "limit_kw": view.get("limit"),
        "room_kw": view.get("room"),
        "window": view.get("window"),
        "last_month_kw": view.get("last_month"),
    }


def _demand_cost(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    """How the demand charge is worked out."""
    view = hub.foresight.demand_view(_now())
    return {"rate": view.get("rate"), "days_in_month": view.get("days")}


def _caution(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    """Days counted, and how far the plan leans to the poor-day figure."""
    caution = hub.foresight.caution
    return {"days": len(caution.recent), "leaning": round(caution.blend, 2)}


def _has_demand(hub: HecsCoordinator) -> bool:
    return hub.foresight.demand is not None


X2_SENSORS: tuple[HecsSensor, ...] = (
    HecsSensor(
        key="charge_slowdown",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value=lambda h, _d: h.foresight.slows_from(h.battery_spec().max_charge),
        attrs=_slowdown,
        when=_battery,
    ),
    HecsSensor(
        key="battery_goal_status",
        value=lambda h, _d: h.foresight.goal_status(_now())["text"],
        attrs=_goal,
        when=_battery,
    ),
    HecsSensor(
        key="stored_value",
        native_unit_of_measurement=PRICE,
        suggested_display_precision=3,
        value=lambda h, d: (
            d.plan.stored_value if d.plan.slots and not h._planned_blind else None
        ),
        when=_battery,
    ),
    HecsSensor(
        key="sun_lost_today",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda h, d: (
            Foresight.sun_lost(d.plan, _now())["today"]
            if d.plan.slots and not h._planned_blind
            else None
        ),
        attrs=_sun_lost,
        when=_both,
    ),
    HecsSensor(
        key="demand_peak",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=2,
        value=lambda h, _d: h.foresight.demand_view(_now()).get("peak"),
        attrs=_demand,
        when=_has_demand,
    ),
    HecsSensor(
        key="demand_cost",
        native_unit_of_measurement=MONEY,
        value=lambda h, _d: h.foresight.demand_view(_now()).get("cost"),
        attrs=_demand_cost,
        when=_has_demand,
    ),
    HecsSensor(
        key="solar_caution",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value=lambda h, _d: h.foresight.hit_rate,
        attrs=_caution,
        when=_solar,
    ),
)
# ---------------------------------------------------------------- end v2 X2

CAR_SENSORS: tuple[PartSensor, ...] = (
    PartSensor(
        key="home_charge_power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=2,
        value=_home_charge_power,
        when=lambda c: bool(c.data.get(CONF_POWER)),
    ),
    PartSensor(
        key="car_status",
        value=lambda c: c.status_line(),
        attrs=lambda c: {
            "amps": c.command.amps if c.command.on else 0,
            "home_confirmed": c.location_ok,
            "vehicle_location": "home"
            if c.location_ok
            else ("away" if c.state.home is False else "unknown"),
            "plugged": c.state.plugged,
            "readings_valid": c.state.ready,
            "session": (
                "unconfirmed"
                if not c.location_ok or not c.state.ready
                else "managed"
                if c.control.ours
                else "external"
                if c.state.charging
                else "idle"
            ),
            "unplanned_kwh": round(c.short_kwh, 2),
            "battery_kwh": round(c.pack_kwh, 1),
            "battery_measured": c.pack.estimate(0.0)[1],
            "house_meters_see": (
                None if c.match.seen is None else round(c.match.seen * 100)
            ),
            "level_estimated": c.carry.carried,
            "usual_leave": c.usual_leave(),
            "ready_by_used": c.ready_by_used(dt_util.now()),
        },
    ),
    PartSensor(
        key="next_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda c: c.next_start,
    ),
    PartSensor(
        key="last_charge",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=_charge_kwh,
        attrs=_last_charge,
    ),
)

LOAD_SENSORS: tuple[PartSensor, ...] = (
    PartSensor(
        key="load_status",
        value=lambda x: x.command.reason[:255],
        attrs=lambda x: {
            "unplanned_kwh": round(x.short_kwh, 2),
            "minutes_remaining": round(
                max(0.0, x.control.spec.daily_minutes - x.control.minutes_today), 1
            ),
            **(
                {
                    "runtime_source": "meter" if x.data.get(CONF_POWER) else "switch",
                    "pump_power_confirmed": x.powered
                    if x.data.get(CONF_POWER)
                    else None,
                }
                if x.kind == KIND_POOL
                else {}
            ),
            **(
                {
                    "water_temperature": x.pool.water,
                    "run_time_today_min": round(x.control.spec.daily_minutes),
                }
                if x.water_probe
                else {}
            ),
        },
    ),
    PartSensor(
        key="minutes_today",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        value=lambda x: x.control.minutes_today,
    ),
    PartSensor(
        key="next_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda x: x.next_start,
        when=lambda x: x.kind != KIND_AC and x.controllable,
    ),
    PartSensor(
        key="comfort_advice",
        value=lambda x: x.advice.reason[:255] if x.advice else None,
        attrs=lambda x: {"action": x.advice.action} if x.advice else {},
        when=lambda x: x.kind == KIND_AC,
    ),
)


def _run_mark(tracker: Any) -> dict[str, Any]:
    """Say when a part of the last run was not seen, so it can have used more."""
    run = tracker.last_run
    return {"partly_seen": True} if run and run.partly else {}


APPLIANCE_SENSORS: tuple[PartSensor, ...] = (
    PartSensor(
        key="last_run_cost",
        native_unit_of_measurement=MONEY,
        value=lambda t: t.last_run.cost if t.last_run else None,
        attrs=lambda t: {"runs": t.runs} | _run_mark(t),
    ),
    PartSensor(
        key="last_run_energy",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value=lambda t: t.last_run.kwh if t.last_run else None,
        attrs=_run_mark,
    ),
    PartSensor(
        key="usual_run_energy",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value=lambda t: t.typical_kwh.value,
    ),
)


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: HecsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors that make sense for this house."""
    hub = entry.runtime_data
    entities: list[Any] = [Sensor(hub, d) for d in SENSORS if d.when(hub)]
    entities += [Sensor(hub, d) for d in X2_SENSORS if d.when(hub)]  # v2 X2
    for key, car in hub.cars.items():
        entities += [
            PartEntity(hub, d, car, key, car.name) for d in CAR_SENSORS if d.when(car)
        ]
    for key, load in hub.loads.items():
        entities += [
            PartEntity(hub, d, load, key, load.name)
            for d in LOAD_SENSORS
            if d.when(load)
        ]
    for key, (name, _, tracker) in hub.appliances.items():
        entities += [PartEntity(hub, d, tracker, key, name) for d in APPLIANCE_SENSORS]
    entities += meter_sensors(hub)
    for part, group in parts(hub, entities):
        async_add_entities(group, config_subentry_id=part)


class _Base(HecsEntity, SensorEntity):
    """Fills in the currency."""

    _unrecorded_attributes = frozenset(
        {
            "plan",
            "providers",
            "last_30_days",
            "problems",
            "recent",
            "usual_leave",
            "flow_power_kw",
            "flow_power_valid",
            "flow_sample_time",
            "phases",
            "cars",
            "sample_time",
            # The backup time sensor works these out afresh on every plan.
            "assumed_load_kw",
            "protected_ac_kwh",
            "above_reserve_ac_kwh",
        }
    )

    def __init__(
        self, hub: HecsCoordinator, description: SensorEntityDescription, *part: str
    ) -> None:
        super().__init__(hub, description, *part)
        currency = hub.hass.config.currency
        if description.native_unit_of_measurement == MONEY:
            self._attr_native_unit_of_measurement = currency
            self._attr_device_class = SensorDeviceClass.MONETARY
            self._attr_suggested_display_precision = 2
        elif description.native_unit_of_measurement == PRICE:
            self._attr_native_unit_of_measurement = f"{currency}/kWh"

    def _no_minus_nil(self, value: Any) -> Any:
        """A rounding rest of money is nothing: it must not read as a loss.

        Money is shown with two decimals, so a loss under half a cent would
        read as minus zero.
        """
        money = self.entity_description.native_unit_of_measurement == MONEY
        if not money or value is None:
            return value
        if round(value, 6) == 0 or (value < 0 and round(value, 2) == 0):
            return 0.0
        return value


class Sensor(_Base):
    """A sensor of the house."""

    entity_description: HecsSensor

    @property
    def native_value(self) -> Any:
        """The value."""
        return self._no_minus_nil(
            self.entity_description.value(self.hub, self.hub.data)
        )

    @property
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """More detail."""
        attrs = self.entity_description.attrs
        return attrs(self.hub, self.hub.data) if attrs else None


class PartEntity(_Base):
    """A sensor of one car, load or appliance."""

    entity_description: PartSensor

    def __init__(
        self,
        hub: HecsCoordinator,
        description: PartSensor,
        source: Any,
        part: str,
        name: str,
    ) -> None:
        """Keep the thing it reads from."""
        super().__init__(hub, description, part, name)
        self.source = source

    @property
    def native_value(self) -> Any:
        """The value."""
        return self._no_minus_nil(self.entity_description.value(self.source))

    @property
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """More detail."""
        attrs = self.entity_description.attrs
        return attrs(self.source) if attrs else None
