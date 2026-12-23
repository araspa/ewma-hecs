# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Only a credible solar refill can pay for an overnight EV charge."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from math import nan
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ev import FEED_KEEP_KWH
from custom_components.hecs.core.morning import morning_budget
from custom_components.hecs.core.planner import CHARGE, SELF_USE, PlanSlot

NOW = datetime(2026, 1, 5, 4, 30, tzinfo=UTC)
PACK = BatterySpec(20, 5, 6)


def forecast(now=NOW):
    slots = []
    for i in range(48):
        start = datetime.fromtimestamp(now.timestamp() + 1800 * i, now.tzinfo)
        slots.append(
            PlanSlot(
                start,
                0.5,
                SELF_USE,
                0,
                80,
                2 if 6 <= start.hour < 16 else 0,
                0.25,
                0,
                0,
                0,
                0.09,
                0,
            )
        )
    return slots


def evaluate(now=NOW, slots=None, spec=PACK, **changes):
    params = {
        "soc": 80,
        "reserve_soc": 10,
        "margin_kwh": 0.5,
        "solar_factor": 0.8,
        "load_factor": 1.2,
        "max_kw": 3,
        "min_kw": 1.4,
        "needed_kwh": 4.0,
    }
    return morning_budget(
        now, forecast(now) if slots is None else slots, spec, **(params | changes)
    )


def test_delays_small_top_up_but_starts_earlier_for_more_energy():
    early = NOW.replace(hour=3, minute=0)
    assert evaluate(early).kw == 0
    assert evaluate(early, needed_kwh=7).kw == 3
    assert evaluate(early, departure=early + timedelta(hours=1)).kw == 3
    assert evaluate().kw == 3
    assert evaluate(running=True, needed_kwh=0.2).kw == pytest.approx(0.2 * 3600 / 330)
    assert evaluate(needed_kwh=0.01).kw == 0


def test_overnight_window_and_departure_are_real_deadlines():
    assert evaluate(NOW.replace(hour=5, minute=0)).kw == 0
    assert evaluate(NOW.replace(hour=21)).kw == 0
    assert evaluate(NOW.replace(hour=22), running=True).kw > 0
    assert evaluate(departure=NOW).kw == 0
    assert evaluate(departure=NOW + timedelta(seconds=60)).kw == 0
    assert evaluate(departure=NOW.replace(tzinfo=None)).kw == 0
    assert evaluate(NOW.replace(tzinfo=None), slots=forecast()).kw == 0


def test_spare_is_ac_energy_after_the_reserve_house_margin_and_losses():
    result = evaluate()
    # 90 minutes until solar. The house uses 0.6 kW in the poor scenario.
    ceiling = (16 - 2 - 0.5 - FEED_KEEP_KWH) * PACK.one_way - 0.9
    assert result.spare_kwh == pytest.approx(ceiling, abs=0.001)
    assert evaluate(soc=25).kw == 0
    assert evaluate(reserve_soc=75).kw == 0
    assert evaluate(spec=replace(PACK, max_discharge=2)).kw == pytest.approx(1.4)
    assert evaluate(spec=replace(PACK, max_discharge=1.9)).kw == 0


def test_neither_clouds_taper_nor_other_jobs_can_be_ignored():
    assert evaluate(solar_factor=0.1).kw == 0
    assert evaluate(spec=replace(PACK, taper=(0.1,) * 20)).kw == 0
    assert evaluate(slots=[replace(s, flex=2) for s in forecast()]).kw == 0
    assert evaluate(slots=forecast()[:4]).kw == 0


@pytest.mark.parametrize(
    "change",
    [
        {"action": CHARGE},
        {"grid_in": 0.01},
        {"pv": nan},
        {"load": -1},
        {"hours": 0},
        {"soc": 105},
        {"start": NOW.replace(tzinfo=None)},
        {"start": NOW + timedelta(hours=4)},
    ],
)
def test_bought_or_untrustworthy_refill_blocks_a_start(change):
    slots = forecast()
    slots[2] = replace(slots[2], **change)
    assert evaluate(slots=slots).kw == 0


@pytest.mark.parametrize(
    "change",
    [
        {"soc": None},
        {"soc": nan},
        {"soc": 101},
        {"solar_factor": 1.1},
        {"load_factor": 0.8},
        {"min_kw": 4},
        {"margin_kwh": -1},
        {"needed_kwh": 0},
    ],
)
def test_bad_limits_and_unknown_measurements_fail_closed(change):
    assert evaluate(**change).kw == 0


def test_stale_plans_are_rejected_and_partial_slots_are_prorated():
    assert evaluate(NOW + timedelta(minutes=6), forecast()).kw == 0
    partial = evaluate(NOW + timedelta(minutes=2), forecast())
    assert partial.spare_kwh == pytest.approx(evaluate().spare_kwh + 0.02, abs=0.001)


@pytest.mark.parametrize(("month", "day", "want"), [(3, 29, 2), (10, 25, 0)])
def test_clocks_changing_change_the_time_left_to_charge(month, day, want):
    # 00:30 to 05:00 spans 3.5 real hours in spring, 5.5 in autumn.
    now = datetime(2026, month, day, 0, 30, tzinfo=ZoneInfo("Europe/London"))
    assert evaluate(now, max_kw=2, needed_kwh=8).kw == want


def test_pending_start_keeps_its_remaining_wait_near_the_deadline():
    now = NOW.replace(minute=58)
    assert evaluate(now).kw == 0
    assert evaluate(now, start_wait_s=30).kw == 3
    assert evaluate(now, running=True).kw == 3
    assert evaluate(now, start_wait_s=-1).kw == 0


def test_later_grid_purchase_invalidates_a_near_refill():
    # Even the house alone just reaches full by solar before the peak.
    # There is no extra generation to repay a car, despite a high forecast.
    slots = forecast()
    # At sunrise the battery is down 4 stored kWh plus 0.9 AC kWh.
    surplus = (4 + 0.9 / PACK.one_way) / PACK.one_way
    slots[3] = replace(slots[3], pv=(0.3 + surplus / 3) / 0.8)
    slots[4] = replace(slots[4], pv=slots[3].pv)
    slots[5] = replace(slots[5], pv=slots[3].pv)
    slots[6] = replace(slots[6], grid_in=0.1)
    assert evaluate(slots=slots).kw == 0
