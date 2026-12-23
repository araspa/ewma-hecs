# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Test stale weather, alarm handling and battery-to-car charging."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall

from custom_components.hecs.coordinator import ALARM
from custom_components.hecs.core import ev

from .common import GRID, House, at, part
from .test_cars import POWER, Charger, begin, choose
from .test_loads import INDOOR, air, sunny

OUTDOOR = "sensor.test_outdoor"
SMOKE = "binary_sensor.test_smoke"
HOME = "binary_sensor.test_home"
PHONE = "notify.test_phone"
CELSIUS = {"unit_of_measurement": "°C"}


async def test_an_old_outdoor_reading_is_not_trusted(house: House) -> None:
    """A weather feed that froze still shows a normal number."""
    house.hass.states.async_set(OUTDOOR, "31", CELSIUS)
    await house.start({"outdoor_temp": OUTDOOR})
    await house.minutes(2)
    assert house.hub.data.t_out == 31
    assert "outdoor" not in house.hub.data.problems
    await house.jump(at("2026-06-10T08:01"))
    assert "7 hours" in house.hub.data.problems["outdoor"]
    assert house.hub.data.t_out != 31  # the forecast took its place
    house.hass.states.async_set(OUTDOOR, "30", CELSIUS)
    await house.tick()
    assert house.hub.data.t_out == 30
    assert "outdoor" not in house.hub.data.problems


# ----------------------------------------------------------------------- alarms


async def test_a_smoke_alarm_stops_the_air_con(house: House, sky: Any) -> None:
    unit = await sunny(house, sky)
    house.hass.states.async_set(INDOOR, "28", CELSIUS)
    house.hass.states.async_set(SMOKE, "off")
    await house.start({"indoor_temp": [INDOOR], "alarms": [SMOKE]}, [air()])
    await house.control()
    await house.minutes(5)
    assert unit.mode == "cool"
    house.hass.states.async_set(SMOKE, "on")
    await house.minutes(1)
    assert unit.mode == "off"
    assert house.state("sensor", "air_load_status") == ALARM
    assert "alarm" in house.hub.data.problems
    await house.minutes(30)
    assert unit.mode == "off"
    house.hass.states.async_set(SMOKE, "off")
    await house.minutes(20)
    assert unit.mode == "cool"
    assert "alarm" not in house.hub.data.problems


async def test_a_smoke_alarm_leaves_a_unit_started_by_hand(
    house: House, sky: Any
) -> None:
    """HECS only undoes what it did. A person may have a reason."""
    unit = await sunny(house, sky)
    unit.mode = "cool"
    unit.show()
    house.hass.states.async_set(INDOOR, "28", CELSIUS)
    house.hass.states.async_set(SMOKE, "on")
    await house.start({"indoor_temp": [INDOOR], "alarms": [SMOKE]}, [air()])
    await house.control()
    await house.minutes(5)
    assert unit.calls == []
    assert unit.mode == "cool"
    assert house.state("sensor", "air_load_status") == ALARM


async def test_a_smoke_alarm_counts_while_the_meters_are_silent(
    house: House, sky: Any
) -> None:
    """A fire can take the meters out first."""
    unit = await sunny(house, sky)
    house.hass.states.async_set(INDOOR, "28", CELSIUS)
    house.hass.states.async_set(SMOKE, "off")
    await house.start({"indoor_temp": [INDOOR], "alarms": [SMOKE]}, [air()])
    await house.control()
    await house.minutes(5)
    assert unit.mode == "cool"
    real = house.report

    def lost(seconds: float = 0) -> None:
        real(seconds)
        house.hass.states.async_set(GRID, "unavailable")

    house.report = lost
    await house.minutes(2)
    assert "Waiting" in house.state("sensor", "why")
    assert unit.mode == "cool"
    house.hass.states.async_set(SMOKE, "on")
    await house.minutes(1)
    assert unit.mode == "off"


# ------------------------------------------------------------------ empty house


@pytest.mark.parametrize(
    ("option", "soc", "runs"),
    [(False, 100, False), (True, 100, True), (True, 60, False)],
)
async def test_an_empty_house_is_cooled_only_on_sun_nobody_wants(
    house: House, sky: Any, option: bool, soc: float, runs: bool
) -> None:
    unit = await sunny(house, sky)
    house.soc = soc
    house.hass.states.async_set(INDOOR, "28", CELSIUS)
    house.hass.states.async_set(HOME, "off")
    options = {"indoor_temp": [INDOOR], "presence": HOME}
    await house.start(options, [air(empty_sun=option)])
    await house.control()
    await house.minutes(8)
    assert (unit.mode == "cool") is runs


# --------------------------------------------------------------- battery to car


@pytest.fixture
async def car(house: House) -> Charger:
    """A charger in a house whose battery is full."""
    charger = Charger(house)
    house.soc = 100
    await charger.add()
    return charger


@pytest.mark.parametrize("allowed", [False, True])
async def test_the_home_battery_may_charge_a_car(
    house: House, car: Charger, allowed: bool
) -> None:
    """Only when the owner said so, and only what the plan does not need."""
    house.pv, house.load = 0.5, 0.5
    await begin(
        house, "2026-06-10T11:00", options={"capacity": 40.0}, from_battery=allowed
    )
    assert house.state("select", "car_car_mode") == "solar"
    await house.minutes(8)
    assert car.on is allowed
    if allowed:
        assert house.state("sensor", "car_car_status") == ev.FED
        assert car.amps == 13  # 3 kW and no more
        grid = float(house.hass.states.get("sensor.test_grid_power").state)
        assert grid <= 0


async def test_a_small_battery_is_not_emptied_into_a_car(
    house: House, car: Charger
) -> None:
    """The house needs most of a 10 kWh battery overnight."""
    house.pv, house.load = 0.5, 0.5
    await begin(house, "2026-06-10T17:00", from_battery=True)
    await house.minutes(8)
    assert not car.on


# ------------------------------------------------------------- car battery size


async def test_the_car_battery_is_measured_from_a_real_charge(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    car.soc = 60
    await begin(house, "2026-06-10T11:00", "now")
    seen = house.attributes("sensor", "car_car_status")
    assert seen["battery_kwh"] == 60
    assert seen["battery_measured"] is False
    await house.minutes(125)  # 60% to 80% at 7.4 kW
    assert not car.on
    learned = house.hub.cars["car"].pack.size
    assert learned.n == 1
    assert learned.value == pytest.approx(60, rel=0.05)
    # One charge is not proof yet, and the count outlives a restart.
    assert house.attributes("sensor", "car_car_status")["battery_measured"] is False
    assert house.entry is not None
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.hub.cars["car"].pack.size.n == 1


class Liar(Charger):
    """Reports three times what it draws, like a wrong count of phases."""

    def _report(self, seconds: float = 0.0) -> None:
        super()._report(seconds)
        watts = str(round(self.kw() * 3000))
        self.house.hass.states.async_set(POWER, watts, {"unit_of_measurement": "W"})


async def test_a_car_meter_the_house_disagrees_with(house: House) -> None:
    class SinglePhase(Liar):
        def kw(self) -> float:
            # Only one phase draws power. The charger reports all three,
            # still within its rating. The house sees the actual draw.
            return super().kw() / 3

    liar = SinglePhase(house)
    house.soc = 100
    await liar.add()
    liar.soc = 20
    await begin(house, "2026-06-10T11:00", "off")
    for _ in range(6):
        await choose(house, "now")
        await house.minutes(4)
        await choose(house, "off")
        await house.minutes(3)
    assert house.attributes("sensor", "car_car_status")["house_meters_see"] == 33
    assert "33%" in house.hub.data.problems["carmeter_car"]
    assert "Test car" in house.hub.data.problems["carmeter_car"]


async def test_impossible_power_stops_our_home_session(house: House) -> None:
    """An invalid high reading cannot silently leave our charger running."""
    liar = Liar(house)
    house.soc = 100
    await liar.add()
    await begin(house, "2026-06-10T11:00", "off")
    await choose(house, "now")
    await house.minutes(1)
    assert ("on", None) in liar.said()
    assert ("off", None) in liar.said()
    assert not liar.on
    vehicle = house.hub.cars["car"]
    assert vehicle.state.home_kw == 0
    assert vehicle.control.power_fault
    assert vehicle.dump()["power_fault"] is True
    await house.minutes(4)
    assert liar.said().count(("on", None)) == 1
    assert not vehicle.can_start
    liar.plugged = False
    await house.minutes(1)
    assert not vehicle.control.power_fault
    assert not vehicle.can_start


async def test_an_honest_car_meter_is_left_alone(house: House, car: Charger) -> None:
    car.soc = 20
    await begin(house, "2026-06-10T11:00", "off")
    for _ in range(6):
        await choose(house, "now")
        await house.minutes(4)
        await choose(house, "off")
        await house.minutes(3)
    assert house.attributes("sensor", "car_car_status")["house_meters_see"] == 100
    assert "carmeter_car" not in house.hub.data.problems


# ----------------------------------------------------------------------- alerts


class Phone:
    """Collects what was sent."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Register as a notify action."""
        self.got: list[str] = []
        hass.services.async_register("notify", "test_phone", self.hear)

    async def hear(self, call: ServiceCall) -> None:
        """One message."""
        self.got.append(call.data["message"])


PARKED = {
    "name": "Test car",
    "plugged": "sensor.test_plug",
    "tracker": "device_tracker.parked",
    "soc": "sensor.test_soc",
    "power": "sensor.test_car_power",
    "switch": "switch.test_charger",
    "car_kwh": 60,
    "max_amps": 10,
}


def park(hass: HomeAssistant, plug: str, soc: int) -> None:
    """A car in the drive."""
    hass.states.async_set("switch.test_charger", "off")
    hass.states.async_set("sensor.test_plug", plug)
    hass.states.async_set("sensor.test_soc", str(soc))
    hass.states.async_set("sensor.test_car_power", "0", {"unit_of_measurement": "kW"})


async def test_sun_is_sold_past_an_unplugged_car(
    hass: HomeAssistant, house: House
) -> None:
    phone = Phone(hass)
    house.freezer.move_to(at("2026-06-10T10:00"))
    park(hass, "disconnected", 30)
    house.pv, house.soc = 5.0, 100
    options = {"notify": [PHONE], "alerts": ["car"]}
    hass.states.async_set("device_tracker.parked", "home")
    await house.start(options, [part("car", "car", "Test car", PARKED)])
    await house.minutes(8)
    assert phone.got == []
    await house.minutes(5)
    assert phone.got == [
        "Test car is home at 30% and 4.5 kW of sun is being sold. Plug it in to use it."
    ]
    await house.minutes(90)
    assert len(phone.got) == 1


@pytest.mark.parametrize(
    ("mode", "peak"), [("solar", 0.0), ("solar", 1200.0), ("smart", 0.0)]
)
async def test_a_car_waiting_for_sun_that_will_not_come(
    hass: HomeAssistant, house: House, sky: Any, mode: str, peak: float
) -> None:
    sky.peak = peak
    phone = Phone(hass)
    house.freezer.move_to(at("2026-06-10T20:30"))
    park(hass, "connected", 30)
    options = {"notify": [PHONE], "alerts": ["car"]}
    hass.states.async_set("device_tracker.parked", "home")
    await house.start(options, [part("car", "car", "Test car", PARKED)])
    await choose(house, mode)
    await house.minutes(12)
    hass.states.async_set("device_tracker.parked", "home")
    park(hass, "connected", 30)
    await house.minutes(13)
    waiting = [text for text in phone.got if "spare sun" in text]
    if mode == "smart" or peak:
        assert waiting == []  # smart charges by itself, and sun tomorrow is no dead end
        return
    assert waiting == [
        "Test car is at 30% and only charges on spare sun. The forecast has none "
        "for it before tomorrow night. Switch it to smart, or charge it now."
    ]
