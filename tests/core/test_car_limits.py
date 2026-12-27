# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Two car limits, the gap before a refill, and starting on part of the sun."""

import pytest

from custom_components.hecs.core import ev
from custom_components.hecs.core.ev import CarController, CarSpec, CarState, SiteState

CAR = CarSpec("car", "Car")
LEAST_KW = CAR.kw(CAR.min_amps)


def site(ts, **kw):
    return SiteState(ts=ts, export_kw=0.0, import_kw=0.0, **kw)


def plugged(soc, **kw):
    return CarState(plugged=True, charging=False, soc=soc, home=True, **kw)


def follow(controller, mode, spare, seconds, start=0, car=None, house=None, **kw):
    """Run the controller with a car that does what it is told."""
    car = car or plugged(50)
    log = []
    for ts in range(start, start + seconds, 30):
        command = controller.decide(
            mode, car, site(ts, **(house or {})), spare(ts), **kw
        )
        if command.on is not None:
            kwatt = CAR.kw(command.amps) if command.on else 0.0
            car = CarState(
                True,
                command.on,
                kwatt,
                soc=car.soc,
                target_soc=car.target_soc,
                grid_soc=car.grid_soc,
                home=True,
            )
        log.append((ts, command))
    return log, car


def test_one_limit_behaves_as_before():
    controller = CarController(CAR)
    command = controller.decide(ev.CHEAP, plugged(50), site(0), 0.0, cheap=True)
    assert command.on is True
    assert command.reason == "Charging on cheap power"


def test_cheap_power_stops_at_the_grid_limit():
    controller = CarController(CAR)
    car = plugged(70, target_soc=90, grid_soc=60)
    command = controller.decide(ev.CHEAP, car, site(0), 0.0, cheap=True)
    assert command.on is None
    assert "spare sun" in command.reason


def test_booked_time_stops_at_the_grid_limit():
    controller = CarController(CAR)
    car = plugged(60, target_soc=90, grid_soc=60)
    command = controller.decide(ev.SMART, car, site(0), 0.0, booked=True)
    assert command.on is None


def test_sun_carries_on_past_the_grid_limit():
    controller = CarController(CAR)
    car = plugged(70, target_soc=90, grid_soc=60)
    log, car = follow(controller, ev.CHEAP, lambda ts: 3.0, 600, car=car, cheap=True)
    assert car.charging
    assert log[-1][1].reason == "Past 60%, so on spare sun only"


def test_sun_still_stops_at_the_target():
    controller = CarController(CAR)
    car = plugged(90, target_soc=90, grid_soc=60)
    log, car = follow(controller, ev.CHEAP, lambda ts: 5.0, 600, car=car, cheap=True)
    assert not car.charging
    assert log[-1][1].reason == "Charged to 90%"


def test_charge_now_ignores_the_grid_limit():
    controller = CarController(CAR)
    car = plugged(70, target_soc=90, grid_soc=60)
    command = controller.decide(ev.NOW, car, site(0), 0.0)
    assert command.on is True


def test_a_grid_limit_above_the_target_changes_nothing():
    controller = CarController(CAR)
    car = plugged(79, target_soc=80, grid_soc=95)
    assert controller.decide(ev.CHEAP, car, site(0), 0.0, cheap=True).on is True
    car = plugged(80, target_soc=80, grid_soc=95)
    assert controller.decide(ev.CHEAP, car, site(30), 0.0, cheap=True).on is not True


def test_a_full_car_is_not_topped_up_for_one_point():
    controller = CarController(CAR)

    def ask(ts, soc):
        return controller.decide(ev.CHEAP, plugged(soc), site(ts), 0.0, cheap=True)

    assert ask(0, 80).reason == "Charged to 80%"
    assert ask(30, 79).on is None
    assert ask(60, 78).on is None
    assert ask(90, 77).on is True


def test_a_car_that_never_reached_its_target_charges_one_point_under():
    controller = CarController(CAR)
    command = controller.decide(ev.CHEAP, plugged(79), site(0), 0.0, cheap=True)
    assert command.on is True


def test_a_higher_target_restarts_at_once():
    controller = CarController(CAR)
    controller.decide(ev.CHEAP, plugged(80), site(0), 0.0, cheap=True)
    car = plugged(79, target_soc=90)
    assert controller.decide(ev.CHEAP, car, site(30), 0.0, cheap=True).on is True


def test_plugging_in_again_forgets_the_gap():
    controller = CarController(CAR)
    controller.decide(ev.CHEAP, plugged(80), site(0), 0.0, cheap=True)
    away = CarState(plugged=False, charging=False, soc=79, home=True)
    controller.decide(ev.CHEAP, away, site(30), 0.0, cheap=True)
    assert controller.decide(ev.CHEAP, plugged(79), site(60), 0.0, cheap=True).on


def test_charge_now_tops_up_a_car_one_point_under():
    controller = CarController(CAR)
    controller.decide(ev.NOW, plugged(80), site(0), 0.0)
    assert controller.decide(ev.NOW, plugged(79), site(30), 0.0).on is True
    assert controller.decide(ev.NOW, plugged(80), site(60), 0.0).on is not True


def test_the_grid_limit_has_the_same_gap():
    controller = CarController(CAR)

    def ask(ts, soc):
        car = plugged(soc, target_soc=90, grid_soc=60)
        return controller.decide(ev.CHEAP, car, site(ts), 0.0, cheap=True)

    assert ask(0, 60).on is None
    assert ask(30, 58).on is None
    assert ask(60, 57).on is True


def test_part_sun_starts_the_car_early():
    controller = CarController(CAR)
    spare = LEAST_KW * 0.5 + 0.2
    log, car = follow(controller, ev.SOLAR, lambda ts: spare, 600, sun_share=0.5)
    assert car.charging
    assert controller.amps == CAR.min_amps
    assert log[-1][1].reason == ev.PART_SUN


def test_without_a_share_the_same_sun_is_not_enough():
    controller = CarController(CAR)
    spare = LEAST_KW * 0.5 + 0.2
    _log, car = follow(controller, ev.SOLAR, lambda ts: spare, 600)
    assert not car.charging


def test_part_sun_waits_while_the_home_battery_is_filling():
    controller = CarController(CAR)
    spare = LEAST_KW * 0.5 + 0.2
    house = {"battery_soc": 50.0, "battery_first_soc": 80.0}
    _log, car = follow(
        controller, ev.SOLAR, lambda ts: spare, 600, house=house, sun_share=0.5
    )
    assert not car.charging
    house = {"battery_soc": 90.0, "battery_first_soc": 80.0}
    _log, car = follow(
        controller, ev.SOLAR, lambda ts: spare, 600, 600, house=house, sun_share=0.5
    )
    assert car.charging


def test_part_sun_stops_when_the_sun_falls_under_the_share():
    controller = CarController(CAR)
    spare = LEAST_KW * 0.5 + 0.2
    _log, car = follow(controller, ev.SOLAR, lambda ts: spare, 600, sun_share=0.5)
    assert car.charging
    log, car = follow(
        controller, ev.SOLAR, lambda ts: 0.2, 600, 600, car=car, sun_share=0.5
    )
    assert not car.charging
    assert any(c.reason == "Stopped: not enough spare sun" for _ts, c in log)


def _minutes_to_restart(controller, car, start):
    """Take the sun away until the car stops, then give it back at once."""
    log, car = follow(controller, ev.SOLAR, lambda ts: 0.0, 420, start, car=car)
    stopped = next(ts for ts, c in log if c.on is False)
    log, car = follow(controller, ev.SOLAR, lambda ts: 3.0, 1800, start + 420, car=car)
    began = next(ts for ts, c in log if c.on)
    return (began - stopped) / 60, car


def test_clouds_that_keep_stopping_a_car_make_it_wait_longer():
    controller = CarController(CAR)
    _log, car = follow(controller, ev.SOLAR, lambda ts: 3.0, 600)
    waits = []
    for start in (600, 3000, 9000):
        minutes, car = _minutes_to_restart(controller, car, start)
        waits.append(minutes)
    # The second stop is 40 minutes after the first, the third 100 after the second.
    assert waits == [10, 20, 10]


def test_a_solar_dip_is_reported_while_charging_waits_to_pause():
    controller = CarController(CAR)
    _log, car = follow(controller, ev.SOLAR, lambda ts: 3.0, 600)
    assert car.charging
    log, car = follow(controller, ev.SOLAR, lambda ts: 0.0, 120, 600, car=car)
    assert car.charging
    assert any(command.on and command.reason == ev.LOW_SUN for _, command in log)
    assert all(command.reason != "Charging on spare sun" for _, command in log)
    log, _car = follow(controller, ev.SOLAR, lambda ts: 3.0, 120, 720, car=car)
    assert log[-1][1].reason == "Charging on spare sun"


def test_part_sun_with_plenty_of_sun_says_so_plainly():
    controller = CarController(CAR)
    log, _car = follow(controller, ev.SOLAR, lambda ts: 3.0, 600, sun_share=0.5)
    assert log[-1][1].reason == "Charging on spare sun"


def test_the_share_is_never_less_than_a_quarter():
    controller = CarController(CAR)
    _log, car = follow(controller, ev.SOLAR, lambda ts: 0.2, 600, sun_share=0.0)
    assert not car.charging
    spare = LEAST_KW * ev.LEAST_SUN_SHARE + 0.2
    _log, car = follow(controller, ev.SOLAR, lambda ts: spare, 600, 600, sun_share=0.0)
    assert car.charging


def test_past_the_grid_limit_part_sun_buys_nothing():
    # Above the grid limit the car is on spare sun only. A share of the sun that
    # would start it early must not turn into three quarters from the grid.
    spare = LEAST_KW * 0.25 + 0.2
    controller = CarController(CAR)
    car = plugged(70, target_soc=90, grid_soc=60)
    log, car = follow(
        controller, ev.CHEAP, lambda ts: spare, 900, car=car, cheap=True, sun_share=0.25
    )
    assert not car.charging
    assert all(command.on is not True for _ts, command in log)
    # with the whole of its least power to spare, it does start
    log, car = follow(
        controller,
        ev.CHEAP,
        lambda ts: LEAST_KW + 0.2,
        900,
        900,
        car=car,
        cheap=True,
        sun_share=0.25,
    )
    assert car.charging


def test_below_the_grid_limit_part_sun_still_works():
    spare = LEAST_KW * 0.25 + 0.2
    controller = CarController(CAR)
    car = plugged(50, target_soc=90, grid_soc=60)
    _log, car = follow(
        controller, ev.SOLAR, lambda ts: spare, 900, car=car, sun_share=0.25
    )
    assert car.charging


def test_cheap_power_is_not_the_home_battery():
    """What the home battery gives is not room on the grid for a car."""
    controller = CarController(CAR)
    house = site(0, battery_out_kw=5.0, import_limit_kw=1.0, battery_held=True)
    command = controller.decide(ev.CHEAP, plugged(50), house, 0.0, cheap=True)
    assert command.on is not True
    assert "power limit" in command.reason


def test_cheap_power_room_leaves_out_the_home_battery():
    controller = CarController(CAR)
    plenty = site(0, import_limit_kw=7.0)
    full = controller.decide(ev.CHEAP, plugged(50), plenty, 0.0, cheap=True)
    controller = CarController(CAR)
    house = site(0, battery_out_kw=2.0, import_limit_kw=7.0, battery_held=True)
    less = controller.decide(ev.CHEAP, plugged(50), house, 0.0, cheap=True)
    assert full.on is True
    assert less.on is True
    assert less.amps < full.amps
    assert CAR.kw(less.amps) <= 5.0 + 1e-6


def test_booked_time_room_leaves_out_the_home_battery():
    controller = CarController(CAR)
    house = site(0, battery_out_kw=5.0, import_limit_kw=1.0, battery_held=True)
    command = controller.decide(ev.SMART, plugged(50), house, 0.0, booked=True)
    assert command.on is not True


def test_charge_now_stays_under_the_main_breaker_when_the_battery_is_kept():
    """The house moves onto the grid when the battery is kept, so it counts."""
    controller = CarController(CAR)
    plenty = site(0, import_limit_kw=7.0)
    full = controller.decide(ev.NOW, plugged(50), plenty, 0.0)
    controller = CarController(CAR)
    house = site(0, battery_out_kw=2.0, import_limit_kw=7.0, battery_held=True)
    less = controller.decide(ev.NOW, plugged(50), house, 0.0)
    assert less.on is True
    assert less.reason == ev.NOW_WORD
    assert less.amps < full.amps
    assert CAR.kw(less.amps) <= 5.0 + 1e-6


def test_a_battery_that_is_not_kept_leaves_the_grid_room_to_the_car():
    """In a demand window the battery runs the house: the car gets the headroom."""
    controller = CarController(CAR)
    plenty = site(0, import_limit_kw=7.0)
    full = controller.decide(ev.CHEAP, plugged(50), plenty, 0.0, cheap=True)
    controller = CarController(CAR)
    house = site(0, battery_out_kw=3.0, import_limit_kw=7.0)
    same = controller.decide(ev.CHEAP, plugged(50), house, 0.0, cheap=True)
    assert same.on is True
    assert same.amps == full.amps


def test_a_car_does_not_take_the_battery_for_grid_room_in_a_demand_window():
    """The battery feeding a charging car does not make room on the grid for it."""
    controller = CarController(CAR)
    start = controller.decide(
        ev.CHEAP, plugged(50), site(0, import_limit_kw=7.0), 0.0, cheap=True
    )
    assert start.on is True
    drawing = CarState(plugged=True, charging=True, soc=50, kw=3.2, home=True)
    # The battery at 5 kW runs the rest of the house (2.1 kW) and 2.9 kW of the car.
    window = SiteState(
        ts=30,
        export_kw=0.0,
        import_kw=0.3,
        battery_out_kw=5.0,
        import_limit_kw=0.43,
        battery_to_cars_kw=ev.battery_to_cars(5.0, 5.3, 0.0, 3.2),
    )
    command = controller.decide(ev.CHEAP, drawing, window, 0.0, cheap=True)
    assert command.on is not True
    assert "power limit" in command.reason


def test_the_battery_runs_the_rest_of_the_house_before_the_cars():
    assert ev.battery_to_cars(5.0, 5.3, 0.0, 3.2) == pytest.approx(2.9)
    # The sun covers part of the house, so more of the battery goes to the car.
    assert ev.battery_to_cars(3.0, 4.0, 1.0, 2.0) == pytest.approx(2.0)
    # The battery only runs the house: nothing goes to the car.
    assert ev.battery_to_cars(1.5, 3.3, 0.0, 1.8) == pytest.approx(0.0, abs=1e-9)
    # Never more than the cars draw, never below nothing.
    assert ev.battery_to_cars(9.0, 2.0, 0.0, 1.0) == 1.0
    assert ev.battery_to_cars(0.0, 2.0, 0.0, 1.0) == 0.0
    # With no load reading, all the battery up to the cars' draw counts.
    assert ev.battery_to_cars(5.0, None, 0.0, 3.2) == 3.2


def test_a_load_reading_without_the_car_is_topped_up_from_the_meters():
    """A load sensor that leaves out the car charger does not hide the car."""
    # House 1.5 kW, car 1.84 kW: the battery gives 2 kW, the grid 1.34 kW.
    load = ev.load_with_cars(1.5, pv=0.0, grid_in=1.34, grid_out=0.0, battery_kw=2.0)
    assert load == pytest.approx(3.34)
    assert ev.battery_to_cars(2.0, load, 0.0, 1.84) == pytest.approx(0.5)
    # A load that holds the car already is kept.
    assert ev.load_with_cars(
        3.4, pv=0.0, grid_in=1.34, grid_out=0.0, battery_kw=2.0
    ) == pytest.approx(3.4)
    # No grid meter: the load reading is all there is.
    assert (
        ev.load_with_cars(1.5, pv=0.0, grid_in=None, grid_out=None, battery_kw=2.0)
        == 1.5
    )
    assert (
        ev.load_with_cars(None, pv=1.0, grid_in=0.5, grid_out=None, battery_kw=-0.5)
        == 1.0
    )


def test_a_car_inside_the_grid_room_keeps_charging_when_the_battery_is_at_its_limit():
    """A battery that can only run the house does not stop the car in a loop."""
    controller = CarController(CAR)
    # Paused: the battery (2 kW at most) runs the 1.5 kW house, 2 kW room left.
    paused = SiteState(
        ts=0, export_kw=0.0, import_kw=0.0, battery_out_kw=1.5, import_limit_kw=2.0
    )
    start = controller.decide(ev.CHEAP, plugged(50), paused, 0.0, cheap=True)
    assert start.on is True
    car_kw = CAR.kw(start.amps)
    # Charging: the battery gives its 2 kW, the grid the rest; still within room.
    load = 1.5 + car_kw
    charging = SiteState(
        ts=30,
        export_kw=0.0,
        import_kw=load - 2.0,
        battery_out_kw=2.0,
        import_limit_kw=2.0,
        battery_to_cars_kw=ev.battery_to_cars(2.0, load, 0.0, car_kw),
    )
    drawing = CarState(plugged=True, charging=True, soc=50, kw=car_kw, home=True)
    again = controller.decide(ev.CHEAP, drawing, charging, 0.0, cheap=True)
    assert again.on is True


def test_a_paused_car_does_not_take_the_battery_another_car_draws_for_room():
    controller = CarController(CAR)
    # Another car draws 3 kW, all of it from the battery; the house is 1 kW.
    other = SiteState(
        ts=0,
        export_kw=0.0,
        import_kw=0.0,
        battery_out_kw=4.0,
        import_limit_kw=0.5,
        battery_to_cars_kw=ev.battery_to_cars(4.0, 4.0, 0.0, 3.0),
    )
    command = controller.decide(ev.CHEAP, plugged(50), other, 0.0, cheap=True)
    assert command.on is not True
