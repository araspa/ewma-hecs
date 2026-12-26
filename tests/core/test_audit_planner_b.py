# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Rules checked by the audit: which warning texts mean a storm."""

import pytest

from custom_components.hecs.core.storm import storm_in, warning_texts

LIVE = "Severe thunderstorms are likely this evening"


@pytest.mark.parametrize(
    "text",
    [
        f"{LIVE}. The earlier flood watch has been cancelled",
        f"The earlier flood watch has been cancelled. {LIVE}.",
        f"{LIVE}. Minor flood warning for the river expired; stay indoors",
        f"{LIVE}\nThe fire weather warning is no longer current",
        "Severe Weather Warning for damaging winds. "
        "The marine wind warning has been cancelled.",
    ],
)
def test_planner_07_a_live_warning_counts_when_another_one_is_over(text: str) -> None:
    """A live storm warning counts even if its text says a flood warning is over."""
    # Control: the same warning without the sentence about the other one.
    assert storm_in([LIVE]) == LIVE
    assert storm_in([text]) == text[:120]


@pytest.mark.parametrize(
    "text",
    [
        # The sentence that says it is over is about the storm warning itself.
        "Severe Thunderstorm Warning for the city. This warning has been cancelled.",
        "Severe Thunderstorm Warning for the city. The warning is no longer current.",
        "Severe Weather Warning for damaging winds. The threat has passed. All clear.",
        "Severe Thunderstorm Warning. This and the flood watch have been cancelled.",
        "Severe Thunderstorm Warning. The warning and the flood watch have expired.",
        "Severe Thunderstorm Warning. The flood watch and this warning have expired.",
        "Severe Thunderstorm Warning. Flood and thunderstorm warnings are cancelled.",
        # Only a flood warning is left once the storm is over.
        "The thunderstorm warning has been cancelled. The flood watch continues.",
        # The flood warning is over, and what is left never counted.
        "The flood watch has been cancelled. Hazardous surf continues.",
    ],
)
def test_planner_07_a_storm_warning_that_is_over_does_not_count(text: str) -> None:
    """A storm warning that says itself that it is over does not count."""
    assert storm_in([text]) is None


@pytest.mark.parametrize("phase", ["cancelled", "Canceled", "expired", " CANCELLED "])
def test_planner_07_a_cancelled_item_in_a_list_does_not_count(phase: str) -> None:
    """An item in a list of warnings that says it is cancelled is not a storm."""
    gone = {"title": "Severe Thunderstorm Warning", "phase": phase}
    live = {"title": "Severe Weather Warning", "phase": "renewal"}
    # Controls: a live item counts, also next to a cancelled one.
    assert storm_in(warning_texts("sensor", "1", {"warnings": [live]})) == live["title"]
    texts = warning_texts("sensor", "2", {"warnings": [live, gone]})
    assert storm_in(texts) == live["title"]
    texts = warning_texts("sensor", "1", {"warnings": [gone]})
    assert storm_in(texts) is None
