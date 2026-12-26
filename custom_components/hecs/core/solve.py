# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""One whole plan from its inputs: the battery, then the cars and loads.

Home Assistant runs this for every plan, and dev/replay_diagnostics.py runs the
same code on a saved one.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from typing import Any

from .battery import BatterySpec
from .planner import (
    SELF_USE,
    Booking,
    Job,
    Limits,
    Plan,
    PlanSlot,
    Slot,
    bill_plan,
    plan_battery,
    schedule_ranked,
)


def one_plan(
    has_battery: bool,
    slots: Sequence[Slot],
    soc: float,
    spec: BatterySpec,
    limits: Limits,
    flex: list[float] | None,
    options: dict[str, Any],
) -> Plan:
    """The plan with this much extra use in each slot."""
    if has_battery and spec.capacity > 0:
        return plan_battery(slots, soc, spec, limits, flex=flex, **options)
    plan = Plan(reason="There is no battery to run")
    for index, slot in enumerate(slots):
        extra = flex[index] if flex else 0.0
        net = slot.pv - slot.load - extra
        grid_out = min(max(net, 0.0), limits.export_kw * slot.hours)
        if slot.stopped:  # HECS holds this sun back, so it does not go out
            grid_out = 0.0
        grid_in = max(-net, 0.0)
        plan.cost += grid_in * slot.buy - grid_out * slot.earns
        plan.slots.append(
            PlanSlot(
                slot.start,
                slot.hours,
                SELF_USE,
                0.0,
                0.0,
                slot.pv,
                slot.load,
                extra,
                grid_in,
                grid_out,
                slot.buy,
                slot.sell,
                max(net - grid_out, 0.0),
            )
        )
    return bill_plan(plan, slots)


def solve(
    slots: Sequence[Slot],
    jobs: Sequence[Job],
    ahead: Collection[str],
    import_kw: float,
    make: Callable[[list[float] | None], Plan],
) -> tuple[Plan, list[Booking], Plan]:
    """The plan without the jobs, where they went, and the plan with them.

    make plans the battery with a given extra use in each slot. The jobs named in
    ahead may also have the sun that the plan would store.
    """
    base = make(None)
    if not jobs:
        return base, [], base
    bookings, flex = schedule_ranked(
        [j for j in jobs if j.key in ahead],
        [j for j in jobs if j.key not in ahead],
        slots,
        base,
        import_kw,
        make,
    )
    return base, bookings, make(flex)
