# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A live storm warning is not dropped for an end that is not its own."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.storm import storm_in

STORM = "Severe Thunderstorm Warning for the city."
LIVE = "Severe thunderstorms are expected this evening"


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(f"{LIVE}. Trains have been cancelled.", id="control"),
        f"{LIVE} and trains have been cancelled.",
        f"{LIVE} and the concert has been cancelled.",
        f"{LIVE}, so all flights are cancelled.",
        f"{LIVE} with large hail and ferries are no longer running.",
        "Severe thunderstorms expected tonight, trains cancelled.",
        "Trains have been cancelled because of severe thunderstorms.",
        "Trains cancelled ahead of severe thunderstorms this evening.",
        "Due to severe thunderstorms, trains have been cancelled.",
        "The council has cancelled the market as severe thunderstorms are likely.",
        "Severe thunderstorms may cause delays and flight cancellations.",
        "Severe thunderstorms have forced the cancellation of trains.",
        "Severe thunderstorm warning for the city: trains cancelled.",
        "The flood watch has been cancelled as severe thunderstorms are expected.",
        f"{STORM} Trains cancelled.",
        f"{STORM} Cancel outdoor plans.",
        f"{STORM} Cancel indoor events too.",
        f"{STORM} It is no longer safe to be outside.",
        # An older warning ended, and this one goes on.
        f"The severe weather warning has been cancelled. {LIVE} and trains have "
        "been cancelled.",
    ],
)
def test_lead_241_the_end_of_trains_or_a_concert_keeps_the_storm(text: str) -> None:
    """Only the end of the warning itself ends a storm, not that of trains."""
    assert storm_in([text]) == text[:120]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(f"{STORM} It remains in force.", id="control"),
        f"{STORM} Stay inside until this warning has been cancelled.",
        f"{STORM} Stay inside until the all clear is given.",
        f"{STORM} This warning will be updated or cancelled by 5 pm.",
        "The severe thunderstorm warning may be cancelled later this evening.",
    ],
)
def test_lead_241_an_end_that_is_still_to_come_keeps_the_storm(text: str) -> None:
    """A warning that will end later, or tells what to do until then, is live."""
    assert storm_in([text]) == text[:120]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(
            "Severe weather warning cancelled for the south. The severe weather "
            "warning for the north remains in force.",
            id="control",
        ),
        "Severe Weather Warning. Severe weather is no longer occurring in the west "
        "district and the warning for this district is CANCELLED.",
        "Severe weather warning cancelled for the south, continues for the north.",
        "Severe weather warning for the south cancelled, continues for the north.",
        "Severe weather warning for the south cancelled. It remains in force for the "
        "north.",
        "Severe weather warning cancelled for the south.",
        "Severe Weather Warning. The warning for the south has been cancelled.",
        "Severe Weather Warning for the north and south. The warning for the south "
        "has been cancelled.",
        "The severe weather warning for the south has been cancelled. Severe "
        "Thunderstorm Warning for the city.",
        "Severe weather is expected in the east district. Severe weather is no longer "
        "expected in the west district.",
        "Severe Weather Warning for damaging winds. This warning has been cancelled "
        "for Example Bay.",
    ],
)
def test_lead_241_an_end_for_one_district_keeps_the_storm(text: str) -> None:
    """A warning that ends for one district may go on elsewhere, so it counts."""
    assert storm_in([text]) == text[:120]


@pytest.mark.parametrize(
    "text",
    [
        # Plain ends.
        f"{STORM} This warning has been cancelled.",
        f"{STORM} The immediate threat has passed. The warning is cancelled.",
        "Cancellation of Severe Weather Warning for the south.",
        "Cancellation of severe thunderstorm warning for Example Bay",
        "Cancel: Severe Thunderstorm Warning",
        "Severe Thunderstorm Warning. Warning No Longer In Force",
        "Severe Thunderstorm Warning (Example Bay) cancelled",
        "Severe Thunderstorm Warning - Example Bay - cancelled",
        "The bureau has cancelled the severe thunderstorm warning.",
        "The bureau no longer expects severe thunderstorms.",
        "Severe thunderstorm warning cancelled as the storm has weakened.",
        f"{LIVE}, but this warning has been cancelled.",
        "Damaging winds and heavy rain are no longer expected.",
        # A list of places is the whole warning, not one district of it.
        "The severe thunderstorm warning for the hills, the plains and the coast has "
        "been cancelled.",
        # The end is for the same place as the warning.
        f"{STORM} The warning for the city has been cancelled.",
        f"{STORM} Severe thunderstorms are no longer expected in the city.",
        f"{STORM} The warning has been cancelled for all districts.",
        f"{STORM} Severe thunderstorms are no longer occurring in the area.",
        # The only warning in the text is over.
        "The severe weather warning for the south has been cancelled. Further severe "
        "weather warnings will be issued if necessary.",
        "Severe weather is no longer occurring in the west district and the severe "
        "weather warning is cancelled.",
        "The severe thunderstorm warning in force until 5 pm has been cancelled.",
        # What goes on after it is not the storm.
        f"{STORM} This warning has been cancelled, but continue to watch the sky.",
        f"{STORM} This warning has been cancelled. It remains windy in the hills.",
        f"{STORM} This warning has been cancelled. Trains are no longer running.",
    ],
)
def test_lead_241_a_plain_end_still_ends_the_storm(text: str) -> None:
    """Control: a warning that is said to be over as a whole does not count."""
    assert storm_in([text]) is None
