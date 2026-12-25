# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import (
    CHARGE,
    EXPORT,
    HOLD,
    SELF_USE,
    Job,
    Limits,
    Plan,
    PlanSlot,
    Slot,
    caution,
    plan_battery,
    runs_low_at,
    schedule,
    spare_energy,
    step,
    three_days,
)

from .effort import LINES_A_STEP, effort

SPEC = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=0.9)
START = datetime(2026, 7, 1, 0, 0, tzinfo=UTC)


def price(hour: float) -> float:
    if 9 <= hour < 15:
        return 0.09
    if 15 <= hour < 21:
        return 0.55
    return 0.24


def day(pv_peak: float = 0.0, start_hour: int = 9, hours: int = 24, load=1.0):
    slots = []
    for i in range(hours * 2):
        when = START + timedelta(hours=start_hour, minutes=30 * i)
        hour = when.hour + when.minute / 60
        sun = max(0.0, 1 - abs(hour - 12) / 6)
        slots.append(
            Slot(when, 0.5, pv_peak * sun * 0.5, load * 0.5, price(hour), 0.02)
        )
    return slots


def test_buys_cheap_before_peak_and_never_during():
    plan = plan_battery(day(), 20, SPEC, Limits())
    assert any(s.action == CHARGE for s in plan.slots)
    assert all(s.buy < 0.2 for s in plan.slots if s.action == CHARGE)
    peak = [s for s in plan.slots if s.buy > 0.5]
    assert sum(s.grid_in for s in peak) < 1.0


@pytest.mark.parametrize("soc", [30, 60, 85, 95])
def test_stops_grid_charging_when_the_sun_can_do_it(soc):
    # A dear spell on a sunny day, just after a charge from the grid. Charging at the
    # rate of the spare sun costs nothing on paper, but a cloud would turn it into
    # buying at the highest price.
    slots = [replace(s, buy=0.9 if i < 4 else s.buy) for i, s in enumerate(day(8))]
    plan = plan_battery(slots, soc, SPEC, Limits(), previous=CHARGE)
    assert plan.action == SELF_USE


@pytest.mark.parametrize("previous", [None, SELF_USE, HOLD, CHARGE, EXPORT])
def test_never_charges_from_the_grid_at_the_highest_price(previous):
    rng = random.Random(7)
    for _ in range(40):
        slots = [
            replace(s, buy=rng.choice([0.1, 0.2, 0.3, 0.5]), pv=s.pv * rng.random())
            for s in day(rng.uniform(0, 10), start_hour=rng.randrange(24))
        ]
        slots[0] = replace(slots[0], buy=0.5)
        plan = plan_battery(
            slots,
            rng.uniform(5, 100),
            SPEC,
            Limits(allow_export=rng.random() < 0.5),
            sun_short=rng.uniform(0, 0.6),
            load_extra=rng.uniform(0, 0.5),
            margin_kwh=rng.uniform(0, 2),
            previous=previous,
        )
        assert plan.action != CHARGE
        assert all(s.action != CHARGE for s in plan.slots if s.buy == 0.5)


def test_finishes_buying_before_the_price_rises():
    plan = plan_battery(day(), 20, SPEC, Limits())
    last = max(s.start for s in plan.slots[:12] if s.action == CHARGE)
    assert last.hour < 14


def test_sunny_day_needs_no_grid():
    plan = plan_battery(day(pv_peak=8), 20, SPEC, Limits(), sun_short=0.2)
    assert all(s.action != CHARGE for s in plan.slots[:12])


def test_caution_makes_it_buy_for_a_marginal_day():
    slots = day(pv_peak=3.2)
    relaxed = plan_battery(slots, 20, SPEC, Limits())
    careful = plan_battery(slots, 20, SPEC, Limits(), sun_short=0.6, load_extra=0.3)

    def bought(plan: Plan) -> float:
        return sum(s.grid_in for s in plan.slots[:12])

    assert bought(careful) > bought(relaxed)


def test_holds_the_battery_for_peak_when_it_is_short():
    slots = day(start_hour=21, hours=24, load=0.6)
    # Buying is off, so what is in the battery has to be rationed.
    plan = plan_battery(slots, 40, SPEC, Limits(allow_grid_charge=False))
    peak = [s for s in plan.slots if s.buy > 0.5]
    assert any(s.action == HOLD for s in plan.slots)
    assert sum(s.grid_in for s in peak) < sum(s.load for s in peak) * 0.3


def test_flat_tariff_never_grid_charges():
    slots = [
        Slot(START + timedelta(minutes=30 * i), 0.5, 0, 0.5, 0.33, 0.03)
        for i in range(48)
    ]
    plan = plan_battery(slots, 50, SPEC, Limits())
    assert {s.action for s in plan.slots} == {SELF_USE}


def test_the_sentence_leaves_the_sun_out_at_night():
    def flat(pv: float) -> list[Slot]:
        return [
            Slot(START + timedelta(minutes=30 * i), 0.5, pv, 0.5, 0.33, 0.03)
            for i in range(48)
        ]

    night = plan_battery(flat(0.0), 50, SPEC, Limits())
    assert night.reason == "The plan expects the battery to supply the house"
    dusk = plan_battery(flat(0.2), 50, SPEC, Limits())
    assert dusk.reason == "The plan expects solar and battery power to supply the house"
    empty = plan_battery(flat(0.0), 0, SPEC, Limits())
    assert (
        empty.reason
        == "The plan expects the grid to supply the house at the battery reserve"
    )
    surplus = plan_battery(flat(2.0), 50, SPEC, Limits())
    assert surplus.slots[0].charge_kw > 0
    assert (
        surplus.reason
        == "The plan expects solar to supply the house and charge the battery"
    )


def test_the_sentence_matches_the_actual_power_flows():
    full = plan_battery([Slot(START, 1, 3, 1, 0.3, 0.05)], 100, SPEC, Limits())
    assert full.slots[0].grid_out == 2
    assert "filling" not in full.reason
    assert "grid" in full.reason
    capped = plan_battery([Slot(START, 1, 0, 12, 0.3, 0.05)], 100, SPEC, Limits())
    assert capped.slots[0].soc > 40
    assert "reserve" not in capped.reason
    assert "battery" in capped.reason
    assert "grid" in capped.reason


def test_previous_sale_does_not_force_export_when_only_the_house_is_supplied():
    slot = Slot(START, 0.5, 0, 0.2, 0.3, 0.5)
    limits = Limits(allow_export=True, export_kw=0.0)
    plan = plan_battery([slot], 80, SPEC, limits, previous=EXPORT)
    assert plan.slots[0].grid_out == 0.0
    assert plan.action == SELF_USE


def test_export_only_when_allowed_and_worth_it():
    slots = day(start_hour=9, hours=30, load=0.2)
    slots = [
        Slot(s.start, s.hours, 0, s.load, s.buy, 0.9 if s.start.hour == 18 else 0.02)
        for s in slots
    ]
    off = plan_battery(slots, 90, SPEC, Limits())
    on = plan_battery(slots, 90, SPEC, Limits(allow_export=True))
    assert all(s.action != EXPORT for s in off.slots)
    sold = [s.start.hour for s in on.slots if s.action == EXPORT]
    assert sold
    assert set(sold) == {18}


def test_an_empty_battery_stops_selling():
    """What it did before may break a tie, but not keep an order going for nothing."""
    slots = [replace(s, buy=0.3, sell=0.05) for s in day(start_hour=19)]
    limits = Limits(allow_export=True, reserve_soc=10)
    for soc in (5, 10):
        plan = plan_battery(slots, soc, SPEC, limits, previous=EXPORT)
        assert plan.action != EXPORT


def test_holding_ends_when_there_is_nothing_to_save_for():
    """Flat prices: the energy is worth the same now and later, so use it."""
    slots = [replace(s, buy=0.3, sell=0.05) for s in day(start_hour=2)]
    plan = plan_battery(slots, 80, SPEC, Limits(), previous=HOLD)
    assert plan.action == SELF_USE


def test_main_breaker_limit_is_respected():
    limits = Limits(import_kw=3)
    plan = plan_battery(day(load=2), 10, SPEC, limits)
    assert max(s.grid_in for s in plan.slots if s.action == CHARGE) <= 1.5 + 1e-9


def test_storm_reserve_buys_even_at_peak():
    slots = day(start_hour=16, hours=12)
    plan = plan_battery(slots, 30, SPEC, Limits(storm_soc=80))
    assert plan.action == CHARGE
    assert "storm" in plan.reason


def test_negative_prices_fill_the_battery():
    slots = [
        Slot(START + timedelta(minutes=30 * i), 0.5, 0, 0.5, -0.05 if i < 4 else 0.3, 0)
        for i in range(24)
    ]
    plan = plan_battery(slots, 20, SPEC, Limits())
    assert all(s.action == CHARGE for s in plan.slots[:3])


def test_energy_is_conserved_in_every_slot():
    for action in (SELF_USE, HOLD, CHARGE, EXPORT):
        for soc in (0, 1, 5, 9.9, 10):
            for pv, load in ((0, 1), (3, 1), (1, 3), (0, 0)):
                slot = Slot(START, 0.5, pv, load, 0.2, 0.05)
                after, grid_in, grid_out, charge, discharge = step(
                    slot, 0.2, soc, action, 1.0, SPEC, Limits(allow_export=True)
                )
                assert pv + grid_in + discharge == pytest.approx(
                    load + 0.2 + grid_out + charge
                )
                assert -1e-9 <= after <= 10 + 1e-9
                lost = soc + charge - discharge - after
                assert lost >= -1e-9


def test_no_battery_gives_an_empty_plan():
    empty = BatterySpec(capacity=0, max_charge=0, max_discharge=0)
    assert plan_battery(day(), 0, empty, Limits()).slots == []
    assert plan_battery([], 50, SPEC, Limits()).slots == []


def test_caution_rule():
    assert caution(0.46, 0.06) == pytest.approx(1.19, abs=0.05)
    assert caution(0, 0.1) == 0
    assert caution(0.01, 1) == 0
    assert caution(9, 0.001) < 1.7


def test_jobs_take_spare_sun_then_cheap_power():
    slots = day(pv_peak=6, start_hour=6)
    spare = [max(s.pv - s.load, 0) for s in slots]
    jobs = [
        Job("pool", 1.0, 2.0, solar_only=True),
        Job("car", 7.0, 14.0, latest=slots[0].start + timedelta(hours=24)),
    ]
    bookings, total = schedule(jobs, slots, spare)
    pool, car = bookings
    assert pool.short == 0
    assert all(spare[i] > 0 for i in pool.slots)
    assert all(slots[i].buy < 0.2 for i in car.slots)
    assert sum(total) == pytest.approx(16.0)


def test_contiguous_job_stays_in_one_piece():
    slots = day(start_hour=6)
    bookings, _ = schedule([Job("wash", 2, 2.0, contiguous=True)], slots, [0.0] * 48)
    used = sorted(bookings[0].slots)
    assert used == list(range(used[0], used[0] + len(used)))
    assert bookings[0].starts(slots).hour in range(9, 15)


def test_job_reports_what_did_not_fit():
    slots = day(hours=2)
    bookings, _ = schedule([Job("car", 2, 50)], slots, [0.0] * 4)
    assert bookings[0].short == pytest.approx(46)


def test_a_deadline_inside_a_slot_books_only_the_time_before_it():
    slots = day(hours=2, start_hour=6)[:4]  # 06:00 to 08:00, cheapest from 07:00
    slots[2] = replace(slots[2], buy=0.05)
    latest = slots[2].start + timedelta(minutes=15)
    bookings, total = schedule([Job("wash", 2.0, 2.0, latest=latest)], slots, [0.0] * 4)
    assert total[2] == pytest.approx(0.5)  # 2 kW for the 15 minutes left
    assert total[3] == 0.0
    assert bookings[0].short == pytest.approx(0.0)


def test_two_jobs_cannot_use_the_whole_slots_sun_and_grid_before_a_deadline():
    # 15 minutes of a 30 minute slot. At 2 kW of sun plus 2 kW from
    # the grid, the first car can use only 1 kWh and the second must wait.
    slot = Slot(START, 0.5, 1.0, 0, 0.3, 0.05)
    deadline = START + timedelta(minutes=15)
    cars = [Job(k, 7, 3, latest=deadline) for k in ("one", "two")]
    bookings, total = schedule(cars, [slot], [1.0], import_kw=2)
    assert total == pytest.approx([1.0])
    assert bookings[0].cost == pytest.approx(0.5 * (0.3 + 0.05))
    assert bookings[1].short == 3


def _plan(points: list[tuple[float, float]]) -> Plan:
    """A plan from (soc at the end of the slot, price to buy) pairs."""
    return Plan(
        slots=[
            PlanSlot(
                START + timedelta(minutes=30 * i),
                0.5,
                SELF_USE,
                0.0,
                soc,
                0.0,
                0.5,
                0.0,
                0.0,
                0.0,
                buy,
                0.0,
            )
            for i, (soc, buy) in enumerate(points)
        ]
    )


def test_reaching_the_reserve_on_the_cheapest_power_is_not_running_low():
    planned = _plan([(50, 0.30), (20, 0.30), (11, 0.08), (11, 0.08), (40, 0.08)])
    assert runs_low_at(planned, 11) is None
    flat = _plan([(50, 0.30), (11, 0.30), (11, 0.30)])
    assert runs_low_at(flat, 11) == flat.slots[1].start
    dear = _plan([(50, 0.08), (11, 0.08), (11, 0.55), (30, 0.08)])
    assert runs_low_at(dear, 11) == dear.slots[2].start
    assert runs_low_at(Plan(), 11) is None


def test_spare_energy_ignores_battery_exports():
    plan = plan_battery(day(pv_peak=20), 90, SPEC, Limits())
    assert sum(spare_energy(plan)) > 0


def test_planning_is_quick_enough() -> None:
    """One plan does the work of one plan, on a slow machine and on a fast one."""
    slots = day(pv_peak=5, hours=36)
    plan, steps, lines = effort(
        lambda: plan_battery(slots, 50, SPEC, Limits(allow_export=True)), step
    )
    assert len(plan.slots) == 72
    # Six choices a slot: self-use, hold, three charge rates and selling. The table
    # tries each at 41 battery levels in the 71 later slots, the plan itself tries
    # each once in all 72: 71 x 41 x 6 + 72 x 6.
    assert 0 < steps <= 17_898
    assert lines <= LINES_A_STEP * steps


# ------------------------------------------------------- several possible days


def test_three_days_weigh_the_same_when_nothing_leans() -> None:
    poor, usual, good = three_days(0.2, 0.1)
    assert poor[0] == pytest.approx(good[0])
    assert poor[0] + usual[0] + good[0] == pytest.approx(1)
    assert usual[1:] == (1.0, 1.0)
    assert poor[1] < 1 < poor[2]  # less sun and more use
    assert good[1] > 1 > good[2]


def test_a_lean_makes_the_poor_day_count_for_more() -> None:
    poor, usual, good = three_days(0.2, 0.1, lean=1.5)
    assert poor[0] > good[0]
    assert poor[0] + usual[0] + good[0] == pytest.approx(1)
    assert min(poor[0], usual[0], good[0]) > 0
    for lean in (0.01, 100.0):
        weights = [w for w, _, _ in three_days(0.2, 0.1, lean=lean)]
        assert min(weights) > 0
        assert sum(weights) == pytest.approx(1)


def test_a_forecast_is_never_taken_to_be_hopeless() -> None:
    poor, _, good = three_days(5.0, 5.0)
    assert poor[1] > 0.3
    assert good[2] > 0.3


def test_no_doubt_gives_the_plain_plan() -> None:
    slots = day(pv_peak=3)
    plain = plan_battery(slots, 20, SPEC, Limits())
    same = plan_battery(slots, 20, SPEC, Limits(), scenarios=three_days(0, 0))
    assert [s.action for s in same.slots] == [s.action for s in plain.slots]
    assert same.cost == pytest.approx(plain.cost)


def test_doubt_buys_more_ahead_of_a_dear_evening() -> None:
    slots = day(pv_peak=3)
    plain = plan_battery(slots, 20, SPEC, Limits())
    unsure = plan_battery(slots, 20, SPEC, Limits(), scenarios=three_days(0.35, 0.35))
    leaning = plan_battery(
        slots, 20, SPEC, Limits(), scenarios=three_days(0.35, 0.35, lean=3)
    )

    def bought_cheap(plan: Plan) -> float:
        low = min(s.buy for s in slots)
        return sum(s.grid_in for s in plan.slots if s.buy == low)

    assert bought_cheap(unsure) >= bought_cheap(plain)
    assert bought_cheap(leaning) >= bought_cheap(unsure)
    assert bought_cheap(leaning) > bought_cheap(plain)
