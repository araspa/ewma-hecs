# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A support report can be planned again elsewhere, and gives the same plan."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.hecs import support
from custom_components.hecs.diagnostics import async_get_config_entry_diagnostics

from .common import TOU, House, at, part
from .test_cars import CAR, Charger
from .test_home import request
from .test_loads import add_pump, pump

ROOT = Path(__file__).resolve().parents[2]


def _script() -> ModuleType:
    path = ROOT / "dev/replay_diagnostics.py"
    spec = importlib.util.spec_from_file_location("replay_diagnostics", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _script()


async def _everything(house: House) -> None:
    """A battery, a car that needs charge and a pool pump."""
    await add_pump(house)
    charger = Charger(house)
    await charger.add()
    extra, car = house.extra, charger.kw
    assert extra
    house.extra = car
    assert await async_setup_component(house.hass, "websocket_api", {})
    await house.start(
        {"plan": TOU},
        parts=[
            part("car", "secretcar", "Secret car", {**CAR, "name": "Secret car"}),
            pump(name="Secret pump", daily_minutes=120),
        ],
    )
    for key in ("secretcar_car_mode", "pump_load_mode"):
        await house.call(
            "select.select_option", house.entity("select", key), option="smart"
        )
    await house.control()
    await house.tick(3)


async def _download(house: House, client: WebSocketGenerator) -> dict[str, Any]:
    result = await request(await client(house.hass), type="hecs/support")
    assert result["success"], result
    return result["result"]


def _run(tmp_path: Path, doc: Any, *options: str) -> int:
    path = tmp_path / "hecs-support.json"
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    return script.main([str(path), *options])


async def test_the_report_plans_again_to_the_same(
    house: House,
    hass_ws_client: WebSocketGenerator,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await _everything(house)
    doc = await _download(house, hass_ws_client)
    part_ = doc["planner_replay"]
    assert part_["format"] == 1
    assert {job["key"] for job in part_["inputs"]["jobs"]} == {"car 1", "load 1"}
    assert len(part_["result"]["bookings"]) == 2
    assert len(part_["inputs"]["slots"]) == len(house.hub.slots) > 40
    # The numbers come through whole.
    assert [s["load"] for s in part_["inputs"]["slots"]] == [
        s.load for s in house.hub.slots
    ]
    # No names, ids, zone or real dates.
    text = json.dumps(part_).lower()
    for word in ("secret", "pump", "sensor.", "test plan", "2026", "+10:00"):
        assert word not in text
    first = part_["inputs"]["slots"][0]["start"]
    assert first.startswith("2001-01-10T01:")
    assert first.endswith("+00:00")

    for given in (doc, part_):
        assert _run(tmp_path, given) == 0
        out = capsys.readouterr().out
        assert out.rstrip().endswith("same")
        assert "grid out" in out
        assert "copy is" not in out


async def test_the_script_runs_without_home_assistant(
    hass: HomeAssistant, house: House, tmp_path: Path
) -> None:
    await _everything(house)
    path = tmp_path / "hecs-support.json"
    path.write_text(json.dumps(support.report(house.hub, "test")), encoding="utf-8")
    code = (
        "import runpy, sys\n"
        "run = runpy.run_path(sys.argv[1])\n"
        "code = run['main']([sys.argv[2]])\n"
        "assert not any(m.startswith('homeassistant') for m in sys.modules)\n"
        "sys.exit(code)\n"
    )
    command = [
        sys.executable,
        "-I",
        "-c",
        code,
        str(ROOT / "dev/replay_diagnostics.py"),
    ]
    done = await hass.async_add_executor_job(
        lambda: subprocess.run(  # noqa: S603
            [*command, str(path)], capture_output=True, text=True, check=False
        )
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.rstrip().endswith("same")


async def test_the_diagnostics_download_replays_too(
    hass: HomeAssistant, house: House, tmp_path: Path
) -> None:
    await _everything(house)
    assert house.entry
    found = await async_get_config_entry_diagnostics(hass, house.entry)
    assert _run(tmp_path, {"data": found}) == 0


async def test_changes_and_another_version(
    house: House,
    hass_ws_client: WebSocketGenerator,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await _everything(house)
    doc = await _download(house, hass_ws_client)
    for options in (
        ("--reserve", "80"),
        ("--capacity", "2"),
        ("--soc", "99"),
    ):
        assert _run(tmp_path, doc, *options) == 1, options
        assert "different, first at" in capsys.readouterr().out
    assert _run(tmp_path, doc, "--no-export") == 0
    capsys.readouterr()
    doc["planner_replay"]["version"] = "0.0.1"
    doc["planner_replay"]["inputs"]["slots"][0]["from_a_newer_version"] = 1
    assert _run(tmp_path, doc) == 0
    out = capsys.readouterr().out
    assert "The file is from HECS '0.0.1'" in out
    assert "unknown field slot.from_a_newer_version" in out


async def test_a_missing_field_takes_the_default(
    house: House, hass_ws_client: WebSocketGenerator, tmp_path: Path
) -> None:
    await _everything(house)
    doc = await _download(house, hass_ws_client)
    for slot in doc["planner_replay"]["inputs"]["slots"]:
        del slot["goal_soc"]
    assert _run(tmp_path, doc) == 0


async def test_a_clock_change_stays_in(
    hass: HomeAssistant, house: House, tmp_path: Path
) -> None:
    await hass.config.async_update(time_zone="Australia/Sydney")
    house.freezer.move_to(at("2026-04-04T23:00:10"))  # the clocks go back at 3 am
    await house.start({"plan": TOU})
    doc = support.report(house.hub, "test")
    starts = [s["start"] for s in doc["planner_replay"]["inputs"]["slots"]]
    assert any(s.endswith("+00:00") for s in starts)
    assert any(s.endswith("-01:00") for s in starts)
    assert sum("T02:00:00" in s for s in starts) >= 2  # that hour comes twice
    assert _run(tmp_path, doc) == 0


async def test_a_month_end_stays_in(house: House, tmp_path: Path) -> None:
    house.freezer.move_to(at("2026-06-30T18:00:10"))
    await house.start({"plan": TOU})
    doc = support.report(house.hub, "test")
    starts = [s["start"][:10] for s in doc["planner_replay"]["inputs"]["slots"]]
    assert starts[0] == "2001-01-31"
    assert "2001-02-01" in starts
    assert _run(tmp_path, doc) == 0


async def test_no_plan_is_said_plainly(
    house: House,
    hass_ws_client: WebSocketGenerator,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert await async_setup_component(house.hass, "websocket_api", {})
    await house.start()
    house.hub.last_plan = None
    doc = await _download(house, hass_ws_client)
    assert doc["planner_replay"] is None
    assert _run(tmp_path, doc) == 2
    assert "no completed plan" in capsys.readouterr().err


def _spoil(
    change: Callable[[dict[str, Any]], object],
) -> Callable[[dict[str, Any]], Any]:
    def spoil(doc: dict[str, Any]) -> Any:
        change(doc["planner_replay"])
        return doc

    return spoil


DAMAGED: dict[str, Callable[[dict[str, Any]], Any]] = {
    "cut short": lambda doc: json.dumps(doc)[:500],
    "not a report": lambda doc: [1, 2],
    "too big": lambda doc: " " * 6_000_000,
    "nested": lambda doc: "[" * 100_000,
    "not a number": _spoil(lambda p: p["inputs"].update(soc=float("nan"))),
    "infinite": lambda doc: json.dumps(doc).replace(
        '"soc": ', '"soc": 1e999, "x": ', 1
    ),
    "huge": _spoil(lambda p: p["inputs"].update(soc=10**400)),
    "text for a number": _spoil(lambda p: p["inputs"]["slots"][0].update(pv="2")),
    "number for a flag": _spoil(lambda p: p["inputs"].update(has_battery=1)),
    "no slots": _spoil(lambda p: p["inputs"].update(slots=[])),
    "too many slots": _spoil(lambda p: p["inputs"]["slots"].extend([{}] * 300)),
    "no length": _spoil(lambda p: p["inputs"]["slots"][0].update(hours=0)),
    "bad date": _spoil(lambda p: p["inputs"]["slots"][0].update(start="soon")),
    "missing field": _spoil(lambda p: p["inputs"]["spec"].pop("capacity")),
    "newer format": _spoil(lambda p: p.update(format=2)),
    "no result": _spoil(lambda p: p.pop("result")),
    "bad scenarios": _spoil(lambda p: p["inputs"]["options"].update(scenarios=[[1]])),
}


async def test_damaged_files_are_refused(
    house: House,
    hass_ws_client: WebSocketGenerator,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await _everything(house)
    good = json.dumps(await _download(house, hass_ws_client))
    for name, damage in DAMAGED.items():
        assert _run(tmp_path, damage(json.loads(good))) == 2, name
        err = capsys.readouterr().err
        assert err.strip(), name
        assert "Traceback" not in err
    assert script.main([str(tmp_path / "nothing.json")]) == 2


def test_the_table_shows_no_minus_nothing() -> None:
    start = at("2026-06-10T01:00:00")
    slot = SimpleNamespace(
        start=start, soc=50.0, action="self_use", grid_in=-1e-12, grid_out=0.0, buy=0.3
    )
    inputs = SimpleNamespace(slots=[slot], has_battery=True)
    assert "-0.00" not in script.table(inputs, SimpleNamespace(slots=[slot]))


# A result with parts gone or odd must not read as the same plan.
SPOILT_RESULT: dict[str, Callable[[dict[str, Any]], Any]] = {
    "empty result": _spoil(lambda p: p.update(result={})),
    "no plan": _spoil(lambda p: p["result"].pop("plan")),
    "no bookings": _spoil(lambda p: p["result"].pop("bookings")),
    "no cost": _spoil(lambda p: p["result"]["plan"].pop("cost")),
    "empty slots": _spoil(
        lambda p: p["result"]["plan"].update(
            slots=[{} for _ in p["result"]["plan"]["slots"]]
        )
    ),
    "empty booking": _spoil(lambda p: p["result"].update(bookings=[{}, {}])),
}


async def test_a_spoilt_result_is_not_called_the_same(
    house: House,
    hass_ws_client: WebSocketGenerator,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await _everything(house)
    good = json.dumps(await _download(house, hass_ws_client))
    for name, damage in SPOILT_RESULT.items():
        assert _run(tmp_path, damage(json.loads(good))) == 2, name
        assert "result" in capsys.readouterr().err, name
    # A whole number too long for a float is a difference, never a crash.
    doc = json.loads(good)
    doc["planner_replay"]["result"]["plan"]["cost"] = 10**400
    assert _run(tmp_path, doc) in (1, 2)


async def test_a_planner_that_cannot_run_says_so(
    house: House,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await house.start({"plan": TOU})
    doc = support.report(house.hub, "test")

    def broken(inputs: Any) -> Any:
        raise ZeroDivisionError

    monkeypatch.setattr(script._core().Inputs, "run", broken)
    assert _run(tmp_path, doc) == 2
    assert "cannot run with these values" in capsys.readouterr().err


async def test_a_superseded_plan_is_not_kept(house: House) -> None:
    await house.start({"plan": TOU})
    hub = house.hub
    kept = hub.last_plan
    assert kept
    real = hub._one_plan

    def changed_meanwhile(*args: Any) -> Any:
        hub._replan = True
        return real(*args)

    hub._one_plan = changed_meanwhile  # type: ignore[method-assign]
    await house.jump(at("2026-06-10T03:00:10"))
    assert hub.last_plan is kept
