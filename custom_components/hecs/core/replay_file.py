# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The last plan's inputs and result, as a file that can be run again elsewhere.

The file holds numbers and the planner's own words only. Cars and loads become
car 1 and load 1, a daily limit becomes limit 1, and the dates move to a made-up day.

Fields are read from the dataclasses themselves, so a new field travels without
work here. A new type of field needs an entry in _READ (and in _plain when it
is not a number or a list).
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import MISSING, dataclass, fields, is_dataclass, replace
from datetime import date, datetime, timedelta, timezone
from math import isclose, isfinite
from typing import Any

from .allowance import Tier
from .battery import BatterySpec
from .planner import (
    CHARGE,
    EXPORT,
    HOLD,
    SELF_USE,
    Booking,
    Job,
    Limits,
    Plan,
    Slot,
    plan_battery,
)
from .solve import one_plan, solve

KEY = "planner_replay"
FORMAT = 1
MADE_UP_DAY = date(2001, 1, 10)
MONTH_CHANGE = date(2001, 2, 1)  # a plan over a month end keeps its month end
_WORDS = frozenset({SELF_USE, HOLD, CHARGE, EXPORT})
_LABEL = re.compile(r"(car|load|job|limit) \d{1,3}")
# Bounds for a file from somebody else. Far more than HECS ever writes.
_MOST = 1e9
_MOST_SLOTS = 200
_MOST_JOBS = 64


class ReplayError(ValueError):
    """The file cannot be read."""


@dataclass(frozen=True)
class Record:
    """What went into the last completed plan and what came out. Kept in memory."""

    slots: tuple[Slot, ...]
    soc: float
    spec: BatterySpec
    limits: Limits
    options: Mapping[str, Any]
    jobs: tuple[Job, ...]
    ahead: frozenset[str]
    has_battery: bool
    blind: bool
    names: Mapping[str, str]  # car or load key: car 1, load 1
    plan: Plan
    bookings: tuple[Booking, ...]


@dataclass
class Inputs:
    """A plan's inputs as read from a file."""

    slots: list[Slot]
    soc: float
    spec: BatterySpec
    limits: Limits
    options: dict[str, Any]
    jobs: list[Job]
    ahead: set[str]
    has_battery: bool

    def run(self) -> tuple[list[Booking], Plan]:
        """Plan again with the planner of this copy of HECS."""
        _, bookings, plan = solve(
            self.slots,
            self.jobs,
            self.ahead,
            self.limits.import_kw,
            lambda flex: one_plan(
                self.has_battery,
                self.slots,
                self.soc,
                self.spec,
                self.limits,
                flex,
                self.options,
            ),
        )
        return bookings, plan


@dataclass
class Saved:
    """A file that was read."""

    inputs: Inputs
    result: dict[str, Any]
    version: str
    blind: bool
    notes: list[str]


# ------------------------------------------------------------------- writing


def _plain(value: Any, move: Callable[[datetime], str]) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        if not isfinite(value):
            raise ReplayError("a number in the plan is not finite")
        return float(value)
    if isinstance(value, str):
        return value if value in _WORDS or _LABEL.fullmatch(value) else "other"
    if isinstance(value, datetime):
        return move(value)
    if is_dataclass(value):
        return _dump(value, move)
    if isinstance(value, Mapping):
        return {str(k): _plain(v, move) for k, v in value.items()}
    return [_plain(v, move) for v in value]


def _dump(item: Any, move: Callable[[datetime], str], skip: str = "") -> dict[str, Any]:
    return {
        f.name: _plain(getattr(item, f.name), move)
        for f in fields(item)
        if f.name != skip
    }


def _mover(slots: Sequence[Slot]) -> Callable[[datetime], str]:
    """Move moments to the made-up day. The clock time and real lengths stay.

    The offset from UTC is counted from that of the first slot, so a clock change
    stays in and the time zone does not.
    """
    if not slots:
        return lambda when: when.replace(tzinfo=None).isoformat()
    first = slots[0].start
    zone, base = first.tzinfo, first.utcoffset() or timedelta()
    month = next((s.start for s in slots if s.start.month != first.month), None)
    if month is None:
        days = first.date() - MADE_UP_DAY
    else:
        days = month.date().replace(day=1) - MONTH_CHANGE

    def move(when: datetime) -> str:
        here = when.astimezone(zone)
        offset = (here.utcoffset() or timedelta()) - base
        return (
            (here.replace(tzinfo=None) - days)
            .replace(tzinfo=timezone(offset))
            .isoformat()
        )

    return move


def _result(
    plan: Plan, bookings: Sequence[Booking], move: Callable[[datetime], str]
) -> dict[str, Any]:
    """Everything in the plan but its sentence, which the planner does not need."""
    made = {
        f.name: _plain(getattr(plan, f.name), move)
        for f in fields(plan)
        if f.name not in ("slots", "reason")
    }
    made["slots"] = [_dump(s, move) for s in plan.slots]
    return {"plan": made, "bookings": [_dump(b, move) for b in bookings]}


def dump(record: Record, version: str) -> dict[str, Any]:
    """The part of a report that can be run again."""
    move = _mover(record.slots)
    other: dict[str, str] = {}

    def name(key: str) -> str:
        return record.names.get(key) or other.setdefault(key, f"job {len(other) + 1}")

    # A limit is known by its day and its period's name. Neither leaves the house.
    limits: dict[str, str] = {}
    slots = [
        slot
        if slot.tier is None
        else replace(
            slot,
            tier=replace(
                slot.tier,
                key=limits.setdefault(slot.tier.key, f"limit {len(limits) + 1}"),
            ),
        )
        for slot in record.slots
    ]
    jobs = [replace(job, key=name(job.key)) for job in record.jobs]
    bookings = [replace(b, key=name(b.key)) for b in record.bookings]
    return {
        "format": FORMAT,
        "version": version,
        "blind": record.blind,
        "inputs": {
            "has_battery": record.has_battery,
            "soc": _plain(record.soc, move),
            "spec": _dump(record.spec, move),
            "limits": _dump(record.limits, move),
            "options": _plain(record.options, move),
            "slots": [_dump(s, move) for s in slots],
            "jobs": [_dump(j, move) for j in jobs],
            "ahead": sorted(name(k) for k in record.ahead if k in record.names),
        },
        "result": _result(record.plan, bookings, move),
    }


# ------------------------------------------------------------------- reading


def _number(value: Any, what: str) -> float:
    if type(value) not in (int, float) or not -_MOST <= value <= _MOST:
        raise ReplayError(f"{what} must be a number of a sensible size")
    return float(value)


def _flag(value: Any, what: str) -> bool:
    if type(value) is not bool:
        raise ReplayError(f"{what} must be true or false")
    return value


def _text(value: Any, what: str) -> str:
    if not isinstance(value, str) or len(value) > 64:
        raise ReplayError(f"{what} must be a short text")
    return value


def _moment(value: Any, what: str) -> datetime:
    try:
        when = datetime.fromisoformat(_text(value, what))
    except ValueError:
        raise ReplayError(f"{what} is not a date and time") from None
    if when.tzinfo is None or not 1990 <= when.year <= 2100:
        raise ReplayError(f"{what} is not a date and time")
    return when


def _list(value: Any, what: str, most: int) -> list[Any]:
    if not isinstance(value, list) or len(value) > most:
        raise ReplayError(f"{what} must be a list of at most {most}")
    return value


def _object(value: Any, what: str) -> dict[str, Any]:
    if not isinstance(value, dict) or len(value) > 500:
        raise ReplayError(f"{what} is missing or is not an object")
    return value


def _numbers(value: Any, what: str) -> tuple[float, ...]:
    return tuple(_number(v, what) for v in _list(value, what, _MOST_SLOTS))


def _cases(value: Any, what: str) -> list[tuple[float, ...]]:
    cases = [_numbers(case, what) for case in _list(value, what, 9)]
    if any(len(case) != 3 for case in cases):
        raise ReplayError(f"{what} must hold three numbers each")
    return cases


# By the written type of the field. "| None" is handled for every type.
_READ: dict[str, Callable[[Any, str], Any]] = {
    "float": _number,
    "int": lambda value, what: int(_number(value, what)),
    "bool": _flag,
    "str": _text,
    "datetime": _moment,
    "tuple[float, ...]": _numbers,
    "Sequence[tuple[float, float, float]]": _cases,
}


def _read(kind: str, value: Any, what: str) -> Any:
    plain = kind.removesuffix(" | None")
    if value is None and plain != kind:
        return None
    if reader := _READ.get(plain):
        return reader(value, what)
    raise ReplayError(f"this copy of HECS cannot read a field of type {kind}")


def _load[T](kind: type[T], data: Any, what: str, notes: set[str]) -> T:
    data = _object(data, what)
    known = {f.name: f for f in fields(kind)}  # type: ignore[arg-type]
    notes.update(f"unknown field {what}.{k[:64]}" for k in data.keys() - known.keys())
    given = {}
    for name, f in known.items():
        if name in data:
            given[name] = _read(str(f.type), data[name], f"{what}.{name}")
        elif f.default is MISSING and f.default_factory is MISSING:
            raise ReplayError(f"{what}.{name} is missing")
    return kind(**given)


def _tier(value: Any, what: str) -> Tier:
    return _load(Tier, value, what, set())


_READ["Tier"] = _tier


def _options(data: Any, notes: set[str]) -> dict[str, Any]:
    takes = inspect.signature(plan_battery).parameters
    options = {}
    for name, value in _object(data, "options").items():
        parameter = takes.get(name)
        if parameter is None or parameter.kind != parameter.KEYWORD_ONLY:
            notes.add(f"unknown field options.{name[:64]}")
        elif name != "flex":
            options[name] = _read(str(parameter.annotation), value, f"options.{name}")
    return options


def _has(data: Any, what: str, names: tuple[str, ...]) -> dict[str, Any]:
    found = _object(data, what)
    if missing := [name for name in names if name not in found]:
        raise ReplayError(f"{what}.{missing[0]} is missing")
    return found


def _whole_result(data: Any) -> dict[str, Any]:
    """The saved result. With its main parts gone, nothing would be compared."""
    saved = _has(data, "result", ("plan", "bookings"))
    plan = _has(saved["plan"], "result.plan", ("action", "cost", "slots"))
    for slot in _list(plan["slots"], "result.plan.slots", _MOST_SLOTS):
        _has(slot, "result slot", ("action", "soc", "grid_in", "grid_out"))
    for booking in _list(saved["bookings"], "result.bookings", _MOST_JOBS):
        _has(booking, "result booking", ("key", "slots", "short"))
    return saved


def load(document: Any) -> Saved:
    """Read a support report, a diagnostics download or the bare part itself."""
    found = document
    if isinstance(found, dict) and isinstance(found.get("data"), dict):
        found = found["data"]
    if isinstance(found, dict) and KEY in found:
        found = found[KEY]
    elif not (isinstance(found, dict) and "inputs" in found):
        raise ReplayError(f"there is no {KEY} in this file")
    if found is None:
        raise ReplayError("HECS had no completed plan when the file was made")
    part = _object(found, KEY)
    if part.get("format") != FORMAT:
        raise ReplayError(f"the format is not {FORMAT}, which this copy reads")
    notes: set[str] = set()
    given = _object(part.get("inputs"), "inputs")
    slots = _list(given.get("slots"), "inputs.slots", _MOST_SLOTS)
    jobs = _list(given.get("jobs"), "inputs.jobs", _MOST_JOBS)
    ahead = _list(given.get("ahead"), "inputs.ahead", _MOST_JOBS)
    inputs = Inputs(
        slots=[_load(Slot, s, "slot", notes) for s in slots],
        soc=_number(given.get("soc"), "inputs.soc"),
        spec=_load(BatterySpec, given.get("spec"), "spec", notes),
        limits=_load(Limits, given.get("limits"), "limits", notes),
        options=_options(given.get("options"), notes),
        jobs=[_load(Job, j, "job", notes) for j in jobs],
        ahead={_text(k, "inputs.ahead") for k in ahead},
        has_battery=_flag(given.get("has_battery"), "inputs.has_battery"),
    )
    if not inputs.slots or not all(0 < s.hours <= 48 for s in inputs.slots):
        raise ReplayError("the slots must have a length above nothing")
    return Saved(
        inputs=inputs,
        result=_whole_result(part.get("result")),
        version=_text(part.get("version"), "version"),
        blind=_flag(part.get("blind"), "blind"),
        notes=sorted(notes),
    )


# ----------------------------------------------------------------- comparing


def result(bookings: Sequence[Booking], plan: Plan) -> dict[str, Any]:
    """A replayed result in the form of the saved one."""
    return _result(plan, bookings, datetime.isoformat)


def difference(saved: Any, new: Any, where: str = "") -> str | None:
    """The first place two results differ, or None.

    Only what both know is compared. Moving the dates changes the last bits of a
    time difference, so numbers may differ by a millionth.
    """
    if isinstance(saved, dict) and isinstance(new, dict):
        for key, value in new.items():
            if key in saved and (
                found := difference(saved[key], value, f"{where}.{key}".lstrip("."))
            ):
                return found
        return None
    if isinstance(saved, list) and isinstance(new, list):
        for index, (a, b) in enumerate(zip(saved, new, strict=False), 1):
            if found := difference(a, b, f"{where} {index}"):
                return found
        if len(saved) != len(new):
            return f"{where}: {len(saved)} saved, {len(new)} now"
        return None
    if type(saved) in (int, float) and type(new) in (int, float):
        if isclose(saved, new, rel_tol=1e-9, abs_tol=1e-6):
            return None
    elif saved == new:
        return None
    return f"{where}: saved {str(saved)[:64]}, now {str(new)[:64]}"
