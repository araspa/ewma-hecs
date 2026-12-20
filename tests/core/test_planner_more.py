# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Goals by a set time, the charge taper, demand peaks, lost sun and stored value."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import (
    CHARGE,
    SELF_USE,
    Job,
    Limits,
    Slot,
    plan_battery,
    schedule,
    schedule_ranked,
    slot_cost,
    spare_energy,
    step,
    sun_to_battery,
)

SPEC = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=0.9)
START = datetime(2026, 7, 1, 0, 0, tzinfo=UTC)


def flat(count: int = 24, *, pv: float = 0.0, load: float = 0.5, buy: float = 0.30):
    return [
        Slot(START + timedelta(minutes=30 * i), 0.5, pv, load, buy, 0.02)
        for i in range(count)
    ]


def test_goal_is_reached_by_its_time_and_not_kept_after():
    # One price all day, so nothing but the goal is a reason to buy.
    slots = flat()
    slots[9] = replace(slots[9], goal_soc=80.0)
    plan = plan_battery(slots, 30, SPEC, Limits())
    assert plan.slots[9].soc >= 79.0
    assert any(s.action == CHARGE for s in plan.slots[:10])
    assert all(s.action != CHARGE for s in plan.slots[10:])
    assert plan.slots[-1].soc < 60  # it is used afterwards, not hoarded


def test_goal_buys_in_the_cheapest_slots_before_it():
    slots = flat()
    for index in (2, 3):
        slots[index] = replace(slots[index], buy=0.10)
    slots[9] = replace(slots[9], goal_soc=80.0)
    plan = plan_battery(slots, 30, SPEC, Limits())
    bought = {i: s.grid_in for i, s in enumerate(plan.slots) if s.action == CHARGE}
    # Two cheap slots cannot quite do it while the house also runs, so a small
    # top-up later is right. Nearly all of it is still bought cheap.
    assert {2, 3} <= set(bought)
    assert bought[2] + bought[3] >= 0.8 * sum(bought.values())
    assert plan.slots[9].soc >= 79.0


def test_goal_out_of_reach_gets_as_close_as_it_can():
    slots = flat()
    slots[0] = replace(slots[0], goal_soc=100.0)
    plan = plan_battery(slots, 10, SPEC, Limits())
    assert plan.action == CHARGE
    # 5 kW for half an hour, less the loss on the way in.
    assert plan.slots[0].soc == pytest.approx(10 + 25 * SPEC.one_way, abs=0.5)


def test_goal_above_the_top_of_the_battery_is_the_top():
    spec = replace(SPEC, max_soc=90)
    slots = flat()
    slots[6] = replace(slots[6], goal_soc=100.0)
    plan = plan_battery(slots, 50, spec, Limits())
    assert max(s.soc for s in plan.slots) <= 90.01
    assert plan.slots[6].soc >= 89.0


def test_no_goal_changes_nothing():
    slots = flat()
    assert plan_battery(slots, 30, SPEC, Limits()).action == SELF_USE


def test_taper_limits_the_charge_at_a_high_level():
    taper = tuple([5.0] * 18 + [1.0, 0.5])
    spec = replace(SPEC, taper=taper)
    slot = Slot(START, 0.5, 0.0, 0.0, 0.1, 0.0)
    low = step(slot, 0.0, 5.0, CHARGE, 1.0, spec, Limits())
    high = step(slot, 0.0, 9.2, CHARGE, 1.0, spec, Limits())
    top = step(slot, 0.0, 9.6, CHARGE, 1.0, spec, Limits())
    assert low[3] == pytest.approx(2.5)
    # 0.3 kWh to reach 95% at 1 kW, then the rest of the half hour at 0.5 kW
    first = 0.3 / spec.one_way
    assert high[3] == pytest.approx(first + 0.5 * (0.5 - first))
    assert top[3] == pytest.approx(0.25)


def test_taper_also_limits_what_the_sun_puts_in():
    spec = replace(SPEC, taper=tuple([5.0] * 19 + [0.4]))
    slot = Slot(START, 0.5, 3.0, 0.0, 0.3, 0.05)
    after, _, grid_out, charged, _ = step(slot, 0.0, 9.6, SELF_USE, 0.0, spec, Limits())
    assert charged == pytest.approx(0.2)
    assert grid_out == pytest.approx(2.8)
    assert after == pytest.approx(9.6 + 0.2 * spec.one_way)


def test_taper_unknown_buckets_use_the_rated_speed():
    spec = replace(SPEC, taper=tuple([0.0] * 20))
    assert spec.charge_limit(9.9) == 5
    assert replace(SPEC, taper=(9.0,) * 20).charge_limit(5.0) == 5  # never above rated
    assert SPEC.charge_limit(5.0) == 5


def test_taper_makes_the_plan_start_a_goal_earlier():
    slots = flat(12)
    slots[5] = replace(slots[5], goal_soc=100.0)
    quick = plan_battery(slots, 70, SPEC, Limits())
    slow = plan_battery(
        slots, 70, replace(SPEC, taper=tuple([5.0] * 16 + [1.0] * 4)), Limits()
    )
    first_quick = next(i for i, s in enumerate(quick.slots) if s.action == CHARGE)
    first_slow = next(i for i, s in enumerate(slow.slots) if s.action == CHARGE)
    assert first_slow < first_quick


def test_demand_peak_makes_the_battery_cover_the_window():
    # Cheap flat power, so without a demand charge the battery has no reason to run.
    slots = flat(12, load=2.0, buy=0.10)
    limits = Limits(allow_grid_charge=False, wear=0.2)
    plain = plan_battery(slots, 90, SPEC, limits)
    assert all(s.grid_in > 1.9 for s in plain.slots[:4])
    window = [replace(s, peak_kw=1.0) if 2 <= i < 6 else s for i, s in enumerate(slots)]
    capped = plan_battery(window, 90, SPEC, replace(limits, peak_cost=15.0))
    for index in range(2, 6):
        assert capped.slots[index].grid_in / 0.5 <= 1.01
    assert capped.slots[0].grid_in > 1.9  # outside the window nothing changes


def test_demand_peak_stops_grid_charging_in_the_window():
    slots = flat(12, load=0.25, buy=0.10)
    slots = [replace(s, buy=0.60) if i >= 8 else s for i, s in enumerate(slots)]
    window = [replace(s, peak_kw=1.0) if 4 <= i < 8 else s for i, s in enumerate(slots)]
    plan = plan_battery(window, 20, SPEC, Limits(peak_cost=15.0))
    assert any(s.action == CHARGE for s in plan.slots[:4])
    for index in range(4, 8):
        assert plan.slots[index].grid_in / 0.5 <= 1.01


def test_lost_sun_is_counted_and_is_not_battery_energy():
    limits = Limits(export_kw=2.0)
    slots = flat(4, pv=4.0, load=0.5)  # 7 kW of spare sun, 2 kW may leave
    plan = plan_battery(slots, 100, SPEC, limits)
    first = plan.slots[0]
    assert first.grid_out == pytest.approx(1.0)
    assert first.lost == pytest.approx(2.5)
    assert plan.lost == pytest.approx(10.0)
    assert sun_to_battery(plan)[0] == pytest.approx(0.0)
    assert spare_energy(plan)[0] == pytest.approx(3.5)


def test_no_export_limit_loses_nothing():
    plan = plan_battery(flat(4, pv=4.0, load=0.5), 100, SPEC, Limits())
    assert plan.lost == 0
    assert all(s.lost == 0 for s in plan.slots)


def test_lost_sun_is_free_and_used_first():
    slot = Slot(START, 0.5, 4.0, 0.5, 0.30, 0.10)
    assert slot_cost(slot, 3.5, 2.0, 2.5) == pytest.approx(0.0)
    assert slot_cost(slot, 3.5, 3.0, 2.5) == pytest.approx(0.5 * 0.10)
    assert slot_cost(slot, 3.5, 4.0, 2.5) == pytest.approx(1.0 * 0.10 + 0.5 * 0.30)
    assert slot_cost(slot, 3.5, 2.0) == pytest.approx(2.0 * 0.10)


def test_jobs_go_to_the_slots_where_sun_would_be_lost():
    # Same spare sun and same prices in every slot, but only two would lose any.
    slots = flat(6, pv=3.0, load=0.5)
    spare = [2.5] * 6
    lost = [0.0, 0.0, 0.0, 1.5, 1.5, 0.0]
    job = Job("pool", kw=2.0, kwh=2.0)
    bookings, total = schedule([job], slots, spare, lost=lost)
    assert set(bookings[0].slots) == {3, 4}
    assert bookings[0].cost == pytest.approx(0.0)
    assert sum(total) == pytest.approx(2.0)


def test_two_jobs_do_not_both_take_the_same_lost_sun():
    slots = flat(4, pv=3.0, load=0.5)
    jobs = [Job("a", kw=3.0, kwh=1.5), Job("b", kw=3.0, kwh=1.5)]
    bookings, _ = schedule(jobs, slots, [2.5] * 4, lost=[0.0, 1.5, 0.0, 0.0])
    assert bookings[0].cost == pytest.approx(0.0)
    assert bookings[1].cost == pytest.approx(1.5 * 0.02)


def test_ranked_booking_sees_lost_sun():
    limits = Limits(export_kw=1.0)
    slots = flat(6, pv=0.0, load=0.5)
    slots[3] = replace(slots[3], pv=4.0)
    plan = plan_battery(slots, 100, SPEC, limits)
    assert plan.slots[3].lost > 1.0  # the battery took some, the limit the rest
    bookings, _ = schedule_ranked([], [Job("car", kw=4.0, kwh=1.0)], slots, plan)
    assert set(bookings[0].slots) == {3}
    assert bookings[0].cost == pytest.approx(0.0)


def test_stored_value_follows_the_price_ahead():
    cheap = plan_battery(flat(buy=0.10), 50, SPEC, Limits(allow_grid_charge=False))
    dear = plan_battery(flat(buy=0.50), 50, SPEC, Limits(allow_grid_charge=False))
    assert cheap.stored_value == pytest.approx(0.10 * SPEC.one_way, abs=0.02)
    assert dear.stored_value == pytest.approx(0.50 * SPEC.one_way, abs=0.05)


def test_stored_value_is_never_negative():
    plan = plan_battery(flat(4, pv=5.0, load=0.1, buy=0.3), 100, SPEC, Limits())
    assert plan.stored_value is not None
    assert plan.stored_value >= 0


def test_charge_room_slows_inside_the_slot():
    taper = tuple([5.0] * 15 + [0.5] * 5)  # full speed up to 75%, then 0.5 kW
    spec = replace(SPEC, taper=taper)
    assert spec.charge_room(5.0, 0.5) == pytest.approx(2.5)  # nowhere near 75%
    first = 0.1 / spec.one_way  # kWh in to reach 75% from 74%
    assert spec.charge_room(7.4, 0.5) == pytest.approx(first + 0.5 * (0.5 - first / 5))
    assert spec.charge_room(8.0, 0.5) == pytest.approx(0.25)
    assert spec.charge_room(10.0, 0.5) == pytest.approx(0.25)  # the top bucket's speed
    assert spec.charge_room(7.4, 0.0) == 0.0
    assert SPEC.charge_room(7.4, 0.5) == pytest.approx(2.5)  # nothing learned


def test_a_half_hour_charge_across_the_slow_point_matches_the_taper():
    taper = tuple([5.0] * 15 + [0.5] * 5)
    spec = replace(SPEC, taper=taper)
    slot = Slot(START, 0.5, 0.0, 0.0, 0.10, 0.02)
    after = step(slot, 0.0, 7.4, CHARGE, 1.0, spec, Limits())
    first = 0.1 / spec.one_way
    want = 7.5 + (0.5 - first / 5) * 0.5 * spec.one_way
    assert after[0] == pytest.approx(want, abs=0.01)


def demand_day(load=2.0):
    slots = flat(12, load=load, buy=0.10)
    return [replace(s, peak_kw=1.0) if 2 <= i < 6 else s for i, s in enumerate(slots)]


def test_peak_over_is_the_one_new_high_the_month_would_see():
    # An empty battery cannot help: every window slot runs 4 kW, 3 kW over.
    limits = Limits(allow_grid_charge=False, peak_cost=15.0)
    plan = plan_battery(demand_day(), 10, SPEC, limits)
    assert plan.peak_over == pytest.approx(3.0, abs=0.05)
    # no window, or no demand charge: nothing to report
    assert plan_battery(flat(12), 50, SPEC, limits).peak_over == 0.0
    free = plan_battery(demand_day(), 10, SPEC, Limits(allow_grid_charge=False))
    assert free.peak_over == 0.0


def test_a_small_demand_charge_is_paid_once_not_once_per_slot():
    # Wear of $0.50 a kWh makes four slots of battery cover cost about $2.
    # A new high of 3 kW at $0.10 a kW costs $0.30, once. Buying is cheaper.
    limits = Limits(allow_grid_charge=False, wear=0.5, peak_cost=0.10)
    plan = plan_battery(demand_day(), 90, SPEC, limits)
    assert all(plan.slots[i].grid_in > 1.9 for i in range(2, 6))
    assert plan.peak_over == pytest.approx(3.0, abs=0.05)
    # A real demand charge still gets covered.
    dear = plan_battery(demand_day(), 90, SPEC, replace(limits, peak_cost=15.0))
    for index in range(2, 6):
        assert dear.slots[index].grid_in / 0.5 <= 1.01
    assert dear.peak_over == pytest.approx(0.0, abs=0.02)


def test_a_battery_too_small_for_the_window_is_not_worn_out_for_nothing():
    # Four kWh in hand cover two of the four window slots. The other two still
    # set a new high of 4 kW, so covering the first two buys nothing: the
    # battery is left alone and the new high is reported.
    limits = Limits(allow_grid_charge=False, wear=0.02, peak_cost=15.0)
    plan = plan_battery(demand_day(), 50, SPEC, limits)
    assert [round(plan.slots[i].grid_in / 0.5, 1) for i in range(2, 6)] == [4.0] * 4
    assert plan.slots[-1].soc == pytest.approx(50, abs=0.5)
    assert plan.peak_over == pytest.approx(3.0, abs=0.05)
    # With grid charging allowed it fills up first and covers the whole window.
    filled = plan_battery(
        demand_day(), 50, SPEC, replace(limits, allow_grid_charge=True)
    )
    assert filled.peak_over == pytest.approx(0.0, abs=0.02)
    for index in range(2, 6):
        assert filled.slots[index].grid_in / 0.5 <= 1.01


def test_stored_value_is_never_more_than_the_dearest_power_ahead():
    slots = flat(48, load=0.5, buy=0.30)
    storm = plan_battery(slots, 20, SPEC, Limits(storm_soc=80, import_kw=3))
    assert storm.stored_value is not None
    assert storm.stored_value <= 0.30 + 1e-9
    goal = [replace(s, goal_soc=100.0) if i == 47 else s for i, s in enumerate(slots)]
    held = plan_battery(goal, 20, SPEC, Limits(allow_grid_charge=False))
    assert held.stored_value is not None
    assert held.stored_value <= 0.30 + 1e-9


def test_may_charge_lets_one_slot_buy_with_grid_charging_off():
    # Grid charging is off for the plan, but the slots before the goal may buy.
    slots = flat()
    slots = [
        replace(s, may_charge=True if i <= 9 else None, goal_soc=80.0 * (i == 9))
        for i, s in enumerate(slots)
    ]
    plan = plan_battery(slots, 30, SPEC, Limits(allow_grid_charge=False))
    assert plan.slots[9].soc >= 79.0
    assert all(p.action != CHARGE for p in plan.slots[10:])


def test_may_charge_false_stops_buying_with_grid_charging_on():
    slots = flat()
    slots[9] = replace(slots[9], goal_soc=80.0)
    slots = [replace(s, may_charge=False) for s in slots]
    plan = plan_battery(slots, 30, SPEC, Limits())
    assert all(p.action != CHARGE for p in plan.slots)
    assert plan.slots[9].soc < 40.0


def test_may_charge_none_changes_nothing():
    slots = flat()
    slots[9] = replace(slots[9], goal_soc=80.0)
    for limits in (Limits(), Limits(allow_grid_charge=False)):
        same = [replace(s, may_charge=None) for s in slots]
        assert plan_battery(same, 30, SPEC, limits) == plan_battery(
            slots, 30, SPEC, limits
        )


def test_goal_out_of_reach_with_grid_charging_off_and_no_may_charge():
    slots = flat()
    slots[9] = replace(slots[9], goal_soc=80.0)
    plan = plan_battery(slots, 30, SPEC, Limits(allow_grid_charge=False))
    assert all(p.action != CHARGE for p in plan.slots)
