# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Finds saved hours in which the battery meter was read the wrong way round.

A battery level that rises has to go with charging. When the owner flips the
direction, or the sensor itself changes, the hours saved before that still say the
opposite. The level that was saved with every hour tells which hours those are, so
they can be turned round without asking anybody.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise

from .ledger import HourRow

LEAST_KWH = 0.3  # smaller moves are rounding
TURN = 3.5  # a change of direction has to explain at least four hours
SURE = 4  # hours that prove a direction
SHARE = 0.8  # of the hours in a wrong stretch that have to say so


def moves(rows: Sequence[HourRow], capacity: float) -> dict[int, bool]:
    """Hour to whether the level moved the way the meter said. Unclear ones are out."""
    found: dict[int, bool] = {}
    for before, after in pairwise(rows):
        if after.ts - before.ts != 3600 or before.soc is None or after.soc is None:
            continue
        moved = (after.soc - before.soc) / 100 * capacity
        power = after.batt_in - after.batt_out
        if abs(moved) >= LEAST_KWH and abs(power) >= LEAST_KWH:
            found[after.ts] = moved * power > 0
    return found


def _stretches(votes: Sequence[bool]) -> list[tuple[bool, int, int]]:
    """Split into stretches that were read one way: (right way, first, past last).

    An odd hour out does not start a new stretch: a change costs as much as `TURN`
    hours that disagree.
    """
    cost, ways = [0.0, 0.0], []
    for vote in votes:
        came = [way if cost[way] <= cost[1 - way] + TURN else 1 - way for way in (0, 1)]
        ways.append(came)
        cost = [
            min(cost[way], cost[1 - way] + TURN) + (vote != bool(way)) for way in (0, 1)
        ]
    way = 1 if cost[1] <= cost[0] else 0
    found: list[tuple[bool, int, int]] = []
    end = len(votes)
    for index in range(len(votes) - 1, -1, -1):
        came_from = ways[index][way]
        if index == 0 or came_from != way:
            found.append((bool(way), index, end))
            end = index
        way = came_from
    return found[::-1]


def wrong_way(rows: Sequence[HourRow], capacity: float) -> list[int]:
    """Hours that were saved with charging and discharging swapped.

    Nothing until the newest hours prove the present direction. Before that the
    setting itself may still be wrong, and the owner has to see that.
    """
    if capacity <= 0:
        return []
    said = moves(rows, capacity)
    hours, votes = list(said), list(said.values())
    stretches = _stretches(votes)
    if not stretches:
        return []
    right, first, end = stretches[-1]
    if not right or sum(votes[first:end]) < SURE:
        return []
    wrong: list[int] = []
    since: float = float("-inf")
    for right, first, end in stretches:
        against = end - first - sum(votes[first:end])
        if not right and against >= max(SURE, SHARE * (end - first)):
            # Up to the last hour that says so. Quiet hours after it prove nothing.
            wrong += [r.ts for r in rows if since < r.ts <= hours[end - 1]]
        since = hours[end - 1]
    return wrong


def turn_round(row: HourRow) -> bool:
    """Swap charging and discharging in one saved hour. Returns whether its use changed.

    Without a meter for the house, its use was worked out from the other meters. It
    was wrong as well then, and is worked out again. The hour itself tells which it
    was: a real meter does not follow from the wrong battery reading.
    """
    rest = row.pv + row.grid_in - row.grid_out
    mistaken = max(rest + row.batt_out - row.batt_in, 0.0)
    row.batt_in, row.batt_out = row.batt_out, row.batt_in
    right = max(rest + row.batt_out - row.batt_in, 0.0)
    if abs(row.load - mistaken) >= abs(row.load - right):
        return False  # it was measured
    row.load = right
    row.ev = min(row.ev, row.load)
    row.flex = min(row.flex, row.load - row.ev)
    return True
