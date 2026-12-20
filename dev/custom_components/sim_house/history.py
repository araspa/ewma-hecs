# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Writes a believable past, so that HECS has something to learn from on day one."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .model import House, habits
from .sensor import KINDS, SENSORS

STEP_S = 300


def replay(now: House, start: datetime, hours: int) -> dict[str, list[tuple[Any, ...]]]:
    """Hourly (start, mean, min, max) for every sensor."""
    house = House(now.latitude, now.longitude)
    table: dict[str, list[tuple[Any, ...]]] = {row[0]: [] for row in SENSORS}
    for hour in range(hours):
        begin = start + timedelta(hours=hour)
        samples: dict[str, list[float]] = {key: [] for key in table}
        for piece in range(3600 // STEP_S):
            when = dt_util.as_local(begin + timedelta(seconds=piece * STEP_S))
            habits(house, when, STEP_S)
            house.step(when, STEP_S)
            for key, _, _, kind, read in SENSORS:
                samples[key].append(read(house) * (1000 if kind == "power" else 1))
        for key, values in samples.items():
            row = (begin, sum(values) / len(values), min(values), max(values))
            table[key].append(row)
    return table


async def async_seed(hass: HomeAssistant, model: House, days: int) -> None:
    """Put the past into the recorder's long-term statistics."""
    end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(days=days)
    past = await hass.async_add_executor_job(replay, model, start, days * 24)
    for key, name, _, kind, _ in SENSORS:
        unit = KINDS[kind][1]
        metadata = StatisticMetaData(
            mean_type=StatisticMeanType.ARITHMETIC,
            has_sum=False,
            name=name,
            source="recorder",
            statistic_id=f"sensor.sim_{key}",
            unit_class={"W": "power", "°C": "temperature"}.get(unit),
            unit_of_measurement=unit,
        )
        async_import_statistics(
            hass,
            metadata,
            [StatisticData(start=a, mean=m, min=b, max=c) for a, m, b, c in past[key]],
        )
