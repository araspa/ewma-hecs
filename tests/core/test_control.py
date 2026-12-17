from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hecs.core import ev, loads
from custom_components.hecs.core.appliances import ApplianceTracker
from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.battery_control import BatteryControl
from custom_components.hecs.core.ev import CarController, CarSpec, CarState, SiteState
from custom_components.hecs.core.health import (
    StringWatch,
    balance_error,
    battery_sign_ok,
    trust,
)
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.loads import LoadController, LoadSpec
from custom_components.hecs.core.planner import CHARGE, HOLD, SELF_USE, Limits
from custom_components.hecs.core.savings import bill, compare_plans, cost_gap, what_if
from custom_components.hecs.core.tariff import Tariff, Window

CAR = CarSpec("car", "Car")


def site(ts, export=0.0, imp=0.0, **kw):
    return SiteState(ts=ts, export_kw=export, import_kw=imp, **kw)


def drive(controller, mode, spare, seconds, start=0, car=None, **kw):
    """Run the controller with a car that obeys it."""
    car = car or CarState(plugged=True, charging=False, soc=50)
    log = []
    for ts in range(start, start + seconds, 30):
        command = controller.decide(mode, car, site(ts), spare(ts), **kw)
        if command.on is not None:
            kwatt = CAR.kw(command.amps) if command.on else 0.0
            car = CarState(True, command.on, kwatt, soc=car.soc)
        log.append((ts, command))
    return log, car


def test_solar_waits_then_starts_and_follows():
    controller = CarController(CAR)
    log, car = drive(controller, ev.SOLAR, lambda ts: 3.0, 600)
    first = next(ts for ts, c in log if c.on)
    assert first >= ev.START_HOLD_S
    assert car.charging
    assert controller.amps == 13
    log, _ = drive(controller, ev.SOLAR, lambda ts: 2.0, 300, 600, car)
    assert controller.amps == 8


def test_solar_rides_through_a_short_cloud_but_stops_for_a_long_one():
    controller = CarController(CAR)
    _, car = drive(controller, ev.SOLAR, lambda ts: 3.0, 300)
    log, car = drive(controller, ev.SOLAR, lambda ts: 0.5, 120, 300, car)
    assert all(c.on is not False for _, c in log)
    log, car = drive(controller, ev.SOLAR, lambda ts: 0.5, 400, 420, car)
    assert any(c.on is False for _, c in log)
    # and it waits before trying again
    log, _ = drive(controller, ev.SOLAR, lambda ts: 5.0, 300, 820, car)
    assert all(not c.on for _, c in log)


def test_solar_never_asks_for_less_than_the_minimum():
    controller = CarController(CAR)
    log, _ = drive(controller, ev.SOLAR, lambda ts: 1.6 if ts < 400 else 1.3, 800)
    assert all(c.amps >= 6 for _, c in log if c.on)


def test_now_is_absolute_but_respects_the_breaker():
    controller = CarController(CAR)
    car = CarState(True, False, soc=50)
    command = controller.decide(
        ev.NOW, car, site(0, imp=6.0, import_limit_kw=10), spare_kw=-6
    )
    assert command.on
    assert command.amps == 17
    busy = controller.decide(
        ev.NOW,
        CarState(True, True, kw=3.9, soc=50),
        site(30, imp=13, import_limit_kw=10),
        spare_kw=-9,
    )
    assert busy.on is False


def test_only_stops_what_it_started():
    controller = CarController(CAR)
    car = CarState(True, True, kw=7, soc=50)
    assert controller.decide(ev.OFF, car, site(0), 0).on is None
    assert controller.decide(ev.SOLAR, car, site(30), 0).on is None


@pytest.mark.parametrize(
    ("car", "text"),
    [
        (CarState(False, False), "Not plugged in"),
        (CarState(True, False, home=False), "away"),
        (CarState(True, False, soc=81), "Charged"),
    ],
)
def test_reasons_not_to_charge(car, text):
    command = CarController(CAR).decide(ev.NOW, car, site(0), 9)
    assert command.on is None
    assert text in command.reason


def test_unknown_is_not_no():
    car = CarState(plugged=None, charging=None, soc=None, home=None)
    assert CarController(CAR).decide(ev.NOW, car, site(0), 0).on


def test_stops_at_target():
    controller = CarController(CAR)
    _, _ = drive(controller, ev.NOW, lambda ts: 0, 60)
    full = CarState(True, True, kw=7, soc=80)
    assert controller.decide(ev.NOW, full, site(90), 0).on is False


def test_gives_up_on_a_car_that_keeps_stopping():
    controller = CarController(CAR)
    ts = 0
    for _ in range(2):
        controller.decide(ev.NOW, CarState(True, False, soc=50), site(ts), 0)
        controller.decide(ev.NOW, CarState(True, True, 7, soc=50), site(ts + 30), 0)
        for wait in (60, 120, 200):
            controller.decide(ev.NOW, CarState(True, False, soc=50), site(ts + wait), 0)
        ts += 1000
    command = controller.decide(ev.NOW, CarState(True, False, soc=50), site(ts), 0)
    assert command.on is None
    assert "replugged" in command.reason
    # plugging in again clears it
    controller.decide(ev.NOW, CarState(False, False), site(ts + 30), 0)
    again = controller.decide(ev.NOW, CarState(True, False, soc=50), site(ts + 60), 0)
    assert again.on


def test_fixed_rate_charger():
    fixed = CarSpec("c", "C", max_amps=10, adjustable=False)
    controller = CarController(fixed)
    for ts in range(0, 300, 30):
        command = controller.decide(
            ev.SOLAR, CarState(True, False, soc=1), site(ts), 2.0
        )
        assert command.on is None
    for ts in range(300, 600, 30):
        command = controller.decide(
            ev.SOLAR, CarState(True, False, soc=1), site(ts), 2.6
        )
    assert command.on
    assert command.amps == 10


def test_spare_counts_battery_only_after_it_has_had_its_share():
    low = site(0, export=0.2, battery_in_kw=3, battery_soc=50)
    high = site(0, export=0.2, battery_in_kw=3, battery_soc=90)
    assert ev.spare_for_cars(low, 0) == pytest.approx(0.2)
    assert ev.spare_for_cars(high, 0) == pytest.approx(3.2)
    draining = site(0, battery_out_kw=2, battery_soc=90)
    assert ev.spare_for_cars(draining, 1.4) == pytest.approx(-0.6)


def test_car_order():
    assert ev.car_order([("a", 70, False), ("b", 20, False), ("c", 60, True)]) == [
        "c",
        "b",
        "a",
    ]


def test_energy_needed():
    assert ev.energy_needed(60, 50, 80) == pytest.approx(20)
    assert ev.energy_needed(60, 90, 80) == 0
    assert ev.energy_needed(60, None, 90) == pytest.approx(20)


POOL = LoadSpec("pool", "Pool", 1.0, daily_minutes=60)


def run_load(controller, mode, spare, seconds, start=0, on=False, **kw):
    log = []
    for ts in range(start, start + seconds, 30):
        controller.observe(ts, on)
        command = controller.decide(mode, ts, on, spare(ts), **kw)
        if command.on is not None:
            on = command.on
        log.append((ts, command, on))
    return log, on


def test_load_runs_on_sun_until_its_daily_target():
    controller = LoadController(POOL)
    log, on = run_load(controller, loads.SOLAR, lambda ts: 2.0, 6000)
    assert not on
    assert controller.minutes_today == pytest.approx(60, abs=1)
    assert "complete" in log[-1][1].reason


def test_load_rides_through_cloud_then_stops():
    controller = LoadController(LoadSpec("x", "X", 1.0))
    _, on = run_load(controller, loads.SOLAR, lambda ts: 2.0, 1200)
    assert on
    _, on = run_load(controller, loads.SOLAR, lambda ts: 0.0, 240, 1200, on)
    assert on
    _, on = run_load(controller, loads.SOLAR, lambda ts: 0.0, 900, 1440, on)
    assert not on


def test_person_switching_off_wins_for_the_day():
    controller = LoadController(LoadSpec("x", "X", 1.0))
    _, on = run_load(controller, loads.SOLAR, lambda ts: 2.0, 600)
    assert on
    log, on = run_load(controller, loads.SOLAR, lambda ts: 5.0, 3000, 600, False)
    assert not on
    assert "by hand" in log[-1][1].reason
    controller.new_day()
    _, on = run_load(controller, loads.SOLAR, lambda ts: 5.0, 3000, 3600, False)
    assert on


def test_person_switching_on_is_left_alone():
    controller = LoadController(POOL)
    log, on = run_load(controller, loads.OFF, lambda ts: -3.0, 900, 0, True)
    assert on
    assert all(c.on is None for _, c, _ in log)


def test_run_now_and_then_off():
    controller = LoadController(POOL)
    controller.run_for(0, 10)
    log, on = run_load(controller, loads.OFF, lambda ts: -3.0, 900)
    assert log[0][1].on
    assert not on


def test_load_unavailable():
    assert LoadController(POOL).decide(loads.SOLAR, 0, None, 9).on is None


def test_battery_command_lifecycle():
    c = BatteryControl()
    assert c.want(0, SELF_USE, 0, 100, permitted=True) is None
    order = c.want(0, CHARGE, 5, 80, permitted=True)
    assert order.mode == CHARGE
    assert c.want(30, CHARGE, 5, 80, permitted=True) is None
    c.check(60, 4.5, 0, 40)
    assert c.confirmed
    assert c.want(300, CHARGE, 5, 80, permitted=True) is None
    assert c.want(700, CHARGE, 5, 80, permitted=True) is not None  # renewed lease
    assert c.confirmed
    release = c.want(800, SELF_USE, 0, 100, permitted=True)
    assert release.mode == SELF_USE
    assert c.owned
    c.check(860, 0, 1, 80)
    assert not c.owned


def test_battery_reports_a_command_that_did_nothing():
    c = BatteryControl()
    sent = 0
    for ts in range(0, 800, 30):
        sent += c.want(ts, CHARGE, 5, 80, permitted=True) is not None
        c.check(ts, 0, 0.5, 40)
    assert sent == 5
    assert "did not charge" in c.problem


def test_battery_tries_again_long_after_giving_up():
    """The inverter was away for an hour, then came back."""
    battery = BatteryControl()
    sent = []
    for ts in range(0, 7200, 30):
        if battery.want(ts, CHARGE, 3.0, 80, permitted=True):
            sent.append(ts)
        battery.check(ts, 3.0 if ts > 3600 and sent[-1] > 3600 else 0.0, 0.0, 50)
        if 600 <= ts < 3600:
            assert battery.problem == "The battery did not charge when asked"
    tries = [ts for ts in sent if ts < 3600]
    assert 8 <= len(tries) <= 12  # quickly at first, then every ten minutes
    assert battery.problem is None
    assert battery.confirmed


def test_losing_permission_releases_at_once():
    c = BatteryControl()
    c.want(0, CHARGE, 5, 80, permitted=True)
    assert c.want(30, CHARGE, 5, 80, permitted=False).mode == SELF_USE


def test_release_is_repeated_until_it_could_be_sent():
    c = BatteryControl()
    c.want(0, HOLD, 0, 80, permitted=True)
    c.want(400, SELF_USE, 0, 100, permitted=True)
    c.failed("offline")
    c.check(460, 0, 1, 50)
    assert c.owned
    assert c.want(461, SELF_USE, 0, 100, permitted=True) is not None
    c.check(500, 0, 1, 50)
    assert not c.owned


def test_restart_remembers_ownership_but_not_confirmation():
    c = BatteryControl()
    c.want(0, CHARGE, 5, 80, permitted=True)
    after = BatteryControl()
    after.load(c.dump())
    assert after.owned
    assert not after.confirmed
    assert after.want(10, SELF_USE, 0, 100, permitted=True).mode == SELF_USE
    never = BatteryControl()
    never.load(BatteryControl().dump())
    assert not never.owned


def test_never_flips_modes_quickly():
    c = BatteryControl()
    c.want(0, HOLD, 0, 80, permitted=True)
    assert c.want(60, CHARGE, 5, 80, permitted=True) is None
    assert c.want(301, CHARGE, 5, 80, permitted=True).mode == CHARGE


def test_ending_a_forced_charge_never_waits():
    """The house is near its power limit, so the charge has to stop now."""
    c = BatteryControl()
    c.want(0, CHARGE, 5, 80, permitted=True)
    assert c.want(30, HOLD, 0, 80, permitted=True).mode == HOLD
    assert c.want(60, CHARGE, 5, 80, permitted=True) is None


def test_less_power_never_waits_but_more_does():
    c = BatteryControl()
    c.want(0, CHARGE, 5, 80, permitted=True)
    assert c.want(5, CHARGE, 4.8, 80, permitted=True) is None  # not worth it
    assert c.want(30, CHARGE, 2, 80, permitted=True).kw == 2
    assert c.want(60, CHARGE, 5, 80, permitted=True) is None
    assert c.want(90, CHARGE, 5, 80, permitted=True).kw == 5


def test_appliance_run_and_cost():
    tracker = ApplianceTracker()
    done = None
    for ts in range(0, 6000, 30):
        watts = 2000 if 600 <= ts < 4200 and not 1800 <= ts < 2000 else 1
        done = tracker.update(ts, watts, 0.5) or done
    assert tracker.runs == 1
    assert done.kwh == pytest.approx(1.9, abs=0.1)
    assert done.cost == pytest.approx(done.kwh * 0.5)
    other = ApplianceTracker()
    other.load(tracker.dump())
    assert other.last_run == tracker.last_run


def test_dead_string_needs_fair_minutes():
    watch = StringWatch()
    for ts in range(0, 9000, 60):
        assert not watch.update(ts, {"a": 0.0, "b": 2.0}, counted=False)
    dead = []
    for ts in range(9000, 15000, 60):
        dead = watch.update(ts, {"a": 0.0, "b": 2.0}, counted=True)
    assert dead == ["a"]


def test_weak_string_found_by_share():
    watch = StringWatch()
    ts = 0
    weak = []
    for day in range(14):
        for _ in range(240):
            ts += 60
            watch.update(ts, {"a": 1.0 if day == 13 else 3.0, "b": 3.0}, counted=True)
        weak = watch.end_day()
    assert [name for name, _ in weak] == ["a"]


def rows(n=48, **kw):
    base = {"pv": 1.0, "load": 2.0, "grid_in": 1.0, "seconds": 3600}
    return [HourRow(ts=i * 3600, **{**base, **kw}) for i in range(n)]


def test_balance_and_sign_checks():
    assert balance_error(rows()) == pytest.approx(0)
    assert balance_error(rows(grid_in=0.0)) == pytest.approx(0.5)
    assert balance_error(rows(5)) is None
    good = [
        HourRow(ts=i * 3600, batt_in=1.0, soc=20.0 + 10 * i, seconds=3600)
        for i in range(8)
    ]
    assert battery_sign_ok(good, 10)
    flipped = [
        HourRow(ts=i * 3600, batt_out=1.0, soc=20.0 + 10 * i, seconds=3600)
        for i in range(8)
    ]
    assert battery_sign_ok(flipped, 10) is False
    assert battery_sign_ok([], 10) is None


def test_trust_grows():
    assert trust(0, None, None) == 0
    assert trust(3, 0.2, 0.2) < trust(30, 0.2, 0.2) <= 100


def clock(ts):
    return datetime.fromtimestamp(ts, UTC)


def test_bills_and_plans():
    flat = Tariff("Flat", 0.3, supply_per_day=1.0)
    cheap_days = Tariff("Days", 0.5, [Window("Day", 0.1, 480, 1080)])
    data = [
        HourRow(ts=i * 3600, load=2, pv=1, grid_in=1, cost=0.3, seconds=3600)
        for i in range(24)
    ]
    result = bill(data, flat, clock)
    assert result.actual == pytest.approx(24 * 0.3 + 1)
    assert result.saved_battery == pytest.approx(0)
    assert result.saved_total == pytest.approx(7.2)
    assert cost_gap(data, flat, clock) == pytest.approx(0)
    assert cost_gap(data, cheap_days, clock) == pytest.approx(24 * 0.2)
    ranked = compare_plans(data, [cheap_days, flat], clock)
    assert ranked[0][1] < ranked[1][1]


def test_what_if_bigger_battery_is_never_worse():
    tariff = Tariff(
        "TOU", 0.24, [Window("C", 0.09, 540, 900), Window("P", 0.55, 900, 1260)]
    )
    data = []
    start = datetime(2026, 7, 1, tzinfo=UTC)
    for i in range(24 * 6):
        hour = (start + timedelta(hours=i)).hour
        pv = max(0, 3 * (1 - abs(hour - 12) / 5))
        data.append(HourRow(ts=int(start.timestamp()) + i * 3600, pv=pv, load=1.2))
    costs = []
    for size in (0, 5, 10, 20):
        spec = BatterySpec(size, 5, 5)
        simple, smart = what_if(data, tariff, spec, Limits(), clock)
        assert smart <= simple + 1e-9
        costs.append(smart)
    assert costs == sorted(costs, reverse=True)
