# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Cars end to end: a pretend charger that obeys, or does not."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.ev import CarCommand

from .common import FLAT, FRONIUS, TOU, House, at, part

SWITCH = "input_boolean.test_charger"
AMPS = "input_number.test_amps"
POWER = "sensor.test_charger_power"
PLUG = "binary_sensor.test_plug"
LEVEL = "sensor.test_car_level"
WAKE = "input_button.test_wake"
TRACKER = "device_tracker.test_car"

CAR = {
    "name": "Test car",
    "switch": SWITCH,
    "current": AMPS,
    "power": POWER,
    "plugged": PLUG,
    "soc": LEVEL,
    "volts": 230,
    "phases": 1,
    "min_amps": 6,
    "max_amps": 32,
    "car_kwh": 60,
}


class Charger:
    """A 60 kWh car on a 32 A charger."""

    def __init__(self, house: House) -> None:
        """Plugged in and half full."""
        self.house = house
        self.soc = 50.0
        self.plugged = True
        self.obeys = True
        self.stuck_on = False
        self.full_at = 100.0
        house.extra = self.kw
        self.report = house.report
        house.report = self._report

    async def add(self) -> None:
        """Create the helpers that stand in for the charger."""
        hass = self.house.hass
        assert await async_setup_component(
            hass, "input_boolean", {"input_boolean": {"test_charger": {}}}
        )
        amps = {"min": 5, "max": 32, "step": 1, "initial": 32}
        # The inverter helpers use the same domain, so both live in one set-up.
        assert await async_setup_component(
            hass, "input_number", {"input_number": {"test_amps": amps}}
        )
        assert await async_setup_component(
            hass, "input_button", {"input_button": {"test_wake": {}}}
        )
        await hass.async_block_till_done(wait_background_tasks=True)

    @property
    def on(self) -> bool:
        """Whether the charger is switched on."""
        state = self.house.hass.states.get(SWITCH)
        return state is not None and state.state == "on"

    @property
    def amps(self) -> float:
        """What the charger is set to."""
        state = self.house.hass.states.get(AMPS)
        return float(state.state) if state else 32.0

    def kw(self) -> float:
        """What the car draws."""
        on = (self.on and self.obeys) or self.stuck_on
        if not on or not self.plugged or self.soc >= self.full_at:
            return 0.0
        return self.amps * 0.23

    def _report(self, seconds: float = 0.0) -> None:
        self.report(seconds)
        kw = self.kw()
        self.soc = min(self.soc + kw * seconds / 3600 / 60 * 90, 100.0)
        put = self.house.hass.states.async_set
        put(POWER, str(round(kw * 1000)), {"unit_of_measurement": "W"})
        put(PLUG, "on" if self.plugged else "off")
        put(LEVEL, f"{self.soc:.2f}", {"unit_of_measurement": "%"})

    def said(self) -> list[tuple[str, Any]]:
        """What HECS told the charger, shortly."""
        names = {
            "input_boolean.turn_on": "on",
            "input_boolean.turn_off": "off",
            "input_number.set_value": "amps",
            "input_button.press": "wake",
        }
        return [
            (names[name], data.get("value"))
            for name, data in self.house.calls
            if name in names
        ]


@pytest.fixture
async def car(house: House) -> Charger:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Charger(house)
    house.soc = 100
    await charger.add()
    return charger


async def begin(house: House, when: str, mode: str | None = None, **data: Any) -> None:
    """Set the house up with one car and control on."""
    house.freezer.move_to(at(when))
    plan = data.pop("plan", FLAT)
    options = data.pop("options", {})
    parts = [part("car", "car", data.get("name", "Test car"), {**CAR, **data})]
    await house.start({"plan": plan, **options}, parts)
    await house.control()
    if mode:
        await choose(house, mode)


async def choose(house: House, mode: str) -> None:
    """Pick a mode, as a person would."""
    await house.call(
        "select.select_option", house.entity("select", "car_car_mode"), option=mode
    )


async def test_solar_follows_the_sun(house: House, car: Charger) -> None:
    """Starts on real spare sun, follows it, rides through a cloud, then stops."""
    house.pv, house.load = 0.5, 0.5
    await begin(house, "2026-06-10T11:00")
    assert house.state("select", "car_car_mode") == "solar"
    await house.minutes(5)
    assert car.said() == []
    house.pv = 4.0  # 3.5 kW spare is 15 A
    await house.tick()
    assert not car.on
    await house.minutes(5)
    assert car.on
    assert car.said()[:2] == [("amps", 15.0), ("on", None)]
    house.pv = 3.0
    await house.minutes(4)
    assert car.amps == 10
    assert float(house.hass.states.get("sensor.test_grid_power").state) <= 0
    house.pv = 0.5  # a cloud
    await house.minutes(1.5)
    house.pv = 3.0
    await house.minutes(3)
    assert car.on
    house.pv = 0.5  # the sun is gone
    await house.minutes(8)
    assert not car.on
    # A charge started by hand later should not crawl at 6 A.
    assert car.amps == 32
    count = len(car.said())
    await house.minutes(20)
    assert len(car.said()) == count


async def test_watch_only_never_touches_the_car(house: House, car: Charger) -> None:
    house.pv = 5.0
    await begin(house, "2026-06-10T11:00", "now")
    await house.control(False)
    await choose(house, "solar")
    house.calls.clear()
    await house.minutes(10)
    assert car.said() == []
    assert "control is off" in house.state("sensor", "car_car_status")
    with pytest.raises(HomeAssistantError, match="control first"):
        await house.call("button.press", house.entity("button", "car_charge_now"))


async def test_watch_only_says_it_is_only_watching(house: House, car: Charger) -> None:
    """In Watch only the status says so, and what HECS would have done."""
    house.pv = 5.0
    house.freezer.move_to(at("2026-06-10T11:00"))
    parts = [part("car", "car", "Test car", CAR)]
    await house.start({"plan": FLAT, "watch_only": True}, parts)
    house.calls.clear()
    await house.minutes(5)
    assert car.said() == []
    status = house.state("sensor", "car_car_status")
    assert status == "Watching only: spare sun could charge it now"
    car.plugged = False
    await house.minutes(2)
    assert house.state("sensor", "car_car_status") == "Watching only: not plugged in"
    assert car.said() == []


async def test_off_leaves_a_charge_it_did_not_start(house: House, car: Charger) -> None:
    await begin(house, "2026-06-10T11:00", "off")
    await house.call("input_boolean.turn_on", SWITCH)
    house.calls.clear()
    await house.minutes(10)
    assert car.said() == []
    await choose(house, "solar")  # still not ours
    await house.minutes(10)
    assert car.said() == []
    assert car.on
    assert "else" in house.state("sensor", "car_car_status").lower()


async def test_now_runs_to_the_target_and_stops(house: House, car: Charger) -> None:
    car.soc = 75
    await begin(house, "2026-06-10T20:00", "now")
    await house.minutes(2)
    assert car.on
    assert car.amps == 32
    await house.tick(40, seconds=60)
    assert car.said()[-2:] == [("off", None), ("amps", 32.0)]
    assert 80 <= car.soc < 81
    assert "80%" in house.state("sensor", "car_car_status")


async def test_now_respects_the_main_breaker(house: House, car: Charger) -> None:
    house.load, house.battery = 1.0, 0.0
    await begin(
        house,
        "2026-06-10T20:00",
        "now",
        options={"import_limit": 6, "has_battery": False},
    )
    await house.minutes(3)
    assert car.amps == 21  # 5 kW
    house.load = 3.5
    await house.tick(2)
    assert car.amps == 10
    house.load = 5.5  # not even 6 A fits
    await house.tick(2)
    assert not car.on
    assert "power limit" in house.state("sensor", "car_car_status")


async def test_charge_now_goes_back_to_the_old_mode(house: House, car: Charger) -> None:
    await begin(house, "2026-06-10T20:00")
    await house.call("button.press", house.entity("button", "car_charge_now"))
    await house.minutes(2)
    assert car.on
    assert house.state("select", "car_car_mode") == "now"
    car.plugged = False
    await house.minutes(1)
    assert house.state("select", "car_car_mode") == "solar"


async def test_charge_car_action(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    await begin(house, "2026-06-10T20:00")
    assert house.entry
    device = next(
        d.id
        for d in dr.async_entries_for_config_entry(
            dr.async_get(hass), house.entry.entry_id
        )
        if any(i == (DOMAIN, f"{house.entry.entry_id}_car") for i in d.identifiers)
    )
    with pytest.raises(Exception, match="target"):
        await house.call("hecs.charge_car", device_id=device, target=15)
    await house.call("hecs.charge_car", device_id=device, target=20)
    await house.tick()
    number = hass.states.get(house.entity("number", "car_car_target"))
    assert number
    assert float(number.state) == number.attributes["min"] == 20
    await house.call("hecs.charge_car", device_id=device, target=90)
    await house.minutes(2)
    assert car.on
    assert house.state("number", "car_car_target") == "90.0"
    car.plugged = False
    await house.minutes(1)
    with pytest.raises(HomeAssistantError, match="not plugged in"):
        await house.call("hecs.charge_car", device_id=device)
    with pytest.raises(ServiceValidationError, match="Test car"):
        await house.call("hecs.charge_car", device_id="something else")


async def test_cheap_waits_for_the_cheap_hours(house: House, car: Charger) -> None:
    await begin(house, "2026-06-10T23:00", "cheap", plan=TOU)
    await house.minutes(30)
    assert car.said() == []
    await house.jump(at("2026-06-11T00:02"))
    await house.minutes(2)
    assert car.on
    assert "cheap" in house.state("sensor", "car_car_status").lower()
    await house.jump(at("2026-06-11T06:02"))
    await house.minutes(8)
    assert not car.on


async def test_smart_is_ready_on_time(house: House, car: Charger) -> None:
    car.soc = 70  # 6.7 kWh from the wall: under an hour
    await begin(house, "2026-06-10T18:00", "smart", plan=TOU)
    await house.call(
        "time.set_value", house.entity("time", "car_ready_by"), time="05:00:00"
    )
    await house.minutes(6)
    assert car.said() == []  # dear now
    starts = at(house.state("sensor", "car_next_start"))
    assert at("2026-06-11T00:00") <= starts < at("2026-06-11T05:00")
    await house.jump(at("2026-06-10T23:55"))
    await house.tick(150, seconds=120)
    assert car.soc >= 79.5
    assert not car.on


async def test_a_car_that_sleeps_is_woken_then_reported(
    house: House, car: Charger
) -> None:
    car.obeys = False
    await begin(house, "2026-06-10T20:00", "now", wake=WAKE)
    await house.minutes(10)
    said = [word for word, _ in car.said()]
    assert said.count("on") == 3
    assert said.count("wake") == 2  # only from the second try
    assert house.state("binary_sensor", "problem") == "on"
    assert "did not start charging" in house.state("sensor", "health")
    car.obeys = True
    await house.minutes(2)
    assert house.state("binary_sensor", "problem") == "off"


async def test_a_stop_is_repeated(house: House, car: Charger) -> None:
    await begin(house, "2026-06-10T20:00", "now")
    await house.minutes(2)
    car.stuck_on = True
    house.calls.clear()
    await choose(house, "off")
    await house.minutes(10)
    said = [word for word, _ in car.said()]
    assert said.count("off") == 3  # and then it is left alone


async def test_a_lost_message_is_sent_again(
    hass: HomeAssistant, house: House, car: Charger, caplog: pytest.LogCaptureFixture
) -> None:
    """Turning down protects the breaker, so a failed try must not be forgotten."""
    broken = False
    amps = 32.0

    async def set_value(call: ServiceCall) -> None:
        nonlocal amps
        if broken:
            raise HomeAssistantError("No answer")
        amps = call.data["value"]
        hass.states.async_set(AMPS, str(amps), {"min": 5, "max": 32})

    hass.services.async_register("input_number", "set_value", set_value)
    house.load, house.battery = 1.0, 0.0
    await begin(
        house,
        "2026-06-10T20:00",
        "now",
        options={"import_limit": 6, "has_battery": False},
    )
    await house.minutes(3)
    assert car.amps == 21
    broken = True
    house.load = 3.5
    await house.minutes(2)
    assert "Could not reach the charger" in house.state("sensor", "health")
    broken = False
    await house.minutes(1)
    assert car.amps == 10
    await house.minutes(1)
    assert house.state("binary_sensor", "problem") == "off"


async def test_a_charge_is_still_ours_after_a_restart(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    house.pv, house.load = 4.0, 0.5
    await begin(house, "2026-06-10T11:00")
    await house.minutes(6)
    assert car.on
    assert house.entry
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    house.pv = 0.3
    await house.minutes(10)
    assert not car.on


async def test_a_car_that_is_out(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    hass.states.async_set("device_tracker.test_car", "not_home")
    house.pv = 5.0
    await begin(house, "2026-06-10T11:00", tracker="device_tracker.test_car")
    await house.minutes(6)
    assert car.said() == []
    assert house.state("sensor", "car_car_status") == "Car is away"


@pytest.mark.parametrize("location", [None, "unknown", "unavailable", "not_home"])
async def test_tracked_car_requires_home(
    hass: HomeAssistant, house: House, car: Charger, location: str | None
) -> None:
    """Missing or away means no actions, bookings or queued charge-now requests."""
    if location:
        hass.states.async_set(TRACKER, location)
    house.pv = 6.0
    await begin(house, "2026-06-10T11:00", "smart", tracker=TRACKER, wake=WAKE)
    await house.minutes(4)
    vehicle = house.hub.cars["car"]
    assert vehicle.key not in house.hub.bookings
    assert car.said() == []
    if location != "not_home":
        assert "location is unknown" in vehicle.command.reason
    with pytest.raises(HomeAssistantError, match="at home"):
        await house.hub.async_charge_car(vehicle.key, 95)
    with pytest.raises(HomeAssistantError, match="at home"):
        await choose(house, "now")
    assert vehicle.mode == "smart"
    assert vehicle.target_soc == 80
    hass.states.async_set(TRACKER, "home")
    await house.tick()
    await choose(house, "now")
    await house.minutes(1)
    assert car.on


async def test_tracked_stop_retry_after_departure(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    """A cached home reading cannot authorise a queued stop or an amps reset."""
    hass.states.async_set(TRACKER, "home")
    car.stuck_on = True
    await begin(house, "2026-06-10T20:00", tracker=TRACKER)
    vehicle = house.hub.cars["car"]
    assert vehicle.state.home
    assert vehicle.state.charging
    vehicle.stopping = 2
    vehicle.command = CarCommand(None, 0, "Stopped")
    hass.states.async_set(TRACKER, "not_home")
    await vehicle.apply(house.freezer().timestamp(), None)
    assert vehicle.stopping == 0
    await house.minutes(2)
    hass.states.async_set(TRACKER, "home")
    await house.minutes(2)
    assert car.said() == []


async def test_tracked_location_changes_during_start(
    hass: HomeAssistant, house: House, car: Charger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The car can leave during the first of a pair of writes."""
    tracker = "binary_sensor.test_at_home"
    hass.states.async_set(tracker, "on")
    await begin(house, "2026-06-10T20:00", tracker=tracker)
    vehicle = house.hub.cars["car"]
    set_amps = vehicle._set_amps

    async def leave(amps: int, context: Any) -> None:
        await set_amps(amps, context)
        hass.states.async_set(tracker, "unavailable")

    monkeypatch.setattr(vehicle, "_set_amps", leave)
    vehicle.command = CarCommand(True, 16, "Testing")
    await vehicle.apply(house.freezer().timestamp(), None)
    assert car.said() == [("amps", 16.0)]


async def test_your_own_actions(hass: HomeAssistant, house: House) -> None:
    """No switch, no amps entity: just two lists of actions."""
    heard: list[tuple[str, Any]] = []

    async def listen(call: ServiceCall) -> None:
        heard.append((call.service, call.data.get("amps")))
        hass.states.async_set(PLUG, "charging" if call.service == "go" else "connected")

    hass.services.async_register("test_charger", "go", listen)
    hass.services.async_register("test_charger", "halt", listen)
    hass.states.async_set(PLUG, "connected")
    data = {
        "name": "Test car",
        "plugged": PLUG,
        "start_actions": [
            {"action": "test_charger.go", "data": {"amps": "{{ amps }}"}}
        ],
        "stop_actions": [{"action": "test_charger.halt"}],
        "max_amps": 16,
    }
    house.freezer.move_to(at("2026-06-10T20:00"))
    await house.start({"plan": FLAT}, [part("car", "car", "Test car", data)])
    await house.control()
    await choose(house, "now")
    await house.minutes(2)
    assert heard == [("go", 16)]
    await choose(house, "off")
    await house.minutes(2)
    assert heard == [("go", 16), ("halt", None)]


async def test_two_cars_share_the_sun(hass: HomeAssistant, house: House) -> None:
    """The emptier one first, and never more than there is."""
    for key in ("one", "two"):
        hass.states.async_set(f"sensor.{key}_plug", "connected")
    hass.states.async_set("sensor.one_soc", "70")
    hass.states.async_set("sensor.two_soc", "40")
    told: list[tuple[str, float]] = []

    async def listen(call: ServiceCall) -> None:
        told.append((call.data["car"], call.data["amps"]))

    hass.services.async_register("test_charger", "go", listen)

    def one(key: str) -> Any:
        data = {
            "name": key,
            "plugged": f"sensor.{key}_plug",
            "soc": f"sensor.{key}_soc",
            "start_actions": [
                {
                    "action": "test_charger.go",
                    "data": {"car": key, "amps": "{{ amps }}"},
                }
            ],
            "stop_actions": [{"action": "test_charger.go", "data": {"car": key}}],
        }
        return part("car", key, key, data)

    house.freezer.move_to(at("2026-06-10T11:00"))
    house.soc, house.pv, house.load = 100, 2.5, 0.5
    await house.start({"plan": FLAT}, [one("one"), one("two")])
    await house.control()
    await house.minutes(2.5)
    assert told == [("two", 8)]


async def test_the_battery_keeps_out_of_a_car_on_cheap_power(
    house: House, car: Charger
) -> None:
    """A car charging on bought power never empties the home battery."""
    await house.add_inverter()
    await begin(house, "2026-06-11T00:02", "cheap", plan=TOU, options=FRONIUS)
    await house.minutes(6)
    assert car.on
    status = house.state("sensor", "car_car_status")
    assert house.state("sensor", "why") == (
        "Keeping the battery for the house while Test car charges"
    ), status
    assert house.state("sensor", "battery_action") == "hold"
    await choose(house, "off")
    await house.minutes(6)
    assert house.state("sensor", "battery_action") != "hold"


async def test_the_battery_hold_follows_a_car_that_pauses(
    house: House, car: Charger
) -> None:
    """A car that stops and starts again is not fed by the battery meanwhile."""
    await house.add_inverter()
    await begin(house, "2026-06-11T00:02", "cheap", plan=TOU, options=FRONIUS)
    await house.minutes(6)
    assert house.state("sensor", "battery_action") == "hold"
    car.obeys = False  # the car pauses by itself
    await house.minutes(2)
    assert house.state("sensor", "battery_action") != "hold"
    car.obeys = True  # and draws again: the hold must not wait its turn
    await house.minutes(1)
    assert house.state("sensor", "battery_action") == "hold"


async def test_a_car_that_does_not_charge_does_not_keep_the_battery(
    house: House, car: Charger
) -> None:
    """Asked to start is not charging: the house keeps its battery then."""
    car.obeys = False
    await house.add_inverter()
    await begin(house, "2026-06-11T00:02", "cheap", plan=TOU, options=FRONIUS)
    await house.minutes(6)
    assert car.on
    assert house.state("sensor", "battery_action") != "hold"
    assert "Keeping the battery" not in house.state("sensor", "why")
