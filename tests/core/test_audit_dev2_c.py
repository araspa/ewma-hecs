# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""More checks of dev/smoke.py, each run against a pretend HECS, right and wrong."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable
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
                self.why = "Filling to at least 80% for the storm reserve. Storm reserve"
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
