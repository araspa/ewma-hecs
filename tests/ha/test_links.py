# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Inverters HECS reads and controls itself, and the energy sensors that come with them."""

from __future__ import annotations

from datetime import datetime
from ipaddress import IPv4Network
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from homeassistant.core import HomeAssistant, State
from pytest_homeassistant_custom_component.common import (
    mock_restore_cache_with_extra_data,
)

from custom_components.hecs import diagnostics, links
from custom_components.hecs.link import Found, Link, LinkConfig, LinkError, Reading
from custom_components.hecs.links import Links, combine, covered, home_networks, limits

from .common import House, at

PLACE = LinkConfig(
    driver="solax", host="10.0.0.20", port=502, unit=1, user="me", password="hush"
)
MODES = ("self_use", "hold", "charge", "export")
HYBRID = Found(
    config=PLACE,
    model="Test hybrid",
    has_battery=True,
    capacity=10.0,
    max_charge=5.0,
    max_discharge=5.0,
    modes=MODES,
)
READING = Reading(pv=2.0, grid=-0.5, battery=1.0, soc=60.0, load=0.5)
SAVED = links.to_option(HYBRID, READING)


class Pretend(Link):
    """An inverter in memory."""

    def __init__(self, reading: Reading = READING) -> None:
        """Ready."""
        self.config, self.found = PLACE, HYBRID
        self.reading: Reading | Exception = reading
        self.sent: list[tuple[str, float, float, float, float]] = []
        self.refuse: Exception | None = None
        self.opened = 0
        self.closed = 0

    async def read(self) -> Reading:
        """Answer, or not."""
        if isinstance(self.reading, Exception):
            raise self.reading
        return self.reading

    async def send(
        self, mode: str, kw: float, soc_target: float, soc_min: float, minutes: float
    ) -> None:
        """Remember the order."""
        if self.refuse:
            raise self.refuse
        self.sent.append((mode, kw, soc_target, soc_min, minutes))

    async def close(self) -> None:
        """Count."""
        self.closed += 1


@pytest.fixture
def inverter(monkeypatch: pytest.MonkeyPatch) -> Pretend:
    """Every connection goes here."""
    pretend = Pretend()

    async def open_link(config: LinkConfig) -> Link:
        assert config == PLACE
        pretend.opened += 1
        return pretend

    monkeypatch.setattr(links, "open_link", open_link)
    return pretend


def direct(**more: Any) -> dict[str, Any]:
    """A house without any meter entity."""
    return {
        "links": [SAVED],
        "grid_power": [],
        "solar_power": [],
        "battery_power": [],
        "battery_soc": "",
        **more,
    }


# --------------------------------------------------------------- small parts


async def test_networks_are_private_and_small(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only home networks, and never more than 254 addresses each."""

    def card(address: str, bits: int, *, enabled: bool = True) -> dict[str, Any]:
        return {
            "enabled": enabled,
            "ipv4": [{"address": address, "network_prefix": bits}],
        }

    async def cards(_: HomeAssistant) -> list[dict[str, Any]]:
        return [
            card("10.0.0.3", 8),
            card("192.168.5.9", 25),  # privacy: ok
            card("172.16.0.9", 24, enabled=False),  # privacy: ok
            card("8.8.8.8", 24),
            card("127.0.0.1", 8),
        ]

    monkeypatch.setattr(links.network, "async_get_adapters", cards)
    assert await home_networks(hass) == [
        IPv4Network("10.0.0.0/24"),
        IPv4Network("192.168.5.0/25"),
    ]


def test_several_inverters_add_up() -> None:
    """Power adds up. The charge level counts by battery size."""
    both = combine(
        [
            (Reading(pv=1, grid=0.5, battery=1, soc=50, load=3), 10),
            (Reading(pv=2, battery=-0.5, soc=80), 5),
        ]
    )
    assert both == Reading(pv=3, grid=0.5, battery=0.5, soc=60, load=None)
    assert combine([(Reading(), 1)]) == Reading()


def test_what_is_remembered() -> None:
    """Only what the inverter really has and reads."""
    plain = links.to_option(
        Found(config=PLACE, model="Plain", has_solar=False), READING
    )
    assert plain["reads"] == ["grid", "load"]
    assert covered({"links": [plain, SAVED]}) == {
        "pv",
        "grid",
        "battery",
        "soc",
        "load",
    }
    assert covered({}) == set()
    assert limits({"links": [SAVED, SAVED, plain]}) == {
        "capacity": 20.0,
        "max_charge": 10.0,
        "max_discharge": 10.0,
    }
    assert LinkConfig.from_dict(SAVED) == PLACE
    assert "hush" not in repr(PLACE)


async def test_order_is_shared_by_size(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two batteries, one twice the other. A refusal does not stop the second."""
    big, small = Pretend(), Pretend()

    async def open_link(config: LinkConfig) -> Link:
        return big if config.host == "10.0.0.20" else small

    monkeypatch.setattr(links, "open_link", open_link)
    pair = Links({"links": [SAVED, {**SAVED, "host": "10.0.0.21", "capacity": 5.0}]})
    await pair.async_send("charge", 6, 90, 10, 20)
    assert big.sent == [("charge", 4.0, 90, 10, 20)]
    assert small.sent == [("charge", 2.0, 90, 10, 20)]
    big.refuse = LinkError("no")
    with pytest.raises(LinkError, match="no"):
        await pair.async_send("self_use", 0, 90, 10, 20)
    assert small.sent[-1][0] == "self_use"


async def test_sleeping_solar_does_not_hide_the_battery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What only the silent inverter reads is unknown. The rest is still there."""
    hybrid, roof = Pretend(), Pretend()
    roof.reading = LinkError("asleep")

    async def open_link(config: LinkConfig) -> Link:
        return hybrid if config.host == "10.0.0.20" else roof

    monkeypatch.setattr(links, "open_link", open_link)
    saved = {**SAVED, "host": "10.0.0.22", "reads": ["pv"], "modes": []}
    pair = Links({"links": [SAVED, saved]})
    assert await pair.async_read() == Reading(pv=None, grid=-0.5, battery=1.0, soc=60.0)
    assert "asleep" in pair.problem


@pytest.mark.parametrize("lost", [None, float("nan")])
async def test_missing_one_pack_does_not_show_partial_totals(
    lost: float | None,
) -> None:
    """One link still answers, but its two battery values have gone away."""
    pair = Links({"links": [SAVED, {**SAVED, "host": "10.0.0.23"}]})
    pair.links = [
        Pretend(),
        Pretend(Reading(pv=2.0, grid=-0.5, battery=lost, soc=lost, load=0.5)),
    ]
    assert await pair.async_read() == Reading(pv=4.0, grid=-0.5)
    pair.links[1] = Pretend()
    assert await pair.async_read() == Reading(pv=4.0, grid=-0.5, battery=2.0, soc=60.0)


async def test_a_silent_inverter_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    """A timeout has no words of its own, so Health still says what happened."""
    slow = Pretend()
    slow.reading = TimeoutError()

    async def open_link(config: LinkConfig) -> Link:
        return slow

    monkeypatch.setattr(links, "open_link", open_link)
    one = Links({"links": [SAVED]})
    assert await one.async_read() is None
    assert one.problem.endswith("did not answer: it took too long")


def test_must_be_able_to_go_back() -> None:
    """An inverter that can not be put back to normal is not controlled."""
    assert Links({"links": [SAVED]}).can("charge")
    assert not Links({"links": [{**SAVED, "modes": ["charge"]}]}).can("charge")
    assert not Links({"links": [{**SAVED, "modes": []}]}).can("charge")
    assert not Links({})


# ------------------------------------------------------------ a running house


async def test_read_without_any_entity(house: House, inverter: Pretend) -> None:
    """The plan works from the inverter alone, over one connection."""
    await house.start(direct())
    await house.tick(3)
    meters = house.hub.data.meters
    assert (meters.pv, meters.grid_in, meters.grid_out) == (2.0, 0.0, 0.5)
    assert (meters.batt_in, meters.batt_out, meters.soc) == (1.0, 0.0, 60.0)
    assert inverter.opened == 1
    assert not inverter.sent, "HECS must only watch until it is switched on"
    assert house.state("sensor", "grid_power") == "-0.5"
    assert house.state("sensor", "battery_level") == "60.0"
    assert house.state("sensor", "solar_power") == "2.0"
    assert house.state("sensor", "battery_power") == "1.0"
    assert float(house.state("sensor", "solar_energy")) > 0
    assert float(house.state("sensor", "grid_energy_out")) > 0
    assert float(house.state("sensor", "battery_energy_in")) > 0
    assert float(house.state("sensor", "grid_energy_in")) == 0
    assert float(house.state("sensor", "battery_energy_out")) == 0


async def test_own_sensor_wins(house: House, inverter: Pretend) -> None:
    """A sensor the owner picked is used before the inverter's own value."""
    house.pv = 4.0
    await house.start(direct(solar_power=["sensor.test_solar_power"]))
    assert house.hub.data.meters.pv == 4.0
    assert house.hub.data.meters.soc == 60.0


async def test_no_answer_is_not_zero(house: House, inverter: Pretend) -> None:
    """A silent inverter gives no reading, and the totals do not move."""
    await house.start(direct())
    await house.tick(4)
    total = house.state("sensor", "battery_energy_in")
    assert float(total) == pytest.approx(1.0 * 4 * 30 / 3600, abs=0.01)
    inverter.reading = LinkError("nobody there")
    await house.tick(2)
    meters = house.hub.data.meters
    assert (meters.grid_in, meters.soc, meters.load) == (None, None, None)
    assert house.state("sensor", "battery_level") in ("unknown", "unavailable")
    assert "nobody there" in house.hub.links.problem
    inverter.reading = READING
    await house.tick()
    assert not house.hub.links.problem
    assert float(house.state("sensor", "battery_energy_in")) == pytest.approx(
        float(total), abs=0.0001
    ), "the time without a reading must not be filled in"


async def test_totals_survive_a_restart(
    hass: HomeAssistant, house: House, inverter: Pretend
) -> None:
    """Lifetime totals never go back to zero."""
    await house.start(direct())
    entity = house.entity("sensor", "solar_energy")
    entry = house.entry
    assert entry is not None
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert inverter.closed == 1, "other programs may want the connection"
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(entity, "1234.5"),
                {"native_value": 1234.5, "native_unit_of_measurement": "kWh"},
            )
        ],
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert float(house.state("sensor", "solar_energy")) == 1234.5


async def test_control_and_hand_back(
    hass: HomeAssistant, house: House, inverter: Pretend
) -> None:
    """Switched on, a night order goes to the inverter. Unloading gives it back."""
    inverter.reading = Reading(pv=0.0, grid=0.5, battery=0.0, soc=15.0, load=0.5)
    house.load = 2.0
    await house.start(direct(inverter="direct"))
    await house.call("switch.turn_on", house.entity("switch", "control"))
    await house.call("button.press", house.entity("button", "charge_battery"))
    await house.tick(3)
    assert inverter.sent, house.hub.data
    mode, kw, target, _, minutes = inverter.sent[-1]
    assert mode == "charge"
    assert 0 < kw <= 5
    assert target > 15
    assert minutes == 20, "the order must run out by itself when HECS stops"
    assert house.entry is not None
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    assert inverter.sent[-1][0] == "self_use"


async def test_a_direct_inverter_that_refuses_an_order(
    house: House, inverter: Pretend
) -> None:
    """An order that fails on the link is reported in plain words and tried again."""
    inverter.reading = Reading(pv=0.0, grid=0.5, battery=0.0, soc=15.0, load=0.5)
    inverter.refuse = LinkError("no answer")
    house.load = 2.0
    await house.start(direct(inverter="direct"))
    await house.control()
    await house.call("button.press", house.entity("button", "charge_battery"))
    await house.tick(3)
    # A link error is a refused order. Anything else would be logged as an error,
    # and the suite fails on every error in the log.
    told = "The inverter did not take the order: no answer"
    assert house.hub.battery.problem == told
    assert inverter.sent == []
    inverter.refuse = None
    await house.minutes(1)  # a refused order goes again after a minute
    assert [order[0] for order in inverter.sent] == ["charge"]
    inverter.reading = Reading(pv=0.0, grid=3.5, battery=3.0, soc=15.0, load=0.5)
    await house.minutes(3)
    # The battery is now seen to charge, so nothing is sent again.
    assert [order[0] for order in inverter.sent] == ["charge"]
    assert house.hub.battery.problem is None


@pytest.mark.parametrize("watch_only", [False, True])
async def test_no_order_goes_to_the_inverter_without_control(
    house: House, inverter: Pretend, watch_only: bool
) -> None:
    """With control off, or Watch only on, a direct inverter gets no order at all.

    An order over a link is not an action call, so only the inverter can show it.
    """
    inverter.reading = Reading(pv=0.0, grid=0.5, battery=0.0, soc=15.0, load=0.5)
    house.load = 2.0
    # The last cheap hour before a dear day: a low battery and no sun to fill it.
    house.freezer.move_to(at("2026-06-10T05:00"))
    options = direct(inverter="direct", has_solar=False, watch_only=watch_only)
    await house.start(options)
    await house.minutes(30)
    assert house.hub.data.action == "charge", "nothing to hold back proves nothing"
    assert inverter.sent == []
    if not watch_only:  # the same house, switched on, is told to charge
        await house.control()
        await house.minutes(10)
        assert [order[0] for order in inverter.sent][:1] == ["charge"]


async def test_password_is_not_in_diagnostics(
    hass: HomeAssistant, house: House, inverter: Pretend
) -> None:
    """People post these files in public."""
    entry = await house.start(direct())
    text = str(await diagnostics.async_get_config_entry_diagnostics(hass, entry))
    for secret in ("hush", "10.0.0.20", "'me'"):
        assert secret not in text


async def test_jump_does_not_add_energy(house: House, inverter: Pretend) -> None:
    """After a long gap nobody knows what happened in it."""
    await house.start(direct())
    await house.tick(2)
    before = float(house.state("sensor", "solar_energy"))
    house.freezer.move_to(
        datetime(2026, 6, 10, 5, 0, 10, tzinfo=ZoneInfo("Australia/Brisbane"))
    )
    await house.tick()
    assert float(house.state("sensor", "solar_energy")) == pytest.approx(before)
