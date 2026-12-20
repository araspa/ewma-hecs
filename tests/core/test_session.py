# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import json

import pytest

from custom_components.hecs.core import session as sm
from custom_components.hecs.core.session import Session, Sessions, combine

BUY = 0.30
SELL = 0.05


def reading(**kw):
    values = {
        "plugged": True,
        "car_kw": 7.0,
        "grid_in": 0.0,
        "battery_out": 0.0,
        "buy": BUY,
        "sell": SELL,
    }
    values.update(kw)
    return values


def feed(sessions, start, seconds, step=30, **kw):
    """Feed readings every `step` seconds; return the sessions that closed."""
    done = []
    for ts in range(start, start + seconds + 1, step):
        closed = sessions.update(float(ts), **reading(**kw))
        if closed is not None:
            done.append(closed)
    return done


def one_hour(**kw):
    sessions = Sessions()
    feed(sessions, 0, 3600, **kw)
    return sessions


def unplug(sessions, ts):
    return sessions.update(float(ts), **reading(plugged=False, car_kw=0.0))


def test_one_hour_splits_grid_then_battery_then_sun():
    sessions = one_hour(grid_in=2.0, battery_out=3.0)
    now = sessions.current
    assert now is not None
    assert now.start == 0.0
    assert now.end == 3600.0
    assert now.kwh == pytest.approx(7.0)
    assert now.grid_kwh == pytest.approx(2.0)
    assert now.battery_kwh == pytest.approx(3.0)
    assert now.sun_kwh == pytest.approx(2.0)
    assert now.cost == pytest.approx(2.0 * BUY)
    assert now.lost_credit == pytest.approx(2.0 * SELL)


def test_grid_covers_the_car_before_anything_else():
    now = one_hour(grid_in=10.0, battery_out=5.0).current
    assert now is not None
    assert now.grid_kwh == pytest.approx(7.0)
    assert now.battery_kwh == 0.0
    assert now.sun_kwh == 0.0
    assert now.sun_share == 0.0


def test_battery_tops_up_what_the_grid_does_not_cover():
    now = one_hour(grid_in=1.0, battery_out=10.0).current
    assert now is not None
    assert now.battery_kwh == pytest.approx(6.0)
    assert now.sun_kwh == 0.0
    assert now.cost == pytest.approx(BUY)
    assert now.lost_credit == 0.0


def test_all_sun():
    now = one_hour().current
    assert now is not None
    assert now.sun_share == 1.0
    assert now.price == pytest.approx(SELL)


def test_price_and_sun_share_mix():
    now = one_hour(grid_in=3.5).current
    assert now is not None
    assert now.sun_share == pytest.approx(0.5)
    assert now.price == pytest.approx((3.5 * BUY + 3.5 * SELL) / 7.0)


def test_empty_session_reads_zero_not_an_error():
    empty = Session(start=0.0, end=0.0)
    assert empty.sun_share == 0.0
    assert empty.price == 0.0


def test_negative_prices_carry_through():
    now = one_hour(grid_in=7.0, buy=-0.05).current
    assert now is not None
    assert now.cost == pytest.approx(-0.35)
    assert now.price == pytest.approx(-0.05)


def test_negative_powers_count_as_nothing():
    now = one_hour(grid_in=-2.0, battery_out=-1.0).current
    assert now is not None
    assert now.sun_kwh == pytest.approx(7.0)
    sessions = Sessions()
    feed(sessions, 0, 600, car_kw=-3.0)
    assert sessions.current is None


def test_unplugging_closes_and_returns_the_session():
    sessions = one_hour()
    done = unplug(sessions, 3630)
    assert done is not None
    assert done.kwh == pytest.approx(7.0)
    assert sessions.current is None
    assert sessions.last == done
    assert sessions.recent == (done,)


def test_unplug_with_nothing_open_returns_none():
    sessions = Sessions()
    assert unplug(sessions, 0) is None
    assert sessions.last is None
    assert sessions.recent == ()


def test_unplugged_reading_counts_no_energy():
    sessions = Sessions()
    feed(sessions, 0, 600, plugged=False)
    assert sessions.current is None


def test_a_tiny_session_is_dropped():
    sessions = Sessions()
    # 7.6 kW for 90 s is 0.19 kWh: dropped. 6.3 kW for 120 s is 0.21 kWh: kept.
    feed(sessions, 0, 90, car_kw=7.6)
    assert unplug(sessions, 120) is None
    assert sessions.last is None
    assert sessions.current is None
    feed(sessions, 1000, 120, car_kw=6.3)
    kept = unplug(sessions, 1150)
    assert kept is not None
    assert kept.kwh == pytest.approx(0.21)


def test_first_reading_counts_nothing():
    sessions = Sessions()
    sessions.update(0.0, **reading())
    assert sessions.current is None


def test_gap_edges():
    sessions = Sessions()
    sessions.update(0.0, **reading())
    sessions.update(180.0, **reading())
    now = sessions.current
    assert now is not None
    assert now.kwh == pytest.approx(7.0 * 180 / 3600)
    sessions.update(361.0, **reading())
    assert sessions.current == now


def test_time_going_backwards_counts_nothing():
    sessions = one_hour()
    before = sessions.current
    sessions.update(3000.0, **reading())
    assert sessions.current == before
    sessions.update(3000.0, **reading())
    assert sessions.current == before


def test_standby_draw_is_not_charging():
    sessions = Sessions()
    feed(sessions, 0, 600, car_kw=sm.CHARGING_KW / 2)
    assert sessions.current is None
    feed(sessions, 700, 600, car_kw=sm.CHARGING_KW)
    assert sessions.current is not None


def test_session_starts_at_the_reading_before_the_first_energy():
    sessions = Sessions()
    feed(sessions, 0, 300, car_kw=0.0)
    feed(sessions, 330, 300)
    now = sessions.current
    assert now is not None
    assert now.start == 300.0


@pytest.mark.parametrize("name", ["car_kw", "grid_in", "battery_out", "buy", "sell"])
def test_an_unknown_reading_counts_no_energy(name):
    sessions = Sessions()
    feed(sessions, 0, 600, **{name: None})
    assert sessions.current is None
    feed(sessions, 630, 600, **{name: float("nan")})
    assert sessions.current is None


def test_unknown_plug_neither_opens_nor_closes():
    sessions = Sessions()
    feed(sessions, 0, 600, plugged=None)
    assert sessions.current is None
    sessions = one_hour()
    before = sessions.current
    assert sessions.update(3630.0, **reading(plugged=None)) is None
    assert sessions.current == before


def test_bad_clock_is_ignored():
    sessions = one_hour()
    before = sessions.dump()
    assert sessions.update(float("nan"), **reading(plugged=False)) is None
    assert sessions.dump() == before


def test_six_quiet_hours_close_it_and_the_next_charge_starts_a_new_one():
    sessions = one_hour()
    end = 3600
    assert sessions.update(end + sm.IDLE_S - 1, **reading(car_kw=0.0)) is None
    assert sessions.current is not None
    done = sessions.update(end + sm.IDLE_S, **reading(car_kw=0.0))
    assert done is not None
    assert done.kwh == pytest.approx(7.0)
    assert sessions.current is None
    feed(sessions, int(end + sm.IDLE_S) + 30, 600)
    assert sessions.current is not None
    assert sessions.current.start == end + sm.IDLE_S
    assert sessions.last == done


def test_new_energy_after_six_quiet_hours_closes_the_old_and_opens_a_new():
    sessions = one_hour()
    sessions.update(3630.0, **reading(car_kw=0.0))
    late = 3600 + sm.IDLE_S + 10
    done = sessions.update(late, **reading())
    assert done is not None
    assert done.end == 3600.0
    assert sessions.current is None  # the gap since the last reading counts nothing
    assert sessions.update(late + 30, **reading()) is None
    now = sessions.current
    assert now is not None
    assert now.start == late
    assert now.kwh == pytest.approx(7.0 * 30 / 3600)


def test_new_energy_in_the_closing_reading_opens_a_new_session():
    sessions = one_hour()
    feed(sessions, 3630, int(sm.IDLE_S) - 60, car_kw=0.0)
    done = sessions.update(3600 + sm.IDLE_S, **reading())
    assert done is not None
    now = sessions.current
    assert now is not None
    assert now.end == 3600 + sm.IDLE_S


def test_quiet_hours_with_a_restart_still_close_it():
    sessions = one_hour()
    done = sessions.update(3600 + sm.IDLE_S, **reading(plugged=None))
    assert done is not None


def test_recent_is_newest_first_and_capped():
    sessions = Sessions()
    for n in range(25):
        start = n * 10_000
        feed(sessions, start, 600)
        unplug(sessions, start + 630)
    assert len(sessions.recent) == sm.RECENT
    ends = [s.end for s in sessions.recent]
    assert ends == sorted(ends, reverse=True)
    assert sessions.last == sessions.recent[0]
    assert len(sessions.closed) == 25


def test_kept_sessions_are_capped():
    sessions = Sessions()
    for n in range(sm.KEEP + 5):
        start = n * 10_000
        sessions.update(float(start), **reading())
        sessions.update(start + 120.0, **reading())
        unplug(sessions, start + 150)
    assert len(sessions.closed) == sm.KEEP
    assert sessions.closed[-1].start == 5 * 10_000


def test_totals_add_sessions_that_ended_after_since():
    sessions = Sessions()
    for n, grid in enumerate((0.0, 7.0, 3.5)):
        start = n * 10_000
        feed(sessions, start, 3600, grid_in=grid)
        unplug(sessions, start + 3630)
    total = sessions.totals(10_000 + 3600 - 1)
    assert total is not None
    assert total.kwh == pytest.approx(14.0)
    assert total.grid_kwh == pytest.approx(10.5)
    assert total.sun_kwh == pytest.approx(3.5)
    assert total.start == 10_000
    assert total.end == 20_000 + 3600
    assert sessions.totals(20_000 + 3600) is None


def test_totals_with_nothing_closed():
    assert Sessions().totals(0.0) is None


def test_combine_adds_every_part():
    a = Session(10, 20, 3, 1, 1, 1, 0.3, 0.05)
    b = Session(0, 15, 2, 2, 0, 0, 0, 0.1)
    both = combine(a, b)
    assert (both.start, both.end, both.kwh, both.sun_kwh) == (0, 20, 5, 3)
    assert (both.battery_kwh, both.grid_kwh, both.cost) == (1, 1, 0.3)
    assert both.lost_credit == pytest.approx(0.15)


def test_restart_in_the_middle_carries_on():
    sessions = Sessions()
    feed(sessions, 0, 1800, grid_in=2.0)
    saved = json.loads(json.dumps(sessions.dump()))
    again = Sessions()
    again.load(saved)
    assert again.current == sessions.current
    feed(again, 1830, 1770, grid_in=2.0)
    done = unplug(again, 3630)
    assert done is not None
    assert done.kwh == pytest.approx(7.0)
    assert done.grid_kwh == pytest.approx(2.0)


def test_restart_after_a_long_stop_counts_no_energy_across_it():
    sessions = one_hour()
    again = Sessions()
    again.load(sessions.dump())
    again.update(4000.0, **reading())
    assert again.current == sessions.current


def test_closed_sessions_survive_a_restart():
    sessions = Sessions()
    for n in range(3):
        feed(sessions, n * 10_000, 600)
        unplug(sessions, n * 10_000 + 630)
    again = Sessions()
    again.load(json.loads(json.dumps(sessions.dump())))
    assert again.recent == sessions.recent
    assert again.current is None


def test_saved_sessions_are_put_back_in_order():
    sessions = Sessions()
    sessions.load({"closed": [[0, 10, 1, 1, 0, 0, 0, 0], [20, 30, 1, 1, 0, 0, 0, 0]]})
    assert [s.end for s in sessions.recent] == [30, 10]


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        "x",
        42,
        {},
        {"active": "x", "closed": "y", "ts": "z"},
        {"active": [1, 2, 3], "closed": [None, [], {"a": 1}]},
        {"active": [0, 10, 1, 1, 0, 0, 0, float("nan")]},
        {"active": [0, 10, 1, 1, 0, 0, 0, True]},
        {"active": [10, 0, 1, 1, 0, 0, 0, 0]},
        {"active": [0, 10, 1, 2, -1, 0, 0, 0]},
        {"active": [0, 10, 5, 1, 0, 0, 0, 0]},
        {"active": [0, 10, 1, 1, 0, 0, 0, 0, 9]},
        {"ts": float("inf")},
        {"ts": True},
    ],
)
def test_load_survives_garbage(data):
    sessions = Sessions()
    sessions.load(data)
    assert sessions.current is None
    assert sessions.recent == ()
    assert sessions.last_ts is None
    feed(sessions, 0, 600)
    assert sessions.current is not None


def test_load_garbage_on_top_of_state_keeps_state():
    sessions = one_hour()
    before = sessions.dump()
    sessions.load("broken")
    assert sessions.dump() == before


def test_load_keeps_good_rows_and_drops_bad_ones():
    sessions = Sessions()
    good = [0, 10, 1, 0.5, 0.25, 0.25, 3 / 40, 1 / 40]
    sessions.load({"closed": [good, [0, 10, "1", 0, 0, 0, 0, 0]], "ts": 10})
    assert sessions.recent == (Session(*good),)
    assert sessions.last_ts == 10.0


def test_two_cars_do_not_claim_the_same_grid_power():
    first, second = Sessions(), Sessions()
    for ts in range(0, 3601, 30):
        first.update(float(ts), **reading(car_kw=4.0, grid_in=6.0))
        share = min(4.0, 6.0)
        second.update(float(ts), **reading(car_kw=4.0, grid_in=6.0 - share))
    one, two = first.current, second.current
    assert one is not None
    assert two is not None
    assert one.grid_kwh + two.grid_kwh == pytest.approx(6.0)
    assert two.sun_kwh == pytest.approx(2.0)
    assert "second car" in (Sessions.__doc__ or "")
