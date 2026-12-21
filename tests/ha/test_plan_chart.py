# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Layout and series checks for the responsive plan image."""

import re
from itertools import pairwise

import pytest

from custom_components.hecs.chart import draw
from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE

from .test_views import SVG, read, slot


@pytest.mark.parametrize("count", [72, 96])
def test_small_card_keeps_every_series_and_uses_room_for_readable_labels(
    count: int,
) -> None:
    actions = (CHARGE, HOLD, EXPORT, SELF_USE)
    slots = [
        slot(i, action=actions[i % 4], buy=-0.11 if i % 2 else 0.55, pv=i % 6)
        for i in range(count)
    ]
    root = read(draw(slots, has_battery=True, current_soc=45, currency="AUD"))
    left, _, width, _ = map(float, root.attrib["viewBox"].split())
    style = root.findtext(f"{SVG}style") or ""
    default_font = re.search(r"text\{font:(\d+)px", style)
    assert default_font
    assert 10 <= float(default_font[1]) * 374 / width <= 11
    labels = list(root.iter(f"{SVG}text"))
    words = " ".join("".join(t.itertext()) for t in labels)
    for label in (
        "Charging from the grid",
        "Holding",
        "Selling",
        "AUD/kWh",
        "Sun",
        "House, cars and loads",
    ):
        assert label in words
    signed = next(t for t in labels if t.text == "-0.11")
    assert float(signed.attrib["x"]) - left > 5 * 15
    bars = list(root.iter(f"{SVG}rect"))
    assert sum(b.get("class") == "price" for b in bars) == count
    for action in (CHARGE, HOLD, EXPORT):
        assert sum(b.get("class") == action for b in bars) == count // 4
    lines = {e.get("class"): e.attrib["d"] for e in root.iter(f"{SVG}path")}
    assert lines["battery line"].count(" L") == count
    assert lines["solar line"].count("H") == count
    assert lines["house line"].count("H") == count


@pytest.mark.parametrize("offset", range(12))
def test_abbreviated_dates_clear_clock_ticks_and_keep_midnight_lines(
    offset: int,
) -> None:
    slots = [slot(i + offset) for i in range(96)]
    root = read(draw(slots, has_battery=True))
    labels = list(root.iter(f"{SVG}text"))
    now = next(t for t in labels if t.text == "Now")
    ticks = sorted(float(t.attrib["x"]) for t in labels if t.get("y") == now.get("y"))
    assert len(ticks) >= 7
    assert all(b - a >= 82 for a, b in pairwise(ticks))
    midnights = [s.start for s in slots if s.start.hour == s.start.minute == 0]
    assert sum(
        line.get("class") == "day" for line in root.iter(f"{SVG}line")
    ) == 3 * len(midnights)
    assert midnights[-1].strftime("%a") in [t.text for t in labels]
