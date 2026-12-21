# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Analytical solutions and safety boundaries for the air-con model."""

import json
from math import exp, inf, log, nan

import pytest

from custom_components.hecs.core.thermal import Thermal, advise


def test_exact_temperature_is_independent_of_step_size():
    house = Thermal(k=0.5, g=1.0)
    # The equilibrium with this sun is 32 °C. Even a long step cannot overshoot.
    expected = 32 - 12 * exp(-3)
    assert house.forecast(20, [(30, 1)], 6) == pytest.approx([expected])
    assert house.forecast(20, [(30, 1)] * 24, 0.25)[-1] == pytest.approx(expected)
    assert house.forecast(20, [(30, 1)] * 3, 2.5, first_step_h=1)[-1] == pytest.approx(
        expected
    )


@pytest.mark.parametrize("cooling", [True, False])
def test_lead_time_and_learned_rate_are_inverse(cooling):
    house = Thermal(k=0.5, g=0)
    start, outside = (30, 26) if cooling else (18, 22)
    goal = 24
    # ±2 °C/h of active heating or cooling shifts equilibrium by ±4 °C.
    equilibrium = 22 if cooling else 26
    end = equilibrium + (start - equilibrium) * exp(-1.5)
    assert house.learn_active(start, end, outside, 0, 3, cooling)
    learned = house.cool_rate if cooling else house.heat_rate
    assert learned.value == pytest.approx(2)
    assert house.lead_hours(start, goal, outside, 0, cooling) == pytest.approx(
        2 * log(4)
    )
    assert house.lead_hours(start, equilibrium, outside, 0, cooling) is None
    unreachable = equilibrium - 1 if cooling else equilibrium + 1
    assert house.lead_hours(start, unreachable, outside, 0, cooling) is None


def test_close_but_reachable_target_has_a_finite_lead():
    house = Thermal(k=0.5, g=0)
    assert house.lead_hours(22.2, 22.1, 26, 0, True) == pytest.approx(2 * log(2))


@pytest.mark.parametrize("cooling", [True, False])
def test_coast_stops_at_crossing_even_partway_through_a_step(cooling):
    house = Thermal(k=0.5, g=0)
    start, outside = (20, 30) if cooling else (30, 20)
    weather = [(start, 0), (outside, 0)]
    assert house.coast_hours(
        start, 25, weather, 2, cooling, first_step_h=0.25
    ) == pytest.approx(0.25 + 2 * log(2))
    assert house.coast_hours(outside, 25, [(start, 0)], 6, cooling) == 0


def test_idle_fit_uses_the_mean_of_the_exponential_path():
    house = Thermal(k=0.5, g=0.5)
    end = 26 - 6 * exp(-1)
    assert house.learn_idle(20, end, 25, 1, 2)
    assert house.error.value == pytest.approx(0, abs=1e-12)
    assert house.k == pytest.approx(0.5)
    assert house.g == pytest.approx(0.5)


@pytest.mark.parametrize("bad", [nan, inf, -inf])
def test_nonfinite_observations_cannot_poison_learning_or_advice(bad):
    for index in range(5):
        house = Thermal(n=50)
        before = json.dumps(house.dump())
        sample = [20, 21, 30, 0.5, 1]
        sample[index] = bad
        assert not house.learn_idle(*sample)
        assert not house.learn_active(*sample, cooling=False)
        assert json.dumps(house.dump()) == before
    assert house.forecast(24, [(32, 0.6), (bad, 0.5)], 1) == []
    assert house.coast_hours(24, 26, [(32, bad)], 1, True) == 0
    assert house.lead_hours(24, 22, 30, bad, True) is None
    for name in ("t_in", "comfort", "pre_target", "surplus_kw", "ac_kw", "stored_kwh"):
        assert _advice(**{name: bad}).action == "idle"
    assert _advice(prices=[0.1, bad]).action == "idle"


@pytest.mark.parametrize("time", [0, -1, inf, nan])
def test_invalid_step_sizes_are_not_forecasts(time):
    house = Thermal(n=50)
    for kwargs in ({"step_h": time}, {"step_h": 1, "first_step_h": time}):
        assert not house.forecast(20, [(30, 1)], **kwargs)
        assert house.coast_hours(20, 22, [(30, 1)], cooling=True, **kwargs) == 0
        assert _advice(**kwargs).action == "idle"


@pytest.mark.parametrize(
    "patch",
    [
        {"p": [nan, 0, 0, 1]},
        {"p": [0.001, 0, 0, inf]},
        {"p": [0.001, 0.04, 0.04, 0.1]},  # indefinite matrix
        {"p": [0.001, 0.001, 0, 0.1]},  # asymmetric
        {"p": [-0.001, 0, 0, 0.1]},
        {"p": [1e300, 0, 0, 1]},
        {"n": -1},
        {"n": inf},
        {"k": 10**500},
        {"g": nan},
    ],
)
def test_invalid_saved_fit_cannot_authorise_control(patch):
    house = Thermal()
    house.load({**Thermal(n=100).dump(), **patch})
    assert not house.ready
    assert house.learn_idle(20, 21, 30, 0.5, 1)
    json.dumps(house.dump(), allow_nan=False)


def test_persistent_same_weather_cannot_break_the_covariance():
    house = Thermal()
    for _ in range(5000):
        assert house.learn_idle(20, 20.2, 19, 1, 1)
    other = Thermal()
    other.load(house.dump())
    assert other.dump() == house.dump()
    a, b, c, d = house.p
    assert b == c
    assert a * d > b * c


def _advice(**changes):
    kwargs = {
        "cooling": True,
        "t_in": 25,
        "comfort": 26,
        "pre_target": 23,
        "weather": [(35, 0)] * 2,
        "prices": [0.09, 0.55],
        "surplus_kw": 3,
        "ac_kw": 2,
        "step_h": 1,
    }
    kwargs.update(changes)
    return advise(Thermal(k=0.1, g=0, n=50), **kwargs)


def test_only_time_limited_cheap_power_prompts_early_conditioning():
    assert _advice(step_h=3, surplus_kw=0).action == "idle"
    assert _advice(step_h=3, first_step_h=0.25, surplus_kw=0).action == "run"
    # Discomfort is several hours away, but the last cheap hour is now.
    assert (
        _advice(
            weather=[(25, 0)] * 3 + [(40, 0)],
            prices=[0.09, 0.55, 0.55, 0.55],
            surplus_kw=0,
        ).action
        == "run"
    )
    # A price spike that is over before discomfort starts is irrelevant.
    assert (
        _advice(
            weather=[(25, 0), (25, 0), (40, 0)], prices=[0.09, 0.55, 0.09], surplus_kw=0
        ).action
        == "idle"
    )


def test_unreachable_and_invalid_targets_never_trigger_preconditioning():
    assert _advice(weather=[(44, 0)] * 2).action == "idle"
    assert _advice(pre_target=27).action == "idle"
    assert _advice(ac_kw=0).action == "idle"


@pytest.mark.parametrize("running", [True, False])
def test_solar_reason_does_not_promise_free_electricity(running):
    advice = _advice(running=running, surplus_kw=1.8)
    assert advice.action == "run"
    assert "sun" in advice.reason
    assert "free" not in advice.reason


@pytest.mark.parametrize("cooling", [True, False])
def test_already_outside_comfort_is_not_a_reason_to_defer_for_storage(cooling):
    outside = 27 if cooling else 17
    advice = _advice(
        cooling=cooling,
        t_in=outside,
        comfort=26 if cooling else 18,
        pre_target=23 if cooling else 21,
        weather=[(outside, 0)] * 2,
        surplus_kw=0,
        stored_kwh=40,
        running=True,
    )
    assert advice.action == "run"
    assert "comfort" in advice.reason


@pytest.mark.parametrize("cooling", [True, False])
def test_no_new_paid_start_on_comfort_alone(cooling):
    outside = 27 if cooling else 17
    advice = _advice(
        cooling=cooling,
        t_in=outside,
        comfort=26 if cooling else 18,
        pre_target=23 if cooling else 21,
        weather=[(outside, 0)] * 2,
        prices=[0.55, 0.55],
        surplus_kw=0,
        running=False,
    )
    assert advice.action == "idle"
