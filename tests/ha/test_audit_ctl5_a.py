# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Giving the battery back in a running house: every order that HECS sends."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.hecs import coordinator
from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.planner import CHARGE, SELF_USE

from .common import CHARGING, FRONIUS, HOLDING, MODE, NORMAL, House
from .insight_helpers import restart_with
from .test_audit_coord_life import start_again, stop, wrap
from .test_audit_ctl_a import charging_then_off, options
from .test_outside import holding
from .test_push import Mobile, chosen

STILL_GOING = (
    "HECS gave the battery back, but it still charges from the grid or sells. If "
    "nothing else asked for that, set the inverter to self-use in its own app"
)


async def watching(
    house: House, storage: dict[str, Any], *, obeys: bool = True, **battery: Any
) -> None:
    """HECS starts in Watch only with an order of its own on record.

    The inverter is set to charge. Without `obeys` it ignores every later order.
    """
    house.pv = 0.0
    await house.add_inverter()
    await house.call("input_select.select_option", MODE, option=CHARGING)
    if not obeys:

        async def ignore(_call: ServiceCall) -> None:
            """Take the order and do nothing."""

        house.hass.services.async_register("input_select", "select_option", ignore)
        house.battery = 3.0
    owned = {"battery": {"kw": 3.0, "owned": True, **battery}}
    await restart_with(house, storage, store=owned, watch_only=True, **FRONIUS)


# --------------------------------------------------------------- lead-130


async def test_lead_130_watch_only_leaves_the_charge_of_another_program(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """In Watch only HECS gives its own charge back once, and never writes again."""
    await watching(house, hass_storage, mode="charge")
    await house.tick()
    assert house.mode == NORMAL
    # The program that runs the battery now starts a charge from the grid.
    await house.call("input_select.select_option", MODE, option=CHARGING)
    house.battery = 3.0
    await house.minutes(15)
    assert options(house) == [CHARGING, NORMAL, CHARGING]
    assert house.mode == CHARGING


async def test_lead_130_watch_only_tells_about_a_battery_that_goes_on(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """In Watch only an ignored order is not repeated. Health tells the owner."""
    await watching(house, hass_storage, obeys=False, mode="charge")
    await house.minutes(15)
    assert options(house) == [CHARGING, NORMAL]
    assert house.hub.data.problems.get("inverter") == STILL_GOING
    # The owner ends the charge in the inverter's own app.
    house.battery = None
    house.hass.states.async_set(MODE, NORMAL, {"options": [NORMAL, CHARGING]})
    await house.minutes(2)
    assert "inverter" not in house.hub.data.problems
    assert options(house) == [CHARGING, NORMAL]


async def test_lead_130_control_off_leaves_a_charge_the_owner_starts_at_once(
    hass: HomeAssistant, house: House
) -> None:
    """A mode chosen after HECS let go is the owner's, also when the charge goes on.

    HECS charges at 3 kW. Control goes off and HECS sets the inverter to normal. The
    owner selects the charge again before the next reading, so the meters show one
    long charge.
    """
    await charging_then_off(hass, house, lost=0)
    assert options(house) == [CHARGING, NORMAL]
    house.freezer.tick(10)
    await house.call("input_select.select_option", MODE, option=CHARGING)
    await house.minutes(20)
    assert options(house) == [CHARGING, NORMAL, CHARGING]
    assert house.mode == CHARGING


async def test_lead_130_control_off_leaves_a_charge_the_owner_starts_later(
    hass: HomeAssistant, house: House
) -> None:
    """One normal reading after the release is enough to leave the battery alone."""
    await charging_then_off(hass, house, lost=0)
    await house.tick()
    house.battery = 3.0  # by the inverter's own app: no entity shows it
    await house.minutes(20)
    assert options(house) == [CHARGING, NORMAL]
    assert "inverter" not in house.hub.data.problems


async def test_lead_130_after_a_hold_a_charge_is_somebody_elses(
    house: House, sky: Any
) -> None:
    """HECS held the battery, so a charge right after the release is not HECS's."""
    await holding(house, sky, {})
    await house.control()
    await house.call("number.set_value", house.entity("number", "reserve"), value=40)
    await house.tick(60, seconds=120)
    assert house.mode == HOLDING
    before = options(house)
    await house.control(on=False)
    house.battery = 3.0
    await house.minutes(20)
    assert options(house) == [*before, NORMAL]


async def test_lead_130_an_ignored_release_is_repeated_for_an_hour(
    hass: HomeAssistant, house: House
) -> None:
    """With Control off HECS asks ten times for its own charge, and keeps telling."""
    await charging_then_off(hass, house, lost=1000)
    await house.tick(100, seconds=60)
    # At 0, 1, 2, 3 and 4 minutes, then at 14, 24, 34, 44 and 54.
    assert options(house) == [CHARGING, *[NORMAL] * 10]
    told = "The battery did not return to normal when asked"
    assert house.hub.data.problems.get("inverter") == told


@pytest.mark.parametrize("watch_only", [True, False], ids=["watch_only", "control_off"])
async def test_lead_130_a_start_after_a_stop_that_sent_the_release(
    house: House, hass_storage: dict[str, Any], watch_only: bool
) -> None:
    """A stop that sent the release counts as the one order of Watch only.

    The inverter took that order and did nothing. With Control off HECS asks again
    until the charge ends. In Watch only it sends nothing and tells.
    """
    house.pv, house.battery = 0.0, 3.0
    await house.add_inverter()
    await house.call("input_select.select_option", MODE, option=CHARGING)
    stopped = {"mode": "self_use", "kw": 0.0, "owned": True, "unsent": False}
    await restart_with(
        house,
        hass_storage,
        store={"battery": stopped},
        watch_only=watch_only,
        **FRONIUS,
    )
    await house.minutes(5)
    if watch_only:
        assert options(house) == [CHARGING]
        assert house.hub.data.problems.get("inverter") == STILL_GOING
    else:
        # The first order sets the inverter to normal. It shows that, so there is
        # nothing left to write, though this battery never stops.
        assert options(house) == [CHARGING, NORMAL]


# --------------------------------------------------------------- lead-131


async def on_hold(house: House, sky: Any) -> list[str]:
    """HECS holds the battery at the reserve. Returns the modes it asked for."""
    await holding(house, sky, {})
    await house.control()
    await house.call("number.set_value", house.entity("number", "reserve"), value=40)
    await house.tick(60, seconds=120)
    assert house.mode == HOLDING
    return options(house)


async def test_lead_131_a_hold_that_could_not_be_ended_is_ended_after_a_restart(
    house: House, sky: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A release that never reached the inverter is sent when HECS starts again.

    The inverter refuses every order while Control goes off and while HECS stops. It
    works again when HECS starts.
    """
    monkeypatch.setattr(coordinator, "RELEASE_PAUSE_S", 0)
    await on_hold(house, sky)
    away = True

    async def refuse(_call: ServiceCall) -> None:
        if away:
            raise HomeAssistantError("The inverter is away")

    wrap(house, "input_select.select_option", refuse)
    await house.control(on=False)
    await house.minutes(2)
    await stop(house)
    assert house.mode == HOLDING
    away = False
    before = options(house)
    await start_again(house)
    await house.minutes(15)
    assert house.mode == NORMAL
    assert options(house) == [*before, NORMAL]
    assert not house.hub.battery.owned


async def test_lead_131_the_file_says_whether_the_release_arrived(
    house: House, sky: Any, hass_storage: dict[str, Any]
) -> None:
    """While an order is on its way the file calls it owed. A power cut can hit then."""
    before = await on_hold(house, sky)
    assert house.entry is not None
    key = f"{DOMAIN}.{house.entry.entry_id}"
    seen: list[tuple[str, bool]] = []

    async def note(call: ServiceCall) -> None:
        saved = hass_storage[key]["data"]["battery"]
        assert (saved["mode"], saved["owned"]) == ("self_use", True)
        seen.append((call.data["option"], saved["unsent"]))

    wrap(house, "input_select.select_option", note)
    await house.control(on=False)
    assert options(house) == [*before, NORMAL]
    assert seen == [(NORMAL, True)]
    await house.minutes(5)
    assert hass_storage[key]["data"]["battery"]["unsent"] is False


@pytest.mark.parametrize("watch_only", [True, False], ids=["watch_only", "control_off"])
@pytest.mark.parametrize(
    ("more", "sent"),
    [
        pytest.param({"unsent": True}, [NORMAL], id="never_arrived"),
        pytest.param({}, [NORMAL], id="older_version"),
        pytest.param({"unsent": False}, [], id="arrived"),
    ],
)
async def test_lead_131_the_next_start_sends_only_what_is_owed(
    house: House,
    hass_storage: dict[str, Any],
    more: dict[str, bool],
    sent: list[str],
    watch_only: bool,
) -> None:
    """A release on file goes out once, and only when it had not arrived."""
    await house.add_inverter()
    await house.call("input_select.select_option", MODE, option=HOLDING)
    owed = {"battery": {"mode": "self_use", "kw": 0.0, "owned": True, **more}}
    await restart_with(
        house, hass_storage, store=owed, watch_only=watch_only, **FRONIUS
    )
    await house.minutes(15)
    assert options(house) == [HOLDING, *sent]
    assert not house.hub.battery.owned


# --------------------------------------------------------------- lead-159


async def test_lead_159_letting_go_does_not_take_the_message_away(
    hass: HomeAssistant, house: House
) -> None:
    """The phone keeps saying that the battery did not follow until it does follow."""
    phone = Mobile(hass)
    await house.start(chosen("safety", alerts=["health"]))
    battery = house.hub.battery
    battery.problem = "The battery did not charge when asked"
    await house.minutes(31)
    assert [c["data"]["tag"] for c in phone.got] == ["hecs_problem_inverter"]
    now = dt_util.utcnow().timestamp()
    # A charge that was given up on, an hour old. The plan moves on and HECS lets go.
    battery.mode, battery.owned, battery.confirmed = CHARGE, True, False
    battery.tries, battery.since, battery.sent_at = 5, now - 3600, now - 3600
    battery.want(now, SELF_USE, 0.0, 100.0, permitted=True)
    battery.check(now + 60, 0.0, 0.0, 40)
    await house.minutes(2)
    assert phone.cleared == []
    # The next charge works.
    battery.want(now + 600, CHARGE, 3.0, 90.0, permitted=True)
    battery.check(now + 660, 3.0, 0.0, 40)
    battery.owned = False  # no inverter in this house
    await house.minutes(1)
    assert "hecs_problem_inverter" in phone.cleared
