# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A stuck sensor is named only with evidence, and an honest steady one never is."""

from __future__ import annotations

from collections.abc import Callable
from math import sin

from custom_components.hecs.core.stuck import Found, Sample, Watch

Flows = Callable[[float], list[Sample]]
TICK = 30.0
FINE = 0.001  # kW: a sensor in whole watts


def _house(t: float) -> float:
    return round(1.0 + 0.8 * sin(t / 700) + 0.001 * (t % 7), 3)


def _sun(t: float) -> float:
    return round(2.0 + sin(t / 3000) + 0.001 * (t % 5), 3)


def _meters(
    grid: float | None, sun: float | None, house: float | None, step: float = FINE
) -> list[Sample]:
    return [
        Sample("grid", grid, step, 1),
        Sample("sun", sun, step, 1),
        Sample("house", house, step, -1),
    ]


def _live(t: float) -> list[Sample]:
    return _meters(round(_house(t) - _sun(t), 3), _sun(t), _house(t))


class Clock:
    """Feeds one watch, a tick at a time."""

    def __init__(self) -> None:
        self.watch = Watch()
        self.now = 1_000_000.0

    def run(self, hours: float, flows: Flows, complete: bool = True) -> Found | None:
        found = None
        for _ in range(round(hours * 3600 / TICK)):
            self.now += TICK
            found = self.watch.power(self.now, flows(self.now), complete)
        return found


def _proven() -> Clock:
    clock = Clock()
    assert clock.run(2, _live) is None
    assert clock.watch.proven_at is not None
    return clock


def _frozen_house(t: float) -> list[Sample]:
    grid, sun, _ = _live(t)
    return [grid, sun, Sample("house", 0.412, FINE, -1)]


def test_a_stuck_house_meter_is_named_at_two_hours_and_not_before() -> None:
    clock = _proven()
    start = clock.now + TICK
    assert clock.run(2 - TICK / 3600, _frozen_house) is None
    found = clock.run(TICK / 3600 * 2, _frozen_house)
    assert found == Found(start, (("house", 0.412),))


def test_the_warning_stays_until_the_value_moves() -> None:
    clock = _proven()
    clock.run(3, _frozen_house)
    # The other meters come to rest, so the evidence is gone, but it is still stuck.
    still = lambda t: _meters(0.5, 1.0, 0.412)  # noqa: E731
    assert clock.run(3, still) is not None
    assert clock.run(0.1, _live) is None


def test_a_missing_reading_clears_it_and_says_nothing() -> None:
    clock = _proven()
    clock.run(3, _frozen_house)
    assert clock.run(0.1, lambda t: _meters(_live(t)[0].value, _sun(t), None)) is None
    assert clock.run(1.5, _frozen_house) is None


def test_missing_readings_from_another_meter_give_no_evidence() -> None:
    clock = _proven()
    assert clock.run(4, lambda t: _meters(None, _sun(t), 0.412)) is None


def test_without_proof_that_the_meters_add_up_nothing_is_said() -> None:
    assert Clock().run(8, _frozen_house) is None


def test_meters_that_never_add_up_prove_nothing() -> None:
    wrong = lambda t: _meters(_house(t), _sun(t), _house(t))  # noqa: E731
    clock = Clock()
    clock.run(3, wrong)
    assert clock.watch.proven_at is None


def test_a_house_figure_worked_out_from_the_others_is_no_evidence() -> None:
    clock = _proven()
    assert clock.run(4, _frozen_house, complete=False) is None


def test_an_export_limit_is_honest() -> None:
    held = lambda t: _meters(-3.0, round(_house(t) + 3.0, 3), _house(t))  # noqa: E731
    assert _proven().run(8, held) is None


def test_a_constant_heater_is_honest() -> None:
    heater = lambda t: _meters(round(2.4 - _sun(t), 3), _sun(t), 2.4)  # noqa: E731
    assert _proven().run(8, heater) is None


def test_a_battery_charging_at_its_limit_is_honest() -> None:
    def at_limit(t: float) -> list[Sample]:
        grid = round(_house(t) + 5.0 - _sun(t), 3)
        return [*_meters(grid, _sun(t), _house(t)), Sample("battery", 5.0, FINE, -1)]

    assert _proven().run(8, at_limit) is None


def test_zero_is_never_stuck() -> None:
    night = lambda t: [  # noqa: E731
        *_meters(_house(t), 0.0, _house(t)),
        Sample("battery", 0.0, FINE, -1),
    ]
    assert _proven().run(8, night) is None
    # A grid held at zero while the battery follows the house.
    follows = lambda t: [  # noqa: E731
        *_meters(0.0, 0.0, _house(t)),
        Sample("battery", -_house(t), FINE, -1),
    ]
    assert _proven().run(8, follows) is None


def test_a_short_spike_between_meters_is_not_evidence() -> None:
    def lagging(t: float) -> list[Sample]:
        spike = 4.0 if int(t / TICK) % 40 == 0 else 0.0
        return _meters(round(2.4 - _sun(t) + spike, 3), _sun(t), 2.4)

    assert _proven().run(8, lagging) is None


def test_coarse_steps_need_a_bigger_swing() -> None:
    def coarse(t: float) -> list[Sample]:
        # An honest steady 1 kW house, shown in whole kW, among fine meters.
        real = 1.0 + 0.45 * sin(t / 700)
        sun = _sun(t)
        return [
            Sample("grid", round(real - sun, 3), FINE, 1),
            Sample("sun", sun, FINE, 1),
            Sample("house", float(round(real)), 1.0, -1),
        ]

    assert _proven().run(8, coarse) is None


def test_kw_sized_steps_still_find_a_big_swing() -> None:
    def big(t: float) -> list[Sample]:
        real = 6.0 + 4.0 * sin(t / 700)
        return _meters(round(real - _sun(t), 3), _sun(t), 2.0, step=0.1)

    assert _proven().run(3, big) is not None


def test_one_phase_of_a_sum_can_be_stuck() -> None:
    def phases(stuck: bool) -> Flows:
        def flows(t: float) -> list[Sample]:
            second = 1.0 if stuck else round(1.0 + 0.9 * sin(t / 500), 3)
            real = round(1.0 + 0.9 * sin(t / 500), 3)
            sun = _sun(t)
            return [
                Sample("l1", round(_house(t) - sun, 3), FINE, 1),
                Sample("l2", second, FINE, 1),
                Sample("sun", sun, FINE, 1),
                Sample("house", round(_house(t) + real, 3), FINE, -1),
            ]

        return flows

    clock = Clock()
    assert clock.run(2, phases(False)) is None
    found = clock.run(3, phases(True))
    assert found is not None
    assert found.values == (("l2", 1.0),)


def test_the_first_hours_after_a_restart_are_silent_and_the_proof_is_kept() -> None:
    old = _proven()
    clock = Clock()
    clock.now = old.now
    clock.watch.load(old.watch.dump())
    assert clock.run(1.9, _frozen_house) is None
    assert clock.run(0.2, _frozen_house) is not None


def test_damaged_saved_state_is_left_out() -> None:
    for data in (None, [], "x", {"proven_at": "x"}, {"proven_at": float("nan")}, {}):
        watch = Watch()
        watch.load(data)
        assert watch.proven_at is None


def test_a_long_pause_starts_again() -> None:
    clock = _proven()
    clock.run(1.5, _frozen_house)
    clock.now += 3600
    assert clock.run(1.5, _frozen_house) is None


# ------------------------------------------------------------------ battery level


def _level(
    hours: float,
    power: Callable[[float], float | None],
    level: float = 54.0,
    step: float = 1.0,
    capacity: float = 10.0,
) -> Found | None:
    watch, now, found = Watch(), 1_000_000.0, None
    for _ in range(round(hours * 3600 / TICK)):
        now += TICK
        found = watch.soc(now, Sample("soc", level, step), power(now), capacity)
    return found


def _charging(t: float) -> float:
    return 2.0 + 0.001 * (t % 7)


def test_a_stuck_level_is_named_when_the_battery_moved() -> None:
    assert _level(1.9, _charging) is None
    found = _level(2.1, _charging)
    assert found is not None
    assert found.values == (("soc", 54.0),)
    assert 3.9 < found.moved < 4.3


def test_a_stuck_level_waits_for_a_tenth_of_the_battery() -> None:
    small = lambda t: 0.2 + 0.001 * (t % 7)  # noqa: E731
    assert _level(4.8, small) is None  # under 1 kWh
    assert _level(5.2, small) is not None


def test_a_resting_battery_or_a_trickle_is_honest() -> None:
    assert _level(30, lambda t: 0.0) is None
    assert _level(30, lambda t: -0.08 - 0.001 * (t % 7)) is None


def test_charge_and_discharge_that_cancel_are_honest() -> None:
    assert _level(12, lambda t: 1.0 if t % 1200 < 600 else -1.0) is None


def test_full_and_empty_are_honest() -> None:
    assert _level(8, _charging, level=100.0) is None
    assert _level(8, lambda t: -_charging(t), level=5.0) is None
    assert _level(3, _charging, level=5.0) is not None


def test_a_coarse_level_needs_more_than_two_steps() -> None:
    assert _level(3, _charging, step=10.0, capacity=40.0) is None  # 2 steps = 8 kWh
    assert _level(5, _charging, step=10.0, capacity=40.0) is not None


def test_a_battery_power_that_stands_still_itself_is_no_evidence() -> None:
    assert _level(8, lambda t: 2.0) is None


def test_a_level_with_no_power_or_size_is_silent() -> None:
    assert _level(8, lambda t: None) is None
    assert _level(8, _charging, capacity=0.0) is None


def test_the_level_warning_clears_when_it_moves() -> None:
    watch, now = Watch(), 0.0
    for _ in range(400):
        now += TICK
        found = watch.soc(now, Sample("soc", 54.0, 1.0), _charging(now), 10.0)
    assert found is not None
    assert watch.soc(now + TICK, Sample("soc", 55.0, 1.0), 2.0, 10.0) is None


# ------------------------------------------------------------ outside temperature


def _outdoor(hours: float, forecast: Callable[[float], float | None]) -> Found | None:
    watch, found = Watch(), None
    for n in range(round(hours * 120) + 1):
        hour = n / 120
        found = watch.temperature(
            n * TICK, Sample("out", 18.3), forecast(hour) if forecast else None
        )
    return found


def test_a_stuck_thermometer_is_named_at_twelve_hours() -> None:
    cooling = lambda hour: 20.0 - hour  # noqa: E731
    assert _outdoor(11.9, cooling) is None
    found = _outdoor(12, cooling)
    assert found is not None
    assert found.moved > 11


def test_a_still_night_or_no_forecast_is_honest() -> None:
    assert _outdoor(30, lambda hour: 18.0 + sin(hour) * 1.4) is None
    assert _outdoor(30, lambda hour: None) is None
