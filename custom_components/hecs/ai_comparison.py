# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Compare frozen forecasts. Only the local planner ever picks an action."""

from __future__ import annotations

from datetime import date, timedelta
from functools import partial
from math import isfinite
from statistics import median
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import CONF_AI_VOTE
from .core import forecast_trial
from .core.opinion import MIN_DAYS
from .second_opinion import supports_day, task_ready

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator

WINDOW = 30


def model_id(hub: HecsCoordinator) -> str:
    """Identify a model change visible in HA without persisting provider settings."""
    if not hub.ai_entity:
        return ""
    row = er.async_get(hub.hass).async_get(hub.ai_entity)
    if not row or not row.config_entry_id:
        return ""
    entry = hub.hass.config_entries.async_get_entry(row.config_entry_id)
    if not entry:
        return ""
    sub = (
        entry.subentries.get(row.config_subentry_id) if row.config_subentry_id else None
    )
    data = sub.data if sub else entry.options
    model = data.get("chat_model") or data.get("model") or "default"
    return f"{row.config_entry_id}/{row.config_subentry_id}/{str(model)[:120]}"


def _number(value: Any) -> bool:
    return type(value) in (float, int) and abs(value) < 1e9 and isfinite(value)


class Comparison:
    """Keep local evidence per forecast, including failed scheduled call fees."""

    def __init__(self, hub: HecsCoordinator) -> None:
        self.hub = hub
        self.source = model_id(hub)
        self.results: dict[str, dict[str, float]] = {}
        self.pending: dict[str, dict[str, Any]] = {}
        # Requests made before this comparison began are not in its fees.
        self.earlier: dict[str, str] = hub.ai_usage.latest()
        self.restored = False

    def dump(self) -> dict[str, Any]:
        """Serialise recent paired evidence and pending forecast inputs."""
        return {
            "model": self.source,
            "results": self.results,
            "pending": self.pending,
            "earlier": self.earlier,
        }

    def restore(self, data: Any) -> bool:
        """Reject unrelated, non-finite, future and malformed evidence."""
        if not isinstance(data, dict) or data.get("model") != self.source:
            return False
        now = dt_util.now().date()
        self.restored = True
        # A file from before this was saved charges every fee, as it did then.
        earlier = data.get("earlier")
        self.earlier = {
            job: day
            for job, day in (earlier if isinstance(earlier, dict) else {}).items()
            if isinstance(day, str) and day <= now.isoformat()
        }
        for key, target in (("results", self.results), ("pending", self.pending)):
            raw = data.get(key)
            if not isinstance(raw, dict):
                continue
            for day, item in raw.items():
                if not isinstance(day, str) or not isinstance(item, dict):
                    continue
                try:
                    d = date.fromisoformat(day)
                except ValueError:
                    continue
                age = (now - d).days
                if d.isoformat() != day or age < -1 or age > WINDOW:
                    continue
                if key == "pending":
                    if age <= 1:
                        target[day] = item
                elif age >= 1:
                    fields = {
                        "pv",
                        "base",
                        "ai_pv",
                        "ai_base",
                        "actual_pv",
                        "actual_base",
                    }
                    costs = {"local_cost", "ai_cost", "saved"}
                    if not fields <= item.keys() or not all(
                        _number(item[k]) and item[k] >= 0 for k in fields
                    ):
                        continue
                    if any(not _number(item[k]) for k in costs & item.keys()):
                        continue
                    row = {k: item[k] for k in fields}
                    if (
                        costs <= item.keys()
                        and abs(item["saved"] - (item["local_cost"] - item["ai_cost"]))
                        < 1e-7
                    ):
                        row.update({k: item[k] for k in costs})
                    target[day] = row
        return True

    def capture(self, day: str) -> None:
        """Freeze the original local plan before a provider can answer."""
        hub = self.hub
        if self.source != model_id(hub):
            hub.reset_ai_evidence()
            hub.comparison.capture(day)
            return
        # Model changes never transfer scores or reset the usage ledger.
        self.pending = {
            k: v
            for k, v in self.pending.items()
            if k >= dt_util.now().date().isoformat()
        }
        if (
            not hub.has_battery
            or hub.tariff.live
            or hub.tariff.dynamic_import
            or hub.tariff.dynamic_export
            or hub.tariff.events
            or hub.foresight.demand is not None
            or hub._planned_blind
            or "price" in hub.data.problems
            or not hub.slots
            or not hub.data.plan.slots
        ):
            return
        start = dt_util.start_of_local_day(date.fromisoformat(day))
        prev = next(
            (
                s
                for s in hub.data.plan.slots
                if abs(s.start.timestamp() + s.hours * 3600 - start.timestamp()) < 1
            ),
            None,
        )
        if prev is None:
            return
        frozen = forecast_trial.capture(
            hub.slots,
            start,
            hub.foresight.spec(hub.battery_spec()),
            hub.foresight.limits(hub.limits(), dt_util.now().timestamp()),
            prev.soc,
        )
        if frozen is not None:
            self.pending[day] = frozen

    def record(self, day: str, pair: dict[str, float], pv: float, used: float) -> None:
        """No provider calls. Record errors immediately and price in a worker."""
        hub = self.hub
        if model_id(hub) != self.source:
            hub.reset_ai_evidence()
            return
        if not all(_number(x) for x in (*pair.values(), pv, used)):
            return
        start = dt_util.start_of_local_day(date.fromisoformat(day))
        end = dt_util.start_of_local_day(start.date() + timedelta(days=1))
        rows = list(hub.ledger.between(start.timestamp(), end.timestamp()))
        point = {
            "pv": abs(pair["own_solar"] - pv),
            "base": abs(pair["own_load"] - used),
            "ai_pv": abs(pair["solar"] - pv),
            "ai_base": abs(pair["load"] - used),
            "actual_pv": pv,
            "actual_base": used,
        }
        cutoff = (dt_util.now().date() - timedelta(days=WINDOW)).isoformat()
        self.results = {k: v for k, v in self.results.items() if k >= cutoff}
        self.results[day] = point
        snap = self.pending.pop(day, None)
        hub.save_soon()
        if (
            snap is None
            or hub.tariff.live
            or hub.tariff.dynamic_import
            or hub.tariff.dynamic_export
            or hub.foresight.demand is not None
            or "price" in hub.data.problems
        ):
            return
        stops = hub.foresight.selling_stops(dt_util.now().timestamp())
        evaluate = partial(forecast_trial.evaluate, sales_stop=stops)

        async def price() -> None:
            try:
                result = await hub.hass.async_add_executor_job(
                    evaluate, snap, pair["solar"], pair["load"], rows
                )
            except (ArithmeticError, ValueError, TypeError, KeyError, IndexError):
                return
            if (
                result is None
                or hub.comparison is not self
                or hub._closing
                or self.results.get(day) is not point
            ):
                return
            if all(
                _number(v) for v in (result.local_cost, result.ai_cost, result.saved)
            ):
                point.update(
                    local_cost=result.local_cost,
                    ai_cost=result.ai_cost,
                    saved=result.saved,
                )
                hub.save_soon()
                hub.async_update_listeners()

        hub.config_entry.async_create_background_task(
            hub.hass, price(), "hecs_ai_replay"
        )

    def _recent(self) -> list[dict[str, float]]:
        now = dt_util.now().date()
        cutoff = (now - timedelta(days=WINDOW)).isoformat()
        return [
            v for k, v in sorted(self.results.items()) if cutoff <= k < now.isoformat()
        ]

    def outcome(self) -> tuple[int, float | None, float | None]:
        """Return priced days, estimated gross saving and net where known."""
        points = [r["saved"] for r in self._recent() if "saved" in r]
        if not points:
            return 0, None, None
        gross = sum(points)
        # Charge all scheduled calls over the same window, including failed calls.
        fees = self.hub.ai_usage.comparison_cost(
            dt_util.now().date(), WINDOW, self.earlier
        )
        return len(points), gross, None if fees is None else gross - fees

    def channels(self) -> tuple[bool, bool]:
        """A better combined score must not hide a worse component."""
        rows = self._recent()
        if len(rows) < MIN_DAYS:
            return False, False
        sun = sum(r["pv"] - r["ai_pv"] for r in rows)
        load = sum(r["base"] - r["ai_base"] for r in rows)
        return sun > 0, load > 0

    def trend(self) -> str | None:
        """Compare observed base load with recent matching weekdays only."""
        cutoff = dt_util.now().date()
        for back in (1, 2):
            last = cutoff - timedelta(days=back)
            point = self.results.get(last.isoformat())
            if point is None:
                continue
            earlier = [
                self.results[(last - timedelta(days=n)).isoformat()]["actual_base"]
                for n in (7, 14, 21)
                if (last - timedelta(days=n)).isoformat() in self.results
            ]
            if len(earlier) < 3:
                return None
            usual = median(earlier)
            diff = point["actual_base"] - usual
            if abs(diff) >= max(2.0, 0.25 * usual):
                direction = "higher" if diff > 0 else "lower"
                return (
                    f"On {last.isoformat()}, base demand was {abs(diff):.1f} kWh "
                    f"{direction} than the median of the previous three matching weekdays. "
                    "Check the meter and changes in routine before adjusting targets."
                )
            return None
        return None

    def suspension(self) -> str | None:
        """Withhold adjustments after an adverse replay or model change."""
        if self.hub.ai_entity and self.source != model_id(self.hub):
            return "The AI model changed. Start a fresh comparison."
        today = dt_util.now().date()
        day = (
            today
            if self.hub.ai.get("day") == today.isoformat()
            else today + timedelta(days=1)
        )
        if not supports_day(day):
            return "The hourly meter history does not align with local midnight."
        if len(self._recent()) < MIN_DAYS:
            return "Forecast adjustments need ten paired days in the last 30 days."
        days, gross, net = self.outcome()
        if (
            days >= MIN_DAYS
            and gross is not None
            and (gross if net is None else net) <= 0
        ):
            return "The replay showed no cost improvement."
        return None

    def status(self) -> dict[str, Any]:
        """Provide the same comparison to dashboards and sensor users."""
        hub = self.hub
        usage = hub.ai_usage.status(dt_util.now().date(), hub.options)
        if hub.ai_entity and not task_ready(hub.hass, hub.ai_entity):
            usage["blocked_reason"] = usage["blocked_reason"] or (
                "The chosen AI task cannot be used now. Check it in Home Assistant "
                "or choose another one."
            )
        days, gross, net = self.outcome()
        rows = self._recent()

        def mean(k: str) -> float | None:
            return round(sum(r[k] for r in rows) / len(rows), 3) if rows else None

        def reduction(key: str) -> float | None:
            # Compare paired totals before rounding. An exact local prediction
            # has no percentage denominator, even if both were perfect.
            local = sum(r[key] for r in rows)
            other = sum(r[f"ai_{key}"] for r in rows)
            if local <= 0:
                return None
            percent = (local - other) / local * 100
            # A difference that rounds to zero must not keep a minus sign.
            return round(percent, 1) + 0.0 if isfinite(percent) else None

        advice = ""
        if len(rows) >= MIN_DAYS:
            pv = sum(r["pv"] - r["ai_pv"] for r in rows)
            base = sum(r["base"] - r["ai_base"] for r in rows)
            if pv <= 0 and base <= 0:
                advice = "Local forecasts were as close or closer for both readings."
            elif pv * base < 0:
                advice = (
                    "One forecast got worse. Check solar and house errors separately."
                )
            elif net is None:
                advice = (
                    "Check replay coverage and provider charges before judging savings."
                )
            else:
                advice = "Keep comparing. Check the tariff and battery assumptions before making a change."
        return {
            "comparison_mode": "Forecast adjustment allowed"
            if hub.options.get(CONF_AI_VOTE) is True
            else "Compare only",
            "forecast_hold": self.suspension(),
            "comparison_days": len(rows),
            "solar_error_change_pct": reduction("pv"),
            "load_error_change_pct": reduction("base"),
            "demand_pattern": self.trend(),
            "local_solar_preferred": not self.channels()[0],
            "local_demand_preferred": not self.channels()[1],
            "cost_days": days,
            "local_solar_mae_kwh": mean("pv"),
            "ai_solar_mae_kwh": mean("ai_pv"),
            "local_load_mae_kwh": mean("base"),
            "ai_load_mae_kwh": mean("ai_base"),
            "gross_modelled_saving": None if gross is None else round(gross, 4) + 0.0,
            "estimated_net_saving": None if net is None else round(net, 4) + 0.0,
            "comparison_advice": advice,
            "usage": usage,
        }
