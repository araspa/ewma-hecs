# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A storm warning that is over ends, and one that is live never does."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.storm import storm_in

STORM = "Severe Thunderstorm Warning for the city."
TWO = "Severe Thunderstorm Warning for the city and the hills."
BAY = "Severe Thunderstorm Warning for Example Bay in Sample State."

# ------------------------------------- lead-313: an end for all of the warned area


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(f"{STORM} It has been cancelled for all areas.", id="control"),
        # "All suburbs" of the city is the whole city.
        f"{STORM} The warning has been cancelled for all suburbs.",
        f"{STORM} The warning is now cancelled for all towns.",
        f"{STORM} The warning was cancelled for every suburb.",
        f"{STORM} The warning has been cancelled for all of the suburbs.",
        f"{STORM} The warning is cancelled for all towns and suburbs.",
        f"{STORM} The warning for all suburbs has been cancelled.",
        f"{STORM} Damaging winds were likely. This warning is cancelled for all "
        "suburbs.",
        "Severe Weather Warning for damaging winds and large hail over the city. The "
        "warning has been cancelled for all suburbs.",
        "Severe Thunderstorm Warning for Example City. The warning has expired for all "
        "suburbs.",
        # The state only says where the place lies. It is no second place.
        f"{BAY} The warning for Example Bay has been cancelled.",
        f"{BAY} The warning has been cancelled for Example Bay.",
        f"{BAY} The warning has been cancelled for all suburbs.",
        f"{BAY} Damaging winds were likely. The warning for Example Bay is cancelled.",
        "Severe Thunderstorm Warning for Example City in the north. The warning for "
        "Example City was cancelled at 4 pm.",
        "Severe Weather Warning for the hills in the south of the state. The warning "
        "for the hills has been cancelled.",
        "Severe Thunderstorm Warning for Example City within the Sample Valley. The "
        "warning is no longer in force for Example City.",
    ],
)
def test_lead_313_an_end_for_the_whole_area_ends_the_storm(text: str) -> None:
    """No part of the warned area is left, so the storm is over."""
    assert storm_in([text]) is None


@pytest.mark.parametrize(
    "text",
    [
        f"{TWO} The warning has been cancelled for all areas except the hills.",
        f"{TWO} The warning has been cancelled for the city.",
        # The hills are no suburb.
        f"{TWO} The warning has been cancelled for all suburbs.",
        f"{TWO} The warning is cancelled for all towns.",
        "Severe Thunderstorm Warning for the city, the hills. The warning has been "
        "cancelled for all suburbs.",
        "Severe Thunderstorm Warning for Sample State. The warning has been cancelled "
        "for all towns.",
        "Severe Thunderstorm Warning for the northern district. The warning has been "
        "cancelled for all towns.",
        f"{STORM} The warning has been cancelled for all suburbs except the port.",
        f"{STORM} The warning has been cancelled for all northern suburbs.",
        f"{STORM} The warning has been cancelled for all suburbs in the north.",
        f"{STORM} The warning has been cancelled for some suburbs.",
        f"{STORM} The warning has been cancelled for all suburbs but one.",
        "Severe Thunderstorm Warning for the city plus its farms. The warning has been "
        "cancelled for all suburbs.",
        f"{STORM} It is likely that damaging winds hit the hills. The warning has been "
        "cancelled for all suburbs.",
        f"{STORM} The warning for the hills remains. The warning has been cancelled "
        "for all suburbs.",
        # A second place, or a second state, still has its warning.
        "Severe Thunderstorm Warning for Example Bay in Sample State and Test Creek. "
        "The warning for Example Bay has been cancelled.",
        "Severe Thunderstorm Warning for Example Bay in Sample State, Test Creek. The "
        "warning for Example Bay has been cancelled.",
        "Severe Thunderstorm Warning for Example Bay and Test Creek in Sample State. "
        "The warning for Example Bay has been cancelled.",
        "Severe Thunderstorm Warning for Example Bay in the north as well as the "
        "south. The warning for Example Bay has been cancelled.",
        "Severe Weather Warning for the hills in addition to the plains. The warning "
        "for the hills has been cancelled.",
        "Severe Thunderstorm Warning for Example Bay in Sample State until 5 pm and "
        "for Test Creek until 6 pm. The warning for Example Bay has been cancelled.",
        f"{BAY} Severe Thunderstorm Warning for Test Creek. The warning for Example "
        "Bay has been cancelled.",
        f"{BAY} The warning also covers Test Creek. The warning for Example Bay has "
        "been cancelled.",
        f"{BAY} The warning for Example Bay has been cancelled but Test Creek has one.",
        f"{BAY} The warning has been cancelled for Test Creek.",
        f"{BAY} Nearby farms are in danger. The warning for Example Bay has been "
        "cancelled.",
        f"{BAY} Testville has its own warning. The warning for Example Bay has been "
        "cancelled.",
        "Severe Weather Warning for Heavy Rain in the North. The Warning for Heavy "
        "Rain in the South has been cancelled.",
        # A long list of places is read at once.
        f"Severe Thunderstorm Warning for {'North ' * 60}coasts x. The warning has "
        "been cancelled for all suburbs.",
        f"Severe Thunderstorm Warning for Example Bay in {'North ' * 60}x. The warning "
        "for Example Bay has been cancelled.",
    ],
)
def test_lead_313_a_place_that_is_left_keeps_the_storm(text: str) -> None:
    """Control: some place may still have its warning, so the storm stays."""
    assert storm_in([text]) == text[:120]


# ------------------------------------------- lead-314: an end told in the plain past


@pytest.mark.parametrize(
    "end",
    [
        pytest.param("The bureau has given the all clear.", id="control"),
        "The bureau gave the all clear.",
        "The bureau gave the all clear at 4 pm.",
        "The bureau issued the all clear at 4 pm.",
        "The bureau issued an all clear this afternoon.",
        "The bureau announced the all clear on Friday.",
        "Emergency services gave the all clear.",
        "Emergency services sounded the all clear shortly after 4 pm.",
        "The bureau gave residents the all clear at noon.",
        "At 4 pm the bureau gave the all clear.",
        "The storm moved away and the bureau gave the all clear.",
        "The bureau gave the all clear after the storm passed.",
        "The bureau gave the all clear for the city.",
        "The bureau gave the all clear, and the wind has eased.",
        "The bureau gave the all clear for the city at 4 pm on 3 March.",
        "The bureau sent out the all clear for this warning.",
        "The bureau issued a cancellation of this warning at 4 pm.",
        "The bureau issued a cancellation of the severe thunderstorm warning.",
        "The bureau announced the cancellation of the warning.",
        "The bureau published the cancellation of this warning today.",
    ],
)
def test_lead_314_an_end_told_in_the_past_ends_the_storm(end: str) -> None:
    """The bureau "gave" the all clear as much as it "has given" it."""
    assert storm_in([f"{STORM} {end}"]) is None


@pytest.mark.parametrize(
    "advice",
    [
        "The bureau will give the all clear at 4 pm.",
        "Stay inside and wait for the all clear.",
        "The bureau has not given the all clear.",
        "The bureau has never issued a cancellation of this warning.",
        "The bureau has not yet issued the all clear.",
        "Nobody gave the all clear.",
        "No one issued a cancellation of this warning.",
        "Stay inside until the bureau issued the all clear.",
        "Go outside only once the bureau gave the all clear.",
        "Do not go outside unless the bureau gave the all clear.",
        "Nobody should go outside before the bureau gave the all clear.",
        "By 5 pm the bureau might have issued the all clear.",
        "The bureau gave advice on the all clear.",
        "The bureau issued the all clear by mistake.",
        "Police gave the all clear for the drinking water.",
        "The bureau gave the all clear for the flood watch.",
        "Engineers gave the all clear to the bridge.",
        "The fire service gave the all clear at the school.",
        "The bureau gave the all clear for the hills.",
        "The bureau gave the all clear for the city markets.",
        "The bureau gave the all clear for storm repairs.",
        "The bureau gave the all clear, but the hills still have a warning.",
        "The bureau gave the all clear and the hills are next.",
        "The bureau gave the all clear and thunderstorms are likely again tonight.",
        "Police gave the all clear after a bomb threat.",
        "The bureau issued a cancellation of the flood watch.",
        "The council announced the cancellation of the night market.",
        "The airline issued a cancellation notice for all flights.",
        "The airline issued a cancellation at 4 pm.",
    ],
)
def test_lead_314_an_end_that_nobody_gave_keeps_the_storm(advice: str) -> None:
    """Control: no end of this warning has been told, or it is that of another thing."""
    assert storm_in([f"{STORM} {advice}"]) == f"{STORM} {advice}"[:120]


def test_lead_314_the_all_clear_for_one_district_keeps_the_storm() -> None:
    """Control: an all clear for the hills says nothing about the city."""
    text = f"{TWO} The bureau gave the all clear for the hills."
    assert storm_in([text]) == text[:120]


# ------------------------------------------- lead-315: a time of day in a warning's name


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("issued before noon has been", id="control-noon"),
        pytest.param("in force until sunset has been", id="control-sunset"),
        "issued before dawn has been",
        "issued just before dawn has now been",
        "issued after dusk was",
        "issued after lunch has been",
        "issued before breakfast is",
        "issued before daybreak on Friday has been",
        "issued after nightfall for the city has been",
        "issued after first light has been",
        "in force until dawn has been",
        "in force until nightfall is now",
        "current until dusk has been",
        "valid until lunchtime has been",
        "in force until daybreak tomorrow has been",
    ],
)
def test_lead_315_a_time_of_day_is_not_something_to_wait_for(name: str) -> None:
    """The warning has been cancelled, whatever time stands in its name."""
    assert storm_in([f"The severe thunderstorm warning {name} cancelled."]) is None
    assert storm_in([f"{STORM} The warning {name} cancelled."]) is None


def test_lead_315_a_warning_until_dawn_can_expire() -> None:
    """The end of a warning "in force until dawn" is told without "has been" too."""
    text = "The severe thunderstorm warning in force until dawn expired at 5 am."
    assert storm_in([text]) is None


@pytest.mark.parametrize(
    "advice",
    [
        "Do not return before this warning has been cancelled.",
        "Stay inside until the warning is cancelled.",
        "Stay inside until dawn or the warning is cancelled.",
        "Stay inside until dawn or until this warning is cancelled.",
        "Stay inside until dawn breaks and the warning has been cancelled.",
        "Stay inside until dawn has come and the warning has been cancelled.",
        "Stay inside until lunch is over and the warning is cancelled.",
        "Do not drive before dawn unless the warning has been cancelled.",
        "Do not drive before dawn if the warning is not yet cancelled.",
        "Go out after dawn once the warning is cancelled.",
        "Go out after breakfast when the warning has been cancelled.",
        "This warning is in force until dawn.",
        "This warning is in force until it is cancelled.",
        "This warning is in force until dawn or it is cancelled.",
        "This warning will be cancelled before dawn.",
        "This warning may be cancelled after lunch.",
        "This warning is in force until dawn with trains cancelled.",
        "This warning is in force until dawn and trains are cancelled.",
        "With this warning in force until dawn trains are cancelled.",
        "With this warning in force until nightfall all ferries have been cancelled.",
        "Before dawn all trains were cancelled.",
        "The market planned after lunch has been cancelled.",
        "The concert after nightfall is cancelled.",
        "Trains before dawn have been cancelled.",
    ],
)
def test_lead_315_an_end_to_wait_for_keeps_the_storm(advice: str) -> None:
    """Control: the warning is not cancelled yet, or only a market or a train is."""
    assert storm_in([f"{STORM} {advice}"]) == f"{STORM} {advice}"[:120]


# --------------------------------------- lead-316: a warning that is called a statement


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("The severe weather notice has been cancelled.", id="control"),
        "The severe weather notices have been cancelled.",
        "The severe weather statement has been cancelled.",
        "The severe weather statement for the city has been cancelled.",
        "The severe weather statement issued at 4 pm is cancelled.",
        "All severe weather statements have been cancelled.",
        "The severe thunderstorm bulletins were cancelled.",
        "The cyclone advices have been cancelled.",
        "The damaging winds messages have been cancelled.",
        "The severe thunderstorm notification has been cancelled.",
        "The severe weather information statement has been cancelled.",
        "The statement about severe weather in the city has been cancelled.",
        "Severe weather statement cancelled",
        "Severe weather statements for the city cancelled",
        f"{STORM} The severe weather statement has been cancelled.",
        f"{STORM} The special weather statement has been cancelled.",
        f"{STORM} The storm statement has been cancelled.",
        f"{STORM} This statement has been cancelled.",
        f"{STORM} These notices have been cancelled.",
        f"{TWO} The severe weather statement for the city and the hills is cancelled.",
    ],
)
def test_lead_316_the_end_of_a_storm_message_ends_the_storm(text: str) -> None:
    """What is cancelled here is the message about the storm itself."""
    assert storm_in([text]) is None


@pytest.mark.parametrize(
    "text",
    [
        "Severe thunderstorms hit Example Bay and trains are cancelled.",
        "Severe thunderstorms mean all trains are cancelled.",
        f"{STORM} Boil water notices have been cancelled.",
        f"{STORM} All parking notices have been cancelled.",
        f"{STORM} These boil water notices have been cancelled.",
        f"{STORM} The statement of the mayor has been cancelled.",
        f"{STORM} The road weather statement has been cancelled.",
        f"{STORM} The fire weather statement has been cancelled.",
        f"{STORM} The dust storm statement has been cancelled.",
        f"{STORM} The marine weather statement has been cancelled.",
        f"{STORM} The flood statement has been cancelled.",
        f"{STORM} After severe weather school notices were cancelled.",
        f"{STORM} In severe weather notices are often cancelled.",
        f"{STORM} These statements about the festival have been cancelled.",
        f"{STORM} The storm notices board has been cancelled.",
        f"{STORM} The statement for hail insurance is cancelled.",
        f"{STORM} The severe weather notices about trains were cancelled.",
        f"{STORM} The severe weather statement will be cancelled at 5 pm.",
        f"{STORM} Stay inside until the severe weather statement is cancelled.",
        f"{STORM} Severe weather sports events have been cancelled.",
        f"{TWO} The severe weather statement for the hills has been cancelled.",
        f"{TWO} The severe weather notices for the city have been cancelled.",
    ],
)
def test_lead_316_the_end_of_another_thing_keeps_the_storm(text: str) -> None:
    """Control: trains, water notices or one district do not end the warning."""
    assert storm_in([text]) == text[:120]
