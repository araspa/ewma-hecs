# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Corrects energy added up from power readings to what the meter itself counted.

A power reading is one moment. Between two of them the house can buy and sell many
times, and the meter nets what the readings cannot show. So the readings say when
energy moved, and the meter's own counter says how much. A counter that is away,
reset or clearly wrong changes nothing: the readings are then used as they are.
"""

from __future__ import annotations

from dataclasses import dataclass

MOST_KW = 200.0  # no home connection delivers more, so a bigger step is a new counter
LATE_H = 0.05  # counters that report late can seem to jump by this many hours
MOST_ADDED = 2.0  # kWh that may be added in one go. More is a glitch, not a correction
WRONG_KWH = 5.0  # the counter and the readings may differ by this much at any size
WRONG_SHARE = 0.5  # and by this share of what was measured
WINDOW_KWH = 60.0  # old energy fades from that check after about this much


@dataclass(frozen=True)
class Count:
    """What a counter showed, in kWh, and when it said so."""

    kwh: float
    reported: float
    step: float = 0.0  # the smallest change it can show


@dataclass
class Counter:
    """One direction of the grid meter."""

    last: Count | None = None
    lead: float = 0.0  # kWh booked above what the counter has counted
    owed: float = 0.0  # kWh still to add to what is booked, or to take off
    by_power: float = 0.0
    by_count: float = 0.0

    @property
    def trusted(self) -> bool:
        """Whether the counter agrees well enough with the power readings."""
        gap = abs(self.by_power - self.by_count)
        return gap <= max(WRONG_KWH, WRONG_SHARE * max(self.by_power, self.by_count))

    @property
    def used(self) -> bool:
        """Whether the last energy was corrected to the counter."""
        return self.last is not None and self.trusted

    def _restart(self, count: Count | None) -> None:
        self.last, self.lead, self.owed = count, 0.0, 0.0

    def settle(self, kwh: float, count: Count | None) -> float:
        """The energy to book for the time since the last reading, never below zero.

        `kwh` is what the power readings say. A correction that is larger waits for
        the next readings, so that no hour is ever charged for less than nothing.
        """
        self.lead += kwh
        self.by_power += kwh
        if count is not None and (
            self.last is None or count.reported != self.last.reported
        ):
            self._count(count, kwh)
        if self.last is None or not self.trusted:
            return kwh
        booked = max(kwh + self.owed, 0.0)
        self.owed -= booked - kwh
        self.lead += booked - kwh
        return booked

    def _count(self, count: Count, kwh: float) -> None:
        last = self.last
        if last is None:
            # What came before the first count is not in the counter's difference.
            self.by_power -= kwh
            self._restart(count)
            return
        moved = count.kwh - last.kwh
        hours = (count.reported - last.reported) / 3600
        if moved < 0 or hours < 0 or moved > MOST_KW * (hours + LATE_H):
            self.by_power = self.by_count = 0.0
            self._restart(count)
            return
        self.last = count
        self.lead -= moved
        self.by_count += moved
        # A counter in whole tenths may be nearly one step behind. Within that step
        # nobody can say who is right, so only what lies outside it is corrected.
        step = max(count.step, last.step)
        self.owed = 0.0
        if self.lead > step:
            self.owed = step - self.lead
        elif self.lead < -step:
            self.owed = -step - self.lead
        if not self.trusted or self.owed > MOST_ADDED:
            # Nothing of a counter that measures something else is carried along.
            self.lead = self.owed = 0.0
        if (most := max(self.by_power, self.by_count)) > WINDOW_KWH:
            self.by_power *= WINDOW_KWH / 2 / most
            self.by_count *= WINDOW_KWH / 2 / most

    def pause(self) -> None:
        """Nobody measured the power for a while, so the count starts afresh."""
        self._restart(None)
