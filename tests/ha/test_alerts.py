# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Messages: the right ones, once, and not at night."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from .common import FLAT, GRID, House, at, part

PHONE = "notify.test_phone"


class Phone:
    """Collects what was sent."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Register as a notify action."""
        self.got: list[str] = []
        hass.services.async_register("notify", "test_phone", self.hear)

    async def hear(self, call: ServiceCall) -> None:
        """One message."""
        assert call.data["title"] == "Home energy"
        self.got.append(call.data["message"])


@pytest.fixture
def phone(hass: HomeAssistant) -> Phone:
    """A phone."""
    return Phone(hass)


def want(*alerts: str, **options: Any) -> dict[str, Any]:
    """Options that send these alerts to the phone."""
    return {"notify": [PHONE], "alerts": list(alerts), **options}


def notes(hass: HomeAssistant) -> dict[str, str]:
    """The notifications on screen in Home Assistant."""
    return {
        key: value["message"]
        for key, value in persistent_notification._async_get_or_create_notifications(
            hass
        ).items()
    }


async def test_morning_and_night(house: House, phone: Phone) -> None:
    house.freezer.move_to(at("2026-06-10T06:50"))
    await house.start(want("morning", "night"))
    await house.minutes(9)
    assert phone.got == []
    await house.minutes(15)
    (morning,) = phone.got
    assert "kWh of sun today" in morning
    assert "The battery is at" in morning
    assert "until 15:00" in morning
    await house.jump(at("2026-06-10T21:01"))
    await house.minutes(12)
    assert len(phone.got) == 2
    assert phone.got[1].startswith("Today cost $")
    await house.jump(at("2026-06-11T07:01"))
    await house.minutes(1)
    assert len(phone.got) == 3


async def test_only_what_was_asked_for(house: House, phone: Phone) -> None:
    house.freezer.move_to(at("2026-06-10T06:58"))
    await house.start(want("night"))
    await house.minutes(5)
    assert phone.got == []


async def test_quiet_hours_hold_messages_back(house: House, phone: Phone) -> None:
    """Across midnight, and everything held back comes as one message."""
    options = want("morning", "night", quiet_start="20:30:00", quiet_end="08:00:00")
    house.freezer.move_to(at("2026-06-10T20:52"))
    await house.start(options)
    await house.minutes(11)  # long enough to have worked out what today cost
    await house.jump(at("2026-06-11T07:01"))
    await house.jump(at("2026-06-11T07:58"))
    assert phone.got == []
    await house.minutes(3)
    (message,) = phone.got
    night, morning = message.split("\n")
    assert night.startswith("Today cost")
    assert "sun today" in morning


async def test_quiet_hours_within_a_day(house: House, phone: Phone) -> None:
    house.freezer.move_to(at("2026-06-10T06:58"))
    await house.start(want("morning", quiet_start="13:00", quiet_end="15:00"))
    await house.minutes(3)
    assert len(phone.got) == 1


async def test_a_lasting_problem(
    hass: HomeAssistant, house: House, phone: Phone
) -> None:
    """Short hiccups are nobody's business. A note that was dismissed stays away."""
    await house.start(want("health"))
    house.silent = True
    hass.states.async_set(GRID, "unavailable")
    await house.minutes(20)
    assert phone.got == []
    assert notes(hass) == {}
    await house.minutes(15)
    (message,) = phone.got
    assert "needs a look" in message
    assert "No reading from" in notes(hass)["hecs_health"]
    persistent_notification.async_dismiss(hass, "hecs_health")
    await house.minutes(10)
    assert notes(hass) == {}
    assert len(phone.got) == 1
    await house.tick(40, seconds=600)
    assert len(phone.got) == 2  # still broken six hours later


async def test_a_solved_problem_clears_its_note(
    hass: HomeAssistant, house: House
) -> None:
    await house.start()
    house.silent = True
    hass.states.async_set(GRID, "unavailable")
    await house.minutes(35)
    assert "hecs_health" in notes(hass)
    house.silent = False
    await house.minutes(1)
    assert notes(hass) == {}


async def test_battery_low_comes_before_sunset(house: House, phone: Phone) -> None:
    """Early enough to wait with the oven, and only when it will happen."""
    house.freezer.move_to(at("2026-06-10T14:00"))
    house.soc, house.load = 30, 0.8
    await house.start(want("battery_low", plan=FLAT))
    await house.minutes(5)
    assert phone.got == []
    await house.jump(at("2026-06-10T16:30"))
    await house.minutes(10)
    (message,) = phone.got
    assert "should run low around" in message


async def test_no_battery_warning_when_it_lasts(house: House, phone: Phone) -> None:
    house.freezer.move_to(at("2026-06-10T16:30"))
    house.soc, house.load = 100, 0.2
    await house.start(want("battery_low", plan=FLAT, capacity=30.0))
    await house.minutes(10)
    assert phone.got == []


async def test_something_big_in_the_evening(house: House, phone: Phone) -> None:
    house.freezer.move_to(at("2026-06-10T19:00"))
    house.soc, house.load = 45, 4.8
    await house.start(want("high_load"))
    await house.minutes(3)
    house.load = 1.0  # a kettle is fine
    await house.minutes(2)
    house.load = 4.8
    await house.minutes(4)
    assert phone.got == []
    await house.minutes(2)
    (message,) = phone.got
    assert "4.8 kW" in message
    await house.minutes(20)
    assert len(phone.got) == 1


async def test_panels(hass: HomeAssistant, house: House, phone: Phone) -> None:
    """One string does nothing while the other one works."""
    house.freezer.move_to(at("2026-06-10T10:00"))
    house.pv = 3.0
    report = house.report

    def strings(seconds: float = 0.0) -> None:
        report(seconds)
        watts = {"unit_of_measurement": "W", "friendly_name": "Test shed"}
        hass.states.async_set("sensor.string_a", "3000", watts, force_update=True)
        hass.states.async_set("sensor.string_b", "0", watts, force_update=True)

    house.report = strings  # type: ignore[method-assign]
    await house.start(
        want("panels", solar_strings=["sensor.string_a", "sensor.string_b"])
    )
    await house.tick(120, seconds=60)
    (message,) = phone.got
    assert "Check these panels: Test shed" in message
    assert house.state("binary_sensor", "panel_fault") == "on"


async def test_appliance(hass: HomeAssistant, house: House, phone: Phone) -> None:
    """2 kW for half an hour from the grid."""
    house.battery = 0.0
    watts = {"unit_of_measurement": "W"}
    washer = "sensor.test_washer"
    hass.states.async_set(washer, "0", watts)
    house.freezer.move_to(at("2026-06-10T08:00"))
    await house.start(
        want("appliance"), [part("appliance", "wash", "Test washer", {"power": washer})]
    )
    await house.minutes(2)
    hass.states.async_set(washer, "2000", watts)
    house.extra = lambda: 2.0
    await house.minutes(1)
    assert house.state("binary_sensor", "wash_running") == "on"
    for _ in range(29):  # a plug that measures power keeps reporting it
        hass.states.async_set(washer, "2000", watts, force_update=True)
        await house.minutes(1)
    hass.states.async_set(washer, "1", watts)
    house.extra = None
    await house.minutes(4)
    assert phone.got == []  # it may only be soaking
    await house.minutes(3)
    assert phone.got == ["Test washer has finished. It used 1.0 kWh and cost $0.30."]
    assert float(house.state("sensor", "wash_last_run_cost")) == pytest.approx(0.3, 0.1)
    assert house.state("binary_sensor", "wash_running") == "off"


async def test_car_messages(hass: HomeAssistant, house: House, phone: Phone) -> None:
    """Forgotten to plug in, will not be ready, full."""

    def car(plug: str, soc: int, kw: float = 0.0) -> None:
        hass.states.async_set("device_tracker.parked", "home")
        hass.states.async_set("sensor.test_plug", plug)
        hass.states.async_set("sensor.test_soc", str(soc))
        hass.states.async_set(
            "sensor.test_car_power", str(kw), {"unit_of_measurement": "kW"}
        )

    hass.states.async_set("switch.test_charger", "off")
    house.freezer.move_to(at("2026-06-10T19:20"))
    car("disconnected", 30)
    data = {
        "name": "Test car",
        "plugged": "sensor.test_plug",
        "tracker": "device_tracker.parked",
        "soc": "sensor.test_soc",
        "power": "sensor.test_car_power",
        "switch": "switch.test_charger",
        "car_kwh": 60,
        "max_amps": 10,
    }
    await house.start(want("car"), [part("car", "car", "Test car", data)])
    await house.minutes(15)
    assert phone.got == ["Test car is at 30% and is not plugged in."]
    car("connected", 30)  # 33 kWh at 2.3 kW cannot be done by 7
    await house.call(
        "select.select_option", house.entity("select", "car_car_mode"), option="smart"
    )
    await house.minutes(10)
    assert len(phone.got) == 2
    assert "short by 07:00" in phone.got[1]
    car("connected", 79, 2.3)
    await house.minutes(1)
    car("connected", 80, 2.3)
    await house.minutes(1)
    assert phone.got[2:] == []  # a 49-point jump is doubted for five minutes
    await house.minutes(5)
    assert phone.got[2:] == ["Test car is at 80%."]


async def test_without_a_phone_it_stays_in_home_assistant(
    hass: HomeAssistant, house: House
) -> None:
    house.freezer.move_to(at("2026-06-10T06:59"))
    await house.start({"alerts": ["morning"]})
    await house.minutes(3)
    assert "sun today" in notes(hass)["hecs_message"]


@pytest.mark.parametrize("error", [HomeAssistantError, ValueError, KeyError])
async def test_notify_entities_and_a_dead_phone(
    hass: HomeAssistant,
    house: House,
    caplog: pytest.LogCaptureFixture,
    error: type[Exception],
) -> None:
    """One phone that fails, in any way, must not keep the message from the other."""
    got: list[Any] = []

    async def dead(_call: ServiceCall) -> None:
        raise error("Phone is off")

    async def send(call: ServiceCall) -> None:
        got.append((call.data["entity_id"], call.data["title"]))

    hass.services.async_register("notify", "dead_phone", dead)
    hass.services.async_register("notify", "send_message", send)
    house.freezer.move_to(at("2026-06-10T06:59"))
    await house.start(
        {"alerts": ["morning"], "notify": ["notify.dead_phone", "notify.test_tablet"]}
    )
    await house.minutes(3)
    assert got == [("notify.test_tablet", "Home energy")]
    assert "Phone is off" in caplog.text


async def test_no_message_twice_in_the_same_minute(house: House, phone: Phone) -> None:
    house.freezer.move_to(at("2026-06-10T07:00"))
    await house.start(want("morning"))
    await house.tick(60, seconds=10)
    assert len(phone.got) == 1
