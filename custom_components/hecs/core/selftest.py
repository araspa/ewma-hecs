# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Battery self-test: prove that the battery follows orders before HECS steers it.

The owner presses one button. HECS asks the battery to hold, then to charge a
little, then to sell a little, each for a short time, and checks on the meters
that it really did. Whatever happens, the battery is put back to normal at the
end, also when the test is stopped or a restart cuts it short.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite
from typing import Any

from .ewma import clamp, saved_number
from .planner import CHARGE, EXPORT, HOLD, SELF_USE

PASSED = "passed"
FAILED = "failed"
UNCLEAR = "unclear"
SKIPPED = "skipped"
RESULTS = (PASSED, FAILED, UNCLEAR, SKIPPED)

# Always run in this order: holding asks least of the battery, selling the most.
STEPS = (HOLD, CHARGE, EXPORT)

REST_S = 30.0  # long enough for two or three readings at rest
STEP_S = 120.0  # an inverter can take a minute to answer; two is plenty
PROVEN_S = 20.0  # two readings in a row, so one lucky reading cannot pass a step
LATE_S = 30.0  # a tick later than this means the coordinator stalled, not jitter
MIN_ASK_S = 90.0  # an ask always gets this long, even when its rest ran late
MIN_KW = 0.3  # the least that shows clearly on a battery meter
MAX_KW = 1.0  # small enough that a test costs next to nothing
HOLD_OUT_KW = 0.2  # a held battery still shows meter noise and its own standby use
HOLD_BASE_KW = 0.4  # with less going out at rest, holding back cannot be seen
CHARGE_BASE_KW = 0.2  # with more coming in at rest, the sun is doing the charging
SHARE = 0.5  # half the asked power is a clear answer: the house may take the rest
FULL_MARGIN = 2.0  # this close to full there is no room to charge for two minutes
LOW_MARGIN = 5.0  # selling for two minutes must stay well clear of the reserve

REST = "rest"
ASK = "ask"

FINISHED = "Test finished: the battery is back to normal"
STOPPED = "Test stopped: the battery is back to normal"
RESTARTED = "A restart stopped the test: the battery is back to normal"
_RELEASES = (FINISHED, STOPPED, RESTARTED)

NO_READING = "The battery meter gave no reading during the test."
HOLD_SUN = (
    "The sun was running the house, so there was nothing to hold back. "
    "Try again after dark."
)
CHARGE_SUN = "The sun was already charging the battery. Try again after dark."
FULL = "The battery is full, so charging could not be tested."
LOW = "The battery is too low to test selling."
CANCELLED = "The test was stopped."
RESTART_NOTE = "A restart stopped the test."
_SUN = (HOLD_SUN, CHARGE_SUN)

_NAMES = {HOLD: "hold", CHARGE: "charge", EXPORT: "selling"}
_VERBS = {HOLD: "hold", CHARGE: "charge", EXPORT: "sell"}


@dataclass(frozen=True)
class Reading:
    """What the meters say now. Power in kW, level in percent; None is unknown."""

    battery_in: float | None
    battery_out: float | None
    soc: float | None


@dataclass(frozen=True)
class Order:
    """What to send to the inverter now."""

    mode: str
    kw: float
    reason: str


@dataclass(frozen=True)
class StepResult:
    """How one step of the test went."""

    mode: str
    result: str
    note: str


def _kw(value: float) -> str:
    return f"{value:.1f} kW"


def _join(words: Sequence[str], last: str = "and") -> str:
    if len(words) < 2:
        return "".join(words)
    return f"{', '.join(words[:-1])} {last} {words[-1]}"


class SelfTest:
    """Runs the battery test one tick at a time and remembers how it went."""

    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self._steps: list[str] = []
        self._index = 0
        self._phase: str | None = None
        self._closing: str | None = None
        self._results: list[StepResult] = []
        self._finished_at: float | None = None
        self._reserve = 0.0
        self._max = 100.0
        self._test_kw = MAX_KW
        self._soc = 50.0  # replaced by the known level when a test starts
        self._rest_until = 0.0
        self._due = 0.0
        self._sum_in = 0.0
        self._sum_out = 0.0
        self._count = 0
        self._base_out = 0.0
        self._best: float | None = None
        self._run_since: float | None = None
        self._run_worst = 0.0

    def start(
        self,
        ts: float,
        modes: Sequence[str],
        reading: Reading,
        *,
        reserve_soc: float,
        max_soc: float,
        test_kw: float = 1.0,
    ) -> str | None:
        """Begin a test. Returns a plain sentence saying why not, or None."""
        steps = [mode for mode in STEPS if mode in modes]
        if self.active:
            return "A test is already running."
        if not steps:
            return "The inverter cannot be asked to hold, charge or sell, so there is nothing to test."
        if reading.soc is None:
            return "The battery level is unknown, so the test cannot start."
        if reading.battery_in is None or reading.battery_out is None:
            return "The battery power is unknown, so the test cannot start."
        if not (isfinite(reserve_soc) and isfinite(max_soc) and reserve_soc < max_soc):
            return "The battery limits are not set, so the test cannot start."
        self._steps, self._index, self._results = steps, 0, []
        self._finished_at, self._closing = None, None
        self._reserve, self._max, self._soc = reserve_soc, max_soc, reading.soc
        self._test_kw = clamp(test_kw, MIN_KW, MAX_KW) if isfinite(test_kw) else MIN_KW
        self._begin(ts)
        return None

    def tick(self, ts: float, reading: Reading) -> Order | None:
        """Feed the latest reading. Returns the order to send now, or None."""
        if reading.soc is not None:
            self._soc = reading.soc
        if self._phase == REST:
            self._rest(ts, reading)
        elif self._phase == ASK:
            self._ask(ts, reading)
        return self._order(ts)

    def cancel(self, ts: float) -> None:
        """Stop the test. The next tick puts the battery back to normal."""
        if self._phase is None:
            return
        self._record(UNCLEAR, CANCELLED)
        self._phase, self._closing, self._finished_at = None, STOPPED, ts

    @property
    def active(self) -> bool:
        """True while a test runs or the order to end it is still to be sent."""
        return self._phase is not None or self._closing is not None

    @property
    def results(self) -> list[StepResult]:
        """The steps finished so far, in the order they ran."""
        return list(self._results)

    @property
    def passed(self) -> bool | None:
        """True or False once a test is over; None while running or not judged."""
        if self._phase is not None:
            return None
        found = {step.result for step in self._results}
        if FAILED in found:
            return False
        # A partial run can show useful readings, but must never authorise a
        # pending trial after a stop, a meter failure or a restart.
        if any(s.note in (CANCELLED, RESTART_NOTE) for s in self._results):
            return None
        return True if PASSED in found else None

    @property
    def finished_at(self) -> float | None:
        """When the last test ended, or None."""
        return self._finished_at

    @property
    def summary(self) -> str:
        """One plain sentence for the dashboard."""
        if self._phase is not None:
            return f"Testing: step {self._index + 1} of {len(self._steps)}"
        if not self._results:
            return "Not tested yet"
        verdict = self.passed
        if verdict is False:
            failed = [_VERBS[s.mode] for s in self._results if s.result == FAILED]
            return f"Failed: the battery did not {_join(failed, 'or')} when asked."
        if verdict:
            worked = [_NAMES[s.mode] for s in self._results if s.result == PASSED]
            others = [_NAMES[s.mode] for s in self._results if s.result != PASSED]
            text = f"Passed: {_join(worked)} worked."
            if others:
                rest = _join(others)
                text += f" {rest[0].upper()}{rest[1:]} could not be judged."
            return text
        if self._results[-1].note in (CANCELLED, RESTART_NOTE):
            return self._results[-1].note
        if any(s.note in _SUN for s in self._results):
            return "Could not be judged. Try again after dark."
        return "Could not be judged."

    # The steps, in time order.

    def _begin(self, anchor: float) -> None:
        """Start the next step that can run, or end the test."""
        while self._index < len(self._steps):
            note = self._skip(self._steps[self._index])
            if note is None:
                self._phase = REST
                self._rest_until = anchor + REST_S
                self._due = anchor + REST_S + STEP_S
                self._sum_in = self._sum_out = 0.0
                self._count = 0
                return
            self._record(SKIPPED, note)
            self._index += 1
        self._phase, self._closing = None, FINISHED

    def _skip(self, mode: str) -> str | None:
        soc = self._soc
        if mode == CHARGE and soc >= self._max - FULL_MARGIN:
            return FULL
        if mode == EXPORT and soc <= self._reserve + LOW_MARGIN:
            return LOW
        return None

    def _rest(self, ts: float, reading: Reading) -> None:
        if reading.battery_in is not None and reading.battery_out is not None:
            self._sum_in += reading.battery_in
            self._sum_out += reading.battery_out
            self._count += 1
        if ts < self._rest_until:
            return
        if self._count == 0:
            self._next(ts, UNCLEAR, NO_READING)
            return
        base_in = self._sum_in / self._count
        self._base_out = self._sum_out / self._count
        mode = self._steps[self._index]
        if mode == HOLD and self._base_out < HOLD_BASE_KW:
            self._next(ts, UNCLEAR, HOLD_SUN)
            return
        if mode == CHARGE and base_in >= CHARGE_BASE_KW:
            self._next(ts, UNCLEAR, CHARGE_SUN)
            return
        self._phase = ASK
        self._due = max(self._due, ts + MIN_ASK_S)
        self._best = self._run_since = None

    def _ask(self, ts: float, reading: Reading) -> None:
        mode = self._steps[self._index]
        value = reading.battery_in if mode == CHARGE else reading.battery_out
        if value is not None:
            pick = min if mode == HOLD else max
            self._best = value if self._best is None else pick(self._best, value)
        if value is not None and self._proves(mode, value):
            if self._run_since is None:
                self._run_since, self._run_worst = ts, value
            pick = max if mode == HOLD else min
            self._run_worst = pick(self._run_worst, value)
            if ts - self._run_since >= PROVEN_S:
                self._next(ts, PASSED, self._pass_note(mode))
                return
        else:
            self._run_since = None
        stop = self._limit(mode, reading.soc)
        if stop is not None:
            self._next(ts, UNCLEAR, stop)
        elif ts >= self._due:
            if self._run_since is not None:
                # It answered late. The step now ends once it is proven, or as soon as
                # the battery stops. The next step then gets its whole rest.
                self._due = float("-inf")
            elif self._best is None:
                self._next(ts, UNCLEAR, NO_READING)
            else:
                self._next(ts, FAILED, self._fail_note(mode, self._best))

    def _proves(self, mode: str, value: float) -> bool:
        if mode == HOLD:
            return value <= HOLD_OUT_KW
        if mode == CHARGE:
            return value >= max(MIN_KW, SHARE * self._test_kw)
        return value >= self._base_out + SHARE * self._test_kw and value >= MIN_KW

    def _limit(self, mode: str, soc: float | None) -> str | None:
        """A level that ends the step at once, before the battery goes too far."""
        if soc is None:
            return None
        if mode == CHARGE and soc >= self._max:
            return f"The battery reached {self._max:.0f}%, so charging was stopped before it could be judged."
        if mode == EXPORT and soc <= self._reserve:
            return f"The battery fell to {self._reserve:.0f}%, so selling was stopped before it could be judged."
        return None

    def _pass_note(self, mode: str) -> str:
        seen, asked = _kw(self._run_worst), _kw(self._test_kw)
        if mode == HOLD:
            return f"The battery held back when asked: it gave {seen}, down from {_kw(self._base_out)}."
        if mode == CHARGE:
            return f"The battery charged at {seen} when asked for {asked}."
        return f"The battery gave {seen} when asked to sell at {asked}, up from {_kw(self._base_out)}."

    def _fail_note(self, mode: str, best: float) -> str:
        asked = _kw(self._test_kw)
        end = "."
        if self._proves(mode, best):  # the figure alone would read like a pass
            end = ", but not for long enough to be sure."
        if mode == HOLD:
            return f"Asked the battery to hold; the least it gave was {_kw(best)}{end}"
        if mode == CHARGE:
            return f"Asked the battery to charge at {asked}; the most it took was {_kw(best)}{end}"
        return f"Asked the battery to sell at {asked}; the most it gave was {_kw(best)}, against {_kw(self._base_out)} before{end}"

    def _next(self, ts: float, result: str, note: str) -> None:
        """Close this step and begin the next one."""
        self._record(result, note)
        self._index += 1
        # A tick a little late keeps the schedule, so the test never runs long. After
        # a stall, the next step gets its full time instead of a rushed one.
        late = ts - self._due
        self._begin(self._due if 0 <= late <= LATE_S else ts)

    def _record(self, result: str, note: str) -> None:
        self._results.append(StepResult(self._steps[self._index], result, note))

    def _order(self, ts: float) -> Order | None:
        if self._closing is not None:
            reason, self._closing = self._closing, None
            if self._finished_at is None:
                self._finished_at = ts
            return Order(SELF_USE, 0.0, reason)
        if self._phase == REST:
            step = f"step {self._index + 1} of {len(self._steps)}"
            return Order(
                SELF_USE, 0.0, f"Testing: watching the battery at rest before {step}"
            )
        if self._phase == ASK:
            mode = self._steps[self._index]
            if mode == HOLD:
                return Order(HOLD, 0.0, "Testing: asking the battery to hold")
            kw = self._test_kw
            return Order(
                mode, kw, f"Testing: asking the battery to {_VERBS[mode]} at {_kw(kw)}"
            )
        return None

    # Restarts.

    def dump(self) -> dict[str, Any]:
        """What a restart needs: the results, and whether a test was cut short."""
        running = self._phase is not None
        return {
            "running": running,
            "step": self._steps[self._index] if running else None,
            "closing": self._closing,
            "finished_at": self._finished_at,
            "results": [
                {"mode": s.mode, "result": s.result, "note": s.note}
                for s in self._results
            ],
        }

    def load(self, data: Any) -> None:
        """Restore. A test that was running does not carry on: it is ended safely."""
        if not isinstance(data, dict):
            return
        self._reset()
        raw = data.get("results")
        for item in raw if isinstance(raw, list) else []:
            step = _saved_step(item)
            if step is not None:
                self._results.append(step)
        finished = saved_number(data.get("finished_at"), float("nan"))
        self._finished_at = finished if isfinite(finished) else None
        if data.get("running"):
            step = data.get("step")
            if step in STEPS:
                self._results.append(StepResult(step, UNCLEAR, RESTART_NOTE))
            self._closing, self._finished_at = RESTARTED, None
        elif data.get("closing") in _RELEASES:
            self._closing = data["closing"]


def _saved_step(item: Any) -> StepResult | None:
    if not isinstance(item, dict):
        return None
    mode, result, note = item.get("mode"), item.get("result"), item.get("note")
    if mode not in STEPS or result not in RESULTS or not isinstance(note, str):
        return None
    return StepResult(mode, result, note)
