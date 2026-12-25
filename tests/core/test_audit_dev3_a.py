# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The city the smoke check picks, and what its checks ask of a pretend HECS."""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime, tzinfo
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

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
