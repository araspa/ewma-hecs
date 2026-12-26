# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
from __future__ import annotations

import math
import re

from custom_components.hecs.core import outside
from custom_components.hecs.core.outside import ASIDE_S, IGNORE_S, OutsideWatch
from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE

CHARGED = (
    "Something else charged the battery from the grid at 2.3 kW for 10 minutes, "
    "so HECS is only watching for a day, then it tries again. "
    "Press Take control back to start sooner."
)
SOLD = (
    "Something else sold power from the battery at 1.8 kW for 10 minutes, "
    "so HECS is only watching for a day, then it tries again. "
    "Press Take control back to start sooner."
)


def calm(watch, ts, **kw):
    """A reading with nothing much happening."""
    args = {
        "mode": SELF_USE,
        "in_control": True,
        "battery_in": 0.0,
        "battery_out": 0.5,
        "grid_in": 0.0,
        "grid_out": 0.0,
        "soc": 50.0,
    }
    args.update(kw)
    watch.update(ts, **args)


def charging(watch, start=0.0, seconds=600.0, *, every=30.0, rise=1.0, **kw):
    """Something buys from the grid to charge the battery, the level rising steadily."""
    ts = start
    while ts <= start + seconds:
        soc = 50.0 + rise * (ts - start) / seconds
        args = {"battery_in": 2.3, "grid_in": 3.0, "soc": soc, **kw}
        calm(watch, ts, **args)
        ts += every


def selling(watch, start=0.0, seconds=600.0, *, every=30.0, fall=1.0):
    ts = start
    while ts <= start + seconds:
        soc = 60.0 - fall * (ts - start) / seconds
        calm(watch, ts, battery_out=1.8, grid_out=1.2, soc=soc)
        ts += every


def test_buying_to_charge_for_ten_minutes_is_a_sign():
    watch = OutsideWatch()
    charging(watch, seconds=570)
    assert not watch.aside(570)
    assert watch.reason(570) is None
    assert watch.until(570) is None
    calm(watch, 600, battery_in=2.3, grid_in=3.0, soc=51.0)
    assert watch.aside(600)
    assert watch.reason(600) == CHARGED
    assert watch.until(600) == 600 + ASIDE_S


def test_aside_lasts_a_day_from_the_sign():
    watch = OutsideWatch()
    charging(watch)
    assert watch.aside(600 + ASIDE_S - 1)
    assert not watch.aside(600 + ASIDE_S)
    assert watch.reason(600 + ASIDE_S) is None
    assert watch.until(600 + ASIDE_S) is None


def test_selling_from_the_battery_is_a_sign():
    watch = OutsideWatch()
    selling(watch)
    assert watch.reason(600) == SOLD


def test_hold_also_counts_but_charge_and_sell_orders_do_not():
    watch = OutsideWatch()
    charging(watch, mode=HOLD)
    assert watch.aside(600)
    for mode in (CHARGE, EXPORT):
        watch = OutsideWatch()
        charging(watch, mode=mode)
        assert not watch.aside(600)


def test_nothing_counts_while_hecs_is_not_in_control():
    watch = OutsideWatch()
    charging(watch, in_control=False)
    assert not watch.aside(600)
    watch = OutsideWatch()
    charging(watch, seconds=300)
    calm(watch, 330, in_control=False)
    charging(watch, start=360, seconds=540)
    assert not watch.aside(900)
    charging(watch, start=930, seconds=60)
    assert watch.aside(990)


def test_the_level_must_move_with_it():
    watch = OutsideWatch()
    charging(watch, rise=0.4)
    assert not watch.aside(600)
    watch = OutsideWatch()
    charging(watch, rise=0.5)
    assert watch.aside(600)
    watch = OutsideWatch()
    selling(watch, fall=0.4)
    assert not watch.aside(600)
    watch = OutsideWatch()
    charging(watch, rise=-1.0)
    assert not watch.aside(600)


def test_a_long_run_counts_once_the_level_has_moved():
    watch = OutsideWatch()
    # the level passes 0.5 points between 810 s and 840 s
    charging(watch, seconds=900, rise=0.54)
    assert watch.until(900) == 840 + ASIDE_S
    assert "for 14 minutes" in watch.reason(900)


def test_an_unknown_level_breaks_the_run():
    watch = OutsideWatch()
    charging(watch, seconds=300)
    calm(watch, 330, battery_in=2.3, grid_in=3.0, soc=None)
    charging(watch, start=360, seconds=570)
    assert not watch.aside(930)


def test_a_gap_or_a_misfit_reading_resets_the_timer():
    for gap in (
        {"battery_in": None, "grid_in": 3.0},
        {"battery_in": 2.3, "grid_in": None},
        {"battery_in": 1.0, "grid_in": 3.0},
        {"battery_in": 2.3, "grid_in": 1.0},
    ):
        watch = OutsideWatch()
        charging(watch, seconds=300)
        calm(watch, 330, soc=50.5, **gap)
        charging(watch, start=360, seconds=570)
        assert not watch.aside(930), gap
        charging(watch, start=960, seconds=30)
        assert watch.aside(990), gap


def test_readings_too_far_apart_reset_the_timer():
    watch = OutsideWatch()
    charging(watch, seconds=600, every=181)
    calm(watch, 724, battery_in=2.3, grid_in=3.0, soc=52)
    assert not watch.aside(724)
    watch = OutsideWatch()
    charging(watch, seconds=540, every=180)
    calm(watch, 720, battery_in=2.3, grid_in=3.0, soc=52)
    assert watch.aside(720)


def test_time_going_backwards_resets_the_timer():
    watch = OutsideWatch()
    charging(watch, seconds=300)
    charging(watch, start=100, seconds=570, rise=2.0)
    assert not watch.aside(670)


def test_one_give_up_is_not_a_sign_but_three_in_a_day_are():
    watch = OutsideWatch()
    watch.gave_up(0, "The battery did not charge when asked")
    watch.gave_up(3600, "The battery did not charge when asked")
    assert not watch.aside(3600)
    watch.gave_up(86400, "The battery did not hold when asked.")
    assert watch.aside(86400)
    assert watch.reason(86400) == (
        "The battery did not follow HECS 3 times in a day. "
        "The last time: The battery did not hold when asked. "
        "HECS is only watching for a day, then it tries again. "
        "Press Take control back to start sooner."
    )
    assert watch.give_ups == []


def test_give_ups_spread_over_more_than_a_day_are_not_a_sign():
    watch = OutsideWatch()
    watch.gave_up(0, "a")
    watch.gave_up(3600, "b")
    watch.gave_up(86401, "c")
    assert not watch.aside(86401)
    watch.gave_up(86402, "d")
    assert watch.aside(86402)


def test_a_new_sign_after_the_day_starts_it_again():
    watch = OutsideWatch()
    charging(watch)
    later = 600 + ASIDE_S
    selling(watch, start=later)
    assert watch.reason(later + 600) == SOLD
    assert watch.until(later + 600) == later + 600 + ASIDE_S


def test_take_back_ends_it_and_ignores_signs_for_a_week():
    watch = OutsideWatch()
    charging(watch)
    watch.take_back(700)
    assert not watch.aside(700)
    assert watch.reason(700) is None
    charging(watch, start=1000)
    for n in range(3):
        watch.gave_up(2000 + n, "x")
    assert not watch.aside(2000)
    end = 700 + IGNORE_S
    charging(watch, start=end - 600, seconds=630)
    assert not watch.aside(end + 30)
    charging(watch, start=end, seconds=600)
    assert watch.aside(end + 600)
    watch = OutsideWatch()
    watch.take_back(0)
    for n in range(3):
        watch.gave_up(IGNORE_S + n, "x")
    assert watch.aside(IGNORE_S + 2)


def test_a_restart_changes_nothing():
    watch = OutsideWatch()
    charging(watch)
    fresh = OutsideWatch()
    fresh.load(watch.dump())
    assert fresh.aside(1000)
    assert fresh.reason(1000) == CHARGED
    assert fresh.until(1000) == 600 + ASIDE_S
    watch = OutsideWatch()
    watch.take_back(0)
    fresh = OutsideWatch()
    fresh.load(watch.dump())
    charging(fresh, start=100)
    assert not fresh.aside(700)
    watch = OutsideWatch()
    watch.gave_up(0, "a")
    watch.gave_up(10, "b")
    fresh = OutsideWatch()
    fresh.load(watch.dump())
    fresh.gave_up(20, "c")
    assert fresh.aside(20)


def test_load_survives_garbage():
    for junk in (None, [], 3, "x", {"aside_until": "soon"}, {"give_ups": "x"}):
        watch = OutsideWatch()
        watch.load(junk)
        assert not watch.aside(0)
        assert watch.give_ups == []
    watch = OutsideWatch()
    watch.load(
        {
            "aside_until": 1000,
            "aside_reason": 5,
            "ignore_until": math.nan,
            "give_ups": [[1, "a"], [math.inf, "b"], [2, 3], "x", [1, 2, 3], (3, "c")],
        }
    )
    assert watch.aside(10)
    assert watch.reason(10) == (
        "Something else was steering the battery, "
        "so HECS is only watching for a day, then it tries again. "
        "Press Take control back to start sooner."
    )
    assert watch.ignore_until is None
    assert watch.give_ups == [(1.0, "a"), (3.0, "c")]
    watch = OutsideWatch()
    watch.load({"give_ups": [[n, "x"] for n in range(50)]})
    assert len(watch.give_ups) == outside.KEEP_GIVE_UPS


def test_dump_is_plain_data():
    watch = OutsideWatch()
    watch.gave_up(5, "a")
    assert watch.dump() == {
        "aside_until": None,
        "aside_reason": None,
        "ignore_until": None,
        "give_ups": [[5, "a"]],
    }


BANNED = re.compile(r"!|—|->|\bSOC\b|\bPV\b|\bimport|\bexport|please", re.I)


def test_every_sentence_a_person_reads_is_plain():
    texts = [outside.UNKNOWN, CHARGED, SOLD]
    watch = OutsideWatch()
    for n in range(3):
        watch.gave_up(n, "The battery did not charge when asked")
    texts.append(watch.reason(3))
    for text in texts:
        assert not BANNED.search(text), text


def test_panels_charging_a_dc_battery_while_the_house_buys_is_not_a_sign():
    """A DC-coupled battery charges from the panels while a big load buys power."""
    watch = OutsideWatch()
    charging(watch, pv=3.0)
    assert not watch.aside(600.0)


def test_more_than_the_panels_make_is_still_a_sign():
    watch = OutsideWatch()
    charging(watch, battery_in=3.5, pv=1.2)
    assert watch.aside(600.0)
