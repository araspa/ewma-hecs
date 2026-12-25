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
