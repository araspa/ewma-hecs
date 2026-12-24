# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The way back to normal: a refused step, and an inverter that hangs."""

from __future__ import annotations

from dataclasses import replace

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import inverters
from custom_components.hecs.core.planner import SELF_USE
from custom_components.hecs.inverters import InverterError

from .test_inverters import ORDER, Wires

RELEASE = replace(ORDER, mode=SELF_USE)


# ----------------------------------------------------------------- lead-28


@pytest.mark.parametrize("away", [False, True], ids=["refused", "not there"])
async def test_lead_28_a_failed_mode_is_not_followed_by_the_button(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, away: bool
) -> None:
    """The SolaX button sends the mode that is set, so after a failed step it stays off."""
    monkeypatch.setattr(inverters, "WAIT_AVAILABLE_S", 1)
    wires = Wires(hass)
    inverter = wires.build("solax")
    options = hass.states.get("select.mode")
    assert options is not None
    # The inverter is under a forced charge. The mode cannot be set back to Disabled.
    state = "unavailable" if away else "Enabled Battery Control"
    hass.states.async_set("select.mode", state, options.attributes)
    wires.failing.add("select.mode")
    with pytest.raises(InverterError):
        await inverter.send(RELEASE)
    assert wires.heard == []
    # Control: the next try works, and then the button sends Disabled.
    wires.failing.clear()
    hass.states.async_set("select.mode", "Enabled Battery Control", options.attributes)
    await inverter.send(RELEASE)
    assert wires.heard == [("select.mode", "Disabled"), ("button.trigger", None)]
