# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Which storm warnings are over."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.storm import storm_in

STORM = "Severe Thunderstorm Warning for the city."

# -------------------------------------- lead-213: a sentence about something else


@pytest.mark.parametrize(
    "other",
    [
        pytest.param("The flood watch was cancelled today.", id="control"),
        pytest.param("The flood watch has been cancelled.", id="control-2"),
        # A word of time is not a word for this warning.
        "The flood watch was cancelled this morning.",
        "The flood watch has been cancelled as of this afternoon.",
        "The flood watch issued earlier this week has been cancelled.",
        # Who ended it, or why, may come first.
        "The weather bureau for the state has cancelled the flood watch.",
        "River levels have fallen and the flood watch has been cancelled.",
        "Following a drier week across the catchment, the flood watch has expired.",
        # Other kinds of warning.
        "The heatwave warning has been cancelled.",
        "The frost warning has been cancelled.",
        "The Warning to Sheep Graziers has been cancelled.",
        "The road weather alert for black ice has expired.",
        "The rain warning is no longer current.",
        "The warning for coastal flooding has been cancelled.",
        "The tsunami watch and the surf warning have both been cancelled.",
        "This minor flood warning has expired.",
        "Flood watches and warnings have been cancelled.",
        "This is to advise that the flood watch has been cancelled.",
        "The flood watch has been cancelled, as it is no longer needed.",
        "The flood watch is cancelled and further warnings may follow.",
        "All other warnings have been cancelled.",
        # No warning at all.
        "The outdoor concert has been cancelled.",
        "Ferry services are no longer running this evening.",
        # Not an end.
        "This warning has not been cancelled.",
    ],
)
def test_lead_213_the_end_of_something_else_keeps_the_storm(other: str) -> None:
    """Nothing in the text says that the thunderstorm warning is over, so it counts."""
    assert storm_in([f"{STORM} {other}"]) == f"{STORM} {other}"[:120]
    assert storm_in([f"{other} {STORM}"]) == f"{other} {STORM}"[:120]


@pytest.mark.parametrize(
    "end",
    [
        "This warning was cancelled this morning.",
        "This has been cancelled.",
        "It has been cancelled.",
        "It is no longer current.",
        "Cancelled.",
        "Now expired.",
        "UPDATE 3 - CANCELLED",
        "Has been cancelled as of this afternoon.",
        "The warning has been cancelled this evening.",
        "The danger has passed and the alert is no longer in force.",
        "The threat is no longer present.",
        "All warnings have been cancelled.",
        "The bureau has cancelled the warning.",
        "The heatwave warning and this warning have been cancelled.",
        "The frost warning was cancelled this morning and so was this warning.",
        "Rain, wind and storm warnings have been cancelled.",
        "The storm has moved away and the flood watch has been cancelled.",
        "The flood watch has been cancelled and the storm warning has expired.",
        "The flood watch, the surf warning and this alert have all been cancelled.",
        "This is the final warning for this event.",
    ],
)
def test_lead_213_the_end_of_this_warning_ends_the_storm(end: str) -> None:
    """Control: a sentence that ends this warning ends the storm."""
    assert storm_in([STORM]) == STORM
    assert storm_in([f"{STORM} {end}"]) is None


def test_lead_213_a_place_name_is_not_a_sentence_of_its_own() -> None:
    """Control: a full stop in a name of a place does not hide the end."""
    assert storm_in(["Severe Thunderstorm Warning for St. Example cancelled"]) is None
    assert storm_in(["Severe Weather Warning\nExample Bay - cancelled"]) is None


# --------------------------------------- lead-214: one ends and a storm goes on


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(
            "Flood watch cancelled, severe thunderstorms are expected tonight.",
            id="control",
        ),
        # A headline without "are".
        "Flood watch cancelled, severe thunderstorms expected tonight.",
        "Flood watch cancelled but severe thunderstorms likely tonight.",
        "The flood watch is cancelled, with severe thunderstorms forecast tonight.",
        "Flood watch cancelled, damaging winds possible in the ranges.",
        "Flood watch cancelled, severe thunderstorms developing in the west.",
        "Flood watch cancelled; severe thunderstorm warning current.",
        "Severe thunderstorms expected tonight, flood watch cancelled.",
        "Severe thunderstorms likely tonight but the flood watch has been cancelled.",
        # One storm warning ends and another goes on.
        "The Severe Weather Warning for the south has been cancelled, but the "
        "Severe Thunderstorm Warning for the north remains in force.",
        "The Severe Thunderstorm Warning for the north remains in force, but the "
        "Severe Weather Warning for the south has been cancelled.",
        "The Severe Thunderstorm Warning for the north remains in force and the "
        "Severe Weather Warning for the south has been cancelled.",
        "Damaging winds are no longer expected but severe thunderstorms with hail "
        "are still likely.",
        "Severe thunderstorms with hail are still likely but damaging winds are no "
        "longer expected.",
        "Severe thunderstorms are no longer affecting the city. A more general "
        "severe thunderstorm warning remains current for the ranges.",
        "The Severe Thunderstorm Warning for the south has been cancelled. The "
        "warning for the north remains in force.",
        "The Severe Thunderstorm Warning for the north is still current. The Severe "
        "Thunderstorm Warning for the south has been cancelled.",
        # An earlier one is cancelled and a new one is in force.
        "The earlier severe thunderstorm warning has been cancelled. A new severe "
        "weather warning is now in force.",
        "Severe Weather Warning cancelled. Severe Thunderstorm Warning issued for "
        "the north.",
        "This severe weather warning has been cancelled and replaced by a new "
        "severe thunderstorm warning.",
        "The severe thunderstorm warning has been cancelled. A new warning has been "
        "issued for the city.",
        "Severe thunderstorm warning cancelled. Severe thunderstorms are expected "
        "to redevelop tonight.",
        "The severe weather warning has been cancelled. It is replaced by a severe "
        "thunderstorm warning.",
        "Severe Thunderstorm Warning for the city. The flood watch has been cancelled "
        "and the storm is still approaching.",
    ],
)
def test_lead_214_a_storm_that_goes_on_counts(text: str) -> None:
    """A storm is still in force or still to come, whatever else has ended."""
    assert storm_in([text]) == text[:120].strip()


@pytest.mark.parametrize(
    "text",
    [
        "Flood watch cancelled, severe thunderstorms no longer expected tonight.",
        "Flood watch cancelled, severe thunderstorms not expected tonight.",
        "Flood watch and severe thunderstorm warning cancelled.",
        "Severe thunderstorms are likely this evening. This warning has been cancelled.",
        "Severe thunderstorms are still possible but the warning has been cancelled.",
        "Severe thunderstorms are still possible and this warning is cancelled.",
        "The severe thunderstorm warning was still in force at noon and is now "
        "cancelled.",
        "Severe Thunderstorm Warning continues for the city. UPDATE: Severe "
        "Thunderstorm Warning cancelled.",
        "The severe thunderstorm warning remains in force. It has been cancelled.",
        "The severe thunderstorm warning has been cancelled. Further severe "
        "thunderstorm warnings will be issued if necessary.",
        "This warning has been cancelled. Severe thunderstorms were expected this "
        "evening.",
        "This warning has been cancelled. Severe thunderstorms are easing.",
        "The severe thunderstorm warning has been cancelled. The warning for "
        "flooding remains in force.",
        "The severe thunderstorm warning has been cancelled and replaced by a flood "
        "watch.",
        "The severe thunderstorm warning has been cancelled. The gale warning for "
        "coastal waters remains in force.",
        "The severe thunderstorm warning has been cancelled. Other warnings remain "
        "in force.",
        "The severe weather warning for the north has been cancelled. Damaging winds "
        "are no longer expected.",
    ],
)
def test_lead_214_a_storm_that_is_over_does_not_count(text: str) -> None:
    """Control: the last word on the storm is that it is over."""
    assert storm_in([text]) is None
