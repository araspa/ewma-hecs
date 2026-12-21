# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Stress a fixed schedule under a continuous poor-solar, high-load forecast."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from .battery import BatterySpec
from .planner import CHARGE, Limits, Plan, Slot, step, three_days


def weather_risk(
    slots: Sequence[Slot],
    plan: Plan,
    soc: float,
    spec: BatterySpec,
    limits: Limits,
    solar_error: float,
    load_error: float,
) -> dict[str, float] | None:
    """Replay the planned power with less sun and more base demand.

    Keep deferred work constant. Do not promise relief from a future replan.
    Treat storm reserve as unavailable even for self-use.
    """
    if (
        not slots
        or len(slots) != len(plan.slots)
        or spec.capacity <= 0
        or not 0 <= soc <= 100
    ):
        return None
    _, sun, use = three_days(solar_error, load_error)[0]
    high = max(s.buy for s in slots)
    spread = high > min(s.buy for s in slots)
    e = soc * spec.capacity / 100
    low = e
    limits = replace(limits, reserve_soc=max(limits.reserve_soc, limits.storm_soc))
    bought = peak = spill = expected = hours = 0.0
    for s, order in zip(slots, plan.slots, strict=True):
        if s.hours <= 0 or s.start != order.start or s.hours != order.hours:
            return None
        bad = replace(s, pv=s.pv * sun, load=s.load * use)
        fraction = 0.0
        if order.action == CHARGE:
            fraction = min(
                1.0,
                order.charge_kw * s.hours / max(spec.charge_room(e, s.hours), 1e-12),
            )
        e, gi, go, ci, co = step(
            bad, order.flex, e, order.action, fraction, spec, limits
        )
        bought += gi
        expected += order.grid_in
        low = min(e, low)
        hours += s.hours
        if spread and s.buy == high:
            peak += gi
        spill += max(0.0, bad.pv - bad.load - order.flex + co - ci - go)
    return {
        "horizon_hours": round(hours, 2),
        "solar_pct": round(sun * 100, 1),
        "base_load_pct": round(use * 100, 1),
        "minimum_soc_pct": round(100 * low / spec.capacity, 1),
        "projected_peak_import_kwh": round(peak, 3),
        "extra_import_kwh": round(bought - expected, 3),
        "spill_kwh": round(spill, 3),
        "headroom_kwh": round(
            max(0.0, spec.max_soc - soc) * spec.capacity / (100 * spec.one_way), 3
        ),
    }
