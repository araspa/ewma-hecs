# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Phone alerts: topics, tags, quiet hours, the fallback and the weekly tip."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util

from custom_components.hecs.const import (
    PUSH_NEGATIVE_PRICE,
    PUSH_STEPPED_ASIDE,
    TOPICS,
)
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.push import MESSAGES, Push

from .common import FRONIUS, GRID, House, at, part

PHONE = "notify.mobile_app_test_phone"
CAR = {
    "name": "Test car",
    "plugged": "sensor.test_plug",
    "soc": "sensor.test_soc",
    "power": "sensor.test_car_power",
    "switch": "switch.test_charger",
    "car_kwh": 60,
    "max_amps": 10,
}


class Mobile:
    """A phone with the Home Assistant app: keeps every call in full."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Register as the phone's notify action."""
        self.calls: list[dict[str, Any]] = []
        hass.services.async_register("notify", "mobile_app_test_phone", self.hear)

    async def hear(self, call: ServiceCall) -> None:
        """One call."""
        self.calls.append(dict(call.data))

    @property
    def got(self) -> list[dict[str, Any]]:
        """The messages, without the calls that take one away."""
        return [c for c in self.calls if c["message"] != "clear_notification"]

    @property
    def titles(self) -> list[str]:
        """The title of each message."""
        return [c["title"] for c in self.got]

    @property
    def cleared(self) -> list[str]:
        """The tags taken away."""
        return [
            c["data"]["tag"] for c in self.calls if c["message"] == "clear_notification"
        ]


@pytest.fixture
def phone(hass: HomeAssistant) -> Mobile:
    """A phone."""
    return Mobile(hass)


def chosen(*topics: str, **options: Any) -> dict[str, Any]:
    """Options from the Phone alerts step, with these topics on."""
    return {
        "notify": [PHONE],
        "push_topics": list(topics or TOPICS),
        "quiet_start": "00:00",
        "quiet_end": "00:00",
        **options,
    }


def notes(hass: HomeAssistant) -> dict[str, Any]:
    """The notifications on screen in Home Assistant."""
    return dict(persistent_notification._async_get_or_create_notifications(hass))


def push_of(house: House) -> Push:
    """The running Push."""
    push = house.hub.push
    assert isinstance(push, Push)
    return push


async def settle(hass: HomeAssistant) -> None:
    """Let the sending finish."""
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_each_topic_goes_only_where_it_was_chosen(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    await house.start(chosen("safety", "battery"))
    push = push_of(house)
    assert push.say("safety", "one", "Title", "Safety words.")
    assert push.say("battery", "two", "Title", "Battery words.")
    assert not push.say("money", "three", "Title", "Money words.")
    assert not push.say("advice", "four", "Title", "Advice words.")
    assert not push.tell(PUSH_NEGATIVE_PRICE, price="-$0.05", until="13:00")
    await settle(hass)
    assert [c["message"] for c in phone.got] == ["Safety words.", "Battery words."]


async def test_the_phone_gets_a_tag_a_group_and_a_link(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    await house.start(chosen())
    push = push_of(house)
    push.say("money", "cheap_start", "Cheap power now", "Power is cheap now.")
    push.tell(PUSH_STEPPED_ASIDE, reason="The battery did not follow.")
    await settle(hass)
    plain, urgent = phone.got
    assert plain == {
        "title": "Cheap power now",
        "message": "Power is cheap now.",
        "data": {
            "tag": "hecs_cheap_start",
            "group": "hecs_money",
            "url": "/config/integrations/integration/hecs",
            "clickAction": "/config/integrations/integration/hecs",
        },
    }
    assert urgent["title"] == "HECS stepped aside"
    assert urgent["message"].endswith("The battery did not follow.")
    data = urgent["data"]
    assert data["tag"] == "hecs_stepped_aside"
    assert data["push"] == {"interruption-level": "time-sensitive"}
    assert (data["channel"], data["importance"]) == ("HECS urgent", "high")
    assert "actions" not in data


async def test_quiet_hours_hold_all_but_urgent(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    house.freezer.move_to(at("2026-06-10T10:30"))
    await house.start(chosen(quiet_start="10:00", quiet_end="12:00"))
    push = push_of(house)
    push.say("money", "a", "Title", "Can wait.")
    push.say("battery", "b", "Title", "Can wait too.")
    push.tell(PUSH_STEPPED_ASIDE, reason="Now.")
    await settle(hass)
    assert [c["data"]["tag"] for c in phone.got] == ["hecs_stepped_aside"]
    await house.jump(at("2026-06-10T12:01"))
    await house.minutes(1)
    assert len(phone.got) == 2
    assert phone.got[1]["message"] == "Can wait.\nCan wait too."


async def test_the_same_key_waits_and_replaces(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    await house.start(chosen())
    push = push_of(house)
    assert push.say("money", "cheap_end", "Ended", "First.")
    assert not push.say("money", "cheap_end", "Ended", "Too soon.")
    assert push.say("money", "cheap_end", "Ended", "Second.", repeat=timedelta(0))
    await settle(hass)
    assert [c["data"]["tag"] for c in phone.got] == ["hecs_cheap_end"] * 2
    push.clear("cheap_end")
    await settle(hass)
    assert phone.cleared == ["hecs_cheap_end"]
    assert push.say("money", "cheap_end", "Ended", "Again after a clear.")


async def test_without_a_phone_it_stays_in_home_assistant(
    hass: HomeAssistant, house: House
) -> None:
    await house.start(chosen(notify=[]))
    push = push_of(house)
    push.say("safety", "storm_watch", "Storm watch on", "Kept at the reserve.")
    assert notes(hass)["hecs_storm_watch"]["title"] == "Storm watch on"
    push.clear("storm_watch")
    assert "hecs_storm_watch" not in notes(hass)


async def test_when_every_phone_fails_it_stays_in_home_assistant(
    hass: HomeAssistant, house: House, caplog: pytest.LogCaptureFixture
) -> None:
    async def dead(_call: ServiceCall) -> None:
        raise ValueError("Phone is off")

    hass.services.async_register("notify", "mobile_app_dead", dead)
    await house.start(chosen(notify=["notify.mobile_app_dead"]))
    push_of(house).say("safety", "x", "Title", "Kept.")
    await settle(hass)
    assert notes(hass)["hecs_x"]["message"] == "Kept."
    assert "Phone is off" in caplog.text


async def test_advice_once_a_week_and_never_the_same_twice(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    await house.start(chosen())
    push = push_of(house)
    push.tip("small", "Small tip", "Worth a little.", yearly=10)
    push.tip("big", "Big tip", "Worth a lot.", yearly=200)
    now = dt_util.now()
    assert push.advise(now)
    assert not push.advise(now + timedelta(days=3))
    assert push.advise(now + timedelta(days=8))
    assert not push.advise(now + timedelta(days=16))  # both told, no week of data
    await settle(hass)
    assert phone.titles == ["Big tip", "Small tip"]
    assert all("actions" not in c["data"] for c in phone.got)
    saved = push.dump()
    again = Push(house.hub)
    again.load(saved)
    again.tip("big", "Big tip", "Worth a lot.", yearly=200)
    assert again.advised_at == push.advised_at
    assert not again.advise(now + timedelta(days=30))


async def test_advice_is_off_unless_chosen(house: House, phone: Mobile) -> None:
    await house.start(chosen("safety"))
    push = push_of(house)
    push.tip("big", "Big tip", "Worth a lot.", yearly=200)
    assert not push.advise(dt_util.now())


async def test_tips_from_the_house_own_week(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T20:00"))
    await house.start(chosen())
    push, hub = push_of(house), house.hub
    end = int(dt_util.now().timestamp()) // 3600 * 3600
    for hour in range(7 * 24):
        ts = end - (hour + 1) * 3600
        local = dt_util.as_local(dt_util.utc_from_timestamp(ts)).hour
        evening = 17 <= local < 21
        hub.ledger.rows[ts] = HourRow(
            ts=ts,
            pv=2.0 if 9 <= local < 15 else 0.0,
            load=0.5,
            grid_in=1.0 if evening else 0.1,
            grid_out=1.0 if 9 <= local < 15 else 0.0,
            cost=0.6 if evening else 0.01,
            credit=0.05 if 9 <= local < 15 else 0.0,
            seconds=3600,
        )
    keys = [tip.key for tip in push.house_tips(dt_util.now())]
    assert keys == ["sun_sold", "evening_cost", "night_use"]
    assert push.house_tips(dt_util.now() + timedelta(days=30)) == []


async def test_the_test_button(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """At once, even in quiet hours and with every topic off."""
    house.freezer.move_to(at("2026-06-10T23:00"))
    await house.start(chosen("safety", quiet_start="21:00", quiet_end="07:00"))
    push_of(house).topics.clear()
    await house.call("button.press", house.entity("button", "send_test_alert"))
    assert phone.titles == ["HECS test alert"]


async def test_the_test_button_without_a_phone(
    hass: HomeAssistant, house: House
) -> None:
    await house.start(chosen(notify=[]))
    await house.call("button.press", house.entity("button", "send_test_alert"))
    assert notes(hass)["hecs_test"]["title"] == "HECS test alert"


async def test_watch_only_still_alerts_and_never_writes(
    house: House, phone: Mobile
) -> None:
    await house.add_inverter()
    house.freezer.move_to(at("2026-06-10T23:50"))
    await house.start({**FRONIUS, **chosen("money"), "watch_only": True})
    house.calls.clear()
    await house.minutes(25)
    assert phone.titles == ["Cheap power now"]
    assert house.sent() == []


async def test_an_upgrade_from_1_5_changes_nothing(
    hass: HomeAssistant, house: House
) -> None:
    """Saved before topics: the old alerts, plain messages and no new kinds."""
    got: list[dict[str, Any]] = []

    async def hear(call: ServiceCall) -> None:
        got.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_old_phone", hear)
    house.freezer.move_to(at("2026-06-10T23:50"))
    await house.start(
        {"notify": ["notify.mobile_app_old_phone"], "alerts": ["morning"]}
    )
    push = push_of(house)
    assert not push.chosen
    assert not push.tell(PUSH_NEGATIVE_PRICE, price="-$0.05", until="13:00")
    await house.minutes(25)  # cheap power starts: not a message before v2
    await house.jump(at("2026-06-11T07:01"))
    await house.minutes(1)
    (morning,) = got
    assert morning["title"] == "Home energy"
    assert "data" not in morning
    saved = push.dump()
    assert saved["told"] == []
    assert saved["advised_at"] is None
    # Only what was sent is kept, so it is not sent again after a restart.
    assert set(saved["sent"]) == {"morning"}


async def test_cheap_power_starts_and_ends(house: House, phone: Mobile) -> None:
    """Never at start-up, ten minutes in, and the end replaces the start."""
    house.freezer.move_to(at("2026-06-10T23:50"))
    await house.start(chosen("money"))
    await house.minutes(15)
    assert phone.got == []
    await house.minutes(10)
    (start,) = phone.got
    assert start["title"] == "Cheap power now"
    assert "until 06:00" in start["message"]
    await house.jump(at("2026-06-11T05:58"))
    await house.minutes(15)
    assert phone.titles == ["Cheap power now", "Cheap power has ended"]
    assert phone.cleared == ["hecs_cheap_start"]


async def test_plug_in_reminder_at_the_chosen_time(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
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
    (reminder,) = phone.got
    assert reminder["title"] == "Plug the car in"
    assert reminder["message"].startswith("Test car is at 60% and is not plugged in.")
    assert reminder["data"]["tag"] == "hecs_plug_car"


async def test_a_stopped_reading_has_its_own_message(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    await house.start(chosen("safety", alerts=["health"]))
    house.silent = True
    hass.states.async_set(GRID, "unavailable")
    await house.minutes(35)
    (stopped,) = phone.got
    assert stopped["title"] == "A reading stopped"
    assert stopped["data"]["tag"] == "hecs_stale_meters"
    house.silent = False
    await house.minutes(1)
    assert phone.cleared == ["hecs_stale_meters"]


async def test_the_evening_report(house: House, phone: Mobile) -> None:
    house.freezer.move_to(at("2026-06-10T19:58"))
    await house.start(chosen("reports", alerts=["night"], report_at="20:00"))
    hub = house.hub
    ts = int(dt_util.start_of_local_day().timestamp()) + 3600 * 10
    hub.ledger.rows[ts] = HourRow(
        ts=ts, pv=3.0, grid_in=1.5, grid_out=0.5, seconds=3600
    )
    await house.minutes(4)
    (report,) = phone.got
    assert report["data"]["group"] == "hecs_reports"
    assert "Today: sun 3.0 kWh, bought 1.5 kWh, sold 0.5 kWh." in report["message"]


async def test_every_message_has_words_for_its_values(
    house: House, caplog: pytest.LogCaptureFixture
) -> None:
    await house.start(chosen(notify=[]))
    push = push_of(house)
    for key, kind in MESSAGES.items():
        assert kind.topic in TOPICS
        assert not kind.text.endswith("!")
        names = ("reason", "text", "name", "minutes", "price", "until", "kwh",
                 "saving", "kw", "level", "by", "goal", "planned", "limit", "temp", "hours")  # fmt: skip
        values = dict.fromkeys(names, "1")
        assert push.tell(key, **values), key
    assert not push.tell(PUSH_STEPPED_ASIDE, repeat=timedelta(0))
    assert "missing a value" in caplog.text
    assert not push.tell("no_such_message")


async def test_damaged_saved_state_is_ignored(house: House) -> None:
    await house.start(chosen())
    push = push_of(house)
    for junk in ("x", None, 5, {"told": 5, "advised_at": "nope"}, {"advised_at": 3}):
        push.load(junk)
        assert push.told == set()
        assert push.advised_at is None
    push.load({"told": ["a", 3], "advised_at": "2026-06-10T10:00:00+08:00"})
    assert push.told == {"a"}
    assert push.advised_at is not None
