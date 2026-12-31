# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The room on each phase, as one more upper bound on a car's current.

A limit of 63 A with a margin of 3 A gives a target of 60 A. All numbers are
made up.
"""

from __future__ import annotations

from collections.abc import Callable

from custom_components.hecs.core.ev import (
    CHEAP,
    NOW,
    SMART,
    SOLAR,
    CarController,
    CarSpec,
    CarState,
    SiteState,
)
from custom_components.hecs.core.phase_limit import Charger, PhaseLimit, Reading

Other = Callable[[int, float], float]


class Run:
    """Cars that each want 16 A, and the rest of the house on three phases."""

    def __init__(self, other: Other, *cars: tuple[str, tuple[int, ...]]) -> None:
        self.other = other
        self.limit = PhaseLimit(63, 3)
        self.cars = dict(cars) or {"a": (1,)}
        self.amps = dict.fromkeys(self.cars, 16)
        self.min, self.want = 6, 16
        self.lost: set[int] = set()
        self.seen: list[tuple[float, dict[str, int]]] = []

    def total(self, phase: int, ts: float) -> float:
        drawn = sum(self.amps[k] for k, on in self.cars.items() if phase in on)
        return self.other(phase, ts) + drawn

    def tick(self, ts: float) -> None:
        readings = {
            p: None if p in self.lost else Reading(self.total(p, ts), ts)
            for p in (1, 2, 3)
        }
        chargers = [
            Charger(k, on, self.min, 16, self.amps[k], float(self.amps[k]))
            for k, on in self.cars.items()
        ]
        self.limit.update(ts, readings, chargers)
        for key in self.cars:
            most = self.limit.bound(key)
            amps = self.want if most is None else min(self.want, most)
            amps = amps if amps >= self.min else 0
            self.limit.took(key, amps)
            self.amps[key] = amps

    def until(self, end: int, start: int = 0) -> None:
        for ts in range(start, end, 30):
            self.tick(ts)
            self.seen.append((ts, dict(self.amps)))

    def changes(self, key: str = "a") -> list[tuple[float, int]]:
        found, last = [], 16
        for ts, amps in self.seen:
            if amps[key] != last:
                last = amps[key]
                found.append((ts, last))
        return found


def on_one(extra: float, start: int, end: int, base: float = 20) -> Other:
    """More on L1 for a while."""
    return lambda p, ts: extra if p == 1 and start <= ts < end else base


def test_room_to_spare_changes_nothing() -> None:
    run = Run(lambda p, ts: 20)
    run.until(3600)
    assert run.changes() == []
    assert run.limit.bound("a") is None


def test_a_kettle_passes_without_a_change() -> None:
    run = Run(on_one(54, 300, 540))  # 70 A for four minutes
    run.until(1800)
    assert run.changes() == []


def test_a_big_excess_is_acted_on_at_once() -> None:
    run = Run(on_one(66, 300, 600))  # 82 A, over 125 per cent of the target
    run.until(330)
    assert run.changes() == [(300, 0)]


def test_a_small_excess_waits_minutes_and_lowers_only_as_far_as_needed() -> None:
    run = Run(on_one(47, 300, 10_000))  # 63 A, 5 per cent over
    run.until(1800)
    assert run.changes() == [(720, 13)]


def test_a_clear_excess_is_acted_on_sooner() -> None:
    run = Run(on_one(52, 300, 10_000))  # 68 A, 13 per cent over
    run.until(1800)
    assert run.changes() == [(600, 8)]


def test_the_return_waits_and_then_climbs_in_steps() -> None:
    run = Run(on_one(66, 300, 600))
    run.until(2400)
    assert run.changes() == [
        (300, 0),
        (900, 6),
        (960, 8),
        (1020, 10),
        (1080, 12),
        (1140, 14),
        (1200, 16),
    ]
    assert run.limit.bound("a") is None
    assert run.limit.held == {}


def test_no_step_up_without_spare_room_so_no_swinging() -> None:
    run = Run(on_one(47, 300, 10_000))
    run.until(7200)
    assert run.changes() == [(720, 13)]


def test_a_late_reading_is_not_acted_on_twice() -> None:
    limit = PhaseLimit(63, 3)
    car = [Charger("a", (1,), 6, 32, 32, 32.0)]
    old = {1: Reading(80, 0), 2: Reading(0, 0), 3: Reading(0, 0)}
    limit.update(0, old, car)
    assert limit.bound("a") == 12
    limit.took("a", 12)
    lower = [Charger("a", (1,), 6, 32, 12, 12.0)]
    limit.update(30, old, lower)  # the meter has not reported since the cut
    assert limit.bound("a") == 12


def test_the_draw_of_the_car_is_already_in_the_reading() -> None:
    """A car set to 16 A that takes only 8 A frees no more than 8 A."""
    limit = PhaseLimit(63, 3)
    readings = {p: Reading(80, 0) for p in (1, 2, 3)}
    limit.update(0, readings, [Charger("a", (1,), 6, 32, 32, 30.0)])
    assert limit.bound("a") == 10
    limit = PhaseLimit(63, 3)
    limit.update(0, readings, [Charger("a", (1,), 6, 32, 16, 8.0)])
    assert limit.bound("a") == 0


def test_stale_readings_give_the_lowest_current_after_a_minute() -> None:
    run = Run(lambda p, ts: 20)
    run.until(300)
    run.lost = {1}
    run.until(360, 300)
    assert run.amps["a"] == 16
    run.until(600, 360)
    assert run.amps["a"] == 6
    run.lost = set()
    run.until(2400, 600)
    assert run.amps["a"] == 16


def test_a_phase_the_car_does_not_use_may_be_silent() -> None:
    run = Run(lambda p, ts: 20)
    run.lost = {2, 3}
    run.until(600)
    assert run.changes() == []


def test_blind_never_unpauses_and_never_starts_an_on_off_charger() -> None:
    run = Run(on_one(80, 0, 10_000))
    run.until(30)
    run.lost = {1}
    run.until(600, 30)
    assert run.amps["a"] == 0
    limit = PhaseLimit(63, 3)
    plug = [Charger("a", (1,), 16, 16, 0, 0.0)]
    limit.update(0, {}, plug)
    limit.update(90, {}, plug)
    assert limit.bound("a") == 0


def test_two_cars_the_last_in_line_gives_way_first() -> None:
    run = Run(on_one(40, 300, 10_000), ("a", (1,)), ("b", (1,)))  # 72 A on L1
    run.until(900)
    assert run.changes("a") == []
    assert run.changes("b") == [(600, 0)]


def test_two_cars_share_the_way_back() -> None:
    run = Run(on_one(66, 300, 600), ("a", (1,)), ("b", (1,)))
    run.until(3600)
    assert run.amps == {"a": 16, "b": 16}
    assert all(run.total(1, ts) <= 60 for ts in range(600, 3600, 30))


def test_two_cars_cannot_be_given_the_same_room() -> None:
    limit = PhaseLimit(63, 3)
    cars = [Charger("a", (1,), 6, 16), Charger("b", (1,), 6, 16)]
    limit.update(0, {p: Reading(40, 0) for p in (1, 2, 3)}, cars)
    first = limit.bound("a")
    assert first is None  # 20 A of room
    limit.took("a", 16)
    assert limit.bound("b") == 4


def test_the_lowest_current_is_kept_to_or_the_car_is_paused() -> None:
    limit = PhaseLimit(63, 3)
    readings = {p: Reading(78, 0) for p in (1, 2, 3)}
    limit.update(0, readings, [Charger("a", (1,), 6, 16, 16, 16.0)])
    assert limit.bound("a") == 0  # 2 A would be below the lowest of 6


def test_a_three_phase_car_follows_its_worst_phase() -> None:
    run = Run(lambda p, ts: 53 if p == 2 else 20, ("a", (1, 2, 3)))
    run.until(900)
    assert run.changes() == [(300, 7)]


def test_an_unplugged_car_starts_clean() -> None:
    run = Run(on_one(80, 0, 30))
    run.until(30)
    assert run.limit.held_amps("a") == 0
    run.limit.forget("a")
    assert run.limit.held_amps("a") is None


def day(**extra: int | None) -> list[object]:
    """One car over a made-up day, with every way of charging in turn."""
    car = CarController(CarSpec(key="a", name="Example"))
    on, amps, said = False, 0, []
    for tick in range(0, 86_400, 30):
        hour = tick / 3600
        mode = (NOW, CHEAP, SMART, SOLAR)[int(hour // 6)]
        kw = amps * 0.23 if on else 0.0
        sun = 6.0 if 9 <= hour < 15 else 0.0
        export, bought = max(sun - 0.5 - kw, 0.0), max(kw + 0.5 - sun, 0.0)
        command = car.decide(
            mode,
            CarState(True, on, kw, 40.0, home=True),
            SiteState(tick, export, bought, import_limit_kw=5.0),
            max(sun - 0.5, 0.0),
            cheap=hour % 6 < 3,
            **extra,
        )
        if command.on is not None:
            on = command.on
            amps = command.amps if on else 0
        said.append(command)
    return said


def test_no_bound_is_the_same_day_as_before() -> None:
    plain = day()
    assert plain == day(most_amps=None)
    assert plain == day(most_amps=32)
    assert any(c.on and c.amps > 8 for c in plain)
    assert plain != day(most_amps=8)
    assert all(c.amps <= 8 for c in day(most_amps=8) if c.on)
