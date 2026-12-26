# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""More checks of dev/smoke.py, each run against a pretend HECS, right and wrong."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from custom_components.hecs.core.battery_control import BatteryControl
from custom_components.hecs.core.planner import CHARGE, HOLD, SELF_USE

ROOT = Path(__file__).resolve().parents[2]


class Clock:
    """Time that only passes when the check sleeps."""

    def __init__(self) -> None:
        self.now = 0
        self.every_second: Callable[[], None] = lambda: None

    async def sleep(self, seconds: float) -> None:
        for _ in range(int(seconds)):
            self.now += 1
            self.every_second()

    def monotonic(self) -> float:
        return float(self.now)


def _load(monkeypatch: pytest.MonkeyPatch, name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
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
    _load(monkeypatch, "demo", ROOT / "dev" / "demo.py")
    module = _load(monkeypatch, "smoke", ROOT / "dev" / "smoke.py")
    monkeypatch.setattr(module, "asyncio", SimpleNamespace(sleep=clock.sleep))
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=clock.monotonic))
    return module


async def _nothing(*_args: Any, **_data: Any) -> None:
    return None


# --- lead-17: how long a correct storm fill may take ------------------------


def _storm_house(
    smoke: ModuleType,
    clock: Clock,
    *,
    hold_at: float,
    release_at: float,
    wanted_from: float | None,
    slip: float = 0.0,
) -> Any:
    """A HECS that looks every 30 s and keeps the real five-minute rule.

    It holds the battery at `hold_at`, lets it go at `release_at`, and wants the
    grid charge from `wanted_from` on. `slip` is how early that look runs.
    """
    control = BatteryControl()

    class Stormy(smoke.Smoke):  # type: ignore[misc, name-defined]
        def __init__(self) -> None:
            self.api = SimpleNamespace(login=_nothing)
            self.mode = "auto"
            self.why = ""
            self.charged_at: int | None = None

        def second(self) -> None:
            if clock.now % 30 != 12:  # HECS's look, TICK_S apart
                return
            if self.why == "none":
                self.mode, self.why = "auto", "Solar supplies the house"
                return
            mode = None
            if clock.now == hold_at:
                mode = HOLD
            elif clock.now == release_at:
                mode = SELF_USE
            elif wanted_from is not None and clock.now >= wanted_from:
                mode = CHARGE
            if mode is None or self.charged_at is not None:
                return
            early = slip if mode == CHARGE else 0.0
            order = control.want(clock.now - early, mode, 3.0, 80, permitted=True)
            if order is None:
                return
            if order.mode == CHARGE:
                self.mode = "charge_from_grid"
                self.why = (
                    "Filling to at least 80% for the storm reserve. Storm reserve"
                )
                self.charged_at = clock.now
            else:
                self.mode = "block_discharging" if order.mode == HOLD else "auto"

        async def state(self, name: str) -> str:
            found = {"storm_watch": "on", smoke.MODE: self.mode, "why": self.why}
            return found[name]

        async def number(self, name: str) -> float:
            return 0.0

        async def sim(self, **data: Any) -> None:
            return None

        async def act(self, action: str, **data: Any) -> None:
            if data.get("value") == "none":
                self.why = "none"

    house = Stormy()
    clock.every_second = house.second
    return house


async def test_lead_17_the_storm_fill_may_wait_out_the_five_minute_rule(
    smoke: ModuleType, clock: Clock
) -> None:
    """A fill that HECS's own rules delay is a right fill and must pass."""
    # The run that failed on v2.1.10: a hold at 132 s, let go at 192 s, the charge
    # wanted once the level is believed. 192 + 300 = 492, and the look then ran a
    # moment early, so the order goes at the next one: 522 s.
    house = _storm_house(
        smoke, clock, hold_at=132, release_at=192, wanted_from=372, slip=0.015
    )
    await smoke.check_storm_watch(house)
    assert house.charged_at == 522


async def test_lead_17_the_worst_case_by_hecs_own_rules_passes(
    smoke: ModuleType, clock: Clock
) -> None:
    """The level is doubted, then the plan is old, then a change restarts the rule."""
    # Believed by 360 s, planned by 690 s, let go just before: 672 + 300 = 972 s.
    house = _storm_house(smoke, clock, hold_at=342, release_at=672, wanted_from=702)
    await smoke.check_storm_watch(house)
    assert house.charged_at == 972


async def test_lead_17_control_a_quick_fill_passes(
    smoke: ModuleType, clock: Clock
) -> None:
    """With no order before it, the charge goes as soon as it is wanted."""
    house = _storm_house(smoke, clock, hold_at=-1, release_at=-1, wanted_from=42)
    await smoke.check_storm_watch(house)
    assert house.charged_at == 42


async def test_lead_17_control_a_hecs_that_never_fills_still_fails(
    smoke: ModuleType, clock: Clock
) -> None:
    """The longer wait still ends."""
    house = _storm_house(smoke, clock, hold_at=-1, release_at=-1, wanted_from=None)
    with pytest.raises(AssertionError, match="inverter is in charge_from_grid"):
        await smoke.check_storm_watch(house)
    assert clock.now < 1200


# --- sim-10: only a folder the tool made is cleared -------------------------


def _files(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


def _no_home_assistant(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> list[list[str]]:
    """Stop prepare_house where it would start Home Assistant, and note the folder."""
    seen: list[list[str]] = []

    def names(folder: Path) -> list[str]:
        return sorted(p.name for p in folder.iterdir())

    async def start(config: Path, _port: int) -> None:
        seen.append(names(config))
        raise LookupError("no Home Assistant here")

    monkeypatch.setattr(smoke, "start", start)
    return seen


async def test_sim_10_smoke_leaves_a_folder_it_did_not_make(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A folder with somebody else's files is refused and not one file changes."""
    home = tmp_path / "home"
    files = {
        "configuration.yaml": b"homeassistant:\n",
        ".storage/auth": b"{}",
        "custom_components/other/__init__.py": b"",
    }
    for name, content in files.items():
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_bytes(content)
    seen = _no_home_assistant(smoke, monkeypatch)
    with pytest.raises((SystemExit, LookupError)) as stopped:
        await smoke.prepare_house(home)
    assert _files(home) == files
    assert seen == []
    assert "did not make" in str(stopped.value)


@pytest.mark.parametrize("there", ["missing", "empty", "its own"])
async def test_sim_10_control_smoke_clears_a_folder_of_its_own(
    smoke: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    there: str,
) -> None:
    """A new folder, an empty one and one from an earlier run are used."""
    folder = tmp_path / "house"
    seen = _no_home_assistant(smoke, monkeypatch)
    if there == "empty":
        folder.mkdir()
    if there == "its own":
        with pytest.raises(LookupError):
            await smoke.prepare_house(folder)
        (folder / "left-over").write_text("from the run before")
    with pytest.raises(LookupError):
        await smoke.prepare_house(folder)
    assert "configuration.yaml" in seen[-1]
    assert "left-over" not in seen[-1]


# --- sim-08: the export limit check -----------------------------------------


def _sold_house(
    smoke: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    clock: Clock,
    *,
    obeyed: bool,
) -> Any:
    """The simulated house at noon, and a HECS that says selling stopped.

    With `obeyed` False the limit it writes does not stop the selling.
    """
    model = _load(
        monkeypatch,
        "sim_model",
        ROOT / "dev" / "custom_components" / "sim_house" / "model.py",
    )
    noon = datetime(2026, 1, 15, 2, tzinfo=UTC)  # about noon at this place

    class Sold(smoke.Smoke):  # type: ignore[misc, name-defined]
        def __init__(self) -> None:
            self.home = model.House(-35.31, 149.12)
            self.limit = float(smoke.EXPORT_LIMIT_W)
            self.price = 0.04
            self.since = 0
            self.sold_before = 0.0
            self.sold_at_the_end: float | None = None

        def step(self) -> None:
            self.home.export_kw = self.limit / 1000 if obeyed else None
            self.home.step(noon, 5)

        def second(self) -> None:
            wanted = 0.0 if self.price < 0 else float(smoke.EXPORT_LIMIT_W)
            if clock.now - self.since >= 90 and wanted != self.limit:
                self.limit = wanted
                self.step()

        async def state(self, name: str) -> str:
            found = {"selling_stopped": "on" if self.limit == 0 else "off", "why": ""}
            return found[name]

        async def number(self, name: str) -> float:
            if name == smoke.EXPORT_LIMIT:
                return self.limit
            assert name == "sensor.sim_grid_power"
            if self.limit == 0:
                self.sold_at_the_end = -self.home.grid
            return float(self.home.grid * 1000)

        async def sim(self, **data: Any) -> None:
            for key, value in data.items():
                switches = self.home.switches
                setattr(switches if hasattr(switches, key) else self.home, key, value)
            self.step()

        async def reconfigure(self, **changes: Any) -> dict[str, Any]:
            before = {"plan": {"export_rate": self.price}}
            price = changes["plan"]["export_rate"]
            if price < 0:
                self.sold_before = -self.home.grid
            self.price, self.since = price, clock.now
            return before

    house = Sold()
    clock.every_second = house.second
    return house


async def test_sim_08_a_limit_that_does_not_stop_the_selling_fails(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, clock: Clock
) -> None:
    """The check holds the meter against the limit, not only HECS's own words."""
    house = _sold_house(smoke, monkeypatch, clock, obeyed=False)
    with pytest.raises(AssertionError, match="export limit is 0"):
        await smoke.check_negative_price(house)


async def test_sim_08_the_check_has_something_to_stop(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, clock: Clock
) -> None:
    """A right HECS passes, with sun that was being sold before the price fell."""
    house = _sold_house(smoke, monkeypatch, clock, obeyed=True)
    await smoke.check_negative_price(house)
    assert house.sold_before > 0.5  # kW: several from the panels, under one used
    assert house.sold_at_the_end == pytest.approx(0, abs=1e-9)


# --- sim-09: the always-on figure and the battery goal -----------------------


def _says(smoke: ModuleType, said: str) -> Any:
    class Says(smoke.Smoke):  # type: ignore[misc, name-defined]
        def __init__(self) -> None:
            pass

        async def state(self, name: str) -> str:
            assert name == "always_on"
            return said

    return Says()


@pytest.mark.parametrize("said", ["99999", "250.0", "unavailable"])
async def test_sim_09_an_always_on_figure_with_no_night_measured_fails(
    smoke: ModuleType, said: str
) -> None:
    """The run starts a new house by day, so no night has been measured."""
    with pytest.raises(AssertionError):
        await smoke.check_always_on(_says(smoke, said))


async def test_sim_09_control_an_unknown_always_on_figure_passes(
    smoke: ModuleType,
) -> None:
    """Unknown is the right answer before three nights."""
    await smoke.check_always_on(_says(smoke, "unknown"))


def _goal_house(smoke: ModuleType, hecs: str) -> Any:
    """A half full 13.5 kWh battery that takes 5 kW, and what HECS says of a goal."""

    class Goal(smoke.Smoke):  # type: ignore[misc, name-defined]
        def __init__(self) -> None:
            self.ids = {"battery_goal": "number.goal", "battery_goal_by": "time.by"}
            self.goal = 0.0
            self.by = "00:00"

            async def call(*_args: Any) -> dict[str, str]:
                return {"time_zone": "UTC"}

            self.api = SimpleNamespace(call=call)

        async def act(self, action: str, **data: Any) -> None:
            if action == "number.set_value":
                self.goal = data["value"]
            else:
                assert action == "time.set_value"
                self.by = data["time"][:5]

        async def state(self, name: str) -> str:
            if name == "why":
                return ""
            assert name == "battery_goal_status"
            if not self.goal:
                return "No goal"
            if hecs == "always out of reach":
                return "Out of reach today"
            if hecs == "always on track":
                return f"On track: {self.goal:.0f}% by {self.by}"
            now = datetime.now(UTC)
            hour, minute = map(int, self.by.split(":"))
            hours = ((hour - now.hour) * 60 + minute - now.minute) % 1440 / 60
            reach = min(50 + 5 * hours * 0.95 / 13.5 * 100, 100)
            if reach + 1 >= self.goal:
                return f"On track: {self.goal:.0f}% by {self.by}"
            return f"Out of reach: about {reach:.0f}% by {self.by}"

    return Goal()


@pytest.mark.parametrize("hecs", ["always out of reach", "always on track"])
async def test_sim_09_a_wrong_goal_status_fails(smoke: ModuleType, hecs: str) -> None:
    """A goal with hours to spare is on track, and one minutes away is not."""
    with pytest.raises(AssertionError, match="not within"):
        await smoke.check_battery_goal(_goal_house(smoke, hecs))


async def test_sim_09_control_a_right_goal_status_passes(smoke: ModuleType) -> None:
    """A HECS that works out what the charger can do passes, and 0 takes it away."""
    house = _goal_house(smoke, "right")
    await smoke.check_battery_goal(house)
    assert house.goal == 0
