# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""How much say an outside forecast gets. It has to earn every bit of it.

An AI gives its own guess for tomorrow each evening. Both guesses are scored
against the meters. The outside guess moves nothing until it has been scored for
a while and has been closer than the forecast made here. Even then it can only
pull the forecast part of the way, and never by more than a fifth.
"""

from __future__ import annotations

from math import isfinite

from .ewma import clamp

MIN_DAYS = 10  # scored days before the outside guess counts for anything
MOST_WEIGHT = 0.5  # the outside guess never counts for more than our own
LOW, HIGH = 0.8, 1.2  # the furthest it can move a day's forecast


def weight(theirs: float | None, ours: float | None, days: int) -> float:
    """Share of the say the outside guess has earned, from 0 to a half."""
    if theirs is None or ours is None or days < MIN_DAYS:
        return 0.0
    if ours <= 0 or theirs >= ours:
        return 0.0
    return clamp((ours - theirs) / ours, 0.0, MOST_WEIGHT)


def factor(share: float, theirs: float | None, ours: float | None) -> float:
    """What to multiply our forecast by, given their guess and its share."""
    if share <= 0 or theirs is None or ours is None:
        return 1.0
    if not (isfinite(theirs) and isfinite(ours)) or ours <= 0 or theirs < 0:
        return 1.0
    return clamp(1 + share * (theirs / ours - 1), LOW, HIGH)
