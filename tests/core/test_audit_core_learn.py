# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what is learned from part days, gaps and hours without a temperature."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.load import LoadModel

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
