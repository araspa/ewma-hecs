# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The verdict of dev/smoke.py: its log check and its exit code, with no Home Assistant."""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONTROL_ON = (
    "POST",
    "/api/services/switch/turn_on",
    {"entity_id": "switch.hecs_control"},
)


def _load(monkeypatch: pytest.MonkeyPatch, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "dev" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def smoke(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """dev/smoke.py, which imports dev/demo.py by its bare name."""
    _load(monkeypatch, "demo")
    module = _load(monkeypatch, "smoke")

    async def no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr(module, "asyncio", SimpleNamespace(sleep=no_wait))
    return module


def _line(level: str, logger: str, message: str) -> str:
    return f"2030-01-02 03:04:05.006 {level} (MainThread) [{logger}] {message}"


def _fake_house(
    smoke: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    folder: Path,
    logs: dict[int, str] | None = None,
) -> list[tuple[str, str, Any]]:
    """Stand in for Home Assistant: every start moves the log aside and begins anew.

    `logs` holds what each start writes, counted from 1. Gives back the calls made.
    """
    calls: list[tuple[str, str, Any]] = []
    starts: list[int] = []
    log = folder / "home-assistant.log"

    class Process:
        returncode = None

        async def wait(self) -> int:
            return 0

    async def start(_config: Path, _port: int) -> Process:
        if log.exists():
            log.replace(folder / "home-assistant.log.1")
        starts.append(1)
        log.write_text((logs or {}).get(len(starts), ""))
        return Process()

    async def stop(_process: Process) -> None:
        return None

    async def prepare_house(config: Path) -> None:
        await start(config, 0)

    class Api:
        def __init__(self, _session: Any, _port: int) -> None:
            self.headers: dict[str, str] = {}

        async def wait(self) -> None:
            return None

        async def login(self) -> None:
            return None

        async def call(self, method: str, path: str, body: Any = None) -> Any:
            if method == "POST":
                calls.append((method, path, body))
            if path == "/api/config/config_entries/entry":
                return [{"entry_id": smoke.ENTRY, "state": "loaded"}]
            if path.startswith("/api/states/"):
                return {"state": "auto", "attributes": {}}
            return None

    async def ws(_self: Any, kind: str, **_extra: Any) -> Any:
        if kind != "config/entity_registry/list":
            return []
        return [
            {
                "platform": "hecs",
                "unique_id": f"{smoke.ENTRY}_{key}",
                "entity_id": f"{domain}.hecs_{key}",
            }
            for domain, key in (
                ("switch", "control"),
                ("button", "test_control"),
                ("sensor", "control_test"),
            )
        ]

    for name, fake in (
        ("start", start),
        ("stop", stop),
        ("prepare_house", prepare_house),
        ("Api", Api),
    ):
        monkeypatch.setattr(smoke, name, fake)
    monkeypatch.setattr(smoke.Smoke, "ws", ws)
    return calls


async def _run(
    smoke: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    folder: Path,
    *checks: Callable[[Any], Awaitable[None]],
) -> int:
    """smoke.main() with these checks and no others."""
    for number, check in enumerate(checks):
        monkeypatch.setattr(smoke, f"check_zz{number}", check, raising=False)
    monkeypatch.setattr(sys, "argv", ["smoke.py", "zz", "--config", str(folder)])
    result: int = await smoke.main()
    return result


async def _restarts(house: Any) -> None:
    """A check that starts Home Assistant again, as the restart checks do."""
    await house.boot()


async def test_sim_01_an_error_in_an_earlier_start_is_reported(
    smoke: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An error logged at any start of the run is reported and fails the run."""
    seeding = _line("ERROR", "custom_components.hecs.care", "while seeding")
    first = _line("ERROR", "custom_components.hecs.care", "before the restart")
    _fake_house(smoke, monkeypatch, tmp_path, {1: seeding, 2: first})
    # Three starts: the seeding one, the run's own, and the check's. The last is clean.
    code = await _run(smoke, monkeypatch, tmp_path, _restarts)
    said = capsys.readouterr().out
    assert [line for line in said.splitlines() if " ERROR " in line] == [seeding, first]
    assert code == 1


@pytest.mark.parametrize(("in_last_start", "code"), [("", 0), ("ERROR", 1)])
async def test_sim_01_control_the_last_start_is_judged_as_before(
    smoke: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    in_last_start: str,
    code: int,
) -> None:
    """A clean run ends with 0, and an error in the last start ends it with 1."""
    last = _line(in_last_start, "custom_components.hecs", "x") if in_last_start else ""
    _fake_house(smoke, monkeypatch, tmp_path, {3: last})
    assert await _run(smoke, monkeypatch, tmp_path, _restarts) == code


def test_sim_01_what_a_right_run_provokes_is_not_a_complaint(
    smoke: ModuleType, tmp_path: Path
) -> None:
    """The refused battery test and the deliberate kill leave no complaint."""
    log = tmp_path / "home-assistant.log"
    database = "//synthetic/ewma-hecs/dev/.smoke/home-assistant_v2.db"
    refused = (
        "[1] Error during service call to button.press: HECS is set to watch only, "
        "so it does not test the battery."
    )
    other = _line("ERROR", "custom_components.hecs", refused)
    log.write_text(
        "\n".join(
            [
                _line(
                    "ERROR",
                    "homeassistant.components.websocket_api.http.connection",
                    refused,
                ),
                _line(
                    "WARNING",
                    "homeassistant.components.recorder.util",
                    "The system could not validate that the sqlite3 database at "
                    f"{database} was shutdown cleanly",
                ),
                _line(
                    "WARNING",
                    "homeassistant.components.recorder.util",
                    "Ended unfinished session (id=3 from 2030-01-02 03:00:00)",
                ),
                # The same words from another part are still a complaint.
                other,
            ]
        )
    )
    assert smoke.complaints(log) == [other]


def test_sim_14_every_serious_line_is_counted(
    smoke: ModuleType, tmp_path: Path
) -> None:
    """Critical lines, tracebacks and warnings that do not name HECS all count."""
    log = tmp_path / "home-assistant.log"
    critical = _line("CRITICAL", "homeassistant.core", "it cannot go on")
    called = _line(
        "WARNING",
        "homeassistant.helpers.service",
        "Referenced entities switch.sim_pool_pump are missing",
    )
    worded = _line("ERROR", "homeassistant.components.sensor", "pre-release broke")
    quiet = _line("DEBUG", "custom_components.hecs.providers", "Forecast not read")
    log.write_text(
        "\n".join(
            [
                critical,
                called,
                worded,
                quiet,
                "Traceback (most recent call last):",
                '  File "synthetic.py", line 1, in read',
                "ValueError: synthetic",
            ]
        )
    )
    assert smoke.complaints(log) == [critical, called, worded, quiet]
    log.write_text("Traceback (most recent call last):\nValueError: synthetic")
    assert smoke.complaints(log) == ["Traceback (most recent call last):"]


def test_sim_14_control_hecs_warnings_count_and_known_noise_does_not(
    smoke: ModuleType, tmp_path: Path
) -> None:
    """A HECS warning counts; what every start says about the simulator does not."""
    log = tmp_path / "home-assistant.log"
    ours = _line("WARNING", "custom_components.hecs.links", "no answer")
    log.write_text(
        "\n".join(
            [
                _line(
                    "WARNING",
                    "homeassistant.loader",
                    "We found a custom integration hecs which has not been tested "
                    "by Home Assistant.",
                ),
                _line(
                    "WARNING",
                    "aiohttp_fast_zlib",
                    "zlib_ng and isal are not available, falling back to zlib",
                ),
                _line("DEBUG", "custom_components.hecs.coordinator", "planned"),
                ours,
            ]
        )
    )
    assert smoke.complaints(log) == [ours]


async def test_sim_12_one_unexpected_error_does_not_end_the_run(
    smoke: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One broken check is reported, and the checks after it still run."""
    _fake_house(smoke, monkeypatch, tmp_path)
    ran: list[str] = []

    async def unreadable(_house: Any) -> None:
        float("unavailable")

    async def fine(_house: Any) -> None:
        ran.append("fine")

    try:
        code = await _run(smoke, monkeypatch, tmp_path, unreadable, fine)
    except ValueError:
        pytest.fail("one unexpected error ended the whole run")
    said = capsys.readouterr().out
    assert "FAIL ValueError: could not convert" in said
    assert "1 of 2 passed" in said
    assert ran == ["fine"]
    assert code == 1


@pytest.mark.parametrize(
    "answer", ["something else went wrong", "HECS is set to watch only"]
)
async def test_sim_12_watch_only_is_taken_back_however_the_check_ends(
    smoke: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    answer: str,
) -> None:
    """The self-test check leaves watch only off and control on, passed or failed."""
    calls = _fake_house(smoke, monkeypatch, tmp_path)
    stored = tmp_path / ".storage" / "core.config_entries"
    stored.parent.mkdir()
    entry = {"entry_id": smoke.ENTRY, "options": {"plan": {}}}
    stored.write_text(json.dumps({"data": {"entries": [entry]}}))

    async def refuse(_self: Any, kind: str, **_extra: Any) -> Any:
        if kind == "call_service":
            raise RuntimeError(answer)
        return []

    monkeypatch.setattr(smoke.Smoke, "ws", refuse)
    house = smoke.Smoke(smoke.Api(None, 0), tmp_path)
    house.process = await smoke.start(tmp_path, 0)
    house.ids = {
        "control": "switch.hecs_control",
        "test_control": "button.hecs_test_control",
        "control_test": "sensor.hecs_control_test",
    }
    # learn_names() would forget the ids with this ws, which knows no registry.
    monkeypatch.setattr(smoke.Smoke, "learn_names", _nothing)
    if "watch only" in answer:
        await smoke.check_self_test_refused_in_watch_only(house)
    else:
        with pytest.raises(AssertionError, match="something else"):
            await smoke.check_self_test_refused_in_watch_only(house)
    options = json.loads(stored.read_text())["data"]["entries"][0]["options"]
    assert options == {"plan": {}}
    assert calls == [CONTROL_ON]


async def _nothing(_self: Any) -> None:
    return None
