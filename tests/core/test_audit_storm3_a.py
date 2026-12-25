# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A storm warning that is over ends in two more plain wordings."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.storm import storm_in

CITY = "Severe Thunderstorm Warning for Example City."
STORM = "Severe Thunderstorm Warning for the city."


@pytest.mark.parametrize(
    "text",
    [
        f"{CITY} The warning for the city has been cancelled.",
        f"{CITY} The warning has been cancelled for the city.",
        f"{CITY} The warning for the whole city is cancelled.",
        "Severe Weather Warning for Old Example Town in Sample State. The warning for "
        "the town has been cancelled.",
        "Severe Thunderstorm Warning for Example Island. The warning for the island "
        "was cancelled at 4 pm.",
    ],
)
def test_lead_324_a_short_name_is_the_same_place(text: str) -> None:
    assert storm_in([text]) is None


@pytest.mark.parametrize(
    "text",
    [
        "Severe Thunderstorm Warning for Example City and Testville. The warning for "
        "the city has been cancelled.",
        "Severe Thunderstorm Warning for Testville and Example City. The warning for "
        "the city has been cancelled.",
        "Severe Thunderstorm Warning for Testville, Example City. The warning for the "
        "city has been cancelled.",
        "Severe Thunderstorm Warning for Example City and the hills. The warning for "
        "the city has been cancelled.",
        "Severe Thunderstorm Warning for areas near Example City. The warning for the "
        "city has been cancelled.",
        f"{CITY} The warning for the city centre has been cancelled.",
        f"{CITY} The warning for the hills has been cancelled.",
        f"{CITY} The warning for the city has been cancelled. It still applies in the "
        "hills.",
        f"{CITY} The storm is moving to the hills. The warning for the city has been "
        "cancelled.",
    ],
)
def test_lead_324_another_place_keeps_its_warning(text: str) -> None:
    assert storm_in([text]) is not None


@pytest.mark.parametrize(
    "when",
    [
        "after 4 pm",
        "just after midnight",
        "shortly after midnight",
        "before dawn",
        "just before noon today",
        "soon after sunset",
        "shortly after lunch",
        "after dark",
    ],
)
def test_lead_325_an_all_clear_at_a_named_time_ends_it(when: str) -> None:
    assert storm_in([f"{STORM} The bureau gave the all clear {when}."]) is None


@pytest.mark.parametrize(
    "rest",
    [
        "The bureau gave the all clear after midnight trains came back.",
        "The bureau gave the all clear before noon for the bridge.",
        "The council gave the all clear after dark for the flood.",
        "The bureau has not given the all clear before dawn.",
        "The bureau will give the all clear after midnight.",
        "The bureau gave the all clear just after midnight, but a new storm is near.",
    ],
)
def test_lead_325_another_all_clear_keeps_it(rest: str) -> None:
    assert storm_in([f"{STORM} {rest}"]) is not None
