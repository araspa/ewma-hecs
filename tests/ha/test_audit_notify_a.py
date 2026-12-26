# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Messages that are lost, left behind, late, repeated or badly worded."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.hecs.alerts import Alerts

from .common import GRID, House, at, part
from .test_push import CAR, Mobile, chosen, push_of, settle


@pytest.fixture
def phone(hass: HomeAssistant) -> Mobile:
    """A phone."""
    return Mobile(hass)


async def restart(hass: HomeAssistant, house: House) -> None:
    """Unload and load again, as a Home Assistant restart does."""
    assert house.entry is not None
    assert await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_entities_02_held_messages_are_not_counted_as_sent(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """A message still waiting for quiet hours to end is told again after a restart."""
    house.freezer.move_to(at("2026-06-10T10:30"))
    await house.start(chosen(quiet_start="10:00", quiet_end="12:00"))
    push = push_of(house)
    assert push.say("safety", "stale_meters", "A reading stopped", "No meter.")
    push.tip("t", "A tip", "Tip words.", yearly=1000)
    assert push.advise(dt_util.now())
    await restart(hass, house)
    push = push_of(house)
    push.tip("t", "A tip", "Tip words.", yearly=1000)
    assert push.say("safety", "stale_meters", "A reading stopped", "No meter.")
    assert push.advise(dt_util.now())
    await house.jump(at("2026-06-10T12:01"))
    await settle(hass)
    # Both arrive once, together, when the quiet hours end.
    assert [c["message"] for c in phone.got] == ["No meter.\nTip words."]


async def test_entities_02_control_a_delivered_message_stays_sent(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """A message that reached the phone is not told again after a restart."""
    house.freezer.move_to(at("2026-06-10T12:30"))
    await house.start(chosen(quiet_start="10:00", quiet_end="12:00"))
    push = push_of(house)
    assert push.say("safety", "stale_meters", "A reading stopped", "No meter.")
    push.tip("t", "A tip", "Tip words.", yearly=1000)
    assert push.advise(dt_util.now())
    await settle(hass)
    await restart(hass, house)
    push = push_of(house)
    push.tip("t", "A tip", "Tip words.", yearly=1000)
    assert not push.say("safety", "stale_meters", "A reading stopped", "No meter.")
    assert not push.advise(dt_util.now())
    assert "t" in push.told


async def test_entities_03_inverter_message_goes_when_the_battery_obeys(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """When the battery follows again, the fault message is taken away."""
    await house.start(chosen("safety", alerts=["health"]))
    battery = house.hub.battery
    battery.problem = "The battery did not charge from the grid when asked"
    await house.minutes(31)
    assert [c["data"]["tag"] for c in phone.got] == ["hecs_problem_inverter"]
    # A new order clears the words before anything is seen: not over yet.
    battery.problem, battery.confirmed = None, False
    await house.minutes(2)
    assert phone.cleared == []
    # The meters show that the last charge ended: the battery follows again.
    battery.confirmed, battery.let_go = True, True
    await house.minutes(2)
    assert phone.cleared == ["hecs_problem_inverter"]


async def test_entities_03_plug_messages_go_when_the_car_is_plugged_in(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """Asking to plug a car in is taken away once it is plugged in."""
    hass.states.async_set("switch.test_charger", "off")
    house.freezer.move_to(at("2026-06-10T18:50"))
    hass.states.async_set("sensor.test_plug", "disconnected")
    hass.states.async_set("sensor.test_soc", "60")
    hass.states.async_set("sensor.test_car_power", "0", {"unit_of_measurement": "kW"})
    hass.states.async_set("device_tracker.parked", "home")
    await house.start(
        chosen("cars", plug_at="19:00"),
        [part("car", "car", "Test car", {**CAR, "tracker": "device_tracker.parked"})],
    )
    await house.call(
        "select.select_option", house.entity("select", "car_car_mode"), option="smart"
    )
    await house.minutes(20)
    # The spare sun request, sent the way Alerts sends it.
    assert push_of(house).say("cars", "sun_car", "Home energy", "Plug it in.")
    await settle(hass)
    assert phone.cleared == []
    hass.states.async_set("sensor.test_plug", "connected")
    await house.minutes(2)
    assert sorted(phone.cleared) == ["hecs_plug_car", "hecs_sun_car"]
    # Spare sun is said at most once a day, so the wait is kept.
    assert not push_of(house).say("cars", "sun_car", "Home energy", "Again.")


def cheap_data(
    price: float, cheap: bool, problems: dict[str, str] | None = None
) -> Any:
    """What the cheap window message looks at."""
    return SimpleNamespace(price=price, cheap=cheap, problems=problems or {})


def watch_prices(alerts: Alerts, start: datetime, data: Any) -> None:
    """Twelve minutes of the same prices."""
    for minute in range(13):
        alerts._cheap_window(start + timedelta(minutes=minute), data)


async def test_entities_04_lost_price_feed_is_not_the_end_of_cheap_power(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """A fallback price is never told as news about cheap power."""
    await house.start(chosen("money"))
    alerts = Alerts(house.hub)
    now = dt_util.now()
    watch_prices(alerts, now, cheap_data(0.08, True))
    lost = cheap_data(0.35, False, {"price": "There is no live price"})
    watch_prices(alerts, now + timedelta(minutes=13), lost)
    await settle(hass)
    assert phone.titles == []
    assert alerts.cheap is True
    # Control: a real price rise is still told, after its ten minutes.
    real = now + timedelta(minutes=26)
    alerts._cheap_window(real, cheap_data(0.35, False))
    await settle(hass)
    assert phone.titles == []
    watch_prices(alerts, real, cheap_data(0.35, False))
    await settle(hass)
    assert phone.titles == ["Cheap power has ended"]


def day(**changes: Any) -> Any:
    """A day's data as the morning and evening texts read it."""
    values: dict[str, Any] = {
        "solar_today": None,
        "solar_tomorrow": None,
        "meters": SimpleNamespace(soc=None),
        "price": None,
        "next_change": None,
        "plan": SimpleNamespace(next_action=lambda: None),
        "problems": {},
        "today": None,
        "why": "",
        **changes,
    }
    return SimpleNamespace(**values)


async def test_entities_04_morning_leaves_out_a_fallback_price(house: House) -> None:
    """The morning summary does not give a fallback price as the price."""
    await house.start(chosen())
    alerts = Alerts(house.hub)
    until = at("2026-06-10T15:00")
    known = day(price=0.35, next_change=until)
    assert "until 15:00" in alerts.morning(known)
    lost = day(price=0.35, next_change=until, problems={"price": "No live price"})
    assert "Power costs" not in alerts.morning(lost)


async def test_entities_06_stopped_reading_is_cleared_after_a_restart(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """A restart does not leave 'A reading stopped' on the phone for good."""
    await house.start(chosen("safety", alerts=["health"]))
    house.silent = True
    hass.states.async_set(GRID, "unavailable")
    await house.minutes(35)
    assert phone.titles == ["A reading stopped"]
    await restart(hass, house)
    await house.minutes(2)
    assert phone.cleared == []  # still stopped
    house.silent = False
    await house.minutes(2)
    assert phone.cleared == ["hecs_stale_meters"]


@pytest.mark.parametrize(("later", "arrives"), [(1.0, False), (4.8, True)])
async def test_entities_07_high_use_that_ended_is_not_sent_later(
    house: House, phone: Mobile, later: float, arrives: bool
) -> None:
    """A warning held for quiet hours is dropped once the high use is over."""
    house.freezer.move_to(at("2026-06-10T19:00"))
    house.soc, house.load = 45, 4.8
    await house.start(
        chosen("battery", alerts=["high_load"], quiet_start="18:00", quiet_end="19:30")
    )
    await house.minutes(7)
    assert phone.got == []
    house.load = later
    await house.minutes(2)
    await house.jump(at("2026-06-10T19:31"))
    assert any("The house is using" in c["message"] for c in phone.got) is arrives


async def test_entities_10_sun_lost_is_said_once_a_day_across_a_restart(
    hass: HomeAssistant, house: House, phone: Mobile, sky: Any
) -> None:
    """The sun message comes once a day, restart or not."""
    sky.peak = 1100.0
    house.freezer.move_to(at("2026-06-10T07:30"))
    house.soc = 95
    await house.start(
        {"export_limit": 0.5, "notify": ["notify.mobile_app_test_phone"],
         "alerts": ["sun_lost"]}
    )  # fmt: skip
    await house.minutes(5)
    assert len(phone.got) == 1
    await house.jump(at("2026-06-10T08:40"))
    await restart(hass, house)
    house.soc = 95
    await house.minutes(5)
    assert float(house.state("sensor", "sun_lost_today")) >= 2  # still to be lost
    assert len(phone.got) == 1


async def test_entities_12_nothing_known_sends_no_morning_text(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """A morning with nothing known is not a message holding one full stop."""
    await house.start(chosen("reports", alerts=["morning"]))
    alerts = Alerts(house.hub)
    assert alerts.morning(day()) == ""
    assert alerts.night(day()) == ""


@pytest.mark.parametrize(
    ("action", "words"),
    [
        ("self_use", "running the house"),
        ("hold", "holding its charge"),
        ("export", "selling to the grid"),
        ("charge", "charging from the grid"),
    ],
)
async def test_entities_12_morning_uses_plain_words(
    house: House, action: str, words: str
) -> None:
    """The next battery change is told in plain words, not the mode's name."""
    await house.start(chosen())
    coming = SimpleNamespace(action=action, start=at("2026-06-10T12:17"))
    text = Alerts(house.hub).morning(
        day(plan=SimpleNamespace(next_action=lambda: coming))
    )
    assert text == f"Next battery change: {words} at 12:17."


@pytest.mark.parametrize(
    ("saved", "words"),
    [(-1.5, "Solar and battery cost $1.50 more"), (1.5, "battery saved $1.50")],
)
async def test_entities_12_evening_text_reads_well(
    hass: HomeAssistant, house: House, saved: float, words: str
) -> None:
    """A loss is not 'saved -$1.50', and one full stop ends the text."""
    hass.config.currency = "AUD"
    await house.start(chosen())
    today = SimpleNamespace(actual=4.2, saved_total=saved, days=1)  # a measured day
    text = Alerts(house.hub).night(day(today=today, why="Because you asked."))
    assert words in text
    assert "-$" not in text
    assert text.endswith("Because you asked.")
    assert ".." not in text
