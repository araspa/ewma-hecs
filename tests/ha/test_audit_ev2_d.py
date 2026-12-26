# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Chargers that say something new, answer late or not at all, and our own switch."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs import readings
from custom_components.hecs.core.ev import CarCommand
from custom_components.hecs.core.loads import LoadCommand
from custom_components.hecs.devices import Car

from .common import House, at
from .test_audit_cctl_b import STOP, charge_now
from .test_audit_coord_learn import an_hour_of_charging
from .test_audit_ev2_a import LOGGER, broken
from .test_audit_ev_b import PLACE, Wallbox, cheap_night
from .test_cars import AMPS, CAR, LEVEL, PLUG, SWITCH, TRACKER, begin
from .test_loads import CLIMATE, PUMP, Air, add_pump, air, pump

ON = "input_boolean.turn_on"


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


# ----------------------------------------------------------------------- lead-50


@pytest.mark.parametrize(
    "word",
    [
        "Charging",  # control: a word HECS knows, so the car's power is taken out
        "Charging (solar)",
    ],
)
async def test_lead_50_a_charge_under_an_unknown_word_is_not_house_use(
    hass: HomeAssistant, house: House, box: Wallbox, word: str
) -> None:
    """A status word HECS does not know is no proof that the car does not charge.

    The house used 0.5 kWh in the hour and the car 7.36. A new house assumes
    18 / 24 = 0.75, so anything over 1 means the car was learned as house use.
    It plays a whole hour, as HECS learns from nothing shorter, so it is slow.
    """

    def tell() -> None:
        hass.states.async_set(TRACKER, "home", force_update=True)
        hass.states.async_set(SWITCH, "on")
        hass.states.async_set(PLUG, word)

    hass.states.async_set(TRACKER, "home")
    kwh = await an_hour_of_charging(house, box, tell, tracker=TRACKER, power=None)
    assert kwh < 1.0


@pytest.mark.parametrize(
    ("word", "charging"),
    [
        ("Charging (solar)", None),
        ("Balancing", None),
        ("Charging", True),  # the rest are controls
        ("Paused", False),
        ("Not charging", False),
        ("Preparing", False),
        ("Available", False),
    ],
)
async def test_lead_50_only_a_known_word_says_whether_the_car_charges(
    hass: HomeAssistant, word: str, charging: bool | None
) -> None:
    """An unknown word is unknown. It confirms neither a charge nor a stop."""
    car = Car(hass, "car", {**CAR, "power": None, "switch": None, "current": None})
    hass.states.async_set(PLACE, "home")
    hass.states.async_set(PLUG, word)
    hass.states.async_set(LEVEL, "50", {"unit_of_measurement": "%"})
    assert readings.is_charging(hass, PLUG) is charging
    car.read(1000.0)
    car.sent_at = 0.0  # a stop was sent before this status came in
    assert car._stop_confirmed() is (word in ("Paused", "Preparing"))


# --------------------------------------------------------------------- gapcar-05


class LateLevel(Wallbox):
    """A car that shows its battery level ten minutes late."""

    more = 0.0

    def __init__(self, house: House) -> None:
        """Nothing shown yet."""
        super().__init__(house)
        self.levels: list[float] = []

    def _report(self, seconds: float = 0.0) -> None:
        super()._report(seconds)
        self.levels = [*self.levels, self.soc][-21:]  # 20 updates of 30 seconds
        shown = f"{self.levels[0] + self.more:.2f}"
        self.house.hass.states.async_set(LEVEL, shown, {"unit_of_measurement": "%"})


@pytest.mark.parametrize("leaves", [False, True])
async def test_gapcar_05_the_last_level_counts_only_while_the_car_is_here(
    house: House, leaves: bool
) -> None:
    """The size is measured with the last level, but not with one from elsewhere.

    By hand: 7.36 kW with a tenth lost is 6.62 kW into 60 kWh, 0.184 points a
    minute. Shown ten minutes late, the level is 1.84 points short at the stop.
    From 62 to 81.84 is 19.84 points, but it looks like 18: 60 x 19.84 / 18 = 66.
    Fifteen points take over an hour of updates to charge, so it is slow.
    """
    box = LateLevel(house)
    house.soc = 100
    await box.add()
    await cheap_night(house, box, soc=62)
    for _ in range(300):
        await house.tick()
        if not box.on:
            break
    await house.tick()
    size = house.hub.cars["car"].pack.size
    assert size.n == 1
    counted = size.value
    assert counted == pytest.approx(66, rel=0.02)
    if leaves:
        box.plugged, box.place, box.more = False, "not_home", 10.0
        await house.minutes(2)
        box.place = "home"
    await house.minutes(12)
    size = house.hub.cars["car"].pack.size
    assert size.n == 1
    assert size.value == pytest.approx(counted if leaves else 60, rel=0.01)


# ----------------------------------------------- lead-39, request of fix-coordsafe


async def seconds_taken(house: House, work: Awaitable[Any]) -> int | None:
    """How long this takes on the clock of the house. None: not within 100 s."""
    await house.hub.async_shutdown()  # no update of its own while this one waits
    task = asyncio.ensure_future(work)
    for second in range(100):
        for _ in range(100):
            if task.done():
                await task
                return second
            await asyncio.sleep(0)
        house.freezer.tick(1.001)  # a hair over, or a rounding error hides a second
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    return None


@pytest.fixture
async def silent(house: House) -> AsyncIterator[Callable[[str], None]]:
    """Makes an action that does not come back until the test is over."""
    over = asyncio.Event()

    async def never(call: ServiceCall) -> None:
        await over.wait()

    def silence(name: str) -> None:
        domain, _, service = name.partition(".")
        house.hass.services.async_register(domain, service, never)

    yield silence
    over.set()


@pytest.mark.parametrize(
    ("kind", "action"),
    [
        ("pump", ON),
        ("air", "climate.set_hvac_mode"),
        ("air", "climate.set_temperature"),
    ],
)
async def test_lead_39_a_load_that_never_answers_is_left_after_30_s(
    hass: HomeAssistant,
    house: House,
    silent: Callable[[str], None],
    kind: str,
    action: str,
) -> None:
    """One silent load cannot hold up the update of the whole house.

    The order goes out as in an update, which leaves a load after half a minute.
    """
    await add_pump(house)
    Air(hass)
    await house.start(parts=[pump(), air()])
    load = house.hub.loads[kind]
    assert load.data["entity"] == {"pump": PUMP, "air": CLIMATE}[kind]
    load.command, load.cooling = LoadCommand(True, "Testing"), True
    send = house.hub._send
    assert await seconds_taken(house, send(load, load.apply(None))) == 0  # control
    assert load.problem is None
    silent(action)
    assert await seconds_taken(house, send(load, load.apply(None))) == 30
    assert load.problem == "Could not switch it: no answer"


async def test_lead_39_a_start_action_that_never_answers_is_given_a_minute(
    house: House, box: Wallbox, silent: Callable[[str], None]
) -> None:
    """The owner's own charger actions get no more time than a switch."""
    start = [{"action": ON, "target": {"entity_id": SWITCH}}]
    await begin(house, "2026-06-10T11:00", start_actions=start)
    car = house.hub.cars["car"]
    silent(ON)
    car.command = CarCommand(True, 32, "Testing")
    now = house.freezer().timestamp()
    assert await seconds_taken(house, car.apply(now, None)) == 60
    assert car.problem == "Could not reach the charger: no answer"


async def test_lead_39_a_current_that_is_never_confirmed_ends_the_charge(
    house: House, box: Wallbox, silent: Callable[[str], None]
) -> None:
    """A charge that must slow down is stopped when the charger does not answer."""
    await cheap_night(house, box, soc=30)  # at 32 A
    silent("input_number.set_value")
    car = house.hub.cars["car"]
    car.command = CarCommand(True, 10, "Less room")
    now = house.freezer().timestamp()
    assert await seconds_taken(house, car.apply(now, None)) == 60
    assert box.said() == [("amps", 10.0), ("off", None)]
    assert not box.on


# ------------------------------------------------- lead-90, request of fix-loads7


async def test_lead_90_the_same_failure_is_logged_once(
    house: House, caplog: pytest.LogCaptureFixture
) -> None:
    """A plug that stays away is one line in the log, and one more after it worked."""
    await add_pump(house)
    await house.start(parts=[pump()])
    load = house.hub.loads["pump"]
    load.command = LoadCommand(True, "Testing")

    async def lines(error: Exception, tries: int) -> list[str]:
        broken(house, ON, PUMP, error)
        caplog.clear()
        for _ in range(tries):
            await load.apply(None)
        return [r.getMessage() for r in caplog.records if r.name == LOGGER]

    away = "Test pump: Could not switch it: The plug is away"
    refused = "Test pump: Could not switch it: No"
    assert await lines(HomeAssistantError("The plug is away"), 3) == [away]
    assert await lines(HomeAssistantError("No"), 2) == [refused]  # that is news
    assert load.problem == "Could not switch it: No"
    broken(house, ON, "input_boolean.none", HomeAssistantError("No"))
    await load.apply(None)
    assert load.problem is None
    assert await lines(HomeAssistantError("No"), 2) == [refused]  # so is this


# ------------------------------------------------- lead-75, request of fix-testq3


@pytest.mark.parametrize("mode", ["smart", "off"])
async def test_lead_75_a_switch_left_on_does_not_charge_at_the_dear_price(
    house: House, box: Wallbox, mode: str
) -> None:
    """HECS switched it on, so HECS stops it when the car is back and plugged in.

    Smart, 40 % at 17:00 the next day, 80 % wanted by 07:00: the cheap night has room
    for it, so nothing is due at the peak price of 0.60. In mode Off, HECS sends
    nothing at all.
    """
    await charge_now(house, box)
    box.plugged, box.place = False, "not_home"  # both within one update
    await house.minutes(5)
    await house.call(
        "select.select_option", house.entity("select", "car_car_mode"), option=mode
    )
    house.calls.clear()
    await house.jump(at("2026-06-11T17:00"))
    assert box.said() == []  # a car that is away is never commanded
    # The tracker is slower than the cable, so home and plugged in show together.
    box.plugged, box.place = True, "home"
    before = box.soc
    await house.minutes(10)
    if mode == "off":
        assert box.said() == []
        return
    assert box.said()[:1] == STOP
    assert not box.on
    assert box.soc - before < 0.5


async def test_lead_75_a_switch_touched_while_we_were_out_is_not_ours(
    house: House, box: Wallbox
) -> None:
    """Somebody who turned it off and on again wants this charge."""
    await charge_now(house, box)
    box.plugged, box.place = False, "not_home"
    await house.minutes(5)
    await house.call("input_boolean.turn_off", SWITCH)
    await house.minutes(1)
    await house.call(ON, SWITCH)
    house.calls.clear()
    await house.jump(at("2026-06-11T17:00"))
    box.plugged, box.place = True, "home"
    await house.minutes(10)
    assert box.said() == []
    assert box.on
    assert house.hass.states.get(AMPS) is not None
