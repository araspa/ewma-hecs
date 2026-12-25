# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A storm warning ends only when its whole area, and the warning itself, is over."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.storm import storm_in

STORM = "Severe Thunderstorm Warning for the city."
TWO = "Severe Thunderstorm Warning for the city and the hills."
RAIN = "Severe Weather Warning for heavy rainfall for people in the Example Hills"

# ------------------------------------------- lead-302: an end for all areas but one


@pytest.mark.parametrize(
    "end",
    [
        pytest.param("The warning has been cancelled for the city.", id="control"),
        "The warning has been cancelled for all areas except the hills.",
        "The warning has been cancelled for all areas (except the hills).",
        "The warning has been cancelled for all areas but the hills.",
        "The warning has been cancelled for all areas outside the city.",
        "The warning has been cancelled everywhere except the hills.",
        "The warning for all areas other than the hills has been cancelled.",
        "With the exception of the hills, the warning has been cancelled.",
        "The warning has been cancelled for all areas in the city.",
        "The warning is cancelled for all areas north of the river.",
    ],
)
def test_lead_302_an_end_with_an_exception_keeps_the_storm(end: str) -> None:
    """The storm counts while a part of its area may still be under the warning."""
    assert storm_in([f"{TWO} {end}"]) == f"{TWO} {end}"[:120]


@pytest.mark.parametrize(
    "end",
    [
        "The warning has been cancelled for all areas.",
        "The warning has been cancelled for all parts of the state.",
        "The warning has been cancelled for the whole area.",
        "All warnings except the flood watch have been cancelled.",
        "The warning has been cancelled, but not the flood watch.",
    ],
)
def test_lead_302_an_end_for_the_whole_area_ends_the_storm(end: str) -> None:
    """Control: no part of the storm warning is left."""
    assert storm_in([f"{TWO} {end}"]) is None


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(
            f"{RAIN} district. This warning has been cancelled.", id="control"
        ),
        f"{RAIN} district. The warning for the Example Hills district has been "
        "cancelled.",
        f"{RAIN} district. The warning has been cancelled for the Example Hills "
        "district.",
    ],
)
def test_lead_302_the_cause_of_a_warning_is_not_a_place(text: str) -> None:
    """The rain is no district of its own: the warning is over in its only one."""
    assert storm_in([text]) is None


@pytest.mark.parametrize(
    "text",
    [
        f"{RAIN} and Sample Coast districts. The warning for the Example Hills "
        "district has been cancelled.",
        "Severe Weather Warning for the mountains and for the north coast. The "
        "warning for the north coast has been cancelled.",
        "Severe Weather Warning for wind in the north, and for the south. The "
        "warning for the south has been cancelled.",
    ],
)
def test_lead_302_a_second_place_still_keeps_the_storm(text: str) -> None:
    """Control: a warning for two places is not over when it ends in one of them."""
    assert storm_in([text]) == text[:120]


# ----------------------------------------------- lead-303: an end still to come


@pytest.mark.parametrize(
    "advice",
    [
        pytest.param("Stay inside until the all clear is given.", id="control"),
        # An all clear that has not been given.
        "Stay inside and wait for the all clear.",
        "Do not go outside without the all clear.",
        "Go outside only after the all clear.",
        "Make sure it is all clear before you go outside.",
        "The all clear will be given at 5 pm.",
        "The all clear has not been given.",
        # A cancellation that has not been issued.
        "A further update or cancellation of this warning will be issued by 5 pm.",
        "Cancellation of this warning is expected this evening.",
        "Listen for the cancellation of this warning.",
        "The bureau will cancel this warning when the danger has passed.",
        "This warning will be reviewed at 5 pm and cancelled if the storm has gone.",
        "This warning will no longer be in force after 5 pm.",
        # What to do before or once it is over.
        "Do not return before this warning has been cancelled.",
        "Do not go out before the warning for the hills and the plains has expired.",
        "Power crews start work once this warning has been cancelled.",
        "Go outside only after the warning has been cancelled.",
        "Go out once the storm has passed and the warning has been cancelled.",
        "Stay in until the storm has passed and the warning has been cancelled.",
        "Stay inside until 5 pm or the warning is cancelled.",
    ],
)
def test_lead_303_an_end_that_is_still_to_come_keeps_the_storm(advice: str) -> None:
    """A warning is live while its text only tells what comes after it."""
    assert storm_in([f"{STORM} {advice}"]) == f"{STORM} {advice}"[:120]


@pytest.mark.parametrize(
    "end",
    [
        "All clear.",
        "The all clear has been given.",
        "The bureau has given the all clear.",
        "The danger has passed and it is all clear.",
        "Notice of cancellation of this warning.",
        "The bureau has announced the cancellation of this warning.",
        "After the storm passed the warning has been cancelled.",
        "After 5 pm the warning was cancelled.",
        "The storm weakened after landfall and the warning has been cancelled.",
        "The storm eased when it moved over the hills and the warning is cancelled.",
        "The warning issued before noon has been cancelled.",
        "Winds will be light tonight and the warning is cancelled.",
        "The warning is cancelled. Wait for the water to fall before you drive.",
    ],
)
def test_lead_303_an_end_that_has_come_ends_the_storm(end: str) -> None:
    """Control: these words say that the warning is over now."""
    assert storm_in([f"{STORM} {end}"]) is None


@pytest.mark.parametrize(
    "until",
    [
        pytest.param("5 pm", id="control"),
        pytest.param("Sunday", id="control-day"),
        "sunset",
        "December 27",
    ],
)
def test_lead_303_an_old_end_time_is_not_something_to_wait_for(until: str) -> None:
    """A warning "in force until sunset" that has been cancelled is over."""
    text = f"The severe thunderstorm warning in force until {until} has been cancelled."
    assert storm_in([text]) is None


def test_lead_303_only_the_start_of_a_long_text_is_read() -> None:
    """300 letters are read, as for each text of a sensor, so none can stall HECS."""
    text = f"{STORM} " + "once the warning is " * 1000
    assert storm_in([f"{text} This warning has been cancelled."]) == text[:120]
    assert storm_in(["x" * 300 + STORM]) is None


# --------------------------- lead-304: ferries or an older warning are cancelled


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(f"{STORM} All ferries are cancelled.", id="control"),
        f"{STORM} Strong winds mean all ferries are cancelled.",
        f"{STORM} Strong winds mean ferries are cancelled.",
        f"{STORM} This warning means all trains are cancelled.",
        f"{STORM} Under this warning all trains are cancelled.",
        "Severe thunderstorms mean all trains are cancelled.",
        "Severe thunderstorms mean trains are no longer running.",
        "Severe thunderstorms hit Example Bay and trains are cancelled.",
        "Damaging winds closed the port and all ferries are cancelled.",
        "Due to severe thunderstorms trains have been cancelled.",
        "Night market cancelled under the severe thunderstorm warning.",
        # An older warning ended, and this one took its place.
        f"{STORM} This warning replaces the earlier warning, which has been cancelled.",
        "This severe thunderstorm warning replaces the earlier warning, which has "
        "been cancelled.",
        f"{STORM} The previous warning has been cancelled.",
        f"{STORM} The first warning has been cancelled.",
    ],
)
def test_lead_304_ferries_or_an_older_warning_keep_the_storm(text: str) -> None:
    """The storm counts when only ferries, trains or an older warning are cancelled."""
    assert storm_in([text]) == text[:120]


@pytest.mark.parametrize(
    "text",
    [
        f"{STORM} Weaker winds mean the warning is cancelled.",
        f"{STORM} The bureau said all warnings have been cancelled.",
        f"{STORM} The storm caused damage and this warning has been cancelled.",
        f"{STORM} The warning issued earlier today has been cancelled.",
        f"{STORM} This emergency has been cancelled.",
        "Severe weather cancelled",
        "The previous severe thunderstorm warning has been cancelled.",
        "A flood watch replaces the severe thunderstorm warning, which has been "
        "cancelled.",
        "The severe thunderstorm warning was cancelled and replaced by a flood watch.",
    ],
)
def test_lead_304_the_end_of_the_warning_itself_ends_the_storm(text: str) -> None:
    """Control: here the storm warning itself is what is cancelled."""
    assert storm_in([text]) is None
