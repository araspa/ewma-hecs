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
