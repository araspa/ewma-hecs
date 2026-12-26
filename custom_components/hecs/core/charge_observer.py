# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Required Notice: Copyright (c) 2026 the HECS author (https://github.com/araspa/ewma-hecs)
"""Observe one car's home charging. Nothing here changes a charging decision."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from math import ceil, nan
from typing import Any

from .ev import RESTART_WAIT_S
from .ewma import Ewma, saved_number
from .session import CHARGING_KW

_SOC_EDGES = (60, 80, 90, 95)
_MAX_BANDS = 64
_MAX_COUNT = 1_000_000
_MIN_KW = 0.3
_MAX_KW = 100.0
_MAX_AMPS = 128
_MAX_GAP_S = 90.0
_SHORT_RUN_S = 15 * 60
_REPEAT_S = 2 * 3600
_MAX_PAUSE_S = 3600
type _Band = tuple[int, int]


@dataclass
class _Window:
    """A stable stretch of measured power within one current and SOC band."""

    band: _Band
    start: float
    first_kw: float
    last_kw: float
    kw_seconds: float = 0.0


def _band(amps: float | None, soc: float | None) -> _Band | None:
    # Keep missing optional inputs separate. Never guess how many phases are active.
    current = saved_number(amps, nan) if amps is not None else 0.0
    level = saved_number(soc, nan) if soc is not None else 0.0
    if not 0 <= current <= _MAX_AMPS or not 0 <= level <= 100:
        return None
    soc_band = 1 + bisect_right(_SOC_EDGES, level) if soc is not None else 0
    return int(current + 0.5), soc_band


class ChargeObserver:
    """Learn sustained delivered kW and flag repeated short runs while stopped.

    The caller supplies fresh, home-only, measured power, including idle readings.
    Pass unknown state on loss of home evidence. Setpoints, inferred kW and
    away charging cannot establish how much the charger actually delivered.
    """

    def __init__(self) -> None:
        self._rates: dict[_Band, Ewma] = {}
        self._reset()

    def _reset(self) -> None:
        self._last: float | None = None
        self._window: _Window | None = None
        self._typical: float | None = None
        self._idle: float | None = None
        self._idle_confirmed = False
        self._started: float | None = None
        self._ran = False
        self._previous_stop: float | None = None
        self._streak = 0
        self._wait: int | None = None

    @property
    def typical_kw(self) -> float | None:
        """Measured mean for this band after three stable minutes, if consistent."""
        return self._typical

    @property
    def wait_s(self) -> int | None:
        """Suggested pause remaining at the last reading, for display only."""
        return self._wait

    def observe(
        self,
        now: float,
        *,
        charging: bool | None,
        plugged: bool | None,
        home_kw: float | None,
        soc: float | None,
        amps: float | None,
    ) -> None:
        """Accept one reading, breaking continuity on uncertainty or a clock jump."""
        now = saved_number(now, nan)
        kw = saved_number(home_kw, nan)
        band = _band(amps, soc)
        if (
            plugged is not True
            or not isinstance(charging, bool)
            or not 0 <= now <= 1e11
            or band is None
            or (
                charging
                and (not _MIN_KW <= kw <= _MAX_KW or (amps is not None and not band[0]))
            )
            or (not charging and (not 0 <= kw <= CHARGING_KW or band[0] != 0))
        ):
            self._reset()
            return

        if self._last is not None and not 0 < now - self._last <= _MAX_GAP_S:
            # A duplicate contributes no time. Contradictory readings at the
            # same instant must not leave advice visible during a new charge.
            window = self._window
            if now == self._last and (
                (not charging and window is None)
                or (
                    charging
                    and window is not None
                    and window.band == band
                    and window.last_kw == kw
                )
            ):
                return
            self._reset()
        if charging:
            self._learn(now, kw, band)
        else:
            self._window = None
        self._last = now
        self._cycles(now, charging)
        rate = self._rates.get(band)
        self._typical = None
        if (
            charging
            and rate is not None
            and rate.n >= 3
            and rate.value is not None
            and rate.std <= 0.2 * rate.value
            and abs(kw - rate.value) <= 0.2 * rate.value
        ):
            self._typical = rate.value

    def _learn(self, now: float, kw: float, band: _Band) -> None:
        # Time-weight power so rapid callbacks cannot outweigh a sustained reading.
        window = self._window
        if (
            self._last is not None
            and window is not None
            and window.band == band
            and abs(kw - window.first_kw) <= 0.15 * window.first_kw
        ):
            window.kw_seconds += (now - self._last) * (kw + window.last_kw) / 2
            window.last_kw = kw
            duration = now - window.start
            if duration < 60:
                return
            rate = self._rates.pop(band, None) or Ewma()
            rate.update(window.kw_seconds / duration)
            rate.n = min(rate.n, _MAX_COUNT)
            self._rates[band] = rate
            if len(self._rates) > _MAX_BANDS:
                del self._rates[next(iter(self._rates))]
        self._window = _Window(band, now, kw, kw)

    def _cycles(self, now: float, charging: bool) -> None:
        # A partial run at startup, or a single idle blip, is not a short cycle.
        self._wait = None
        if charging:
            if self._idle_confirmed:
                self._started = now
                self._ran = False
            elif self._idle is not None and not self._ran:
                # Do not join isolated draws across an unconfirmed idle interval.
                self._started = None
            if self._started is not None and now - self._started >= 60:
                self._ran = True
            self._idle = None
            self._idle_confirmed = False
            return
        if self._idle is None:
            self._idle = now
            return
        if now - self._idle < 30:
            return
        self._idle_confirmed = True
        if self._started is not None:
            elapsed = self._idle - self._started
            self._started = None
            if (
                self._previous_stop is None
                or self._idle - self._previous_stop > _REPEAT_S
                or elapsed > _SHORT_RUN_S
            ):
                self._streak = 0
            if self._ran and elapsed <= _SHORT_RUN_S:
                self._streak = min(4, self._streak + 1)
                self._previous_stop = self._idle
        if self._streak >= 2 and self._previous_stop == self._idle:
            pause = min(_MAX_PAUSE_S, RESTART_WAIT_S * 2 ** (self._streak - 1))
            remaining = ceil(pause - (now - self._idle))
            if remaining > 0:
                self._wait = remaining

    def dump(self) -> dict[str, Any]:
        """Persist only bounded aggregates. No timestamps, events or active advice."""
        return {
            "version": 1,
            "rates": [
                [amps, soc_band, rate.n, rate.value, rate.var]
                for (amps, soc_band), rate in self._rates.items()
            ],
        }

    def load(self, raw: Any) -> None:
        """Restore plausible rate bands and discard all transient state."""
        self._reset()
        self._rates.clear()
        if (
            not isinstance(raw, dict)
            or type(raw.get("version")) is not int
            or raw["version"] != 1
        ):
            return
        rows = raw.get("rates")
        if not isinstance(rows, list):
            return
        for row in rows[-_MAX_BANDS:]:
            if not isinstance(row, list) or len(row) != 5:
                continue
            amps, soc_band, count, mean, var = row
            mean = saved_number(mean, nan)
            var = saved_number(var, nan)
            if (
                type(amps) is int
                and 0 <= amps <= _MAX_AMPS
                and type(soc_band) is int
                and 0 <= soc_band <= len(_SOC_EDGES) + 1
                and type(count) is int
                and 1 <= count <= _MAX_COUNT
                and _MIN_KW <= mean <= _MAX_KW
                and 0 <= var <= _MAX_KW**2
            ):
                self._rates[amps, soc_band] = Ewma(value=mean, n=count, var=var)
