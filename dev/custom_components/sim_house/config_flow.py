# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Nothing to ask."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .house import DOMAIN


class SimFlow(ConfigFlow, domain=DOMAIN):
    """Adds the house."""

    async def async_step_user(
        self, _user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Done."""
        return self.async_create_entry(title="Simulated house", data={})
