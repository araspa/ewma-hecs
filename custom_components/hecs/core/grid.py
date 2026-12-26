# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Whether the grid is on, as the owner's own sensor tells it."""

from __future__ import annotations

from typing import Any

BACK_AFTER_S = 300  # the grid counts as back once it has stayed back this long
SILENT_AFTER_S = 900  # no answer for this long is worth telling the owner
NO_ANSWER = ("", "unknown", "unavailable", "none")
GRID_OFF = "Waiting: the grid is off"


def with_reason(why: str, *, off: bool) -> str:
    """The plan's reason, saying first that the grid is off."""
    bare = why.removeprefix(GRID_OFF).removeprefix(". ")
    if not off:
        return bare
    return f"{GRID_OFF}. {bare}" if bare else GRID_OFF


def off_states(text: str | None) -> frozenset[str]:
    """The states that mean the grid is off, as typed: one, or several with commas."""
    return frozenset(
        part.strip().casefold() for part in (text or "").split(",") if part.strip()
    )


class GridWatch:
    """Off counts at once. On again counts only once it has held.

    No answer is neither on nor off: whatever was last known stands.
    """

    def __init__(self, entity: str | None, means_off: str | None) -> None:
        """With no sensor, or no meaning for its states, the grid is never off."""
        self.states = off_states(means_off)
        self.entity = entity if entity and self.states else None
        self.off = False
        self._on_since: float | None = None
        self._silent_since: float | None = None

    def observe(self, now: float, state: str | None) -> bool:
        """Take in the sensor's state. True when off or on has just changed."""
        was = self.off
        said = (state or "").strip().casefold()
        if self.entity is None:
            return False
        if said in NO_ANSWER:
            if self._silent_since is None:
                self._silent_since = now
            self._on_since = None
            return False
        self._silent_since = None
        if said in self.states:
            self.off, self._on_since = True, None
        elif self.off:
            if self._on_since is None or now < self._on_since:
                self._on_since = now
            if now - self._on_since >= BACK_AFTER_S:
                self.off, self._on_since = False, None
        return self.off != was

    def silent(self, now: float) -> bool:
        """The sensor has given no answer for a while."""
        since = self._silent_since
        return since is not None and now - since >= SILENT_AFTER_S

    def dump(self) -> dict[str, Any] | None:
        """What must survive a restart."""
        if self.entity is None:
            return None
        return {"entity": self.entity, "states": sorted(self.states), "off": self.off}

    def load(self, saved: Any) -> None:
        """Take back a saved outage, only for the same sensor and meaning."""
        if (
            self.entity is not None
            and isinstance(saved, dict)
            and saved.get("entity") == self.entity
            and saved.get("states") == sorted(self.states)
        ):
            self.off = saved.get("off") is True
