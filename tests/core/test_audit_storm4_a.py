# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A storm warning ends for its only place, and at any time of the day."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.storm import storm_in

STORM = "Severe Thunderstorm Warning for the city."
TWO = "Severe Thunderstorm Warning for the city and the hills."

# ------------------------------------ lead-330: a short name of the only warned place


@pytest.mark.parametrize(
    ("place", "short"),
    [
        pytest.param("Example City", "the city", id="control"),
        ("the Sample Valley", "the valley"),
        ("the Example Hills", "the hills"),
        ("the City of Example", "the city"),
        ("the City of Example in Sample State", "the whole city"),
        ("the Shire of Testville", "the shire"),
        ("heavy rain in Example City", "the city"),
        ("heavy rain and strong winds across the Sample Valley", "the valley"),
        ("heavy rain in the City of Example", "heavy rain in the city"),
        ("heavy rain in Example City in Sample State", "Example City"),
        ("Heavy Rain in Example City", "Example City"),
        ("Heavy Rain and Strong Winds in Example City", "the city"),
        ("people in Example City", "the city"),
        ("Heavy Rain in Example City", "Heavy Rain"),
    ],
)
@pytest.mark.parametrize(
    "end",
    [
        "The warning for {} has been cancelled.",
        "The warning has been cancelled for {}.",
        "The warning is no longer in force for {}.",
    ],
)
def test_lead_330_a_short_name_of_the_only_place_ends_it(
    place: str, short: str, end: str
) -> None:
    """The text names one place, and the warning ended for all of it."""
    text = f"Severe Weather Warning for {place}. {end.format(short)}"
    assert storm_in([text]) is None


@pytest.mark.parametrize(
    ("place", "ended"),
    [
        ("the Sample Valley and the Example Hills", "the valley"),
        ("the City of Example and Testville", "the city"),
        ("the City of Example or Testville", "the city"),
        ("the City of Example, the Shire of Testville", "the shire"),
        ("the City of Example as well as Testville", "the city"),
        ("Testville And Example City", "the city"),
        ("the hills and in Example City", "the hills"),
        ("heavy rain in Example City and Testville", "the city"),
        ("heavy rain in Testville and strong winds in Example City", "the city"),
        ("Heavy Rain in Testville and Strong Winds in Example City", "Testville"),
        ("the north of the Sample Valley", "the valley"),
        ("the Sample Valley", "the north of the valley"),
        ("the Sample Valley", "the hills"),
        ("the City of Example", "the city centre"),
        ("Snow Creek in Example City", "the city"),
        # The wind is left, or it is not the same warning.
        ("heavy rain and strong winds in Example City", "heavy rain in the city"),
        ("Heavy Rain and Strong Winds in Example City", "Heavy Rain"),
        ("Heavy Rain and Strong Winds in Example City", "Heavy Rain in Example City"),
        ("Example City", "heavy rain in the city"),
        ("Heavy Rain in Testville and Strong Winds in Example City", "Heavy Rain"),
    ],
)
@pytest.mark.parametrize(
    "end",
    ["The warning for {} has been cancelled.", "The warning is cancelled for {}."],
)
def test_lead_330_what_is_left_keeps_its_warning(
    place: str, ended: str, end: str
) -> None:
    """Control: another place, or another danger, may still have its warning."""
    text = f"Severe Weather Warning for {place}. {end.format(ended)}"
    assert storm_in([text]) == text[:120]


# ---------------------------------------- lead-331: an all clear at any time of the day


@pytest.mark.parametrize(
    "when",
    [
        pytest.param("just after midnight", id="control"),
        "before daybreak",
        "after nightfall",
        "before breakfast",
        "just after dinner",
        "shortly before bedtime",
        "at first light",
        "overnight",
        "in the morning",
        "early in the evening",
        "in the late afternoon on Friday",
        "in the early hours of Friday",
        "during the night",
        "later in the day",
        "by mid-afternoon",
        "for the city in the evening",
        "before daybreak for the city",
    ],
)
def test_lead_331_an_all_clear_at_a_time_of_day_ends_it(when: str) -> None:
    """Every word for a time of the day is a time, like "midnight"."""
    assert storm_in([f"{STORM} The bureau gave the all clear {when}."]) is None


@pytest.mark.parametrize("time", ["noon", "dawn", "dark", "morning", "the evening"])
def test_lead_331_a_warning_issued_before_that_time_ends(time: str) -> None:
    """The same words are a time in the name of a warning."""
    text = f"{STORM} The warning issued before {time} has been cancelled."
    assert storm_in([text]) is None


@pytest.mark.parametrize(
    "text",
    [
        f"{STORM} The bureau gave the all clear overnight for the hills.",
        f"{STORM} The bureau gave the all clear in the morning on Friday for the hills.",
        f"{STORM} The bureau gave the all clear at 4 pm on Friday for the hills.",
        f"{TWO} The warning was cancelled early in the morning for the hills.",
        f"{TWO} The warning was cancelled at 4 pm on Friday 3 March for the hills.",
        f"{STORM} The bureau gave the all clear for the morning.",
        f"{STORM} The bureau gave the all clear in the evening markets.",
        f"{STORM} The bureau gave the all clear after breakfast to the bridge.",
        f"{STORM} The council gave the all clear in the evening for the flood.",
        f"{STORM} The bureau has not given the all clear overnight.",
        f"{STORM} The bureau will give the all clear in the evening.",
        f"{STORM} Stay inside until the bureau gave the all clear in the morning.",
        f"{STORM} The bureau gave the all clear overnight but a new storm is near.",
        f"{STORM} The bureau gave the all clear in the morning. Thunderstorms are "
        "expected in the evening.",
        f"{STORM} Stay inside until morning or the warning is cancelled.",
        f"{STORM} Stay inside until morning and the warning is cancelled.",
        f"{STORM} The night market has been cancelled.",
        f"{STORM} Trains in the evening have been cancelled.",
        # A long list of times is read at once.
        f"{STORM} The bureau gave the all clear{' midday' * 36} x.",
        f"{STORM} Stay inside until dawn{' today' * 30} x is cancelled.",
    ],
)
def test_lead_331_another_all_clear_keeps_the_storm(text: str) -> None:
    """Control: the all clear is for another place or thing, or still to come."""
    assert storm_in([text]) == text[:120]
