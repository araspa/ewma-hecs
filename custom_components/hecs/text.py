# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Small helpers for numbers in sentences."""

from __future__ import annotations

from datetime import datetime

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

_SYMBOLS = {"AUD": "$", "USD": "$", "NZD": "$", "CAD": "$", "GBP": "£", "EUR": "€"}


def money(hass: HomeAssistant, amount: float) -> str:
    """Money the way people write it."""
    code = hass.config.currency
    sign = "-" if round(amount, 2) < 0 else ""
    if symbol := _SYMBOLS.get(code):
        return f"{sign}{symbol}{abs(amount):.2f}"
    return f"{sign}{abs(amount):.2f} {code}"


def clock(when: datetime) -> str:
    """Local time of day."""
    return dt_util.as_local(when).strftime("%H:%M")
