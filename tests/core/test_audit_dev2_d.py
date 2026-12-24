# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Checks of dev/demo.py, run with a pretend Home Assistant behind it."""

from __future__ import annotations

import contextlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]


class ReachedStartError(Exception):
    """The demo got as far as starting Home Assistant."""


@pytest.fixture
def demo(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """dev/demo.py, loaded from its file."""
    spec = importlib.util.spec_from_file_location("demo", ROOT / "dev" / "demo.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "demo", module)
    spec.loader.exec_module(module)
    return module


async def _run(demo: ModuleType, monkeypatch: pytest.MonkeyPatch, *args: str) -> str:
    """Run `demo.py` with these words, up to where Home Assistant would start."""

    async def start(*_args: Any, **_options: Any) -> None:
        raise ReachedStartError

    monkeypatch.setattr(demo, "start", start)
    monkeypatch.setattr(sys, "argv", ["demo.py", *args])
    try:
        await demo.main()
    except ReachedStartError:
        return "started"
    except SystemExit:
        return "refused"
    return "ended"


def _zone(folder: Path) -> str:
    lines = (folder / "configuration.yaml").read_text().splitlines()
    return next(x.split()[1] for x in lines if x.strip().startswith("time_zone:"))


# --- gapdev-11: somebody else's folder --------------------------------------


@pytest.mark.parametrize("fresh", [[], ["--fresh"]], ids=["plain", "fresh"])
async def test_gapdev_11_a_folder_the_demo_did_not_make_is_left_alone(
    demo: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    fresh: list[str],
) -> None:
    """The demo changes nothing in a folder it did not make."""
    mine = tmp_path / "home"
    other = mine / "custom_components" / "mine" / "manifest.json"
    other.parent.mkdir(parents=True)
    other.write_text("{}")
    (mine / "configuration.yaml").write_text("# another home\n")
    before = sorted(str(p.relative_to(mine)) for p in mine.rglob("*"))

    ended = await _run(demo, monkeypatch, "--config", str(mine), *fresh)

    assert sorted(str(p.relative_to(mine)) for p in mine.rglob("*")) == before
    assert (mine / "configuration.yaml").read_text() == "# another home\n"
    assert ended == "refused"


async def test_gapdev_11_the_demo_uses_a_new_folder_and_its_own_again(
    demo: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A new or empty folder is taken, and can be started again or afresh."""
    house = tmp_path / "house"
    house.mkdir()  # empty
    assert await _run(demo, monkeypatch, "--config", str(house)) == "started"
    (house / "home-assistant.log").write_text("from the first run\n")
    assert await _run(demo, monkeypatch, "--config", str(house)) == "started"
    assert (house / "home-assistant.log").exists()
    assert await _run(demo, monkeypatch, "--config", str(house), "--fresh") == "started"
    assert not (house / "home-assistant.log").exists()
    new = tmp_path / "new"
    assert await _run(demo, monkeypatch, "--config", str(new), "--fresh") == "started"


# --- sim-11: a restart stays where it was ------------------------------------


async def test_sim_11_a_restart_keeps_the_house_in_its_city(
    demo: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Starting the demo again without --fresh or --city does not move the house."""
    house = ["--config", str(tmp_path / "house")]
    await _run(demo, monkeypatch, *house, "--city", "lima")
    # Hours later it is closest to eleven in the morning somewhere else.
    monkeypatch.setattr(demo, "sunniest", lambda: "canberra")

    await _run(demo, monkeypatch, *house)
    assert _zone(tmp_path / "house") == "America/Lima"


async def test_sim_11_a_new_house_and_a_named_city_still_move(
    demo: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A new or fresh house goes where the sun is, and --city is obeyed."""
    house = ["--config", str(tmp_path / "house")]
    monkeypatch.setattr(demo, "sunniest", lambda: "canberra")
    await _run(demo, monkeypatch, *house)
    assert _zone(tmp_path / "house") == "Australia/Sydney"
    await _run(demo, monkeypatch, *house, "--city", "honolulu")
    assert _zone(tmp_path / "house") == "Pacific/Honolulu"
    await _run(demo, monkeypatch, *house, "--fresh")
    assert _zone(tmp_path / "house") == "Australia/Sydney"


# --- lead-13: the login line means the house is ready ------------------------


async def _login_line(
    demo: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    folder: Path,
    *,
    plan_at: int,
    learned_at: int,
) -> list[tuple[int, str, bool]]:
    """Run `demo.py --ready` on a house whose HECS needs a while.

    Time only passes when the demo sleeps. Returns every printed text with the
    second it was printed at and whether it was flushed.
    """
    now = 0.0
    printed: list[tuple[int, str, bool]] = []

    async def sleep(seconds: float) -> None:
        nonlocal now
        now += seconds

    class House(demo.Api):  # type: ignore[misc, name-defined]
        async def wait(self) -> None:
            return None

        async def login(self) -> None:
            return None

        async def entries(self) -> set[str]:
            return {"sim_house", "hecs"}

        async def set_goal(self, level: float) -> None:
            return None

        async def call(self, method: str, path: str, body: Any = None) -> Any:
            assert (method, path) == ("GET", "/api/states")
            plan = [{}, {}] if now >= plan_at else []
            days = 59 if now >= learned_at else 0
            return [
                {"entity_id": "sensor.hecs_why", "attributes": {"plan": plan}},
                {"entity_id": "sensor.hecs_how", "attributes": {"days_learned": days}},
            ]

    async def wait() -> int:
        return 0

    async def start(*_args: Any, **_options: Any) -> Any:
        return SimpleNamespace(wait=wait, returncode=0)

    def say(text: str, *, flush: bool = False) -> None:
        printed.append((int(now), text, flush))

    monkeypatch.setattr(demo, "Api", House)
    monkeypatch.setattr(demo, "start", start)
    monkeypatch.setattr(demo, "asyncio", SimpleNamespace(sleep=sleep))
    monkeypatch.setattr(demo, "print", say, raising=False)
    monkeypatch.setattr(
        sys, "argv", ["demo.py", "--ready", "--config", str(folder / "house")]
    )
    with contextlib.suppress(SystemExit):
        await demo.main()
    return printed


@pytest.mark.parametrize(
    ("plan_at", "learned_at"),
    [(12, 12), (0, 25), (40, 25)],
    ids=["together", "plan-first", "learned-first"],
)
async def test_lead_13_the_login_line_waits_until_hecs_has_learned_and_planned(
    demo: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    plan_at: int,
    learned_at: int,
) -> None:
    """The login line is printed, and flushed, only when HECS has its first plan."""
    printed = await _login_line(
        demo, monkeypatch, tmp_path, plan_at=plan_at, learned_at=learned_at
    )
    ((second, text, flushed),) = printed
    assert "log in as demo / demo" in text
    # Not before both are there, and no dawdling once they are.
    assert second >= max(plan_at, learned_at)
    assert second <= max(plan_at, learned_at) + 1
    assert flushed


async def test_lead_13_a_house_that_never_plans_still_gets_its_login_line(
    demo: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """After three minutes the demo says there is no plan and shows the address."""
    printed = await _login_line(
        demo, monkeypatch, tmp_path, plan_at=10_000, learned_at=0
    )
    assert [second for second, _, _ in printed] == [180, 180]
    assert "no plan" in printed[0][1]
    assert "log in as demo / demo" in printed[1][1]
