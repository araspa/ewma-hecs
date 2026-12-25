# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS leaves behind when it goes, and one wording for one problem."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.hecs.guard import UNTESTED
from custom_components.hecs.inverters import InverterError

from .common import FLAT, FRONIUS, House
from .insight_helpers import notes

# ------------------------------------------------------------------- lead-92


async def test_lead_92_health_tells_one_problem_in_one_way(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An inverter that stays away for 40 minutes is one line, also in the note."""
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()

    async def away(*_args: Any) -> None:
        raise InverterError("The inverter is away")

    monkeypatch.setattr(house.hub.inverter, "send", away)
    await house.call("hecs.charge_battery", target=95, power=3, hours=10)
    line = "The inverter did not take the order: The inverter is away"
    # Nobody pressed the battery test here. That is a second, separate line.
    both = {line, UNTESTED}
    for _ in range(80):
        await house.tick()
        assert set(house.state("sensor", "health").split("; ")) == both
    told = notes(house.hass)["hecs_health"]
    assert {text.removeprefix("- ") for text in told.splitlines()} == both
    assert house.sent() == []
