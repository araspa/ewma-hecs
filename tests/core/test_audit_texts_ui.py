# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: messages and guides must say what the screen and the program do."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).parents[2]
HECS = ROOT / "custom_components/hecs"
STRINGS = json.loads((HECS / "translations/en.json").read_text(encoding="utf-8"))
MENU = STRINGS["options"]["step"]["init"]["menu_options"]


def _flat(name: str) -> str:
    """The text of a file with every run of white space made one space."""
    return " ".join((ROOT / name).read_text(encoding="utf-8").split())


def _between(name: str, start: str, end: str) -> str:
    return _flat(name).split(start, 1)[1].split(end, 1)[0]


# ---- entities-11
def test_entities_11_the_kettle_check_names_the_sensor_on_screen() -> None:
    """A guide that says to watch a sensor uses the name the sensor has."""
    assert STRINGS["entity"]["sensor"]["house_power"]["name"] == "House usage now"
    text = _flat("docs/troubleshooting.md")
    assert "watch **House usage now**" in text
    assert "watch **House power**" not in text
