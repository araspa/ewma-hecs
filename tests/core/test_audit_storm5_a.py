# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""An end with its time behind the place, and every mix of place, time and ending."""

from __future__ import annotations

import itertools

import pytest

from custom_components.hecs.core.storm import storm_in

BOTH = "Severe Thunderstorm Warning for the city and the hills."
TIMES = (
    "",
    " tonight",
    " this morning",
    " in the evening",
    " at 4:30 pm",
    " at 4 p.m.",
    " at 4 pm CDT",
    " late on Friday 3 March",
)
PLACES = {
    "the city": {"city"},
    "the hills": {"hills"},
    "the city and the hills": {"city", "hills"},
    "Example City": {"example"},
    "Example City and Testville": {"example", "test"},
}
ENDS = (
    "The warning for {place} has been cancelled{time}.",
    "The warning was cancelled for {place}{time}.",
    "The warning was cancelled{time} for {place}.",
    "The bureau gave the all clear for {place}{time}.",
    "The bureau gave the all clear{time} for {place}.",
    "The warning for {place} is no longer in force{time}.",
)


@pytest.mark.parametrize("end", ENDS)
@pytest.mark.parametrize("warned", PLACES)
def test_lead_335_a_storm_ends_when_every_warned_place_has_its_end(
    warned: str, end: str
) -> None:
    """The sets of places give the answer, whatever time stands beside them."""
    wrong = []
    for ended, when, time in itertools.product(PLACES, TIMES, TIMES):
        if not PLACES[warned] & PLACES[ended]:
            continue  # nobody ends a warning for a place that had none
        text = f"Severe Thunderstorm Warning for {warned}{when}. "
        text += end.format(place=ended, time=time)
        is_over = PLACES[warned] <= PLACES[ended]
        if (storm_in([text]) is None) is not is_over:
            wrong.append(text)
    assert wrong == []


@pytest.mark.parametrize(
    "text",
    [
        "Severe Thunderstorm Warning for Example City tonight. The warning for the city "
        "has been cancelled.",
        "Severe Weather Warning for the Sample Valley this afternoon. The warning for "
        "the valley has been cancelled.",
        "Severe Thunderstorm Warning for the Example City area. The warning for the "
        "city has been cancelled.",
        f"{BOTH} The warning was cancelled for all areas this morning.",
        f"{BOTH} The bureau gave the all clear at 4 pm local time.",
        f"{BOTH} The bureau gave the all clear at 1630 UTC.",
        f"{BOTH} The bureau gave the all clear at 4 p.m.",
    ],
)
def test_lead_335_a_time_or_the_word_area_is_no_second_place(text: str) -> None:
    """One warning, and its end is for all of it."""
    assert storm_in([text]) is None


@pytest.mark.parametrize(
    "text",
    [
        f"{BOTH} The warning for the hills was cancelled at 4 pm on Friday in the "
        "latest update.",
        f"{BOTH} The council gave the all clear at 4:30 pm to the bridge.",
        f"{BOTH} The warning was cancelled for this district this morning.",
        f"{BOTH} The warning was cancelled at 4 p.m. The hills still have a severe "
        "thunderstorm warning in force.",
        "Severe Thunderstorm Warning for the Sample Valley. Testville faces large hail "
        "tonight. The warning for the valley has been cancelled.",
    ],
)
def test_lead_335_the_place_that_is_left_keeps_its_warning(text: str) -> None:
    """The end is for one place, or for something else."""
    assert storm_in([text]) is not None
