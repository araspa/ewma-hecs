# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A silent plug, a phone that is gone, a message that is over, and half hours."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.hecs.alerts import Alerts
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.replay import Replay
from custom_components.hecs.core.shadow import ShadowDay

from .common import FLAT, House, at, part
from .test_push import PHONE, Mobile, chosen, notes, settle

PLUG = "sensor.test_washer"
WATTS = {"unit_of_measurement": "W"}
GONE = "notify.mobile_app_old_phone"

# ------------------------------------------- lead-51: a plug that falls silent


async def washing(house: House) -> None:
    """A washer that has been drawing 800 W for two minutes."""
    house.hass.states.async_set(PLUG, "1", WATTS)
    await house.start(parts=[part("appliance", "wash", "Test washer", {"power": PLUG})])
    for _ in range(4):
        house.hass.states.async_set(PLUG, "800", WATTS, force_update=True)
        await house.tick()
    assert house.state("binary_sensor", "wash_running") == "on"


@pytest.mark.parametrize(("lost", "minutes"), [("unavailable", 2), (None, 17)])
async def test_lead_51_a_silent_plug_leaves_running_unknown(
    house: House, lost: str | None, minutes: int
) -> None:
    """With no reading from the plug, whether the appliance runs is not known."""
    await washing(house)
    if lost:
        house.hass.states.async_set(PLUG, lost)
    await house.minutes(minutes)  # with None, the last report grows old
    assert house.state("binary_sensor", "wash_running") == "unknown"


async def test_lead_51_control_a_quiet_plug_still_says_off(house: House) -> None:
    """A plug at rest may stay silent: the appliance is known not to run."""
    await washing(house)
    house.hass.states.async_set(PLUG, "1", WATTS)
    await house.minutes(20)
    assert house.state("binary_sensor", "wash_running") == "off"


# ----------------------------------------- lead-56: a test alert nobody can get


async def press_test(house: House) -> None:
    """Press Send a test alert."""
    await house.call("button.press", house.entity("button", "send_test_alert"))
    await settle(house.hass)


@pytest.mark.parametrize("there", [None, "unavailable"])
async def test_lead_56_a_test_alert_names_a_phone_it_cannot_reach(
    hass: HomeAssistant, house: House, there: str | None
) -> None:
    """A test of the alerts says on screen when a chosen phone did not get it."""
    assert await async_setup_component(hass, "notify", {})
    if there:
        hass.states.async_set(GONE, there)
    await house.start(chosen(notify=[GONE]))
    await press_test(house)
    assert GONE in notes(hass).get("hecs_test", {}).get("message", "")


async def test_lead_56_one_gone_phone_of_two_is_named_until_it_works(
    hass: HomeAssistant, house: House
) -> None:
    """A phone that works does not hide one that is gone, and a good test clears it."""
    assert await async_setup_component(hass, "notify", {})
    phone = Mobile(hass)
    await house.start(chosen(notify=[GONE, PHONE]))
    await press_test(house)
    assert len(phone.got) == 1
    said = notes(hass).get("hecs_test", {}).get("message", "")
    assert GONE in said
    assert PHONE not in said
    hass.services.async_register("notify", "mobile_app_old_phone", phone.hear)
    await press_test(house)
    assert "hecs_test" not in notes(hass)


async def test_lead_56_control_a_working_phone_leaves_no_note(
    hass: HomeAssistant, house: House
) -> None:
    """When the test arrives there is nothing to add on screen."""
    phone = Mobile(hass)
    await house.start(chosen(notify=[PHONE]))
    await press_test(house)
    assert [c["message"] for c in phone.got] == [
        "This is a test from HECS. Alerts reach this phone."
    ]
    assert "hecs_test" not in notes(hass)


# ------------------------------------------ lead-66: high use that is over


async def big_use(house: House) -> Mobile:
    """An evening: 4.8 kW on a battery at 45 percent, and the message about it."""
    phone = Mobile(house.hass)
    house.freezer.move_to(at("2026-06-10T19:00"))
    house.soc, house.load = 45, 4.8
    await house.start(chosen("battery", alerts=["high_load"]))
    await house.minutes(7)
    assert [c["data"]["tag"] for c in phone.got] == ["hecs_high_load"]
    return phone


@pytest.mark.parametrize(("soc", "load"), [(45.0, 1.0), (52.0, 4.8)])
async def test_lead_66_a_high_use_message_is_taken_away_when_it_is_over(
    house: House, soc: float, load: float
) -> None:
    """A delivered warning goes once its cause has been over for five minutes."""
    phone = await big_use(house)
    house.battery = 0.0  # the level now stays where it is put
    house.soc, house.load = soc, load
    await house.minutes(7)
    assert phone.cleared == ["hecs_high_load"]
    house.soc, house.load = 45, 4.8  # back again: not said twice in four hours
    await house.minutes(8)
    assert len(phone.got) == 1


async def test_lead_66_control_a_short_pause_keeps_the_message(house: House) -> None:
    """An oven that switches off for two minutes is not over."""
    phone = await big_use(house)
    house.load = 1.0
    await house.minutes(2)
    house.load = 4.8
    await house.minutes(7)
    assert phone.cleared == []


# ------------------------------------- lead-05: the evening report after midnight


# 1 kWh bought in each saved hour. In Adelaide (UTC+9:30) the first hour starts at
# 23:30, so half of it is today: at 06:30 that is 0.5 + 6 = 6.5 kWh. In Brisbane
# midnight falls between two hours: 6.0 kWh at 06:00.
@pytest.mark.parametrize(
    ("zone", "first", "now", "bought"),
    [
        ("Australia/Adelaide", "23:30", "06:30", "6.5"),
        pytest.param(
            "Australia/Brisbane", "23:00", "06:00", "6.0", id="control-brisbane"
        ),
    ],
)
async def test_lead_05_the_report_counts_today_from_local_midnight(
    house: House, zone: str, first: str, now: str, bought: str
) -> None:
    """The evening report counts the energy from local midnight in every zone."""
    await house.hass.config.async_update(time_zone=zone)
    house.freezer.move_to(at(f"2026-06-10T{now}"))
    await house.start({"plan": FLAT})
    start = int(at(f"2026-06-09T{first}").timestamp())
    house.hub.ledger.rows = {
        ts: HourRow(
            ts=ts, load=1.0, grid_in=1.0, cost=0.3, seconds=3600.0, price_in=None
        )
        for ts in range(start, start + 7 * 3600, 3600)
    }
    said = Alerts(house.hub).report(house.hub.data)
    assert f"bought {bought} kWh" in said


# ---------------------------------- cardshome-06: a saving beside its two costs


async def shown(house: House) -> None:
    """Write the entities again."""
    house.hub.async_update_listeners()
    await house.hass.async_block_till_done()


# The saving is the difference of the two costs as they are shown, to the cent:
# 1.00 - 1.01 = -0.01, 1.00 - 1.00 = 0.00, and 1.50 - 1.20 = 0.30.
@pytest.mark.parametrize(
    ("paid", "hecs", "saving"),
    [
        (
            1.004,
            1.006,
            "-0.01",
        ),
        (
            1.004,
            0.996,
            "0.0",
        ),
        pytest.param(1.50, 1.20, "0.3", id="control"),
    ],
)
async def test_cardshome_06_a_saving_matches_the_costs_shown_beside_it(
    house: House, paid: float, hecs: float, saving: str
) -> None:
    """A saving shown beside two costs is the difference between them."""
    await house.start()
    house.hub.shadow.days = [ShadowDay("2026-06-09", paid, hecs, 24)]
    house.hub.insight.replayed = Replay(
        days=1,
        actual=paid,
        planned=hecs,
        saved=round(paid - hecs, 4),
        per_day=(),
        best_day=None,
        note="Synthetic.",
    )
    await shown(house)
    assert house.state("sensor", "test_run_saving") == saving
    assert house.state("sensor", "replay_saving") == saving


# ------------------------------- money-02: why the own plan cannot be compared

DEMAND = {**FLAT, "demand_rate": 0.35, "demand_start": "16:00", "demand_end": "21:00"}
OFFER = part("plan", "offer", "Offer", {**FLAT, "plan_name": "Offer"})


@pytest.mark.parametrize(
    ("plan", "own", "reason"),
    [
        (
            DEMAND,
            None,
            "The demand charge of your own plan is not known for all of these days",
        ),
        pytest.param(DEMAND, 160.0, None, id="control-priced"),
        pytest.param(FLAT, None, None, id="control-no-demand-charge"),
    ],
)
async def test_money_02_the_comparison_says_why_the_own_plan_is_left_out(
    house: House, plan: dict, own: float | None, reason: str | None
) -> None:
    """When a demand charge is why the own plan has no cost, the sensor says so."""
    await house.start({"plan": plan}, [OFFER])
    house.hub.data.plans = [("Offer", 150.0), ("Test plan", own)]
    await shown(house)
    attrs = house.attributes("sensor", "cheapest_plan")
    assert attrs.get("own_plan_note") == reason


# ---------------------------------- cardsplan-03: the plan cost holds wear


async def test_cardsplan_03_the_plan_cost_is_named_with_its_wear(house: House) -> None:
    """A money figure that includes battery wear says so in its name."""
    await house.start()
    name = house.attributes("sensor", "plan_cost")["friendly_name"]
    assert "battery wear" in name
