# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Places with a number, a city and its region, and a sentence behind "4 p.m."."""

from __future__ import annotations

import itertools
import time

import pytest

from custom_components.hecs.core.storm import storm_in

NUMBERED = {
    "{kind} 4": {4},
    "{kind} 7": {7},
    "{kind} 14": {14},
    "{kind}s 4 and 7": {4, 7},
    "{kind}s 4, 7 and 14": {4, 7, 14},
    "{kind} 04": {4},
    "{kind}s 4, 5 and 6": {4, 5, 6},
    "{kind}s 4 to 6": {4, 5, 6},
    "{kind}s 4-7": {4, 5, 6, 7},
}
ENDS = (
    "The warning for {place} has been cancelled.",
    "The warning was cancelled at 4 pm for {place}.",
    "The warning was cancelled for {place} at 4:30 pm.",
    "The bureau gave the all clear at 4 pm CDT for {place}.",
    "The bureau gave the all clear for {place} at 4 p.m.",
)

BOTH = (
    "Severe Thunderstorm Warning for the city and the hills. The warning was cancelled "
)


@pytest.mark.parametrize("end", ENDS)
@pytest.mark.parametrize("kind", ["Zone", "District", "Region", "Area", "Sector"])
def test_lead_337_an_end_for_one_numbered_place_leaves_the_other_ones(
    kind: str, end: str
) -> None:
    """The numbers give the answer: zone 7 is not zone 4."""
    wrong = []
    for (warned, was), (ended, now) in itertools.product(NUMBERED.items(), repeat=2):
        text = f"Severe Thunderstorm Warning for {warned}. {end}"
        text = text.replace("{place}", ended).replace("{kind}", kind)
        if (storm_in([text]) is None) is not (was <= now):
            wrong.append(text)
    assert wrong == []


@pytest.mark.parametrize(
    "text",
    [
        "Severe Thunderstorm Warning for Example City region. "
        "The warning for Example City has been cancelled.",
        BOTH + "at 4 p.m. BOM says severe thunderstorms are still near the hills.",
        BOTH + "at 4 p.m. SES says severe thunderstorms are expected tonight.",
        BOTH + "at 4 p.m. BOM has issued a new severe thunderstorm warning.",
        BOTH + "at 4 pm. The bureau has issued a severe thunderstorm warning for the "
        "hills.",
        BOTH + "and the bureau has now issued another severe thunderstorm warning.",
    ],
)
def test_lead_337_a_warning_that_still_holds_stays(text: str) -> None:
    """The end was for less than the place of the warning, or new words follow it."""
    assert storm_in([text]) is not None


@pytest.mark.parametrize(
    "text",
    [
        "Severe Thunderstorm Warning for the Example City area. "
        "The warning for Example City has been cancelled.",
        "Severe Thunderstorm Warning for the hills area. "
        "The warning was cancelled for the hills area 4 pm.",
        "Severe Thunderstorm Warning for the hills region. "
        "The warning was cancelled for the hills region 26 December.",
        "Severe Thunderstorm Warning for the city. "
        "The warning was cancelled at 4 p.m. AEST for the city.",
        "The bureau has issued a severe thunderstorm warning for the city. "
        "The warning was cancelled at 4 p.m.",
        "Severe Thunderstorm Warning for the city. The bureau has issued a severe "
        "thunderstorm warning cancellation.",
        "Severe Thunderstorm Warning. The warning has been cancelled. The bureau has now "
        "issued a severe thunderstorm warning all-clear.",
        "Severe Thunderstorm Warning. The warning has been cancelled. Earlier we have "
        "issued a severe thunderstorm warning, which has now ended.",
        "Severe Thunderstorm Warning. The warning has been cancelled. The bureau has "
        "issued a final severe thunderstorm warning: the threat has passed.",
    ],
)
def test_lead_337_a_warning_that_is_over_ends(text: str) -> None:
    """A time or a date behind the place is no number, and the end came last."""
    assert storm_in([text]) is None


@pytest.mark.parametrize(
    "zones",
    [
        ",".join(["1-50"] * 8),
        ",".join(f"{n}-{n + 50}" for n in range(1, 400, 51)),
        ". Zones ".join(f"{n}-{n + 50}" for n in range(1, 600, 51)),
        "1-31",
    ],
)
def test_lead_337_many_wide_ranges_take_no_time(zones: str) -> None:
    """Each range became up to 51 names: eight of them took over 8 seconds."""
    text = f"Severe Thunderstorm Warning. The warning was cancelled for Zones {zones}."
    started = time.process_time()
    storm_in([f"{text} All clear."])
    assert time.process_time() - started < 0.5
