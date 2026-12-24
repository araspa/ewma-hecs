# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Checks of dev/demo.py, run with a pretend Home Assistant behind it."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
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
