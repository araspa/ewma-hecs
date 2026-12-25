# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: the guides quote the program's own names, figures and rules."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from custom_components.hecs.core import battery_control, loads
from custom_components.hecs.core.caution import Caution
from custom_components.hecs.foresight import Foresight

ROOT = Path(__file__).parents[2]
HECS = ROOT / "custom_components/hecs"


def _flat(name: str) -> str:
    """The text of a file with every run of white space made one space."""
    return " ".join((ROOT / name).read_text(encoding="utf-8").split())


def _quotes(name: str, *words: str) -> None:
    text = _flat(name)
    assert [word for word in words if word not in text] == []


def _program(name: str, *words: str) -> None:
    text = (HECS / name).read_text(encoding="utf-8")
    assert [word for word in words if word not in text] == []


# ==== 1
def test_lead_68_a_load_status_is_quoted_as_the_program_writes_it() -> None:
    """The troubleshooting guide names the three statuses a waiting load can show."""
    said = (
        "There is enough spare solar power to run it now",
        "Power is cheap now",
        "Off. No spare sun or cheap power right now",
    )
    _program("coordinator.py", *said)
    _quotes("docs/troubleshooting.md", *said)
    assert "Spare sun can run it for free now" not in _flat("docs/troubleshooting.md")


