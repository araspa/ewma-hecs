# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The city the smoke check picks, and what its checks ask of a pretend HECS."""

from __future__ import annotations

import importlib.util
import json
import sys
from contextlib import nullcontext
from datetime import UTC, datetime, tzinfo
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core.demand import DemandSpec, DemandTracker

ROOT = Path(__file__).resolve().parents[2]


class Clock:
    """Time that only passes when the check sleeps."""

    def __init__(self) -> None:
        self.now = 0

    async def sleep(self, seconds: float) -> None:
        self.now += int(seconds)

    def monotonic(self) -> float:
        return float(self.now)


def _load(monkeypatch: pytest.MonkeyPatch, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "dev" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def smoke(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> ModuleType:
    """dev/smoke.py, which imports dev/demo.py by its bare name, on a pretend clock."""
    _load(monkeypatch, "demo")
    module = _load(monkeypatch, "smoke")
    monkeypatch.setattr(module, "asyncio", SimpleNamespace(sleep=clock.sleep))
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=clock.monotonic))
    return module


async def _nothing(*_args: Any, **_data: Any) -> None:
    return None


# --- lead-105: which city a run is in ----------------------------------------


async def _city_at(
    smoke: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    folder: Path,
    moment: datetime,
) -> str:
    """The city prepare_house picks for a run that starts at this moment."""

    class Then(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:  # type: ignore[override]
            return moment.astimezone(tz)

    monkeypatch.setattr(sys.modules["demo"], "datetime", Then)
    monkeypatch.setattr(smoke, "datetime", Then)
    monkeypatch.setattr(smoke, "fresh_folder", lambda _config: None)
    chosen: list[str] = []

    def prepare(_config: Path, city: str) -> None:
        chosen.append(city)
        raise LookupError  # the city is all this test needs

    monkeypatch.setattr(smoke, "prepare", prepare)
    with pytest.raises(LookupError):
        await smoke.prepare_house(folder)
    return chosen[0]


async def test_lead_105_the_smoke_run_is_put_where_the_sun_is_high(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """At 03:30 UTC in December it is a summer afternoon in Canberra.

    New Delhi is then nearest to eleven o'clock, but it is a winter morning there.
    """
    moment = datetime(2026, 12, 24, 3, 30, tzinfo=UTC)
    assert await _city_at(smoke, monkeypatch, tmp_path, moment) == "canberra"


async def test_lead_105_control_late_morning_in_the_summer_stays(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """At 09:00 UTC in December it is eleven o'clock on a summer day in Pretoria."""
    moment = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
    assert await _city_at(smoke, monkeypatch, tmp_path, moment) == "pretoria"


# --- lead-107: the demand peak before and after a half hour is measured ------

TODAY = datetime(2026, 12, 25, 13, 40, tzinfo=ZoneInfo("Australia/Sydney"))


def _demand_house(
    smoke: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    folder: Path,
    *,
    unmeasured: str = "unknown",
    shows: float = 1.0,
) -> Any:
    """A HECS with a demand charge whose store is a real file.

    `unmeasured` is what its two sensors say before a half hour is measured, and
    `shows` scales what they say afterwards: a right HECS keeps 1.
    """
    monkeypatch.setattr(smoke, "stop", _nothing)
    store = folder / ".storage" / "hecs.demo0hecs"
    store.parent.mkdir()

    class Demanding(smoke.Smoke):  # type: ignore[misc, name-defined]
        def __init__(self) -> None:
            self.config = folder
            self.process = object()
            self.ids = {"car1_car_mode": "select.car1_car_mode"}
            self.tracker: DemandTracker | None = None
            self.plan: dict[str, Any] = {}
            self.chosen = "cheap"
            self.counted: float | None = None

        def _tracker(self) -> DemandTracker:
            start, end = (
                int(self.plan[key][:2]) * 60 + int(self.plan[key][3:])
                for key in ("demand_start", "demand_end")
            )
            keep = self.plan["demand_keep_under"]
            spec = DemandSpec(self.plan["demand_rate"], start, end, keep_under=keep)
            return DemandTracker(spec)

        async def local_now(self) -> datetime:
            return TODAY

        async def reconfigure(self, **changes: Any) -> dict[str, Any]:
            if changes["plan"].get("demand_rate") is None:
                return {}
            self.plan = changes["plan"]
            self.tracker = self._tracker()
            saved = {"data": {"foresight": {"demand": self.tracker.dump()}}}
            store.write_text(json.dumps(saved))
            return {}

        async def boot(self) -> None:
            saved = json.loads(store.read_text())["data"]["foresight"]["demand"]
            self.tracker = self._tracker()
            self.tracker.load(saved)
            self.tracker.update(TODAY.timestamp(), TODAY, 0.0)
            self.counted = self.tracker.measured_peak

        async def sim(self, **_data: Any) -> None:
            return None

        async def act(self, action: str, **data: Any) -> None:
            if action == "select.select_option":
                self.chosen = data["option"]

        async def state(self, name: str) -> str:
            assert self.tracker is not None
            peak = self.tracker.measured_peak
            if name == "demand_peak":
                return unmeasured if peak is None else str(round(peak * shows, 2))
            if name == "demand_cost":
                cost = self.tracker.cost(31) * shows
                return unmeasured if peak is None else str(cost)
            if name.endswith("_car_status"):
                return str(smoke.PAUSED)
            return self.chosen if name.endswith("_car_mode") else "charge_from_grid"

        async def attr(self, _name: str, key: str) -> Any:
            assert self.tracker is not None
            window = f"{self.plan['demand_start']} to {self.plan['demand_end']}"
            said = {"limit_kw": self.tracker.limit, "window": window, "room_kw": 0.3}
            return said[key]

        async def number(self, name: str) -> float:
            if name in ("demand_peak", "demand_cost"):
                return float(await self.state(name))
            charging = name == "sensor.sim_car_power" and self.chosen == "now"
            return 6900.0 if charging else 0.0

    return Demanding()


async def test_lead_107_the_demand_check_takes_unknown_and_then_the_right_peak(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """0.2 kWh bought in one half hour is a peak of 0.4 kW, and unknown before it."""
    house = _demand_house(smoke, monkeypatch, tmp_path)
    await smoke.check_demand_guard(house)
    assert house.counted == pytest.approx(0.4)


async def test_lead_107_the_demand_check_refuses_a_zero_before_any_half_hour(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A peak of 0 before anything is measured is not an unknown peak."""
    house = _demand_house(smoke, monkeypatch, tmp_path, unmeasured="0.0")
    with pytest.raises(AssertionError, match="before a half hour"):
        await smoke.check_demand_guard(house)


async def test_lead_107_the_demand_check_refuses_a_wrong_peak(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A HECS that shows 0.8 kW for a half hour of 0.4 kW is caught."""
    house = _demand_house(smoke, monkeypatch, tmp_path, shows=2.0)
    with pytest.raises(AssertionError, match=r"0\.8"):
        await smoke.check_demand_guard(house)


async def test_lead_107_control_a_missing_sensor_is_still_refused(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An unavailable sensor is not the same as an unknown peak."""
    house = _demand_house(smoke, monkeypatch, tmp_path, unmeasured="unavailable")
    with pytest.raises(AssertionError, match="demand_peak"):
        await smoke.check_demand_guard(house)


# --- lead-161: writes during a stop, and how long the storm fill may take ----


def _watching_house(smoke: ModuleType, *, writes_at_stop: int) -> Any:
    """A watch-only HECS that writes to the pool pump during one of its stops."""

    class Watching(smoke.Smoke):  # type: ignore[misc, name-defined]
        def __init__(self) -> None:
            self.stops = 0
            self.written: list[str] = []

        async def state(self, name: str) -> str:
            return {"control": "off", smoke.MODE: "auto"}.get(name, "off")

        async def number(self, _name: str) -> float:
            return float(smoke.EXPORT_LIMIT_W)

        async def writes(self) -> list[str]:
            return list(self.written)

        async def sim(self, **_data: Any) -> None:
            return None

        async def reconfigure(self, **_changes: Any) -> dict[str, Any]:
            self.stops += 1
            if self.stops == writes_at_stop:
                self.written.append("12:00:00 switch.turn_off switch.sim_pool_pump")
            return {}

    return Watching()


@pytest.mark.parametrize("stop_number", [1, 2])
async def test_lead_161_watch_only_sees_a_write_from_either_of_its_stops(
    smoke: ModuleType, stop_number: int
) -> None:
    """The check restarts twice, and a write during either stop fails it."""
    house = _watching_house(smoke, writes_at_stop=stop_number)
    with pytest.raises(AssertionError, match="written to with control off"):
        await smoke.check_watch_only(house)


async def test_lead_161_the_setup_writes_are_not_held_against_watch_only(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Making the house writes the owner's export limit, which HECS did not do."""
    kept = tmp_path / ".storage" / "sim_house.writes"
    kept.parent.mkdir()

    async def start(*_args: Any) -> object:
        return object()

    async def stop(_process: object) -> None:  # Home Assistant saves as it stops
        kept.write_text(json.dumps({"data": {"writes": ["the owner's limit"]}}))

    api = SimpleNamespace(
        wait=_nothing, login=_nothing, call=_nothing, owner_limit=_nothing
    )
    monkeypatch.setattr(smoke, "start", start)
    monkeypatch.setattr(smoke, "stop", stop)
    monkeypatch.setattr(smoke, "Api", lambda *_args: api)
    monkeypatch.setattr(smoke, "aiohttp", SimpleNamespace(ClientSession=nullcontext))
    for name in ("fresh_folder", "prepare", "add_hecs"):
        monkeypatch.setattr(smoke, name, lambda *_args, **_more: None)
    await smoke.prepare_house(tmp_path)
    assert not kept.exists()


def _storm_house(smoke: ModuleType, clock: Clock, takes: int) -> Any:
    """A HECS that buys `takes` seconds after the storm warning.

    It buys nothing while it doubts the new level, for 300 s after it is set.
    """

    class Stormy(smoke.Smoke):  # type: ignore[misc, name-defined]
        def __init__(self) -> None:
            self.api = SimpleNamespace(login=_nothing)
            self.doubts_until = 0
            self.warned: int | None = None
            self.over = False

        def buying(self) -> bool:
            if self.warned is None or self.over:
                return False
            return clock.now >= max(self.doubts_until, self.warned + takes)

        async def sim(self, **data: Any) -> None:
            if data.get("soc") == 50:
                self.doubts_until = clock.now + 300

        async def act(self, _action: str, **data: Any) -> None:
            if data.get("value") == smoke.STORM:
                self.warned = clock.now
            elif data.get("value") == "none":
                self.over = True

        async def state(self, name: str) -> str:
            if name == "storm_watch":
                return "off" if self.warned is None else "on"
            if name == smoke.MODE:
                return "charge_from_grid" if self.buying() else "auto"
            return "Storm reserve" if self.buying() else "Solar supplies the house"

        async def number(self, _name: str) -> float:
            return 0.0

    return Stormy()


async def test_lead_161_the_storm_fill_gets_no_longer_than_hecs_needs(
    smoke: ModuleType, clock: Clock
) -> None:
    """Two waits of 300 s and one look of 30 s are 10.5 minutes, so 14 is too slow."""
    house = _storm_house(smoke, clock, takes=14 * 60)
    with pytest.raises(AssertionError, match="inverter is in charge_from_grid"):
        await smoke.check_storm_watch(house)


async def test_lead_161_control_a_fill_in_ten_and_a_half_minutes_passes(
    smoke: ModuleType, clock: Clock
) -> None:
    """A right HECS may need 630 s from the warning to the fill."""
    await smoke.check_storm_watch(_storm_house(smoke, clock, takes=630))
