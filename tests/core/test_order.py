# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Who gets the spare sun, and how the home battery hands it over."""

from datetime import timedelta

import pytest

from custom_components.hecs.core import ev
from custom_components.hecs.core.ev import Handover, SiteState
from custom_components.hecs.core.planner import (
    SELF_USE,
    Job,
    Plan,
    PlanSlot,
    Slot,
    schedule,
    schedule_ranked,
    spare_energy,
    sun_to_battery,
)

from .test_planner import START

MOST = 5.0  # the fastest the test battery charges, kW


def site(ts=0.0, export=0.0, imp=0.0, **kw):
    return SiteState(ts=ts, export_kw=export, import_kw=imp, **kw)


# ---------------------------------------------------------------- the share


@pytest.mark.parametrize(
    ("soc", "share"),
    [
        (None, 1.0),
        (20, 0.0),
        (79.9, 0.0),
        (80, 0.0),
        (87.5, 0.5),
        (95, 1.0),
        (100, 1.0),
    ],
)
def test_the_share_grows_evenly_between_the_two_levels(soc, share):
    assert ev.handover(soc, 80, 95) == pytest.approx(share)


def test_the_same_level_twice_is_one_step():
    assert ev.handover(79.9, 80, 80) == 0.0
    assert ev.handover(80, 80, 80) == 1.0


def test_surplus_counts_sun_that_is_sold_used_and_stored():
    here = site(export=0.4, battery_in_kw=3, battery_soc=50)
    assert ev.surplus(here, 1.5) == pytest.approx(4.9)
    buying = site(imp=1.0, battery_out_kw=0.5, battery_soc=50)
    assert ev.surplus(buying, 0.0) == pytest.approx(-1.5)


def test_power_bought_for_the_battery_is_not_sun():
    """Charging from the grid is neither spare sun nor a shortage."""
    here = site(imp=3.0, battery_in_kw=3.0, battery_soc=50, grid_charging_kw=3.0)
    assert ev.sun_into_battery(here) == 0.0
    assert ev.surplus(here, 0.0) == pytest.approx(0.0)


# ------------------------------------------------------- what the battery keeps


def test_one_step_is_what_it_always_was():
    """Below the level the battery keeps what it takes, above it nothing."""
    low = site(export=0.2, battery_in_kw=3, battery_soc=50)
    high = site(export=0.2, battery_in_kw=3, battery_soc=90)
    for here in (low, high):
        share = ev.handover(here.battery_soc, 80, 80)
        left = ev.surplus(here, 0)
        kept = Handover().keep(here, left, share, MOST, gradual=False)
        assert left - kept == pytest.approx(ev.spare_for_cars(here, 0))
    assert ev.spare_for_cars(low, 0) == pytest.approx(0.2)
    assert ev.spare_for_cars(high, 0) == pytest.approx(3.2)


def test_the_battery_keeps_its_part_of_all_the_sun():
    """A third on offer at 85%: the car gets 1.67 kW of 5, before and after it starts."""
    share = ev.handover(85, 80, 95)
    hand = Handover()
    before = site(battery_in_kw=5.0, battery_soc=85)
    kept = hand.keep(before, ev.surplus(before, 0.0), share, MOST)
    assert kept == pytest.approx(5.0 * 2 / 3)
    # The car took its 1.67 kW, so the battery now gets less. Nothing changes.
    after = site(ts=30, battery_in_kw=5.0 - 1.67, battery_soc=85)
    left = ev.surplus(after, 1.67)
    assert left == pytest.approx(5.0)
    assert left - hand.keep(after, left, share, MOST) == pytest.approx(5.0 / 3)


def test_less_sun_takes_from_the_car_too():
    """A car that kept its power when the sun fell would rob the battery."""
    share = ev.handover(85, 80, 95)
    hand = Handover()
    here = site(battery_in_kw=0.33, battery_soc=85)  # 2 kW of sun, car still at 1.67
    left = ev.surplus(here, 1.67)
    assert left - hand.keep(here, left, share, MOST) == pytest.approx(2.0 / 3)


def test_the_battery_never_keeps_more_than_it_can_charge():
    share = ev.handover(50, 80, 95)
    here = site(export=3.0, battery_in_kw=5.0, battery_soc=50)
    assert Handover().keep(here, 8.0, share, MOST) == pytest.approx(5.0)


def test_nothing_is_kept_when_power_is_bought():
    here = site(imp=1.0, battery_soc=50)
    assert Handover().keep(here, -1.0, 0.0, MOST) == 0.0


def test_a_battery_that_takes_less_does_not_get_more():
    """Near full it takes 2 kW of 5. The car gets the rest and keeps it."""
    share, hand = ev.handover(85, 80, 95), Handover()
    for ts in (0, 30, 60):
        slow = site(ts=ts, export=3.0, battery_in_kw=2.0, battery_soc=85)
        kept = hand.keep(slow, ev.surplus(slow, 0.0), share, MOST)
    assert hand.takes_kw == pytest.approx(2.0)
    assert kept == pytest.approx(2.0 * 2 / 3)
    # The car now uses what was sold. Nothing is sold, and nothing swaps back.
    taken = 5.0 - kept
    later = site(ts=90, battery_in_kw=kept, battery_soc=85)
    left = ev.surplus(later, taken)
    assert left - hand.keep(later, left, share, MOST) == pytest.approx(taken)


def test_one_odd_reading_is_not_believed():
    share, hand = ev.handover(85, 80, 95), Handover()
    blip = site(ts=0, export=3.0, battery_in_kw=2.0, battery_soc=85)
    assert hand.keep(blip, 5.0, share, MOST) == pytest.approx(5.0 * 2 / 3)
    calm = site(ts=30, battery_in_kw=5.0, battery_soc=85)
    assert hand.keep(calm, 5.0, share, MOST) == pytest.approx(5.0 * 2 / 3)
    assert hand.takes_kw is None


def learned() -> Handover:
    hand = Handover()
    for ts in (0, 30):
        hand.keep(
            site(ts=ts, export=3.0, battery_in_kw=2.0, battery_soc=85), 5.0, 0.0, MOST
        )
    assert hand.takes_kw == pytest.approx(2.0)
    return hand


@pytest.mark.parametrize(
    "now",
    [
        site(ts=60, battery_in_kw=2.5, battery_soc=85),  # it takes more again
        site(ts=60, battery_in_kw=1.0, battery_soc=83.5),  # it has been used since
        site(ts=60, battery_in_kw=1.0, battery_soc=None),  # no reading
    ],
)
def test_what_the_battery_took_is_forgotten(now):
    hand = learned()
    hand.keep(now, 5.0, 0.0, MOST)
    assert hand.takes_kw is None


def test_now_and_then_the_battery_is_offered_a_little_more():
    """A car that takes the rest hides whether the battery could take more."""
    hand, later = learned(), 30 + ev.REMEMBER_S
    still = {"battery_in_kw": 2.0, "battery_soc": 85}
    assert hand.keep(site(ts=later - 30, **still), 5.0, 0.0, MOST) == 2.0
    assert hand.keep(site(ts=later, **still), 5.0, 0.0, MOST) == 2.5
    assert hand.keep(site(ts=later + 150, **still), 5.0, 0.0, MOST) == 2.5
    # It did not take it, so nothing changes for another quarter of an hour.
    assert hand.keep(site(ts=later + ev.ASK_FOR_S, **still), 5.0, 0.0, MOST) == 2.0
    assert hand.keep(site(ts=later + 600, **still), 5.0, 0.0, MOST) == 2.0


def test_a_battery_that_takes_the_extra_gets_it_all_again():
    hand, later = learned(), 30 + ev.REMEMBER_S
    hand.keep(site(ts=later, battery_in_kw=2.0, battery_soc=85), 5.0, 0.0, MOST)
    more = site(ts=later + ev.ASK_FOR_S, battery_in_kw=2.15, battery_soc=85)
    assert hand.keep(more, 5.0, 0.0, MOST) == 5.0
    assert hand.takes_kw is None


def test_sold_sun_while_it_is_offered_more_settles_it_at_once():
    hand, later = learned(), 30 + ev.REMEMBER_S
    hand.keep(site(ts=later, battery_in_kw=2.0, battery_soc=85), 5.0, 0.0, MOST)
    for ts in (later + 30, later + 60):
        sold = site(ts=ts, export=0.5, battery_in_kw=2.0, battery_soc=85)
        kept = hand.keep(sold, 5.0, 0.0, MOST)
    assert kept == 2.0
    assert hand.asked_at is None


def test_a_charge_power_typed_too_small_does_not_give_the_sun_away():
    """The battery takes 5 kW, but 3 was typed in. Below the first level it keeps 5."""
    hand = Handover()
    fast = site(battery_in_kw=5.0, battery_soc=50)
    assert hand.keep(fast, 5.0, 0.0, 3.0) == 5.0
    # A car on full power took the sun for a while. The battery's part stays 5.
    busy = site(ts=30, battery_in_kw=0.0, battery_soc=50)
    assert hand.keep(busy, 5.0, 0.0, 3.0) == 5.0


def test_a_new_order_for_the_battery_forgets_too():
    hand = learned()
    hand.forget()
    assert hand.takes_kw is None
    assert hand.sold_since is None


# ---------------------------------------------------------------- the order


def test_the_usual_order_is_battery_cars_then_the_rest():
    assert ev.spare_order(None, ["a", "b"], ["pool"]) == ["battery", "a", "b", "pool"]
    assert ev.spare_order([], ["a"], ["pool"], battery=False) == ["a", "pool"]


def test_a_saved_order_is_followed():
    saved = ["pool", "battery", "b", "a"]
    assert ev.spare_order(saved, ["a", "b"], ["pool"]) == saved


def test_a_saved_order_copes_with_changes():
    """Gone or doubled names are skipped, and new ones come last."""
    saved = ["gone", "pool", "pool", "battery", "a"]
    assert ev.spare_order(saved, ["a", "new"], ["pool", "heater"]) == [
        "pool",
        "battery",
        "a",
        "new",
        "heater",
    ]


def test_a_new_car_joins_the_cars_and_not_the_end():
    saved = ["battery", "a", "pool"]
    assert ev.spare_order(saved, ["a", "new"], ["pool"]) == [
        "battery",
        "a",
        "new",
        "pool",
    ]
    assert ev.spare_order(["pool", "battery"], ["new"], ["pool"]) == [
        "pool",
        "battery",
        "new",
    ]
    assert ev.spare_order(["pool"], ["new"], ["pool"], battery=False) == [
        "new",
        "pool",
    ]


def test_a_battery_added_later_comes_first():
    assert ev.spare_order(["pool", "a"], ["a"], ["pool"]) == ["battery", "pool", "a"]
    assert ev.spare_order(["battery", "a"], ["a"], [], battery=False) == ["a"]


# ------------------------------------------------------------------ the plan


def plan_of(rows):
    """A plan from (pv, load, grid_in, grid_out) in kWh per hour."""
    slots, done = [], []
    for hour, (pv, load, grid_in, grid_out) in enumerate(rows):
        when = START + timedelta(hours=hour)
        slots.append(Slot(when, 1.0, pv, load, 0.30, 0.05))
        done.append(
            PlanSlot(
                when,
                1.0,
                SELF_USE,
                0.0,
                50.0,
                pv,
                load,
                0.0,
                grid_in,
                grid_out,
                0.30,
                0.05,
            )
        )
    return slots, Plan(slots=done)


def test_sun_the_plan_stores():
    _, plan = plan_of([(0, 1, 1, 0), (4, 1, 0, 0), (6, 1, 0, 2)])
    assert sun_to_battery(plan) == [0.0, 3.0, 3.0]
    assert spare_energy(plan) == [0.0, 0.0, 2.0]


def test_nothing_ahead_of_the_battery_is_the_usual_booking():
    slots, plan = plan_of([(0, 1, 1, 0), (4, 1, 0, 0), (6, 1, 0, 2)])
    jobs = [Job("car", 3.0, 5.0), Job("pool", 1.0, 2.0)]
    usual = schedule(
        jobs, slots, spare_energy(plan), 10.0, [s.grid_in for s in plan.slots]
    )
    assert schedule_ranked([], jobs, slots, plan, 10.0) == usual


def test_ahead_of_the_battery_also_gets_the_stored_sun():
    slots, plan = plan_of([(0, 1, 1, 0), (4, 1, 0, 0), (6, 1, 0, 2)])
    car = Job("car", 3.0, 5.0)
    (after,), _ = schedule_ranked([], [car], slots, plan, 10.0)
    (ahead,), total = schedule_ranked([car], [], slots, plan, 10.0)
    assert after.slots == {2: 3.0, 0: 2.0}  # 2 kWh of sold sun, the rest bought
    assert after.cost == pytest.approx(2 * 0.05 + 3 * 0.30)
    assert ahead.slots == {1: 3.0, 2: 2.0}  # all of it sun
    assert ahead.cost == pytest.approx(5 * 0.05)
    assert total == [0.0, 3.0, 2.0]


def test_what_comes_after_gets_only_what_is_left_of_the_sold_sun():
    slots, plan = plan_of([(0, 1, 1, 0), (4, 1, 0, 0), (6, 1, 0, 2)])
    car, pool = Job("car", 3.0, 6.0), Job("pool", 1.0, 2.0)
    (first, second), total = schedule_ranked([car], [pool], slots, plan, 10.0)
    assert first.key == "car"
    assert first.slots == {1: 3.0, 2: 3.0}
    # The car used the 2 kWh that would have been sold at noon, so the pool buys.
    assert second.cost == pytest.approx(2 * 0.30)
    assert sum(total) == pytest.approx(8.0)


def test_what_comes_after_is_booked_on_the_plan_made_again():
    """Sun the car took in the morning leaves room in the battery after noon.

    So the sun the first plan sold at noon is stored now, and the pool cannot
    count on it.
    """
    slots, plan = plan_of([(0, 1, 1, 0), (4, 1, 0, 0), (6, 1, 0, 3)])
    _, stores_it = plan_of([(0, 1, 1, 0), (4, 1, 0, 0), (6, 1, 0, 0)])
    car, pool = Job("car", 3.0, 3.0), Job("pool", 1.0, 2.0)
    asked = []

    def again(took):
        asked.append(list(took))
        return stores_it

    (_, naive), _ = schedule_ranked([car], [pool], slots, plan, 10.0)
    (first, second), total = schedule_ranked([car], [pool], slots, plan, 10.0, again)
    assert first.slots == {1: 3.0}
    assert asked == [[0.0, 3.0, 0.0]]
    assert naive.cost == pytest.approx(0.05 + 0.30)  # one hour on sun that is gone
    assert second.cost == pytest.approx(2 * 0.30)
    assert sum(total) == pytest.approx(5.0)


def test_the_plan_is_not_made_again_for_nothing():
    slots, plan = plan_of([(0, 1, 1, 0), (4, 1, 0, 0), (6, 1, 0, 2)])
    car, pool = Job("car", 3.0, 5.0), Job("pool", 1.0, 2.0)

    def never(took):
        raise AssertionError(took)

    schedule_ranked([], [car, pool], slots, plan, 10.0, never)
    schedule_ranked([car], [], slots, plan, 10.0, never)


def test_the_main_fuse_counts_what_the_first_ones_buy():
    slots, plan = plan_of([(0, 1, 1, 0)])
    car, pool = Job("car", 3.0, 3.0), Job("pool", 2.0, 2.0)
    (first, second), _ = schedule_ranked([car], [pool], slots, plan, 4.0)
    assert first.short == 0.0  # 1 for the house and 3 for the car is the limit
    assert second.short == pytest.approx(2.0)
