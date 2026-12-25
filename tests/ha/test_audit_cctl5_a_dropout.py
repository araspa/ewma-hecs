# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A mode entity that drops out after the release, next to a real choice."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant, ServiceCall

from custom_components.hecs import coordinator

from .common import CHARGING, HOLDING, MODE, NORMAL, House
from .test_audit_coord_life import charging, stop
from .test_audit_ctl_a import charging_then_off, options


def show(house: House, *modes: str) -> None:
    """The mode entity shows these one after the other, five seconds apart."""
    for mode in modes:
        house.freezer.tick(5)
        attributes = {"options": [NORMAL, CHARGING, HOLDING]}
        house.hass.states.async_set(MODE, mode, attributes)


@pytest.mark.parametrize("away", ["unavailable", "unknown"])
async def test_lead_190_a_drop_out_is_not_somebody_elses_order(
    hass: HomeAssistant, house: House, away: str
) -> None:
    """The old mode that comes back after a drop-out is still the charge of HECS.

    The inverter took the order back to normal and did nothing. Its mode was away for
    five seconds and came back as it was, so HECS asks again and the charge ends.
    """
    await charging_then_off(hass, house, lost=1)
    assert options(house) == [CHARGING, NORMAL]
    show(house, away, CHARGING)
    await house.minutes(5)
    assert options(house) == [CHARGING, NORMAL, NORMAL]
    assert house.mode == NORMAL


async def test_lead_190_a_drop_out_during_the_order_is_not_a_choice_either(
    hass: HomeAssistant, house: House
) -> None:
    """The mode drops out as the release comes in, and is back five seconds later."""
    await charging(house)

    async def drop_out(call: ServiceCall) -> None:
        """The first order takes the connection down. The next ones work."""
        first = options(house).count(NORMAL) == 1
        show(house, "unavailable" if first else call.data["option"])

    hass.services.async_register("input_select", "select_option", drop_out)
    await house.control(on=False)
    assert options(house) == [CHARGING, NORMAL]
    show(house, CHARGING)
    await house.minutes(5)
    assert options(house) == [CHARGING, NORMAL, NORMAL]
    assert house.mode == NORMAL


@pytest.mark.parametrize(
    "shown",
    [
        pytest.param(("unavailable", HOLDING), id="another_mode_after_a_drop_out"),
        pytest.param(("unavailable", CHARGING, HOLDING), id="another_mode_later"),
        pytest.param((NORMAL, "unavailable", CHARGING), id="normal_before_it"),
        pytest.param((NORMAL, CHARGING), id="a_late_reading_then_the_same_mode"),
    ],
)
async def test_lead_190_control_a_real_choice_is_left_alone(
    hass: HomeAssistant, house: House, shown: tuple[str, ...]
) -> None:
    """A mode that really changed after the release is somebody else's choice.

    All of it happens between two updates of HECS, while the battery keeps charging.
    """
    await charging_then_off(hass, house, lost=1000)
    before = house.written()
    show(house, *shown)
    house.battery = 3.0
    await house.minutes(5)
    assert house.written() == before
    assert house.mode == shown[-1]


async def test_lead_190_the_owners_choice_stays_theirs_through_a_drop_out(
    hass: HomeAssistant, house: House
) -> None:
    """The mode is away for two minutes after the owner chose it. HECS sends nothing."""
    await charging_then_off(hass, house, lost=0)
    house.freezer.tick(10)
    await house.call("input_select.select_option", MODE, option=CHARGING)
    before = house.written()
    show(house, "unavailable")
    house.battery = 3.0
    await house.minutes(2)
    show(house, CHARGING)
    await house.minutes(3)
    assert house.written() == before
    assert house.mode == CHARGING


async def test_lead_190_a_drop_out_before_the_stop_keeps_the_release_owed(
    hass: HomeAssistant, house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HECS stops right after the drop-out, and still ends its own charge."""
    monkeypatch.setattr(coordinator, "RELEASE_PAUSE_S", 0)
    await charging_then_off(hass, house, lost=1)
    show(house, "unavailable", CHARGING)
    await stop(house)
    assert options(house) == [CHARGING, NORMAL, NORMAL]
    assert house.mode == NORMAL
