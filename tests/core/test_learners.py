# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import json
import random
from datetime import UTC, date, datetime, timedelta

import pytest

from custom_components.hecs.core.battery import (
    CapacityLearner,
    Margin,
    round_trip,
)
from custom_components.hecs.core.ewma import Ewma, saved_number
from custom_components.hecs.core.ledger import HourRow, Ledger, Snapshot
from custom_components.hecs.core.load import LoadModel
from custom_components.hecs.core.solar import ShadeProfile, SolarModel, panel_power
from custom_components.hecs.core.tariff import Tariff, Window, parse_time
from custom_components.hecs.core.thermal import Thermal, advise


def test_ewma_first_samples_are_a_plain_average():
    e = Ewma(alpha=0.1)
    for v in (10, 20, 30):
        e.update(v)
    assert e.value == pytest.approx(20)


def test_ewma_rejects_nonsense_and_survives_reload():
    e = Ewma(low=0, high=10)
    e.update(5)
    for bad in (float("nan"), float("inf"), -1, 11):
        assert not e.update(bad)
    assert e.value == 5
    assert e.rejected == 4
    other = Ewma(low=0, high=10)
    other.load(e.dump())
    assert other.value == 5
    for junk in (None, {}, {"value": "x"}, {"value": 99}, []):
        fresh = Ewma(low=0, high=10)
        fresh.load(junk)
        assert fresh.value is None


def test_a_damaged_saved_field_does_not_stop_the_restore():
    e = Ewma(low=0, high=10)
    e.load({"value": 1.0, "n": "3.5", "rejected": "x", "var": "y", "err": True})
    assert (e.value, e.n, e.rejected, e.var, e.err) == (1.0, 1, 0, 0.0, 0.0)
    e.load({"value": 2.0, "n": 4, "rejected": -3})
    assert (e.value, e.n, e.rejected) == (2.0, 4, 0)
    saved = LoadModel().dump()
    saved["day_error"] = {"value": 0.1, "n": 6, "rejected": "x"}
    model = LoadModel()
    model.load(saved)
    assert model.day_error.value == 0.1
    learner = CapacityLearner()
    learner.load([[50.0, "x"], [40.0, 4.0], ["y", 1.0]])
    assert learner.drops == [(40.0, 4.0)]


def test_ewma_step_caps():
    e = Ewma(alpha=1.0, max_drop=0.2, max_rise=0.5)
    e.update(10)
    e.update(0)
    assert e.value == pytest.approx(8)
    e.update(100)
    assert e.value == pytest.approx(12)


def tou() -> Tariff:
    return Tariff(
        "TOU",
        0.24,
        [
            Window("Cheap", 0.09, 540, 900),
            Window("Peak", 0.55, 900, 1260),
            Window("Night", 0.20, 1380, 360),
            Window("Summer weekend", 0.05, 0, 0, "weekends", frozenset({1})),
        ],
        export_rate=0.02,
        export_windows=[Window("Evening", 0.10, 900, 1260)],
    )


def test_tariff_windows():
    t = tou()
    wed = datetime(2026, 7, 1, tzinfo=UTC)
    rates = {h: t.import_rate(wed.replace(hour=h)) for h in range(24)}
    assert rates[8] == 0.24
    assert rates[9] == rates[14] == 0.09
    assert rates[15] == rates[20] == 0.55
    assert rates[23] == rates[0] == rates[5] == 0.20
    assert rates[6] == 0.24
    assert t.export_price(wed.replace(hour=16)) == 0.10
    assert t.export_price(wed) == 0.02
    assert t.period_name(wed.replace(hour=10)) == "Cheap"
    assert t.next_change(wed.replace(hour=10, minute=7)) == wed.replace(hour=15)


def test_tariff_holiday_counts_as_weekend_and_months_filter():
    t = Tariff("x", 0.3, [Window("WE", 0.1, 0, 0, "weekends")])
    wednesday = datetime(2026, 7, 1, 12, tzinfo=UTC)
    assert t.import_rate(wednesday) == 0.3
    t.is_holiday = lambda d: d == date(2026, 7, 1)
    assert t.import_rate(wednesday) == 0.1
    s = Tariff("x", 0.3, [Window("Summer", 0.5, 0, 0, months=frozenset({12, 1}))])
    assert s.import_rate(datetime(2026, 1, 5, tzinfo=UTC)) == 0.5
    assert s.import_rate(wednesday) == 0.3


def test_tariff_events_beat_live_prices():
    t = tou()
    noon = datetime(2026, 7, 1, 12, tzinfo=UTC)
    t.dynamic_import = [(noon, noon + timedelta(hours=1), 0.77)]
    assert t.import_rate(noon) == 0.77
    assert t.period_name(noon) == "Live price"
    t.events = [(noon, noon + timedelta(hours=1), 0.0)]
    assert t.import_rate(noon) == 0.0


@pytest.mark.parametrize("bad", ["25:00", "12:75", "12:-1", "x"])
def test_bad_times(bad):
    with pytest.raises(ValueError):  # noqa: PT011
        parse_time(bad)


def snap(ts, **kw):
    base = {"pv": 2.0, "load": 1.0, "grid_in": 0.0, "grid_out": 1.0}
    return Snapshot(ts=ts, **{**base, **kw})


def test_ledger_integrates_and_closes_hours():
    ledger = Ledger()
    closed = []
    for ts in range(0, 7230, 30):
        closed += ledger.add(snap(ts, price_out=0.1))
    assert [r.ts for r in closed] == [0, 3600]
    row = closed[0]
    assert row.complete
    assert row.pv == pytest.approx(2)
    assert row.credit == pytest.approx(0.1)


def test_ledger_leaves_gaps_alone():
    ledger = Ledger()
    ledger.add(snap(0))
    ledger.add(snap(1800))
    ledger.add(snap(1830))
    row = ledger.rows[0]
    assert row.seconds == 30
    assert not row.complete


def test_late_snapshots_do_not_make_the_ledger_bill_twice():
    ledger = Ledger()
    for ts in (0, 120, 60, 180):
        ledger.add(snap(ts, price_out=0.10))
    assert ledger.rows[0].seconds == 180
    assert ledger.rows[0].credit == pytest.approx(0.005)


def test_linear_meter_ramp_is_split_at_the_hour_before_pricing():
    ledger = Ledger()
    ledger.add(snap(3540, grid_out=0, price_out=0.10, keep_price=True))
    ledger.add(snap(3660, grid_out=6, price_out=0.30, keep_price=True))
    # The ramp is at 3 kW on the boundary, averaging 1.5 then 4.5 kW.
    assert ledger.rows[0].grid_out == pytest.approx(1.5 / 60)
    assert ledger.rows[3600].grid_out == pytest.approx(4.5 / 60)
    assert ledger.rows[0].credit == pytest.approx(1.5 / 60 * 0.10)
    assert ledger.rows[3600].credit == pytest.approx(4.5 / 60 * 0.30)


def test_ledger_round_trips_and_drops_junk():
    ledger = Ledger()
    for ts in range(0, 3700, 60):
        ledger.add(snap(ts, soc=50.0))
    other = Ledger()
    other.load([*ledger.dump(), [1, 2], "x", None])
    assert len(other.rows) == len(ledger.rows)
    assert other.rows[0].pv == pytest.approx(2, abs=1e-3)


def test_panel_power_is_sensible():
    assert panel_power(6.6, 0, 20, 1) == 0
    cold, hot = panel_power(6.6, 1000, 5, 2), panel_power(6.6, 1000, 42, 2)
    assert 4 < hot < cold < 6.6


def test_solar_bias_is_learned_per_provider():
    model = SolarModel()
    random.seed(1)
    for _ in range(40):
        truth = random.uniform(10, 30)
        model.skill("high").score_day(truth * 1.4, truth, throttled=False)
        model.skill("good").score_day(truth * 1.02, truth, throttled=False)
    assert model.skill("high").multiplier == pytest.approx(1 / 1.4, abs=0.03)
    blend = model.blend({"high": {0: 14.0}, "good": {0: 10.2, 1: 5.0}})
    assert blend[0] == pytest.approx(10, abs=0.3)
    assert blend[1] == pytest.approx(5 / 1.02, abs=0.2)


def test_throttled_days_only_raise():
    skill = SolarModel().skill("x")
    for _ in range(10):
        skill.score_day(20, 18, throttled=False)
    before = skill.ratio.value
    assert not skill.score_day(20, 5, throttled=True)
    assert skill.ratio.value == before
    assert skill.score_day(20, 20, throttled=True)


def test_shade_moves_energy_but_keeps_the_total():
    shade = ShadeProfile()
    forecast = dict.fromkeys(range(8, 18), 2.0)
    actual = {h: (0.4 if h >= 15 else 2.0) for h in forecast}
    for _ in range(30):
        shade.learn(forecast, actual)
    shaped = shade.apply(forecast)
    assert sum(shaped.values()) == pytest.approx(20)
    assert shaped[16] < 0.7
    assert shaped[10] > 2.0


def test_load_model_learns_shape_and_heat():
    model = LoadModel(default_kwh_day=10)
    random.seed(2)
    for _ in range(60):
        peak = random.uniform(18, 40)
        temps = {h: peak - abs(h - 15) for h in range(24)}
        hours = {
            h: (1.5 if 17 <= h <= 21 else 0.3) + 0.12 * max(temps[h] - 24, 0)
            for h in range(24)
        }
        model.learn_day(hours, temps, rest_day=False)
    assert model.cool.slope == pytest.approx(0.12, abs=0.04)
    assert model.predict(18, False, 20) == pytest.approx(1.5, abs=0.4)
    assert model.predict(18, False, 38) > model.predict(18, False, 20) + 1
    # A weekend nobody has seen yet borrows the weekday shape.
    assert model.predict(18, True, 20) == model.predict(18, False, 20)
    other = LoadModel()
    other.load(model.dump())
    assert other.predict(18, False, 38) == pytest.approx(model.predict(18, False, 38))


def test_load_model_needs_a_full_day():
    assert not LoadModel().learn_day(dict.fromkeys(range(10), 1.0), {}, False)


def test_thermal_fit_finds_the_house():
    random.seed(3)
    house = Thermal()
    k, g = 1 / 25, 0.8
    t_in = 22.0
    for hour in range(600):
        t_out = 20 + 12 * max(0, 1 - abs(hour % 24 - 14) / 8) + random.gauss(0, 1)
        sun = max(0, 1 - abs(hour % 24 - 12) / 6)
        new = t_in + k * (t_out - t_in) + g * sun + random.gauss(0, 0.05)
        house.learn_idle(t_in, new, t_out, sun, 1.0)
        t_in = new
    assert house.ready
    assert house.time_constant == pytest.approx(25, rel=0.25)
    assert house.g == pytest.approx(0.8, abs=0.2)


def test_thermal_rejects_a_door_left_open():
    assert not Thermal().learn_idle(22, 30, 40, 1, 1)


def test_thermal_advice():
    house = Thermal(k=1 / 12, g=0.8, n=100)
    for _ in range(5):
        house.learn_active(26, 23, 35, 0.5, 1, cooling=True)
    hot = [(38.0, 0.9)] * 4 + [(37.0, 0.5)] * 12
    prices = [0.09] * 3 + [0.55] * 13
    common = {
        "cooling": True,
        "comfort": 26.0,
        "pre_target": 22.0,
        "weather": hot,
        "ac_kw": 2.5,
        "step_h": 0.5,
    }
    sunny = advise(house, t_in=24.5, prices=prices, surplus_kw=4, **common)
    assert sunny.action == "run"
    assert "sun" in sunny.reason
    cheap = advise(house, t_in=24.5, prices=prices, surplus_kw=0, **common)
    assert cheap.action == "run"
    assert "cheaper" in cheap.reason
    done = advise(house, t_in=21.9, prices=prices, surplus_kw=4, **common)
    assert done.action == "coast"
    mild = {**common, "weather": [(22.0, 0.1)] * 16}
    assert advise(house, t_in=22, prices=prices, surplus_kw=4, **mild).action == "idle"


def test_a_battery_that_covers_the_peak_makes_early_cooling_pointless():
    """Buying now to cool early saves nothing when stored power runs it later."""
    house = Thermal(k=1 / 12, g=0.8, n=100)
    for _ in range(5):
        house.learn_active(26, 23, 35, 0.5, 1, cooling=True)
    common = {
        "cooling": True,
        "t_in": 24.5,
        "comfort": 26.0,
        "pre_target": 22.0,
        "weather": [(38.0, 0.9)] * 4 + [(37.0, 0.5)] * 12,
        "prices": [0.09] * 3 + [0.55] * 13,
        "ac_kw": 2.5,
        "step_h": 0.5,
    }
    covered = advise(house, surplus_kw=0, stored_kwh=30, **common)
    assert covered.action == "idle"
    assert "battery covers" in covered.reason
    # A battery with little to spare, or none at all, still pre-cools on cheap power.
    for stored in (1.0, 0.0, None):
        short = advise(house, surplus_kw=0, stored_kwh=stored, **common)
        assert short.action == "run", stored
        assert "cheaper" in short.reason
    # Spare sun is free either way.
    sunny = advise(house, surplus_kw=4, stored_kwh=30, **common)
    assert sunny.action == "run"
    assert "sun" in sunny.reason


def test_lead_time_out_of_reach():
    weak = Thermal(k=0.3, g=2.0)
    assert weak.lead_hours(26, 20, 44, 1, cooling=True) is None
    assert weak.lead_hours(20, 22, 30, 0, cooling=True) == 0


def test_capacity_is_measured_from_real_discharges():
    learner = CapacityLearner()
    ts = 0.0
    for _ in range(8):
        soc = 95.0
        while soc > 30:
            learner.update(ts, soc, 0, 2.0)
            ts += 60
            soc -= 100 * (2.0 / 60) / 8.6
        learner.update(ts, soc, 3.0, 0)
        ts += 60
    size, confirmed = learner.estimate(10)
    assert confirmed
    assert size == pytest.approx(8.6, abs=0.2)


def test_capacity_unconfirmed_keeps_rated():
    assert CapacityLearner().estimate(13.5) == (13.5, False)


def test_round_trip():
    assert round_trip(100, 90, 10, 0) == pytest.approx(0.9, abs=0.001)
    assert round_trip(5, 4, 10, 0) is None


def test_margin_rises_fast_and_falls_slowly():
    margin = Margin(10)
    assert margin.night(10, 10, clean=True) == pytest.approx(0.7)
    assert margin.night(15, 10, clean=True) == pytest.approx(0.35)
    value = margin.value
    for _ in range(13):
        margin.night(60, 10, clean=True)
    assert margin.value == value
    for _ in range(20):
        margin.night(60, 10, clean=True)
    assert margin.value < value
    for _ in range(50):
        margin.night(5, 10, clean=True)
    assert margin.value <= 3.5


def test_margin_keeps_a_small_surplus():
    """Nothing learned, saved or trimmed takes the last 5% of the battery away."""
    margin = Margin(10)
    assert margin.value == pytest.approx(0.5)
    for _ in range(200):
        margin.night(90, 10, clean=True)
    assert margin.value == pytest.approx(0.5)
    margin.load({"value": 0.0})
    assert margin.value == pytest.approx(0.5)


def test_hour_row_base_load_never_negative():
    assert HourRow(ts=0, load=1, ev=2).base_load == 0


def test_clouds_right_now_bend_the_next_hours_only():
    sun = SolarModel()
    now = 1_000_000.0
    slots = {int(now) + h * 3600: 2.0 for h in range(13)}
    sun.see(now, 1.0, 4.0)
    assert sun.live(now, slots) == slots, "one look is not enough"
    for minutes in (5, 10, 15):
        sun.see(now + minutes * 60, 1.0, 4.0)
    bent = list(sun.live(now + 900, slots).values())
    assert bent[0] == pytest.approx(0.5)
    assert bent[:8] == sorted(bent[:8])
    assert bent[9:] == [2.0] * 4
    assert sun.live(now + 7200, slots) == slots, "old news does not count"


def test_dusk_says_nothing_about_clouds():
    sun = SolarModel()
    for minutes in range(0, 30, 5):
        sun.see(minutes * 60, 0.0, 0.1)
    assert not sun.recent


def test_saved_number_takes_a_huge_whole_number_for_the_default():
    huge = json.loads("1" + "0" * 400)
    assert saved_number(huge, 5.0) == 5.0
    assert saved_number(-huge, 5.0) == 5.0
    assert saved_number(7, 5.0) == 7.0
