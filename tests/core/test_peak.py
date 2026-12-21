# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Reference calculations for an opt-in peak price target."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.peak import peak_target, required_energy
from custom_components.hecs.core.planner import Limits, Slot

SPEC = BatterySpec(20, 4, 5, round_trip=0.81)
RULES = Limits(8, 3, wear=0.01, reserve_soc=20)
START = datetime(2025, 5, 26, 12, tzinfo=UTC)


def periods() -> list[Slot]:
    return [
        Slot(START + timedelta(minutes=i * 30), 0.5, 0, 0.3, buy, 0)
        for i, buy in enumerate([0.09] * 6 + [0.41] * 4 + [0.19] * 2)
    ]


def earlier() -> dict[int, HourRow]:
    rows = {}
    for day in range(1, 15):
        for h in (3, 4):
            ts = int((START - timedelta(days=day) + timedelta(hours=h)).timestamp())
            rows[ts] = HourRow(ts, load=day * 0.25, seconds=3600)
    return rows


def test_sun_only_offsets_later_deficits() -> None:
    assert required_energy([(-4, 1), (4, 1)], SPEC) == pytest.approx(4 / 0.9 - 3.6)
    assert required_energy([(4, 1), (-4, 1)], SPEC) == pytest.approx(4 / 0.9)
    assert required_energy([(20, 0.5)], SPEC) == pytest.approx(2.5 / 0.9)


def test_quantile_uses_stored_kwh_and_net_value_after_wear() -> None:
    slots = periods()
    target = peak_target(slots, earlier(), SPEC, RULES)
    assert target
    assert target.percentile == pytest.approx(1 - 0.09 / (0.81 * 0.4))
    assert target.slot == 5
    assert target.days == 14
    # ceil(15*0.72222) selects the 11th of 14 samples.
    assert target.risk_kwh == pytest.approx(11 * 0.5 / 0.9)
    assert target.forecast_kwh == pytest.approx(1.2 / 0.9)
    assert target.target_soc == pytest.approx(20 + 100 * (5.5 / 0.9) / 20)
    assert slots == periods()


def test_incomplete_history_and_future_cannot_leak_into_target() -> None:
    rows = earlier()
    for r in list(rows.values())[::2][:7]:
        r.seconds = 0
    for r in list(rows.values())[-2:]:
        r.unusual_s = 60
    for h in (3, 4):
        ts = int(START.timestamp()) + h * 3600
        rows[ts] = HourRow(ts, load=50, seconds=3600)
    assert peak_target(periods(), rows, SPEC, RULES) is None


def test_controlled_loads_do_not_count_twice() -> None:
    rows = earlier()
    for r in rows.values():
        r.flex = r.load * 0.25
        r.ev = r.load * 0.75
    target = peak_target(periods(), rows, SPEC, RULES)
    watched = peak_target(periods(), rows, SPEC, RULES, exclude_flexible=False)
    assert target
    assert watched
    assert target.risk_kwh == pytest.approx(0)
    assert target.target_soc < watched.target_soc


@pytest.mark.parametrize(
    "limits",
    [
        replace(RULES, allow_grid_charge=False),
        replace(RULES, storm_soc=90),
        replace(RULES, peak_cost=4),
        replace(RULES, wear=0.35),
        replace(RULES, allow_export=True),
        replace(RULES, import_kw=0),
    ],
)
def test_owner_and_price_limits(limits: Limits) -> None:
    assert peak_target(periods(), earlier(), SPEC, limits) is None


@pytest.mark.parametrize(
    ("i", "key", "value"),
    [
        (0, "buy", -0.01),
        (3, "sell", 0.07),
        (1, "goal_soc", 85),
        (0, "may_charge", False),
        (6, "hours", 0.25),
        (6, "pv", float("nan")),
        (7, "peak_kw", 2),
        (11, "buy", 0.6),
        (11, "goal_soc", 24),
        (11, "sell", 0.1),
    ],
)
def test_no_hidden_override_or_malformed_slots(i: int, key: str, value: float) -> None:
    slots = periods()
    slots[i] = replace(slots[i], **{key: value})
    assert peak_target(slots, earlier(), SPEC, RULES) is None


def test_partial_start_and_capacity_cap() -> None:
    slots = periods()
    slots[0] = replace(slots[0], start=START + timedelta(minutes=20), hours=1 / 6)
    small = replace(SPEC, capacity=4, max_soc=88)
    target = peak_target(slots, earlier(), small, RULES)
    assert target
    assert target.target_soc == 88


def test_unfinished_peak_and_missing_local_hour() -> None:
    slots = periods()
    assert peak_target(slots[:10], earlier(), SPEC, RULES) is None
    shifted = [replace(s, start=s.start + timedelta(minutes=30)) for s in slots]
    assert peak_target(shifted, earlier(), SPEC, RULES) is None


def test_bad_physical_inputs_are_skipped() -> None:
    for field, value in (
        ("capacity", float("nan")),
        ("round_trip", 0),
        ("max_soc", 105),
    ):
        assert (
            peak_target(periods(), earlier(), replace(SPEC, **{field: value}), RULES)
            is None
        )


def test_full_battery_cannot_carry_two_battery_loads_through_sunrise() -> None:
    spec = BatterySpec(10, 10, 10, round_trip=1)
    assert required_energy([(-9, 1), (9, 1), (9, 1)], spec) == 0
    assert required_energy([(-5, 1), (9, 1), (9, 1)], spec) == 4
    assert required_energy([(-5, 1), (9, 1), (9, 1)], spec, 40) == 1


def test_monitored_cars_count_when_other_loads_are_controlled() -> None:
    rows = earlier()
    for row in rows.values():
        row.ev = row.load * 0.6
        row.flex = row.load * 0.4
    target = peak_target(periods(), rows, SPEC, RULES, exclude_cars=False)
    assert target
    assert target.risk_kwh == pytest.approx(5.5 * 0.6 / 0.9)
