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
    assert float(default_font[1]) * 274 / width >= 11
    mobile_font = re.search(r"min-width:340px\)\{text\{font-size:(\d+)px", style)
    assert mobile_font
    assert 13 <= float(mobile_font[1]) * 374 / width <= 16
    labels = list(root.iter(f"{SVG}text"))
    words = " ".join("".join(t.itertext()) for t in labels)
    for name in ("Charge", "Hold", "Sell", "Sun", "Use", "AUD/kWh"):
        assert name in words
    words += " ".join(t.get("aria-label", "") for t in labels)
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


def test_action_windows_have_their_own_labelled_rows() -> None:
    root = read(
        draw(
            [slot(i, action=a) for i, a in enumerate((CHARGE, HOLD, EXPORT, SELF_USE))],
            has_battery=True,
        )
    )
    rows = []
    for action, label in ((CHARGE, "Charge"), (HOLD, "Hold"), (EXPORT, "Sell")):
        title = next(t for t in root.iter(f"{SVG}text") if t.text == label)
        bar = next(t for t in root.iter(f"{SVG}rect") if t.get("class") == action)
        row = float(bar.attrib["y"]) + float(bar.attrib["height"]) / 2
        assert float(title.attrib["y"]) - 10 == row
        rows.append(row)
    assert all(b - a >= 48 for a, b in pairwise(rows))


def test_rates_are_signed_and_free_power_has_no_bars() -> None:
    slots = [slot(0, buy=-0.004), slot(1, buy=0), slot(2, buy=0.012)]
    root = read(draw(slots, has_battery=False, currency="NZD"))
    bars = [e for e in root.iter(f"{SVG}rect") if e.get("class") == "price"]
    assert len(bars) == 2
    zero = next(e for e in root.iter(f"{SVG}line") if e.get("class") == "zero")
    assert float(bars[0].attrib["y"]) == float(zero.attrib["y1"])
    assert float(bars[1].attrib["y"]) + float(bars[1].attrib["height"]) == float(
        zero.attrib["y1"]
    )
    assert float(bars[1].attrib["height"]) == 3 * float(bars[0].attrib["height"])
    words = [t.text for t in root.iter(f"{SVG}text")]
    assert "-0.004" in words
    assert "0.012" in words
    assert "NZD/kWh" in words


def test_forecast_low_uses_the_end_of_the_slot_and_the_first_minimum() -> None:
    slots = [slot(10, soc=55), slot(11, soc=14), slot(12, soc=14)]
    root = read(draw(slots, has_battery=True, current_soc=10))
    assert "14% at Thu 00:00" in (root.findtext(f"{SVG}desc") or "")
    point = next(p for p in root.iter(f"{SVG}circle") if p.get("class") == "low")
    assert float(point.attrib["cx"]) == 540
    assert "14%" not in draw(slots, has_battery=False)


def test_empty_intervals_are_never_bridged() -> None:
    root = read(draw([slot(i) for i in (0, 1, 4, 5)], has_battery=True, current_soc=25))
    assert "missing intervals" in (root.findtext(f"{SVG}desc") or "")
    for kind in ("battery line", "solar line", "house line"):
        paths = [p for p in root.iter(f"{SVG}path") if p.get("class") == kind]
        assert len(paths) == 2
    assert "not ready" in draw([slot(0), slot(0)], has_battery=True)
    assert "not ready" in draw([slot(0), slot(1, hours=0)], has_battery=True)
    assert "not ready" in draw([slot(0), slot(1, buy=float("nan"))], has_battery=True)


def test_power_is_average_kw_and_includes_flexible_loads() -> None:
    root = read(draw([slot(0, load=0.5, flex=0.5, pv=1), slot(1)], has_battery=False))
    solar, house = (
        next(p.attrib["d"] for p in root.iter(f"{SVG}path") if p.get("class") == kind)
        for kind in ("solar line", "house line")
    )
    assert solar.split("H")[0] == house.split("H")[0]
    assert any(t.text == "2" for t in root.iter(f"{SVG}text"))
    assert "stroke-dasharray:" in (root.findtext(f"{SVG}style") or "")
