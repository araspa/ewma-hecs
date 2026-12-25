# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Counts the work a piece of code does, which a busy machine cannot change.

A time limit has to be wide enough for the slowest machine, so code that became
twice as slow still passes on a fast one. The number of steps and of lines run is
the same everywhere.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from types import CodeType, FunctionType
from typing import Any

WATCH = sys.monitoring
TOOL = WATCH.PROFILER_ID
# What the planner may spend on one choice in one slot: its physics, its price and
# its place in the table, about sixty lines, with room for a few more rules.
LINES_A_STEP = 100


def effort[T](run: Callable[[], T], step: Callable[..., Any]) -> tuple[T, int, int]:
    """Run something. Returns its result, the calls of step, and all lines run."""
    assert isinstance(step, FunctionType)
    target = step.__code__
    steps = lines = 0

    def called(code: CodeType, _offset: int) -> None:
        nonlocal steps
        steps += code is target

    def line(_code: CodeType, _number: int) -> None:
        nonlocal lines
        lines += 1

    events = WATCH.events
    WATCH.use_tool_id(TOOL, "effort")
    try:
        WATCH.register_callback(TOOL, events.PY_START, called)
        WATCH.register_callback(TOOL, events.LINE, line)
        WATCH.set_events(TOOL, events.PY_START | events.LINE)
        result = run()
    finally:
        WATCH.set_events(TOOL, 0)
        WATCH.register_callback(TOOL, events.PY_START, None)
        WATCH.register_callback(TOOL, events.LINE, None)
        WATCH.free_tool_id(TOOL)
    return result, steps, lines
