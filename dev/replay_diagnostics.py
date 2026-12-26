# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Plan again from a support report, without Home Assistant.

    python dev/replay_diagnostics.py hecs-support.json
    python dev/replay_diagnostics.py hecs-support.json --reserve 30 --no-export

Exit code 0: the same plan as in the file. 1: a different one. 2: the file
cannot be read. The file is read as data only.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from dataclasses import replace
from importlib.machinery import ModuleSpec
from importlib.util import module_from_spec
from pathlib import Path
from typing import Any

HECS = Path(__file__).resolve().parent.parent / "custom_components/hecs"
MOST_BYTES = 5_000_000


def _core() -> Any:
    """Load core/ on its own: the package above it needs Home Assistant."""
    spec = ModuleSpec("hecs_replay_core", None, is_package=True)
    package = module_from_spec(spec)
    package.__path__ = [str(HECS / "core")]
    sys.modules[spec.name] = package
    return importlib.import_module(f"{spec.name}.replay_file")


def _refuse(word: str) -> None:
    raise ValueError(f"{word} is not a number")


def read(path: Path, replay: Any) -> Any:
    """Read the file, or raise ReplayError with a clear reason."""
    try:
        with path.open("rb") as file:
            raw = file.read(MOST_BYTES + 1)
        if len(raw) > MOST_BYTES:
            raise replay.ReplayError(f"the file is over {MOST_BYTES} bytes")
        # Every number as a float: a very long whole number cannot be compared.
        document = json.loads(
            raw.decode("utf-8-sig"), parse_constant=_refuse, parse_int=float
        )
    except OSError as err:
        raise replay.ReplayError(err.strerror or "it cannot be opened") from None
    except (UnicodeDecodeError, ValueError, RecursionError) as err:
        if isinstance(err, replay.ReplayError):
            raise
        raise replay.ReplayError("it is not a whole JSON file") from None
    return replay.load(document)


def table(inputs: Any, plan: Any) -> str:
    """One line for each slot."""
    lines = [
        f"{'day time':<10}{'action':<10}{'battery':>8}{'grid in':>9}"
        f"{'grid out':>10}{'price':>9}"
    ]
    first = inputs.slots[0].start.date()
    for slot in plan.slots:
        day = (slot.start.date() - first).days + 1
        level = f"{slot.soc:.0f}%" if inputs.has_battery else "-"
        lines.append(
            f"{day} {slot.start:%H:%M}   {slot.action:<10}{level:>8}"
            f"{slot.grid_in:>z9.2f}{slot.grid_out:>z10.2f}{slot.buy:>z9.3f}"
        )
    return "\n".join(lines)


def _percent(text: str) -> float:
    value = float(text)
    if not 0 <= value <= 100:
        raise argparse.ArgumentTypeError("use 0 to 100")
    return value


def _size(text: str) -> float:
    value = float(text)
    if not 0 <= value <= 10000:
        raise argparse.ArgumentTypeError("use 0 to 10000 kWh")
    return value


def main(argv: list[str] | None = None) -> int:
    """Run it."""
    parser = argparse.ArgumentParser(description="Plan again from a support report.")
    parser.add_argument("file", type=Path)
    parser.add_argument("--soc", type=_percent, help="battery level at the start, %%")
    parser.add_argument("--reserve", type=_percent, help="battery reserve, %%")
    parser.add_argument("--capacity", type=_size, help="battery size, kWh")
    parser.add_argument("--no-export", action="store_true", help="never sell")
    args = parser.parse_args(argv)
    replay = _core()
    try:
        saved = read(args.file, replay)
    except replay.ReplayError as err:
        print(f"Cannot read {args.file.name}: {err}", file=sys.stderr)
        return 2
    inputs = saved.inputs
    if args.soc is not None:
        inputs.soc = args.soc
    if args.reserve is not None:
        inputs.limits = replace(inputs.limits, reserve_soc=args.reserve)
    if args.capacity is not None:
        inputs.spec = replace(inputs.spec, capacity=args.capacity)
    if args.no_export:
        inputs.limits = replace(inputs.limits, allow_export=False)

    here = json.loads((HECS / "manifest.json").read_text(encoding="utf-8"))["version"]
    if saved.version != here:
        print(f"The file is from HECS {saved.version!a}. This copy is {here}.")
    for note in saved.notes:
        print(f"Left out: {note!a}")
    if saved.blind:
        print("The battery level was unknown, so this plan used a guessed level.")
    try:
        bookings, plan = inputs.run()
    except Exception as err:  # odd values from a file must not end in a traceback
        kind = type(err).__name__
        print(f"The planner cannot run with these values ({kind}).", file=sys.stderr)
        return 2
    print(table(inputs, plan))
    found = replay.difference(saved.result, replay.result(bookings, plan))
    if found is None:
        print("same")
        return 0
    print(f"different, first at {found!a}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
