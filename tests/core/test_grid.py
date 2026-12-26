# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The grid sensor: off at once, back only once it has held."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.grid import GRID_OFF, GridWatch, with_reason


def watch(means_off: str = "off") -> GridWatch:
    return GridWatch("binary_sensor.test_grid", means_off)


def test_off_at_once_and_back_only_after_it_holds() -> None:
    grid = watch()
    assert grid.observe(0, "on") is False
    assert grid.observe(30, "off") is True
    assert grid.off
    assert grid.observe(60, "on") is False
    assert grid.observe(359, "on") is False
    assert grid.off
    assert grid.observe(360, "on") is True
    assert not grid.off


def test_a_flicker_starts_the_wait_again() -> None:
    grid = watch()
    for when, state in ((0, "off"), (30, "on"), (200, "off"), (230, "on")):
        grid.observe(when, state)
    grid.observe(500, "on")
    assert grid.off
    grid.observe(530, "on")
    assert not grid.off


@pytest.mark.parametrize("state", [None, "", "unknown", "unavailable"])
def test_no_answer_is_neither_off_nor_on(state: str | None) -> None:
    grid = watch()
    grid.observe(0, state)
    assert not grid.off
    grid.observe(30, "off")
    grid.observe(60, "on")
    grid.observe(90, state)
    assert grid.off
    grid.observe(500, "on")  # the wait starts again from here
    assert grid.off
    grid.observe(800, "on")
    assert not grid.off


def test_silent_only_after_a_while() -> None:
    grid = watch()
    grid.observe(0, "unavailable")
    assert not grid.silent(899)
    assert grid.silent(900)
    grid.observe(930, "on")
    assert not grid.silent(5000)


def test_the_owner_says_which_states_mean_off() -> None:
    grid = watch(" Off grid , islanded ")
    grid.observe(0, "OFF GRID")
    assert grid.off
    other = watch("on")
    other.observe(0, "off")
    assert not other.off
    other.observe(30, "on")
    assert other.off


@pytest.mark.parametrize(
    ("entity", "states"), [(None, "off"), ("binary_sensor.x", None), ("sensor.x", " ,")]
)
def test_without_a_sensor_or_a_meaning_the_grid_is_never_off(
    entity: str | None, states: str | None
) -> None:
    grid = GridWatch(entity, states)
    assert grid.observe(0, "off") is False
    assert grid.observe(30, "on") is False
    assert not grid.off
    assert not grid.silent(10_000)
    assert grid.dump() is None


def test_an_outage_is_kept_for_the_same_sensor_only() -> None:
    grid = watch()
    grid.observe(0, "off")
    saved = grid.dump()
    again = watch()
    again.load(saved)
    assert again.off
    other = watch("on")
    other.load(saved)
    assert not other.off
    for damaged in (None, [], {"off": True}, {**(saved or {}), "off": "yes"}):
        fresh = watch()
        fresh.load(damaged)
        assert not fresh.off


def test_the_reason_is_added_once_and_taken_away_again() -> None:
    said = with_reason("Sun charges the battery", off=True)
    assert said == f"{GRID_OFF}. Sun charges the battery"
    assert with_reason(said, off=True) == said
    assert with_reason(said, off=False) == "Sun charges the battery"
    assert with_reason("", off=True) == GRID_OFF
    assert with_reason(GRID_OFF, off=False) == ""


def test_a_clock_set_back_does_not_hold_the_outage_for_hours() -> None:
    watch = GridWatch("binary_sensor.grid", "off")
    watch.observe(10_000.0, "off")
    watch.observe(10_010.0, "on")
    watch.observe(5_000.0, "on")  # the clock was put right
    watch.observe(5_300.0, "on")
    assert not watch.off
