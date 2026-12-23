# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A car's level that sticks or drops out is carried on from the energy put in."""

from __future__ import annotations

from custom_components.hecs.core.carcare import SocCarry

from .common import FLAT, House, at, part

PLUG = "sensor.test_plug_status"
POWER = "sensor.test_car_power"
LEVEL = "sensor.test_car_level"


def watched(**data: str) -> dict[str, object]:
    """A 20 kWh car HECS only watches."""
    return {
        "name": "Test car",
        "plugged": PLUG,
        "tracker": "device_tracker.parked",
        "power": POWER,
        "soc": LEVEL,
        "car_kwh": 20,
        **data,
    }


async def start(house: House, plug: str, kw: float, level: str = "50") -> None:
    hass = house.hass

    old = house.report

    def report(seconds: float = 0.0) -> None:
        old(seconds)
        hass.states.async_set("device_tracker.parked", "home")
        hass.states.async_set(PLUG, plug)
        hass.states.async_set(POWER, str(kw * 1000), {"unit_of_measurement": "W"})
        hass.states.async_set(LEVEL, level, {"unit_of_measurement": "%"})

    house.report = report  # type: ignore[method-assign]
    house.soc = 100
    house.freezer.move_to(at("2026-06-10T20:00"))
    await house.start({"plan": FLAT}, [part("car", "car", "Test car", watched())])


def estimated(house: House) -> object:
    return house.attributes("sensor", "car_car_status")["level_estimated"]


async def test_a_stuck_level_is_carried_while_charging(house: House) -> None:
    await start(house, "charging", 2.0)
    await house.minutes(10)
    assert estimated(house) is False
    await house.minutes(20)  # 1 kWh into 20 kWh: a stuck reading
    assert estimated(house) is True
    assert house.hub.cars["car"].state.soc > 52


async def test_warming_the_car_adds_nothing(house: House) -> None:
    """Plugged in and drawing power, but the car says it is not charging."""
    await start(house, "connected", 2.0)
    await house.minutes(40)
    assert estimated(house) is False
    assert house.hub.cars["car"].state.soc == 50


async def test_without_a_status_the_power_decides(house: House) -> None:
    await start(house, "on", 0.8)  # a plug sensor that only says on or off
    await house.minutes(40)
    assert estimated(house) is False
    assert house.hub.cars["car"].state.soc == 50


async def test_without_a_status_real_power_counts(house: House) -> None:
    await start(house, "on", 2.0)
    await house.minutes(30)
    assert estimated(house) is True


async def test_a_missing_level_is_carried(house: House) -> None:
    await start(house, "charging", 2.0)
    await house.minutes(5)
    await start_missing(house)
    await house.minutes(2)
    assert house.hub.cars["car"].state.soc is not None  # held for a moment
    await house.minutes(20)
    assert estimated(house) is True
    assert house.hub.cars["car"].state.soc > 50


async def start_missing(house: House) -> None:
    old = house.report

    def report(seconds: float = 0.0) -> None:
        old(seconds)
        house.hass.states.async_set(LEVEL, "unavailable")

    house.report = report  # type: ignore[method-assign]


async def test_never_known_stays_unknown(house: House) -> None:
    await start(house, "charging", 2.0, level="unknown")
    await house.minutes(20)
    assert house.hub.cars["car"].state.soc is None
    assert estimated(house) is False


async def test_a_moving_level_is_used_as_read(house: House) -> None:
    """The usual case: nothing is estimated and the reading is used."""
    await start(house, "charging", 2.0, level="61")
    await house.minutes(3)
    assert house.hub.cars["car"].state.soc == 61
    assert estimated(house) is False


class Spy(SocCarry):
    """Notes whether each update was told the car is charging."""

    told: list[bool]

    def update(
        self,
        ts: float,
        *,
        soc: float | None,
        kw: float | None,
        charging: bool,
        pack_kwh: float,
        efficiency: float = 0.9,
    ) -> float | None:
        """Note the call, then do the work."""
        self.told.append(charging)
        return super().update(
            ts,
            soc=soc,
            kw=kw,
            charging=charging,
            pack_kwh=pack_kwh,
            efficiency=efficiency,
        )


async def test_fed_only_while_the_car_charges(house: House) -> None:
    """The car says charging, but too little power flows to call it a charge."""
    await start(house, "charging", 0.2)
    car = house.hub.cars["car"]
    spy = Spy()
    spy.told = []
    car.carry = spy
    await house.minutes(10)
    assert spy.told
    assert car.state.charging is False
    assert not any(spy.told)


async def test_fed_while_the_car_charges(house: House) -> None:
    await start(house, "charging", 2.0)
    car = house.hub.cars["car"]
    spy = Spy()
    spy.told = []
    car.carry = spy
    await house.minutes(5)
    assert spy.told
    assert all(spy.told)
