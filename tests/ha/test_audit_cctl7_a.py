# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the owner chose stays, and what HECS still has to stop is stopped."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, ServiceCall

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.loads import LoadCommand

from .common import CHARGING, FLAT, FRONIUS, MODE, NORMAL, House, at, part
from .test_audit_coord_life import OFF, charging, crash, disable, start_again, stop
from .test_audit_csafe_a import delete
from .test_audit_ctl_a import charging_then_off, options
from .test_audit_ev2_d import seconds_taken
from .test_cars import SWITCH, Charger, begin
from .test_loads import PUMP, add_pump, device, pump
from .test_safety_net import running_pump


@pytest.fixture(autouse=True)
def _no_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    """A hand back tries again at once. An entity that is away is asked only once."""
    real = asyncio.sleep
    monkeypatch.setattr("custom_components.hecs.coordinator.RELEASE_PAUSE_S", 0)
    monkeypatch.setattr("custom_components.hecs.care.STOP_SHOWN_S", 0.0)
    monkeypatch.setattr("custom_components.hecs.inverters.WAIT_AVAILABLE_S", 1)
    monkeypatch.setattr(
        "custom_components.hecs.inverters.asyncio.sleep", lambda _s: real(0)
    )


def show(house: House, mode: str) -> None:
    """The inverter's own entity shows this mode, without an order from anybody."""
    old = house.hass.states.get(MODE)
    assert old is not None
    house.hass.states.async_set(MODE, mode, old.attributes)


def on_file(house: House, storage: dict[str, Any]) -> dict[str, Any]:
    """What HECS last saved."""
    assert house.entry is not None
    data: dict[str, Any] = storage[f"{DOMAIN}.{house.entry.entry_id}"]["data"]
    return data


# --------------------------------------------------------------- lead-269


@pytest.mark.parametrize(
    ("minutes", "away"),
    [
        pytest.param(0, False, id="cut_at_once"),
        pytest.param(20, False, id="cut_after_a_regular_save"),
        pytest.param(0, True, id="inverter_back_after_hecs"),
    ],
)
async def test_lead_269_a_charge_of_the_owner_outlives_a_power_cut(
    hass: HomeAssistant,
    house: House,
    hass_storage: dict[str, Any],
    minutes: int,
    away: bool,
) -> None:
    """A mode that the owner chose after HECS let go is left alone after a restart.

    HECS charges, Control goes off and the inverter shows normal. Ten seconds later the
    owner selects a charge from the grid. Then the power fails. HECS sent two orders in
    all: the charge and the release. The third one is the owner's.
    """
    await charging_then_off(hass, house, lost=0)
    await house.tick(seconds=10)
    saved = on_file(house, hass_storage)["battery"]
    assert (saved["mode"], saved["owned"], saved["unsent"]) == ("self_use", True, False)
    await house.call("input_select.select_option", MODE, option=CHARGING)
    house.battery = 3.0
    await house.minutes(minutes)
    await crash(house, hass_storage)
    if away:
        show(house, STATE_UNAVAILABLE)
    await start_again(house)
    await house.minutes(3)
    if away:
        show(house, CHARGING)
    await house.minutes(10)
    assert options(house) == [CHARGING, NORMAL, CHARGING]
    assert house.mode == CHARGING


async def test_lead_269_a_slow_inverter_is_remembered_too(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    """The first mode shown after the release is saved, not only one shown at once."""
    await charging_then_off(hass, house, lost=1)
    assert house.mode == CHARGING  # it took the order, but shows it later
    await house.tick(seconds=10)
    show(house, NORMAL)
    await house.tick(seconds=10)
    show(house, CHARGING)  # the owner, in the inverter's own app
    house.battery = 3.0
    await crash(house, hass_storage)
    await start_again(house)
    await house.minutes(13)
    assert options(house) == [CHARGING, NORMAL]


async def test_lead_269_a_release_that_did_nothing_is_sent_again(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    """The inverter still shows the charge of HECS, so HECS still has to end it."""
    left = await charging_then_off(hass, house, lost=1000)
    await house.tick(seconds=10)
    await crash(house, hass_storage)
    house.calls.clear()
    left[0] = 0
    await start_again(house)
    await house.minutes(5)
    assert options(house) == [NORMAL]
    assert house.mode == NORMAL


@pytest.mark.parametrize("control", [True, False], ids=["control_on", "control_off"])
async def test_lead_269_a_charge_of_hecs_is_ended_after_a_power_cut(
    house: House, hass_storage: dict[str, Any], control: bool
) -> None:
    """A charge that HECS itself had running is given back once by the next start."""
    await charging(house)
    await house.minutes(16)
    await crash(house, hass_storage)
    on_file(house, hass_storage)["settings"]["control"] = control
    show(house, CHARGING)  # the cut left it so
    house.calls.clear()
    await start_again(house)
    await house.minutes(10)
    assert options(house) == [NORMAL]
    assert house.mode == NORMAL


async def test_lead_269_the_charge_of_hecs_shown_late_is_no_takeover(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    """A stop sends the release, the inverter ignores it, and the next start asks again.

    This inverter shows each mode some seconds after the order. So the charge of HECS
    itself came on the screen as a change, and must not count as somebody else's.
    """
    obeys = True

    async def late(call: ServiceCall) -> None:
        """Take the order. The test shows the mode later."""
        if call.data["option"] == NORMAL and obeys:
            show(house, NORMAL)

    await house.add_inverter()
    hass.services.async_register("input_select", "select_option", late)
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    await house.call("hecs.charge_battery", target=95, power=3, hours=10)
    await house.tick()
    assert options(house) == [CHARGING]
    show(house, CHARGING)
    await house.minutes(3)
    obeys = False
    await stop(house)
    assert house.mode == CHARGING
    on_file(house, hass_storage)["settings"]["control"] = False
    house.calls.clear()
    obeys = True
    await start_again(house)
    await house.minutes(5)
    assert options(house) == [NORMAL]
    assert house.mode == NORMAL


async def test_lead_269_a_file_of_an_older_version_acts_as_before(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    """Without a saved mode nobody can tell whose charge it is, so HECS ends it."""
    await charging_then_off(hass, house, lost=0)
    await house.tick(seconds=10)
    show(house, CHARGING)
    house.battery = 3.0
    await crash(house, hass_storage)
    on_file(house, hass_storage)["guard"].pop("modes", None)
    house.calls.clear()
    await start_again(house)
    house.battery = None
    await house.minutes(5)
    assert options(house) == [NORMAL]


# --------------------------------------------------------------- lead-270


async def running(house: House, switch: str) -> None:
    """HECS switched this pump or this charger on."""
    if switch == PUMP:
        await running_pump(house)
        return
    house.soc, house.pv = 100, 4.0
    await Charger(house).add()
    await begin(house, "2026-06-10T11:00", "solar")
    await house.minutes(8)
    assert house.hub.cars["car"].control.ours
    assert house.hass.states.is_state(SWITCH, "on")


def deaf(house: House, switch: str) -> list[bool]:
    """The switch takes the order to go off and does nothing, until this is False."""
    ignores = [True]

    async def off(_call: ServiceCall) -> None:
        if not ignores[0]:
            house.hass.states.async_set(switch, "off")

    house.hass.services.async_register("input_boolean", "turn_off", off)
    return ignores


def shows(house: House, switch: str, *states: str) -> None:
    """The switch shows these states, each five seconds after the one before."""
    for state in states:
        house.freezer.tick(5)
        house.hass.states.async_set(switch, state)


@pytest.mark.parametrize(
    ("switch", "disabled"),
    [
        pytest.param(SWITCH, True, id="charger_after_disabling"),
        pytest.param(SWITCH, False, id="charger_while_running"),
        pytest.param(PUMP, True, id="pump_after_disabling"),
        pytest.param(PUMP, False, id="pump_while_running"),
    ],
)
async def test_lead_270_a_switch_that_was_away_is_not_started_by_somebody(
    house: House, switch: str, disabled: bool
) -> None:
    """HECS started it and the stop did nothing, so HECS still has to stop it.

    In between, the switch is unavailable for five seconds and then shows on again.
    Nobody touched it, though its state now changed after the stop.
    """
    await running(house, switch)
    ignores = deaf(house, switch)
    house.calls.clear()
    await (disable(house) if disabled else house.control(on=False))
    if not house.sent(OFF):
        await house.tick()
    assert house.sent(OFF) == [(OFF, {"entity_id": switch})]
    shows(house, switch, STATE_UNAVAILABLE, "on")
    house.freezer.tick(40)  # a car is asked again after 45 seconds
    house.report()
    ignores[0] = False
    house.calls.clear()
    await delete(house)
    assert house.sent() == [(OFF, {"entity_id": switch})]
    assert house.hass.states.is_state(switch, "off")


async def test_lead_333_an_update_while_closing_does_not_hold_up_the_last_stop(
    house: House,
) -> None:
    """The stop HECS still owes goes out, whenever the last update ran."""
    await running(house, PUMP)
    ignores = deaf(house, PUMP)
    house.calls.clear()
    await house.control(on=False)
    assert house.sent(OFF) == [(OFF, {"entity_id": PUMP})]
    hub = house.hub
    assert house.entry
    await house.hass.config_entries.async_unload(house.entry.entry_id)
    await hub._async_update_data()  # one that was under way while HECS closed
    ignores[0] = False
    house.calls.clear()
    await delete(house)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]


@pytest.mark.parametrize("disabled", [True, False], ids=["disabled", "running"])
@pytest.mark.parametrize("switch", [SWITCH, PUMP], ids=["charger", "pump"])
async def test_lead_270_a_start_after_it_was_off_is_left_alone(
    house: House, switch: str, disabled: bool
) -> None:
    """The switch went off late and somebody started it again: that is not HECS's.

    It was started at the device itself, so no person stands behind the change. A
    moment without a connection after that makes no difference.
    """
    await running(house, switch)
    deaf(house, switch)
    await (disable(house) if disabled else house.control(on=False))
    shows(house, switch, "off", "on", STATE_UNAVAILABLE, "on")
    house.freezer.tick(600 if disabled else 30)
    house.report()
    house.calls.clear()
    await delete(house)
    assert house.sent() == []
    assert house.hass.states.is_state(switch, "on")


# --------------------------------------------------------------- lead-197

SILENT = "Could not switch it: no answer"


def lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    """What HECS wrote in the log about the pump, and nothing of it is left behind."""
    found = [
        r.getMessage()
        for r in caplog.records
        if r.name.startswith("custom_components.hecs") and "Test pump: " in r.message
    ]
    caplog.clear()
    return found


async def test_lead_197_a_load_that_never_answers_is_logged_once(
    house: House, caplog: pytest.LogCaptureFixture
) -> None:
    """The same failure is one line in the log, and one more after it has worked."""
    over = asyncio.Event()

    async def never(_call: ServiceCall) -> None:
        await over.wait()

    await add_pump(house)
    await house.start(parts=[pump()])
    load = house.hub.loads["pump"]
    load.command = LoadCommand(True, "Testing")
    house.hass.services.async_register("input_boolean", "turn_on", never)
    caplog.clear()
    send = house.hub._send
    for _ in range(2):
        assert await seconds_taken(house, send(load, load.apply(None))) is not None
        assert load.problem == SILENT
    assert lines(caplog) == [f"Test pump: {SILENT}"]
    load.problem = None  # it answered in between
    assert await seconds_taken(house, send(load, load.apply(None))) is not None
    assert lines(caplog) == [f"Test pump: {SILENT}"]
    over.set()


async def test_lead_197_an_unknown_error_is_logged_once(
    house: House, caplog: pytest.LogCaptureFixture
) -> None:
    """An error nobody foresaw is one line too, and another error is a new line."""
    await add_pump(house)
    await house.start(parts=[pump()])
    load = house.hub.loads["pump"]
    caplog.clear()

    async def fails(text: str) -> None:
        raise RuntimeError(text)

    for text in ("one", "one", "two"):
        await house.hub._send(load, fails(text))
        assert load.problem == f"Could not switch it: {text}"
    assert lines(caplog) == [
        "Test pump: Could not switch it: one",
        "Test pump: Could not switch it: two",
    ]


# --------------------------------------------------------------- lead-271


def fake_chargers(house: House, silent: set[str]) -> list[tuple[str, float]]:
    """Two chargers and a pump. Those in `silent` never answer, and change nothing.

    Every order is in the list returned: what for, and at what time.
    """
    asked: list[tuple[str, float]] = []
    never = asyncio.Event()
    put, on = house.hass.states.async_set, house.hass.states.is_state

    def answer(state: Callable[[ServiceCall], str]) -> Callable[..., Awaitable[None]]:
        async def service(call: ServiceCall) -> None:
            ids = call.data["entity_id"]
            entity = ids if isinstance(ids, str) else ids[0]
            asked.append((entity.partition(".")[2], house.freezer().timestamp()))
            if entity in silent:
                await never.wait()
            old = house.hass.states.get(entity)
            put(entity, state(call), old.attributes if old else {})

        return service

    register = house.hass.services.async_register
    register("input_boolean", "turn_on", answer(lambda _call: "on"))
    register("input_boolean", "turn_off", answer(lambda _call: "off"))
    register("input_number", "set_value", answer(lambda c: str(c.data["value"])))
    put(PUMP, "off")
    for key in ("one", "two"):
        put(f"input_boolean.{key}", "off")
        put(f"input_number.{key}", "32", {"min": 6, "max": 32, "step": 1})

    def charging(key: str) -> float:
        amps = house.hass.states.get(f"input_number.{key}")
        assert amps is not None
        return float(amps.state) * 0.23 if on(f"input_boolean.{key}", "on") else 0.0

    house.extra = lambda: charging("one") + charging("two") + float(on(PUMP, "on"))
    report = house.report

    def reports(seconds: float = 0.0) -> None:
        report(seconds)
        for key in ("one", "two"):
            put(f"device_tracker.{key}", "home")
            put(f"binary_sensor.{key}", "on")
            watts = {"unit_of_measurement": "W"}
            put(f"sensor.{key}", str(charging(key) * 1000), watts)

    house.report = reports  # type: ignore[method-assign]
    return asked


def a_car(key: str) -> Any:
    """A car on its own 32 A charger."""
    data = {
        "name": key,
        "tracker": f"device_tracker.{key}",
        "plugged": f"binary_sensor.{key}",
        "switch": f"input_boolean.{key}",
        "current": f"input_number.{key}",
        "power": f"sensor.{key}",
        "max_amps": 32,
    }
    return part("car", key, key, data)


@pytest.mark.parametrize("chargers", [["one"], ["one", "two"]], ids=["one", "two"])
async def test_lead_271_silent_chargers_leave_time_to_stop_the_pump(
    house: House, caplog: pytest.LogCaptureFixture, chargers: list[str]
) -> None:
    """The pump is stopped in the same update, however many chargers do not answer.

    Two cars take 7.36 kW each, the pump 1 kW and the house 0.5 kW: 16.2 kW of the 18
    that may be bought. Then the house takes 5 kW, 2.7 kW too much. Both cars have to slow
    down while the run of the pump ends. A silent charger is asked for less, and after a
    minute without an answer to stop. An update may take four minutes in all.
    """
    silent: set[str] = set()
    asked = fake_chargers(house, silent)
    house.freezer.move_to(at("2026-06-10T11:00"))
    house.battery, house.load = 0.0, 0.5
    options = {"plan": FLAT, "import_limit": 18, "has_battery": False}
    await house.start(options, [a_car("one"), a_car("two"), pump()])
    await house.control()
    for key in ("one", "two"):
        house.hub.cars[key].charge_now()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=5)
    await house.minutes(4.5)
    assert all(house.hub.cars[key].state.charging for key in ("one", "two"))
    assert house.hass.states.is_state(PUMP, "on")

    silent |= {
        f"input_{kind}.{key}" for kind in ("boolean", "number") for key in chargers
    }
    house.load = 5.0
    house.freezer.tick(60)
    house.report()
    asked.clear()
    began = house.freezer().timestamp()
    await house.hub.async_shutdown()  # no other update while this one waits
    update = asyncio.ensure_future(house.hub._async_update_data())
    for _ in range(300):
        for _ in range(100):
            await asyncio.sleep(0)
        if update.done():
            break
        house.freezer.tick(1.001)  # a hair over, or a rounding error hides a second
    await asyncio.wait({update})
    caplog.clear()  # the lines about the chargers
    for key in chargers:
        assert [name for name, _ in asked].count(key) == 2  # for less, and to stop
    assert "test_pump" in [name for name, _ in asked]
    assert asked[-1][1] - began < 240
    assert update.exception() is None
    assert house.hass.states.is_state(PUMP, "off")
    for key in chargers:
        car = house.hub.cars[key]
        assert car.problem == "Could not reach the charger: no answer"
        assert car.stopping == 2  # and it is asked again
