# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Phase observations from instrument to dashboard and private report."""

from __future__ import annotations

import json
from typing import Any

import pytest
from homeassistant.util import dt as dt_util

from custom_components.hecs import support
from custom_components.hecs.phases import PhaseEvidence, PhaseMonitor, _read

from .common import House, part
from .test_cars import CAR, LEVEL, PLUG, POWER

MAPPING = {
    f"phase_{role}_{n}": f"sensor.meter_{role}_{n}"
    for role in ("current", "power", "voltage")
    for n in (1, 2, 3)
}


def meters(house: House, kw: float = 0, *, home: str = "home") -> None:
    put = house.hass.states.async_set
    put(CAR["tracker"], home)
    put(PLUG, "on")
    put(LEVEL, "40", {"unit_of_measurement": "%"})
    put(POWER, str(kw), {"unit_of_measurement": "kW"})
    for n, (raw, watts) in enumerate(
        ((-2200, -500), (5300 + kw * 4000, 1000 + kw * 1000), (3000, -500)), 1
    ):
        for role, value, unit in (
            ("current", raw, "mA"),
            ("power", watts, "W"),
            ("voltage", 231, "V"),
        ):
            put(MAPPING[f"phase_{role}_{n}"], str(value), {"unit_of_measurement": unit})


async def start(house: House, **extra: Any) -> None:
    meters(house)
    await house.start(
        {"watch_only": True, **MAPPING},
        [part("car", "ev", "Example", CAR | extra)],
    )


async def test_mixed_flows_watch_only_and_report(house: House) -> None:
    await start(house)
    assert house.state("sensor", "phase_monitor") == "L2 busiest"
    data = house.attributes("sensor", "phase_monitor")
    assert data["observation_only"]
    assert data["limit_a"] is None
    assert [r["amps"] for r in data["phases"]] == [2.2, 5.3, 3]
    assert [r["volts"] for r in data["phases"]] == [231] * 3
    assert [r["power_kw"] for r in data["phases"]] == [-0.5, 1, -0.5]
    car = data["cars"][0]
    assert car["phase"] is None
    assert car["suggested_phase"] is None
    assert car["requested_a"] is None
    assert car["minimum_kw"] == 1.38
    assert car["home_kw"] == 0
    assert car["charging"] is False
    report = support.report(house.hub, "test")["phase_monitor"]
    assert report["phases"][1]["amps"] == 5.3
    assert report["cars"][0]["minimum_kw"] == 1.38
    text = json.dumps(report, allow_nan=False).lower()
    for private in (
        "sample_time",
        "reason",
        "name",
        "sensor.",
        "example",
        "test car",
        "device_tracker",
    ):
        assert private not in text
    await house.tick(5)
    assert house.state("sensor", "phase_monitor") == "Waiting for readings"
    stale = house.attributes("sensor", "phase_monitor")
    assert stale["busiest"] is None
    assert stale["cars"][0]["home_kw"] is None
    assert all(r["status"] == "stale" and r["amps"] is None for r in stale["phases"])
    assert house.sent() == []


@pytest.mark.parametrize(
    ("count", "supply", "minimum", "confirmed"),
    [(1, 1, 1.38, 1), (3, 1, 4.14, None), (1, True, 1.38, None)],
)
async def test_measured_rate_drops_when_location_lost(
    house: House, count: int, supply: Any, minimum: float, confirmed: int | None
) -> None:
    await start(house, phases=count, supply_phase=supply)
    for _ in range(8):
        meters(house, 3.2)
        await house.tick()
    info = house.hub.phase_monitor.attrs["cars"][0]
    assert info["minimum_kw"] == minimum
    assert info["phase"] == confirmed
    assert info["home_kw"] == 3.2
    assert info["typical_kw"] == pytest.approx(3.2)
    for location in ("not_home", "unavailable"):
        meters(house, 7, home=location)
        await house.tick()
        info = house.hub.phase_monitor.attrs["cars"][0]
        assert info["home_kw"] is info["typical_kw"] is info["requested_a"] is None
        assert info["charging"] is None
        assert info["samples"] == 0
    assert house.sent() == []


async def test_three_starts_then_reload(house: House) -> None:
    await start(house)
    hub = house.hub
    for n in range(1, 4):
        for kw in [0.0] * 6 + [3.2] * 5:
            meters(house, kw)
            await house.tick()
        row = hub.phase_monitor.attrs["cars"][0]
        assert row["samples"] == n
        assert row["suggested_phase"] == (2 if n == 3 else None)
        assert row["phase"] is None
    saved = json.loads(json.dumps(hub.phase_monitor.dump(), allow_nan=False))
    restored = PhaseMonitor(hub)
    restored.load(saved)
    key = next(iter(hub.cars))
    assert restored.evidence[key].suggestion == 2
    assert restored.speeds[key].dump() == hub.phase_monitor.speeds[key].dump()
    for changes in (
        {"votes": [1, 1, True]},
        {"votes": [2] * 6},
        {"source": []},
        {"votes": {}},
    ):
        other = PhaseMonitor(hub)
        other.load({key: saved[key] | changes})
        assert not other.evidence[key].votes
    assert house.sent() == []


def cycle(
    e: PhaseEvidence,
    t: int,
    after: tuple[float, ...],
    *,
    disturb: bool = False,
    ramp: bool = False,
) -> None:
    for dt in range(0, 180, 30):
        e.observe(t + dt, (1.1 if disturb and dt == 60 else 0.0, 0.0, 0.0), 0)
    for dt in range(180, 300, 30):
        e.observe(t + dt, after, 1.8 if ramp and dt == 210 else 3.2)


def test_conflict_reversed_generation_and_gaps() -> None:
    e = PhaseEvidence()
    for i, after in enumerate(((0, -3.2, 0), (1.1, 3.2, 0), (0, 1.8, 0), ())):
        cycle(e, i * 300, after)
    cycle(e, 1200, (0, 3.2, 0), disturb=True)
    cycle(e, 1500, (0, 3.2, 0), ramp=True)
    assert not e.votes
    for i in (1800, 2100, 2400):
        cycle(e, i, (0, 3.2, 0))
    assert e.suggestion == 2
    e.observe(3000, (3.2, 0, 0), 3.2)
    assert len(e.votes) == 3
    cycle(e, 3030, (3.2, 0, 0))
    assert e.suggestion is None


async def test_missing_duplicate_wrong_units_out_of_range(house: House) -> None:
    await house.start(
        {
            "phase_current_1": "sensor.one",
            "phase_current_2": "sensor.two",
            "phase_current_3": "sensor.two",
            "phase_limit": 1001,
        }
    )
    hub = house.hub
    now = dt_util.utcnow().timestamp()
    for raw, unit, expected in [
        ("nan", "A", "invalid"),
        ("1", "V", "invalid"),
        ("unknown", "A", "unavailable"),
        ("inf", "A", "invalid"),
        ("0", "A", "ok"),
    ]:
        house.hass.states.async_set("sensor.one", raw, {"unit_of_measurement": unit})
        assert _read(hub, "sensor.one", "current", now)[0] == expected
    for bad in (True, 1, {}):
        assert _read(hub, bad, "current", now)[1] is None
    hub.phase_monitor.observe(now)
    assert hub.phase_monitor.label == "Partial readings"
    assert hub.phase_monitor.attrs["limit_a"] is None
    assert [x["status"] for x in hub.phase_monitor.attrs["phases"]] == [
        "ok",
        "invalid",
        "invalid",
    ]
    assert _read(hub, "sensor.one", "current", now - 300)[0] == "stale"


async def test_no_mapping_no_data(house: House) -> None:
    await house.start()
    monitor = house.hub.phase_monitor
    assert not monitor.enabled
    assert not monitor.attrs
    assert not monitor.dump()
    assert "phase_monitor" not in support.report(house.hub, "test")


def test_no_repeat_votes_from_cached_reports() -> None:
    evidence = PhaseEvidence()
    for t in range(0, 180, 30):
        evidence.sample((t, t, t, t), (0.0, 0.0, 0.0), 0.0)
    for t in range(180, 300, 30):
        evidence.sample((180, t, t, t), (0.0, 3.2, 0.0), 3.2)
    assert not evidence.votes
    assert evidence.start is None
    evidence.sample((170, 170, 170, 170), (0.0, 3.2, 0.0), 3.2)
    assert not evidence.stamps


async def test_reading_after_unplug(house: House) -> None:
    await start(house)
    meters(house, 3.2)
    await house.tick()
    monitor = house.hub.phase_monitor
    assert monitor.attrs["cars"][0]["home_kw"] == 3.2
    house.hass.states.async_set(PLUG, "off")
    monitor.observe(dt_util.utcnow().timestamp())
    assert monitor.attrs["cars"][0]["home_kw"] is None


async def test_reused_line_meter(house: House) -> None:
    meters(house, 3.2)
    await house.start(
        {"watch_only": True, **MAPPING, "phase_power_1": POWER},
        [part("car", "ev", "Example", CAR)],
    )
    assert house.hub.phase_monitor.attrs["cars"][0]["home_kw"] is None


async def test_partial_supply_split_and_zero_voltage(house: House) -> None:
    meters(house)
    await house.start(
        {"watch_only": True, **MAPPING, "phase_limit": 40},
        [part("car", "ev", "Example", CAR)],
    )
    put = house.hass.states.async_set
    put(PLUG, "off")
    put(MAPPING["phase_current_1"], "5300", {"unit_of_measurement": "mA"})
    put(MAPPING["phase_voltage_3"], "0", {"unit_of_measurement": "V"})
    await house.tick()
    monitor = house.hub.phase_monitor
    assert monitor.label == "Monitoring"
    assert monitor.attrs["busiest"] is None
    assert monitor.attrs["limit_a"] == 40
    assert monitor.attrs["phases"][2]["volts"] is None
    assert monitor.attrs["cars"][0]["plugged"] is False
    put(MAPPING["phase_current_1"], "bad", {"unit_of_measurement": "mA"})
    await house.tick()
    assert monitor.attrs["phases"][0]["status"] == "invalid"
    assert house.sent() == []


def test_no_vote_for_small_steps_or_short_baselines() -> None:
    evidence = PhaseEvidence()
    for t in (0, 60, 120):
        evidence.observe(t, (0.0, 0.0, 0.0), 0.0)
    evidence.observe(150, (0.0, 3.2, 0.0), 3.2)
    assert evidence.start is None
    for t in range(180, 360, 30):
        evidence.observe(t, (0.0, 0.0, 0.0), 0.0)
    evidence.observe(360, (0.0, 0.8, 0.0), 0.8)
    assert evidence.start is None


async def test_other_car_charging_blocks_line_suggestion(house: House) -> None:
    meters(house)
    await house.start(
        {"watch_only": True, **MAPPING},
        [
            part("car", "first", "First", CAR),
            part(
                "car",
                "second",
                "Second",
                CAR
                | {
                    "power": "sensor.second_ev",
                    "name": "Second",
                    "switch": "switch.second_ev",
                    "current": "number.second_ev",
                    "plugged": "binary_sensor.second_ev",
                    "tracker": "device_tracker.second_ev",
                    "soc": "sensor.second_soc",
                },
            ),
        ],
    )
    for kw in [0.0] * 6 + [3.2] * 5:
        meters(house, kw)
        house.hass.states.async_set("device_tracker.second_ev", "home")
        house.hass.states.async_set("binary_sensor.second_ev", "on")
        house.hass.states.async_set(
            "sensor.second_soc", "65", {"unit_of_measurement": "%"}
        )
        house.hass.states.async_set(
            "sensor.second_ev", "1.6", {"unit_of_measurement": "kW"}
        )
        await house.tick()
    cars = house.hub.phase_monitor.attrs["cars"]
    assert {c["home_kw"] for c in cars} == {1.6, 3.2}
    assert all(c["samples"] == 0 for c in cars)
    assert house.sent() == []


@pytest.mark.parametrize(("on_off", "expected"), [(False, 1.38), (True, 7.36)])
async def test_meter_only_is_not_a_fixed_current_switch(
    house: House, on_off: bool, expected: float
) -> None:
    profile = {
        k: v for k, v in CAR.items() if k != "current" and (on_off or k != "switch")
    }
    meters(house)
    await house.start(
        {"watch_only": True, **MAPPING}, [part("car", "ev", "Example", profile)]
    )
    hub = house.hub
    car = next(iter(hub.cars.values()))
    row = hub.phase_monitor.attrs["cars"][0]
    assert row["minimum_kw"] == expected
    assert row["requested_a"] is None
    reason = hub._car_watch(car, False, 1.5, False)
    assert ("covers the configured minimum" in reason) is (not on_off)
    assert "covers the configured minimum" not in hub._car_watch(
        car, False, 1.37, False
    )
    assert house.sent() == []
