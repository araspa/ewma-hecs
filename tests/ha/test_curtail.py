# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Stopping sales while selling costs money, and always putting the limit back."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from .common import FRONIUS, House, at

PRICE = "sensor.test_price"
FEED = "sensor.test_feed_in"
LIMIT = "input_number.test_export_limit"
WATTS = {"min": 0, "max": 10000, "step": 10, "initial": 0, "unit_of_measurement": "W"}
LIVE: dict[str, Any] = {
    "plan_type": "live",
    "plan_name": "Live plan",
    "base_rate": 0.30,
    "export_rate": 0.05,
    "supply": 1.0,
    "windows": [],
    "live_import": PRICE,
    "live_export": FEED,
}


async def sunny(
    hass: HomeAssistant, house: House, options: dict[str, Any] | None = None
) -> None:
    """Midday, a full battery, and the sun selling to the grid at a loss."""
    house.freezer.move_to(at("2026-06-10T12:00:10"))
    house.soc, house.pv, house.load = 100.0, 3.0, 0.5
    assert await async_setup_component(
        hass,
        "input_number",
        {
            "input_number": {
                "test_export_limit": {"min": 0, "max": 10000, "initial": 5000},
                "test_charge_power": WATTS,
                "test_discharge_power": WATTS,
            }
        },
    )

    def obeys() -> float:
        # An inverter that keeps to its export limit.
        state = hass.states.get(LIMIT)
        stopped = state is not None and float(state.state) == 0
        return max(house.pv - house.load, 0.0) if stopped else 0.0

    house.extra = obeys
    hass.states.async_set(PRICE, "0.10")
    hass.states.async_set(FEED, "-0.05")
    await house.add_inverter()
    await house.start(
        {
            **FRONIUS,
            "plan": LIVE,
            "export_control": LIMIT,
            "curtail": True,
            **(options or {}),
        }
    )


def limits(house: House) -> list[float]:
    """Every value written to the export limit."""
    return [
        float(c[1]["value"])
        for c in house.sent("input_number.set_value")
        if c[1].get("entity_id") in (LIMIT, [LIMIT])
    ]


def prices(house: House, feed: str) -> None:
    """The price feed reports again."""
    house.hass.states.async_set(PRICE, "0.10", force_update=True)
    house.hass.states.async_set(FEED, feed, force_update=True)


async def test_sales_stop_and_the_limit_comes_back(
    hass: HomeAssistant, house: House
) -> None:
    await sunny(hass, house)
    await house.control()
    assert house.state("binary_sensor", "selling_stopped") == "off"
    await house.minutes(4)
    assert limits(house) == [0.0]
    assert house.state("binary_sensor", "selling_stopped") == "on"
    attrs = house.attributes("binary_sensor", "selling_stopped")
    assert attrs == {**attrs, "state": "on"}
    assert attrs["note"] == "Not selling while the price is below zero"
    prices(house, "0.05")
    await house.minutes(3)
    assert limits(house) == [0.0, 5000.0]
    assert float(hass.states.get(LIMIT).state) == 5000
    assert house.state("binary_sensor", "selling_stopped") == "off"


async def test_watch_only_never_touches_the_limit(
    hass: HomeAssistant, house: House
) -> None:
    await sunny(hass, house, {"watch_only": True})
    await house.minutes(10)
    assert limits(house) == []
    assert house.sent() == []


async def test_the_option_off_never_touches_the_limit(
    hass: HomeAssistant, house: House
) -> None:
    await sunny(hass, house, {"curtail": False})
    await house.control()
    await house.minutes(10)
    assert limits(house) == []


async def test_control_off_puts_the_limit_back_once(
    hass: HomeAssistant, house: House
) -> None:
    await sunny(hass, house)
    await house.control()
    await house.minutes(4)
    assert limits(house) == [0.0]
    await house.control(on=False)
    await house.minutes(5)
    assert limits(house) == [0.0, 5000.0]
    await house.minutes(10)
    assert limits(house) == [0.0, 5000.0]


async def test_a_restart_puts_the_limit_back(hass: HomeAssistant, house: House) -> None:
    await sunny(hass, house)
    await house.control()
    await house.minutes(4)
    assert house.entry is not None
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert limits(house) == [0.0, 5000.0]
    assert float(hass.states.get(LIMIT).state) == 5000


async def test_a_put_back_that_fails_is_tried_again_and_said(
    hass: HomeAssistant, house: House
) -> None:
    """With control off, the only write left is putting back what HECS changed."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(4)
    assert limits(house) == [0.0]
    hub = house.hub
    tried: list[float] = []

    async def refused(_entity_id: str, value: float) -> None:
        tried.append(value)

    original = hub.guard._write
    hub.guard._write = refused  # type: ignore[method-assign]
    await house.control(on=False)
    await house.minutes(7)
    # Five quick tries a minute apart. The sixth tells the owner and keeps trying.
    assert tried == [5000.0] * 6
    assert hub.guard.curtail.pending == 5000.0
    message = (
        "The export limit (test export limit) could not be put back to 5000 yet. "
        "HECS keeps trying. You can also set it by hand."
    )
    assert hub.data.problems["curtail"] == message
    assert house.attributes("binary_sensor", "selling_stopped")["note"] == message
    # Then every 15 minutes, for as long as it takes.
    hub.guard._write = original  # type: ignore[method-assign]
    await house.minutes(16)
    assert float(hass.states.get(LIMIT).state) == 5000
    assert hub.guard.curtail.pending is None
    assert "curtail" not in hub.data.problems


async def test_a_hand_change_always_wins(hass: HomeAssistant, house: House) -> None:
    await sunny(hass, house)
    await house.control()
    await house.minutes(4)
    assert limits(house) == [0.0]
    # The owner sets a value of their own while selling is stopped.
    await house.call("input_number.set_value", LIMIT, value=3000)
    await house.minutes(5)
    assert limits(house) == [0.0, 3000.0]
    assert float(hass.states.get(LIMIT).state) == 3000
    assert house.state("binary_sensor", "selling_stopped") == "off"
    note = house.attributes("binary_sensor", "selling_stopped")["note"]
    assert note == "You changed the export limit, so HECS left it alone"
    # Said on the sensor, but not a fault of the house.
    assert "curtail" not in house.hub.data.problems
    # Nothing is written while the price stays below zero.
    await house.minutes(20)
    assert limits(house) == [0.0, 3000.0]


async def test_watch_only_after_a_restart_still_puts_the_limit_back(
    hass: HomeAssistant, house: House
) -> None:
    """A zero limit is never stranded, not even by Watch only."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(4)
    entry = house.entry
    assert entry is not None
    hub = house.hub

    async def refused(_entity_id: str, _value: float) -> None:
        return None

    hub.guard._write = refused  # type: ignore[method-assign]
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert float(hass.states.get(LIMIT).state) == 0
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "watch_only": True}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(2)
    assert float(hass.states.get(LIMIT).state) == 5000
    assert limits(house) == [0.0, 5000.0]
    # Back where the owner had it. Nothing else is ever written.
    await house.minutes(20)
    assert limits(house) == [0.0, 5000.0]
    assert [c for c in house.sent() if c[1].get("entity_id") != LIMIT] == []
