# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A solar forecast, offered the same way Solcast and Forecast.Solar offer theirs."""

from __future__ import annotations

from datetime import timedelta
from random import Random

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util


async def async_get_solar_forecast(
    hass: HomeAssistant, config_entry_id: str
) -> dict[str, dict[str, float | int]] | None:
    """Expected Wh per hour for today and two more days, a little wrong."""
    entry = hass.config_entries.async_get_entry(config_entry_id)
    if entry is None:
        return None
    model = entry.runtime_data.model
    sunny = 0 if model.latitude < 0 else 180
    start = dt_util.start_of_local_day()
    table: dict[str, float | int] = {}
    for hour in range(72):
        when = dt_util.as_local(dt_util.as_utc(start) + timedelta(hours=hour))
        middle = when + timedelta(minutes=30)
        kw = model.panels(middle, sunny, 5.0) + model.panels(middle, 270, 5.0)
        wrong = Random(when.toordinal() * 13).uniform(0.9, 1.1)
        table[when.isoformat()] = round(kw * wrong * 1000)
    return {"wh_hours": table}
