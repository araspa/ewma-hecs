# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what is learned from part days, gaps and hours without a temperature."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from custom_components.hecs.core import ewma, loads
from custom_components.hecs.core.appliances import ApplianceTracker
from custom_components.hecs.core.health import StringWatch
from custom_components.hecs.core.load import LoadModel
from custom_components.hecs.core.loads import LoadController, LoadSpec

DAY = 86400
HOUR = 3600

COLD = dict.fromkeys(range(24), 5.0)
USED = dict.fromkeys(range(24), 1.5)


def test_learn_12_no_temperature_yet_does_not_count_heating_twice() -> None:
    """Days without a temperature must not have heating added on top a second time."""
    model = LoadModel()
    for _ in range(20):
        model.learn_day(USED, {}, False)
    # The house used 1.5 kWh in every hour, heating included. It is 5 C, as before.
    # Adding 0.05 x (16 - 5) = 0.55 kWh of heating again gives 2.05.
    assert model.predict(18, False, 5.0) == pytest.approx(1.5, abs=0.25)


def test_learn_12_temperature_outage_does_not_raise_the_forecast() -> None:
    """Losing the thermometer for ten days must not change what 5 C is worth."""
    model = LoadModel()
    for _ in range(20):
        model.learn_day(USED, COLD, False)
    assert model.predict(18, False, 5.0) == pytest.approx(1.5, abs=0.05)
    for _ in range(10):
        model.learn_day(USED, {}, False)
    assert model.predict(18, False, 5.0) == pytest.approx(1.5, abs=0.1)


def test_learn_12_control_known_temperature_is_right() -> None:
    """With a temperature for every hour the same house is forecast correctly."""
    model = LoadModel()
    for _ in range(30):
        model.learn_day(USED, COLD, False)
    assert model.predict(18, False, 5.0) == pytest.approx(1.5, abs=0.05)


def test_learn_12_the_weekday_tables_know_it_too() -> None:
    """The forecast for a named weekday does not add the heating again either."""
    model = LoadModel()
    for day in range(28):
        model.learn_day(USED, {}, day % 7 >= 5, day % 7)
    assert model.predict(18, False, 5.0, 2) == pytest.approx(1.5, abs=0.05)
    assert model.predict(18, True, 5.0, 6) == pytest.approx(1.5, abs=0.05)


def test_learn_12_survives_a_restart_and_reads_an_old_save() -> None:
    """The share is saved. A save from before it counts every hour as known."""
    model = LoadModel()
    for _ in range(20):
        model.learn_day(USED, {}, False)
    again = LoadModel()
    again.load(model.dump())
    assert again.predict(18, False, 5.0) == pytest.approx(1.5, abs=0.05)

    old = model.dump()
    for hour in old["work"]:
        del hour["blind"]
    before = LoadModel()
    before.load(old)
    # 1.5 kWh + 0.05 x (16 - 5) of heating.
    assert before.predict(18, False, 5.0) == pytest.approx(2.05, abs=0.01)


def test_learn_12_learns_the_heating_once_there_is_a_thermometer() -> None:
    """After weeks with a temperature, a colder day is again worth more."""
    model = LoadModel()
    for _ in range(20):
        model.learn_day(USED, {}, False)
    for _ in range(40):
        model.learn_day(USED, COLD, False)
    assert model.predict(18, False, 5.0) == pytest.approx(1.5, abs=0.1)
    warmer, colder = model.predict(18, False, 15.0), model.predict(18, False, 5.0)
    assert colder - warmer == pytest.approx(10 * model.heat.slope, abs=0.02)


PUMP = LoadSpec("pump", "Pump", 1.0, min_on_s=900, min_off_s=1800)


def _restarted(controller: LoadController) -> LoadController:
    again = LoadController(controller.spec)
    again.load(controller.dump())
    return again


def _started_by_hecs() -> LoadController:
    controller = LoadController(PUMP)
    controller.observe(0, False)
    controller.decide(loads.SOLAR, 0, False, 3.0)
    assert controller.decide(loads.SOLAR, 120, False, 3.0).on is True
    controller.observe(150, True)
    assert controller.ours
    return controller


@pytest.mark.parametrize("first", [[False], [None, False]])
@pytest.mark.parametrize("mode", [loads.SOLAR, loads.OFF])
def test_life_03_start_by_hand_after_a_restart_is_left_alone(
    mode: str, first: list[bool | None]
) -> None:
    """A load found off after a restart is no longer ours, so a hand start stays on."""
    controller = _restarted(_started_by_hecs())
    for index, state in enumerate(first):
        controller.observe(7200 + 30 * index, state)
        controller.decide(loads.OFF, 7200 + 30 * index, state, 0.0)
    orders = []
    for ts in range(7500, 9600, 30):  # a person switched it on
        controller.observe(ts, True)
        orders.append(controller.decide(mode, ts, True, 0.0).on)
    assert [on for on in orders if on is not None] == []


def test_life_03_control_a_load_still_on_after_a_restart_is_ours() -> None:
    """A load that HECS started and that is still on is stopped by HECS."""
    controller = _restarted(_started_by_hecs())
    controller.observe(7200, True)
    assert controller.decide(loads.OFF, 7200, True, 0.0).on is False


def test_life_03_control_a_hand_start_without_a_restart_is_left_alone() -> None:
    """Without a restart the same hand start is left on."""
    controller = _started_by_hecs()
    controller.observe(7200, False)
    controller.observe(7500, True)
    assert controller.decide(loads.OFF, 7500, True, 0.0).on is None


def test_life_03_a_start_just_before_a_restart_stays_ours() -> None:
    """A slow switch that is still off right after a restart was started by HECS."""
    controller = LoadController(PUMP)
    controller.observe(0, False)
    controller.decide(loads.SOLAR, 0, False, 3.0)
    assert controller.decide(loads.SOLAR, 120, False, 3.0).on is True
    again = _restarted(controller)
    again.observe(150, False)  # the switch has not answered yet
    again.observe(180, True)
    assert again.decide(loads.OFF, 180, True, 0.0).on is False


@pytest.mark.parametrize("awaiting", [9e9, "soon", True, float("nan"), None])
def test_life_03_a_damaged_start_time_does_not_claim_the_load(awaiting: object) -> None:
    """A saved start time that cannot be right is not used to claim a hand start."""
    controller = LoadController(PUMP)
    controller.load({"ours": True, "awaiting_on": awaiting})
    controller.observe(7200, False)
    controller.observe(7230, True)
    assert controller.decide(loads.OFF, 7230, True, 0.0).on is None


def _roof(hour: float) -> dict[str, float | None]:
    """Healthy panels: east makes 2 kW before noon, west makes 2 kW after noon.

    Each string makes 6 h x 2 kW + 6 h x 0.5 kW = 15 kWh, so half of 30 kWh.
    """
    if not 6 <= hour < 18:
        return {"east": 0.0, "west": 0.0}
    return {"east": 2.0, "west": 0.5} if hour < 12 else {"east": 0.5, "west": 2.0}


def _watch_day(
    watch: StringWatch,
    day: int,
    roof: Callable[[float], dict[str, float | None]] = _roof,
    first: float = 0.0,
    last: float = 24.0,
    counted: Callable[[float], bool] = lambda hour: True,
) -> None:
    """One reading a minute between two hours of a day."""
    for second in range(round(first * HOUR), round(last * HOUR), 60):
        hour = second / HOUR
        watch.update(day * DAY + second, roof(hour), counted(hour))


def _knows_the_roof() -> StringWatch:
    watch = StringWatch()
    for day in range(12):
        _watch_day(watch, day)
        assert watch.end_day() == []
    return watch


def test_learn_07_part_day_after_a_restart_is_not_a_fault() -> None:
    """Healthy panels are not reported as weak when only the afternoon was seen."""
    before = _knows_the_roof()
    _watch_day(before, 12, last=12.0)
    after = StringWatch()
    after.load(before.dump())
    _watch_day(after, 12, first=12.0)
    # Seen: east 6 x 0.5 = 3 kWh, west 6 x 2 = 12 kWh. East is 3/15 = 20%, not 50%.
    # That is the time of day, not a fault.
    assert after.end_day() == []


def test_learn_07_throttled_afternoon_is_not_a_fault() -> None:
    """Healthy panels are not reported as weak when the afternoon did not count."""
    watch = _knows_the_roof()
    _watch_day(watch, 12, counted=lambda hour: hour < 12)
    # Counted: west 6 x 0.5 = 3 kWh of 15 kWh, 20% where 50% is usual.
    assert watch.end_day() == []


def test_learn_07_string_without_a_reading_is_not_a_fault() -> None:
    """Hours in which one string has no reading do not count as hours of no power."""

    def three(hour: float) -> dict[str, float | None]:
        return dict.fromkeys(("a", "b", "c"), 1.0 if 6 <= hour < 18 else 0.0)

    def one_missing(hour: float) -> dict[str, float | None]:
        return {**three(hour), "c": None if hour < 12 else three(hour)["c"]}

    watch = StringWatch()
    for day in range(12):
        _watch_day(watch, day, three)
        assert watch.end_day() == []
    _watch_day(watch, 12, one_missing)
    # a and b: 12 kWh each. c: 6 kWh seen, 6 h unknown. 6/30 = 20% where 33% is usual.
    assert watch.end_day() == []


def test_learn_07_control_whole_days_are_judged() -> None:
    """A whole day still clears healthy panels and still finds a weak string."""
    watch = _knows_the_roof()
    _watch_day(watch, 12)
    assert watch.end_day() == []

    def weak_east(hour: float) -> dict[str, float | None]:
        roof = _roof(hour)
        return {"east": (roof["east"] or 0.0) * 0.4, "west": roof["west"]}

    _watch_day(watch, 13, weak_east)
    # East 15 x 0.4 = 6 kWh of 21 kWh = 28.6%, which is 43% below its usual 50%.
    ((name, drop),) = watch.end_day()
    assert name == "east"
    assert drop == pytest.approx(0.43, abs=0.02)


def test_learn_07_a_day_that_is_not_whole_does_not_teach() -> None:
    """The usual shares do not move on a day of which only the afternoon was seen."""
    watch = StringWatch()
    _watch_day(watch, 0, first=12.0)
    assert watch.end_day() == []
    assert watch.share == {}


@pytest.mark.parametrize("asleep", [0.0, None])
def test_learn_07_short_gaps_and_the_night_do_not_spoil_a_day(
    asleep: float | None,
) -> None:
    """A weak string is still found with a short restart, and with strings that
    have no reading at night."""

    def weak_east(hour: float) -> dict[str, float | None]:
        if not 6 <= hour < 18:
            return {"east": asleep, "west": asleep}
        if not 6.5 <= hour < 17.5:  # the first and last light are weak
            return {"east": 0.05, "west": 0.05}
        roof = _roof(hour)
        return {"east": (roof["east"] or 0.0) * 0.4, "west": roof["west"]}

    watch = _knows_the_roof()
    _watch_day(watch, 12, weak_east, last=10.0)
    _watch_day(watch, 12, weak_east, first=10.2)
    assert [name for name, _ in watch.end_day()] == ["east"]


def test_learn_07_a_long_silence_in_daylight_spoils_the_day() -> None:
    """Hours without any reading are missed, whether or not HECS was running."""

    def silent(hour: float) -> dict[str, float | None]:
        return _roof(hour) if hour >= 11 else {"east": None, "west": None}

    for first, roof in ((0.0, silent), (11.0, _roof)):
        watch = _knows_the_roof()
        _watch_day(watch, 12, roof, first=first)
        assert watch.end_day() == []
        assert watch.share["east"].n == 12


def test_life_12_shortest_run_survives_a_restart() -> None:
    """A load that started two minutes ago keeps its shortest run over a restart."""
    controller = _restarted(_started_by_hecs())  # on since 120 s, shortest run 900 s
    stopped = None
    for ts in range(240, 1500, 30):
        controller.observe(ts, True)
        if controller.decide(loads.SOLAR, ts, True, 0.0).on is False:
            stopped = ts
            break
    # 120 + 900 = 1020 s is the first moment it may stop.
    assert stopped is not None
    assert stopped >= 1020


@pytest.mark.parametrize("switched_at", [9e9, "soon", True, None])
def test_life_12_a_damaged_time_does_not_hold_the_load(switched_at: object) -> None:
    """A saved switching time that cannot be right does not block the next start."""
    controller = LoadController(PUMP)
    controller.load({"switched_at": switched_at})
    controller.observe(7200, False)
    controller.decide(loads.SOLAR, 7200, False, 3.0)
    assert controller.decide(loads.SOLAR, 7320, False, 3.0).on is True


def test_life_12_a_stop_just_before_a_restart_is_not_a_hand_stop() -> None:
    """A slow switch that goes off after the restart was still stopped by HECS."""
    controller = _started_by_hecs()
    controller.observe(1200, True)
    assert controller.decide(loads.OFF, 1200, True, 0.0).on is False
    again = _restarted(controller)
    again.observe(1230, True)  # the switch has not answered yet
    again.decide(loads.SOLAR, 1230, True, 0.0)
    again.observe(1260, False)
    assert not again.hands_off
    assert not again.ours


def _second_day(first: float, second: float) -> float:
    model = LoadModel()
    for kwh in (first, second):
        model.learn_day(dict.fromkeys(range(24), kwh), {}, False)
    return model.predict(12, False, None)


def test_learn_09_the_first_days_are_what_the_rules_say() -> None:
    """If the rules promise a plain average of the first days, the code gives one."""
    if "plain average" in str(ewma.__doc__):
        # An odd first day of 3.0 kWh an hour, then 0.5. Plain average: (3 + 0.5) / 2.
        assert _second_day(3.0, 0.5) == pytest.approx(1.75, abs=0.01)
    # One day takes off no more than a fifth: 3.0 x 0.8.
    assert _second_day(3.0, 0.5) == pytest.approx(2.4, abs=0.001)


def test_learn_09_control_ordinary_first_days_are_averaged() -> None:
    """Two ordinary days are averaged: (1.0 + 0.9) / 2."""
    assert _second_day(1.0, 0.9) == pytest.approx(0.95, abs=0.001)


def _wash(tracker: ApplianceTracker, silent: Callable[[int], bool]) -> None:
    """A 3-hour run at 1 kW, one reading every 30 s, then quiet."""
    for ts in range(0, 4 * HOUR, 30):
        watts = 1000.0 if 600 <= ts < 600 + 3 * HOUR else 0.0
        tracker.update(ts, None if silent(ts) else watts, 0.30)


def test_learn_11_run_with_missing_readings_does_not_teach() -> None:
    """A run whose energy is only partly known does not change the usual run energy."""
    tracker = ApplianceTracker()
    for _ in range(5):
        _wash(tracker, lambda ts: False)
        tracker.last = None
    assert tracker.typical_kwh.get(0.0) == pytest.approx(3.0, abs=0.02)
    _wash(tracker, lambda ts: 1800 <= ts < 9000)
    # The run used 3 kWh. 2 of the 3 hours were not seen, so only about 1 kWh was
    # added up. Learning that gives 3 - 0.2 x 2 = 2.6 kWh.
    assert tracker.typical_kwh.get(0.0) == pytest.approx(3.0, abs=0.05)


def test_learn_11_control_whole_runs_teach() -> None:
    """A run that was seen from start to end teaches its energy and its length."""
    tracker = ApplianceTracker()
    _wash(tracker, lambda ts: False)
    assert tracker.typical_kwh.get(0.0) == pytest.approx(3.0, abs=0.02)
    assert tracker.typical_s.get(0.0) == pytest.approx(3 * HOUR, abs=60)


def test_learn_11_the_second_half_of_a_run_does_not_teach() -> None:
    """A restart halfway a run leaves only the second half to see."""
    before = ApplianceTracker()
    _wash(before, lambda ts: False)
    after = ApplianceTracker()
    after.load(before.dump())
    for ts in range(7200, 4 * HOUR, 30):
        after.update(ts, 1000.0 if ts < 600 + 3 * HOUR else 0.0, 0.30)
    assert after.runs == 2  # the run itself is still reported
    assert after.typical_kwh.get(0.0) == pytest.approx(3.0, abs=0.02)
    assert after.typical_s.get(0.0) == pytest.approx(3 * HOUR, abs=60)


def test_learn_11_a_short_gap_still_teaches() -> None:
    """Two minutes without a reading hardly change the energy of a run."""
    tracker = ApplianceTracker()
    _wash(tracker, lambda ts: 1800 <= ts < 1920)
    assert tracker.typical_kwh.n == 1
    assert tracker.typical_kwh.get(0.0) == pytest.approx(3.0, abs=0.05)
