# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The prices and the clock on the plan picture."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.chart import draw
from custom_components.hecs.core.planner import PlanSlot

from .test_views import SVG, read, slot


@pytest.mark.parametrize(
    ("low", "high", "words"),
    [
        (-0.00001, 0.3, "-0.00001 to 0.30"),
        (0.00005, 0.3, "0.00005 to 0.30"),
        (0.3, 12345.678, "0.30 to 12346"),
        (0.3, 123450.004, "0.30 to 123450"),
        # What is left of 0.1 + 0.2 - 0.3 in a computer is not a price.
        (5.6e-17, 0.3, "0.00 to 0.30"),
        (-5.6e-17, 0.3, "0.00 to 0.30"),
        # These were right before.
        (-0.11, 0.004, "-0.11 to 0.004"),
        (0.0, 0.12345, "0.00 to 0.1235"),
        (0.3, 24000.0, "0.30 to 24000.00"),
        (100.004, 1234.567, "100 to 1235"),
    ],
)
def test_cardsplan_07_prices_are_plain_numbers(
    low: float, high: float, words: str
) -> None:
    """A price on the picture is a plain number, however small or large it is."""
    root = read(
        draw([slot(0, buy=low), slot(1, buy=high)], has_battery=False, currency="EUR")
    )
    text = root.findtext(f"{SVG}desc") or ""
    assert f"Grid import {words} EUR per kWh." in text
    # The largest price is also the top of the price scale.
    assert words.rpartition(" ")[2] in [t.text for t in root.iter(f"{SVG}text")]


def cut(start: str, zone: str, hours: int) -> list[PlanSlot]:
    """A plan from a local time, cut at the half hours of UTC as HECS does."""
    here = ZoneInfo(zone)
    begin = datetime.fromisoformat(start).replace(tzinfo=here).astimezone(UTC)
    stop = begin + timedelta(hours=hours)
    slots = []
    while begin < stop:
        half = begin.replace(minute=begin.minute // 30 * 30) + timedelta(minutes=30)
        if not slots and half - begin < timedelta(minutes=2):
            half += timedelta(minutes=30)  # The first slot takes in a short rest.
        end = min(half, stop)
        slots.append(
            slot(
                0,
                start=begin.astimezone(here),  # type: ignore[arg-type]
                hours=(end - begin).total_seconds() / 3600,
            )
        )
        begin = end
    return slots


def axis(slots: list[PlanSlot]) -> tuple[list[tuple[str, float]], list[float]]:
    """The words under the picture, and where a new day has its line."""
    root = read(draw(slots, has_battery=False))
    texts = list(root.iter(f"{SVG}text"))
    row = next(t.get("y") for t in texts if t.text == "Now")
    words = [(t.text or "", float(t.attrib["x"])) for t in texts if t.get("y") == row]
    lines = [e for e in root.iter(f"{SVG}line") if e.get("class") == "day"]
    # Each of the two rows, price and power, has the same lines.
    days = [float(e.attrib["x1"]) for e in lines]
    assert days[::2] == days[1::2]
    return words, days[::2]


@pytest.mark.parametrize(
    "zone",
    [
        "Asia/Kathmandu",
        "Australia/Eucla",
        "Pacific/Chatham",
        # These were right before.
        "Australia/Perth",
        "Australia/Adelaide",
    ],
)
def test_cards_05_the_clock_shows_in_every_time_zone(zone: str) -> None:
    """The picture has its hours and its new day in every time zone.

    From Wednesday 10:15, 36 hours fill 732 units: 20.333 an hour, from 52 on.
    18:00 is 7.75 hours on: 52 + 157.6 = 209.6. Midnight is 13.75 hours on: 331.6.
    Each next 6 hours add 122. Noon is 1.75 hours on, too close to the word Now.
    """
    words, days = axis(cut("2031-06-04T10:15", zone, 36))
    assert words == [
        ("Now", 52.0),
        ("18:00", 209.6),
        ("Thu", 331.6),
        ("06:00", 453.6),
        ("12:00", 575.6),
        ("18:00", 697.6),
    ]
    assert days == [331.6]


@pytest.mark.parametrize(
    ("start", "zone", "hours", "lines", "names"),
    [
        # Saturday ends at 24:00 and Sunday starts at 01:00, 12 hours after noon.
        # Monday starts 23 hours later. 52 + 12 x 20.333 = 296, 52 + 35 x 20.333.
        ("2031-09-06T12:00", "America/Santiago", 36, [296.0, 763.7], ["Sun"]),
        # 732 / 48 is 15.25 an hour: 52 + 183 = 235, 52 + 533.75 = 585.75.
        ("2031-09-06T12:00", "America/Santiago", 48, [235.0, 585.8], ["Sun", "Mon"]),
        # The first slot runs from 23:59 to 00:30. One minute is 0.3 units.
        # The first name would be written over the word Now.
        ("2031-06-04T23:59", "Australia/Perth", 36, [52.3, 540.3], ["Fri"]),
        # The clock reads 00:00 twice in this night. It is one new day.
        ("2031-11-01T12:00", "America/Havana", 36, [296.0], ["Sun"]),
        # This was right before: 0.5 and 24.5 hours on.
        ("2031-06-04T23:30", "Australia/Perth", 36, [62.2, 550.2], ["Fri"]),
    ],
)
def test_cardsplan_11_each_new_day_has_one_line(
    start: str, zone: str, hours: int, lines: list[float], names: list[str]
) -> None:
    """Each new local day has one line, and its name where the name fits."""
    words, days = axis(cut(start, zone, hours))
    assert days == pytest.approx(lines, abs=0.06)
    assert [w for w, _ in words if w[0].isalpha() and w != "Now"] == names
