# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what is learned from part days, gaps and hours without a temperature."""

from __future__ import annotations

import pytest

from custom_components.hecs.core import loads
from custom_components.hecs.core.load import LoadModel
from custom_components.hecs.core.loads import LoadController, LoadSpec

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
