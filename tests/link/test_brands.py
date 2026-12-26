# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What every make is taken for, what it reads, and the exact orders it gets."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from custom_components.hecs.link import (
    DRIVERS,
    LinkAuthError,
    LinkError,
    Reading,
    probe,
)
from custom_components.hecs.link import huawei as huawei_driver
from custom_components.hecs.link.solax import kind_of

from . import brands
from .conftest import Start
from .fake import Fake, near, words
from .helpers import connect, reading, say, to

ALL = (SELF_USE, HOLD, CHARGE, EXPORT)


@pytest.mark.parametrize(
    ("make", "driver", "model", "size", "most", "modes", "values"),
    [
        (
            brands.solax, "solax", "SolaX X3 hybrid (generation 4)",
            12.0, (5.0, 6.0), ALL, reading(3.0, 0.5, 2.0, 64, 1.4),
        ),
        (
            brands.huawei, "huawei", "Huawei SUN2000-5KTL-L1",
            10.0, (5.0, 4.5), ALL, reading(4.0, -1.2, 1.5, 55.5, 1.2),
        ),
        (
            brands.sungrow, "sungrow", "Sungrow SH5.0RS",
            9.6, (6.6, 6.6), ALL, reading(4.2, -1.0, 2.0, 45.5, 1.2),
        ),
        (
            brands.sigenergy, "sigenergy", "SigenStor EC 10.0 TP",
            16.12, (12.0, 14.4), ALL, reading(6.0, 0.4, 3.0, 72.0, 3.4),
        ),
        (
            brands.goodwe, "goodwe", "GoodWe GW10K-ET", None, (10.0, 10.0),
            (SELF_USE, HOLD, CHARGE), reading(2.2, -0.6, -0.9, 48, 2.5),
        ),
        (
            brands.victron, "victron", "Victron GX",
            None, (None, None), ALL, reading(1.5, 0.2, -1.0, 70, 2.7),
        ),
        (
            brands.fronius, "sunspec", "Fronius Symo GEN24 8.0 Plus",
            10.24, (5.12, 5.12), ALL, reading(3.0, 0.3, -0.8, 60.0, 4.0),
        ),
        (
            brands.solaredge, "sunspec", "SolarEdge SE5000H",
            9.7, (5.0, 4.8), (), reading(3.5, -0.7, 1.0, 81.5, 1.7),
        ),
        (
            brands.sma, "sunspec", "SMA STP 6.0",
            None, (None, None), (), reading(3.1, None, None, None, None),
        ),
    ],
)  # fmt: skip
async def test_find_and_read(
    start: Start,
    make: Callable[[], Fake],
    driver: str,
    model: str,
    size: float | None,
    most: tuple[float | None, float | None],
    modes: tuple[str, ...],
    values: Reading,
) -> None:
    fake = await start(make())
    found = await probe(to(fake))
    assert (found.config.driver, found.model) == (driver, model)
    assert found.config.port == fake.port
    assert found.config.unit in DRIVERS[driver].units
    assert found.config.name == model
    assert found.config.serial
    assert not found.needs_login
    assert found.capacity == size
    assert (found.max_charge, found.max_discharge) == most
    assert found.has_battery == (values.soc is not None)
    assert found.modes == modes
    assert found.note

    link = await connect(fake, driver)
    assert await link.read() == values
    assert link.found == found
    assert all(link.can(m) for m in modes)
    await link.close()
    assert not fake.writes  # looking and reading never changes anything


@pytest.mark.parametrize("driver", DRIVERS)
def test_every_driver_explains_itself(driver: str) -> None:
    d = DRIVERS[driver]
    assert d.key == driver
    assert d.name
    assert d.ports
    assert len(d.hint) > 40
    assert not {"—", "-", "/"} & set(d.hint)


@pytest.mark.parametrize(
    ("driver", "make"),
    [
        ("solax", lambda: brands.solax("H3UE0TEST00001")),
        ("huawei", lambda: brands.huawei(battery=False)),
        ("sungrow", lambda: brands.sungrow(battery=False)),
        ("goodwe", lambda: brands.goodwe(battery=False)),
        ("victron", lambda: brands.victron(management=3)),
        ("sunspec", brands.solaredge),
    ],
)
async def test_read_only_makes_refuse_orders(
    start: Start, driver: str, make: Callable[[], Fake]
) -> None:
    fake = await start(make())
    link = await connect(fake, driver)
    assert link.found.modes == ()
    assert link.found.note
    assert (await link.read()).pv is not None
    with pytest.raises(LinkError):
        await say(link, CHARGE, 1)
    assert not fake.writes
    await link.close()


# ---- SolaX --------------------------------------------------------------------


def solax_order(mode: int, seconds: int, push: int = 0) -> tuple[int, list[int]]:
    return 0x7C, [mode, 1, *[0] * 10, seconds, push & 0xFFFF, push >> 16 & 0xFFFF]


async def test_solax_orders(start: Start) -> None:
    fake = await start(brands.solax())
    link = await connect(fake)
    await say(link, CHARGE, 3.5)
    await say(link, EXPORT, 2.5, minutes=10)
    await say(link, HOLD)
    await say(link, SELF_USE)
    assert fake.orders == [
        solax_order(4, 1200, -3500),
        solax_order(4, 600, 2500),
        solax_order(7, 1200),
        (0x7C, [0] * 13),
    ]
    assert {f for f, _, _ in fake.writes} == {16}  # always in one go
    await say(link, CHARGE, 50)  # never more than the battery takes
    assert fake.orders[-1] == solax_order(4, 1200, -5000)
    await say(link, CHARGE, 1, minutes=100000)
    assert fake.orders[-1][1][12] == 28800
    with pytest.raises(LinkError):
        await say(link, CHARGE, 1, minutes=0)
    await link.close()


async def test_solax_later_generation(start: Start) -> None:
    fake = await start(brands.solax("H35A0TEST00001"))
    link = await connect(fake)
    assert link.found.model == "SolaX X3 hybrid (generation 5)"
    # The phases are added up, and so are the third input and the second battery.
    assert await link.read() == reading(3.7, 0.5, 2.5, 64, 1.5)
    await link.close()


async def test_solax_two_batteries_report_the_level_of_both(start: Start) -> None:
    # Source: wills106/homeassistant-solax-modbus, plugin_solax.py. The inverter has a
    # level for the second battery (input 0x12D) and one for both (input 0x12E).
    fake = brands.solax("H35A0TEST00001")
    fake.units[1].input.put(0x12D, 30, 47)
    link = await connect(await start(fake))
    assert (await link.read()).soc == 47
    fake.units[1].input.put(0x12D, 30, 0)  # no level for both: the lower one counts
    assert (await link.read()).soc == 30
    fake.units[1].input.put(0x12D, 0, 0)  # no second battery: the first one alone
    assert (await link.read()).soc == 64
    del fake.units[1].input[0x12D], fake.units[1].input[0x12E]  # not known at all
    assert (await link.read()).soc == 64
    await link.close()


async def test_solax_without_the_newer_registers(start: Start) -> None:
    fake = brands.solax("H35A0TEST00001")
    for address in range(0x124, 0x12A):
        del fake.units[1].input[address]
    fake.units[1].input.put(0x3A, 0, 0)
    link = await connect(await start(fake))
    assert link.found.capacity == 11.5  # the battery's own word for it
    assert await link.read() == reading(3.0, 0.5, 2.0, 64, 1.5)
    await link.close()


async def test_solax_battery_only_and_no_battery(start: Start) -> None:
    link = await connect(await start(brands.solax("F34000TEST0001")))
    assert not link.found.has_solar
    assert (await link.read()).pv is None
    await link.close()
    link = await connect(await start(brands.solax(battery=False)))
    assert not link.found.has_battery
    assert link.found.modes == ()
    assert await link.read() == reading(3.0, 0.5, None, None, 1.4)
    await link.close()


async def test_solax_locked(start: Start) -> None:
    fake = brands.solax()
    unit = fake.units[1]
    unit.input.put(0x54, 0)
    unit.no_write[0x7C] = 4
    link = await connect(await start(fake))
    with pytest.raises(LinkAuthError, match="locked"):
        await say(link, HOLD)
    assert not fake.writes  # no code is ever guessed
    await link.close()
    link = await connect(fake, password="abc")
    with pytest.raises(LinkAuthError, match="number"):
        await say(link, HOLD)
    await link.close()
    link = await connect(fake, password="4321")
    with pytest.raises(LinkAuthError, match="did not accept"):
        await say(link, HOLD)
    assert fake.orders == [(0, [4321])]
    await link.close()


async def test_solax_unlocks_with_the_owners_code(start: Start) -> None:
    fake = brands.solax()
    unit = fake.units[1]
    unit.input.put(0x54, 0)
    unit.no_write[0x7C] = 4

    def unlock(address: int, values: list[int]) -> None:
        if (address, values) == (0, [4321]):
            unit.input.put(0x54, 1)
            unit.no_write.clear()

    fake.on_write = unlock
    link = await connect(await start(fake), password="4321")
    await say(link, HOLD)
    assert fake.orders == [(0, [4321]), solax_order(7, 1200)]
    await link.close()


async def test_solax_refusal_that_is_no_lock(start: Start) -> None:
    fake = brands.solax()
    fake.units[1].no_write[0x7C] = 3
    link = await connect(await start(fake))
    with pytest.raises(LinkError, match="did not accept this value"):
        await say(link, HOLD)
    await link.close()


async def test_solax_series_that_is_too_new(start: Start) -> None:
    fake = brands.solax("ZZ9X00TEST0001")
    with pytest.raises(LinkError):
        await connect(await start(fake))
    fake.units[1].holding.put(0x07, words("solax", 7))
    link = await connect(await start(fake))
    assert link.found.modes == ()
    assert "ZZ9X00" in link.found.note
    assert await link.read() == reading(3.0, 0.5, 2.0, 64.0, None)
    await link.close()


async def test_solax_without_a_battery_that_is_too_new(start: Start) -> None:
    fake = brands.solax("ZZ9X00TEST0001", battery=False)
    fake.units[1].holding.put(0x07, words("solax", 7))
    with pytest.raises(LinkError):
        await connect(await start(fake))


def test_solax_serial_numbers() -> None:
    kind = kind_of("H34A00TEST0001")
    assert kind
    assert (kind.generation, kind.phases, kind.solar) == (4, 3, True)
    assert kind_of("XX0000TEST0001") is None
    assert kind_of("H3") is None
    kind = kind_of("F43000TEST0001")
    assert kind
    assert not kind.solar


# ---- Huawei and iStore ----------------------------------------------------------

START = [(47083, [20]), (47246, [0])]


async def test_huawei_orders(start: Start) -> None:
    fake = await start(brands.huawei())
    link = await connect(fake)
    await say(link, CHARGE, 3)
    assert fake.orders == [(47247, [0, 3000]), *START, (47100, [1])]
    fake.writes.clear()
    await say(link, EXPORT, 2)
    assert fake.orders == [(47249, [0, 2000]), *START, (47100, [2])]
    fake.writes.clear()
    await say(link, HOLD)
    assert fake.orders == [(47100, [0]), (47077, [0, 0])]
    fake.writes.clear()
    await say(link, HOLD)  # given again: the saved setting is not written again
    assert fake.orders == [(47100, [0])]
    fake.writes.clear()
    await say(link, SELF_USE)  # back to what the owner had
    assert fake.orders == [(47100, [0]), (47077, [0, 4000])]
    fake.writes.clear()
    await say(link, SELF_USE)
    assert fake.orders == [(47100, [0])]
    await link.close()


async def test_huawei_hold_then_restart_then_charge(start: Start) -> None:
    fake = await start(brands.huawei())
    link = await connect(fake)
    await say(link, HOLD)
    await link.close()
    fake.writes.clear()
    link = await connect(fake)  # does not know what the limit was
    link.set_up_kw = 4.5
    await say(link, CHARGE, 1)
    assert fake.orders[0] == (47077, [0, 4500])  # the most the battery did at set-up
    assert fake.orders[-1] == (47100, [1])
    await link.close()


async def test_huawei_says_so_when_it_can_not_give_the_limit_back(start: Start) -> None:
    fake = brands.huawei()
    fake.units[1].holding.put(47077, 0, 0).put(37048, 0, 0)
    link = await connect(await start(fake))
    with pytest.raises(LinkError, match="maximum discharge power"):
        await say(link, SELF_USE)
    assert fake.orders == [(47100, [0])]  # the forced order is stopped all the same
    await link.close()


async def test_huawei_that_does_not_say_its_discharge_limit_is_not_held(
    start: Start,
) -> None:
    # The hold is a write of the discharge limit. If the limit can not be read, saying
    # "held" would be a lie, so the order has to fail loudly.
    fake = brands.huawei()
    del fake.units[1].holding[47077], fake.units[1].holding[47078]
    link = await connect(await start(fake))
    with pytest.raises(LinkError, match="cannot be held"):
        await say(link, HOLD)
    await link.close()


async def test_huawei_on_slave_id_zero(start: Start) -> None:
    # Source: wlcrs/huawei_solar README. On the inverter's own network the slave id is
    # typically 0, on a dongle 1.
    fake = brands.huawei()
    fake.units = {0: fake.units[1]}
    fake = await start(fake)
    found = await probe(to(fake))
    assert found.config.driver == "huawei"
    assert found.config.unit == 0
    link = await connect(fake, "huawei")
    assert (await link.read()).pv == 4.0
    await link.close()


async def test_huawei_without_a_meter_and_grid_charging_off(start: Start) -> None:
    fake = brands.huawei(meter=False)
    fake.units[1].holding.put(47087, 0)
    link = await connect(await start(fake))
    assert "Charge from grid" in link.found.note
    assert "No power meter" in link.found.note
    values = await link.read()
    assert (values.grid, values.load, values.pv) == (None, None, 4.0)
    await link.close()


async def test_huawei_at_night(start: Start) -> None:
    fake = brands.huawei()
    fake.units[1].holding.put(32064, 0x7FFF, 0xFFFF).put(37765, 0xFFFF, 0xFC18)
    link = await connect(await start(fake))
    values = await link.read()
    assert values.pv is None
    assert values.battery == -1.0
    await link.close()


@pytest.fixture
async def locked(start: Start, monkeypatch: pytest.MonkeyPatch) -> Fake:
    """An iStore inverter on its own port, with a login."""
    fake = brands.huawei(model="IS-GYB-5000-1PH")
    fake.user, fake.password = "someone", "made-up-word"
    fake.lock_writes = True
    await start(fake)
    monkeypatch.setattr(huawei_driver, "LOGIN_PORT", fake.port)
    return fake


async def test_istore_without_a_login(locked: Fake) -> None:
    found = await probe(to(locked))
    assert found.model == "IS-GYB-5000-1PH"
    assert found.needs_login
    assert found.has_battery
    assert found.modes == ()
    assert "login" in found.note
    link = await connect(locked)
    assert (await link.read()).soc == 55.5  # still worth reading
    await link.close()


async def test_istore_that_tells_nothing_without_a_login(locked: Fake) -> None:
    locked.lock_reads = True
    found = await probe(to(locked))
    assert found.needs_login
    assert found.config.driver == "huawei"
    assert "iStore" in found.model


async def test_istore_with_a_login(locked: Fake) -> None:
    locked.lock_reads = True
    found = await probe(to(locked, user="someone", password="made-up-word"))
    assert not found.needs_login
    assert found.modes == ALL
    assert found.config.password == "made-up-word"
    assert "made-up-word" not in repr(found)
    link = await connect(locked, "huawei", user="someone", password="made-up-word")
    await link.read()
    assert (6, 49999, [1]) in locked.writes  # keeps the login alive
    await say(link, CHARGE, 1)
    assert locked.orders[-1] == (47100, [1])
    # The login runs out: it logs in again by itself, for an order and for a reading.
    logins = locked.logins
    locked.inside.clear()
    await say(link, SELF_USE)
    assert locked.orders[-1] == (47100, [0])
    assert locked.logins == logins + 1
    locked.inside.clear()
    assert (await link.read()).soc == 55.5
    assert locked.logins == logins + 2
    # The connection drops: it connects and logs in again.
    locked.hang_up()
    assert (await link.read()).soc == 55.5
    assert locked.logins == logins + 3
    await link.close()


@pytest.mark.parametrize(
    ("user", "password"), [("someone", "wrong"), ("nobody", "made-up-word")]
)
async def test_istore_refuses_a_wrong_login(
    locked: Fake, user: str, password: str
) -> None:
    with pytest.raises(LinkAuthError) as err:
        await probe(to(locked, user=user, password=password))
    assert password not in str(err.value)
    assert locked.logins == 1  # asked once, never tried again
    assert not locked.writes


async def test_istore_must_know_the_password_too(
    locked: Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    honest = locked.login

    def liar(*args: object) -> bytes:
        answer = honest(*args)  # type: ignore[arg-type]
        return answer[:5] + b"\1" * 32 if answer[1] == 0x25 else answer

    monkeypatch.setattr(locked, "login", liar)
    with pytest.raises(LinkAuthError, match="prove"):
        await probe(to(locked, user="someone", password="made-up-word"))


async def test_huawei_dongle_that_wants_a_login(start: Start) -> None:
    fake = brands.huawei()
    fake.units[1].no_write = {47247: 0x80}
    link = await connect(await start(fake))
    with pytest.raises(LinkAuthError, match="installer login"):
        await say(link, CHARGE, 1)
    await link.close()


# ---- SunSpec ----------------------------------------------------------------------


def places(fake: Fake, *steps: tuple[int, int]) -> list[tuple[int, list[int]]]:
    at = brands.fronius_storage_at(fake)
    return [(at + place, [near(value)]) for place, value in steps]


async def test_fronius_orders(start: Start) -> None:
    fake = await start(brands.fronius())
    link = await connect(fake)
    await say(link, CHARGE, 2.56)
    assert fake.orders == places(
        fake, (17, 1), (13, 10000), (12, -5000), (15, 1200), (5, 2)
    )
    fake.writes.clear()
    await say(link, EXPORT, 1.28)
    assert fake.orders == places(fake, (12, 10000), (13, -2500), (15, 1200), (5, 1))
    fake.writes.clear()
    await say(link, HOLD)
    assert fake.orders == places(fake, (13, 10000), (12, 0), (15, 1200), (5, 2))
    fake.writes.clear()
    await say(link, SELF_USE)
    # Place 17 was 0 before the first order, so that is given back too.
    assert fake.orders == places(fake, (13, 10000), (12, 10000), (5, 0), (17, 0))
    assert "runs out by itself" in link.found.note
    await link.close()


async def test_fronius_without_a_time_limit(start: Start) -> None:
    fake = await start(brands.fronius(revert=False))
    link = await connect(fake)
    assert "no time limit" in link.found.note
    await say(link, HOLD)
    assert fake.orders == places(fake, (13, 10000), (12, 0), (5, 2))
    await link.close()


async def test_fronius_with_floats(start: Start) -> None:
    link = await connect(await start(brands.fronius(floats=True)))
    assert await link.read() == reading(3.0, 0.3, -0.8, 60.0, 4.0)
    await link.close()


async def test_fronius_with_a_nonsense_scale(start: Start) -> None:
    fake = await start(brands.fronius())
    link = await connect(fake)
    at = brands.fronius_storage_at(fake)
    fake.units[1].holding.put(at + 25, 0x8000).put(at + 22, 30)
    assert (await link.read()).soc is None
    with pytest.raises(LinkError):
        await say(link, CHARGE, 1)
    assert not fake.writes
    await link.close()


async def test_sunspec_meter_alone_is_no_inverter(start: Start) -> None:
    fake = brands.fronius()
    fake.units = {1: fake.units[200]}
    await start(fake)
    with pytest.raises(LinkError, match="not an inverter we know"):
        await probe(to(fake))


async def test_solaredge_without_a_battery(start: Start) -> None:
    fake = brands.solaredge()
    h = fake.units[1].holding
    for address in range(0xE140, 0xE186):
        h.pop(address, None)
    link = await connect(await start(fake))
    assert not link.found.has_battery
    assert await link.read() == reading(2.5, -0.7, None, None, 1.7)
    await link.close()


# ---- Sungrow ------------------------------------------------------------------------


async def test_sungrow_orders(start: Start) -> None:
    fake = await start(brands.sungrow())
    link = await connect(fake)
    await say(link, CHARGE, 3)
    assert fake.orders == [(13051, [3000]), (13050, [0xAA]), (13049, [2])]
    fake.writes.clear()
    await say(link, EXPORT, 2)
    assert fake.orders == [(13051, [2000]), (13050, [0xBB]), (13049, [2])]
    fake.writes.clear()
    await say(link, HOLD)
    assert fake.orders == [(33047, [1]), (13050, [0xCC]), (13049, [0])]
    fake.writes.clear()
    await say(link, HOLD)
    assert fake.orders == [(13050, [0xCC]), (13049, [0])]
    fake.writes.clear()
    await say(link, SELF_USE)
    assert fake.orders == [(13050, [0xCC]), (13049, [0]), (33047, [660])]
    await link.close()


async def test_sungrow_after_a_restart_while_holding(start: Start) -> None:
    fake = brands.sungrow()
    fake.units[1].holding.put(33047, 1)
    link = await connect(await start(fake))
    await say(link, SELF_USE)
    assert fake.orders[-1] == (33047, [660])
    await link.close()


@pytest.mark.parametrize(
    ("flows", "raw", "power"), [(4, -1500, -1.5), (4, 1500, -1.5), (2, -1500, 1.5)]
)
async def test_sungrow_battery_direction(
    start: Start, flows: int, raw: int, power: float
) -> None:
    fake = brands.sungrow()
    fake.units[1].input.put(13000, flows).put(13021, raw)
    link = await connect(await start(fake))
    assert (await link.read()).battery == power
    await link.close()


async def test_sungrow_without_a_discharge_limit(start: Start) -> None:
    fake = brands.sungrow()
    del fake.units[1].holding[33047]
    link = await connect(await start(fake))
    await say(link, CHARGE, 1)
    assert fake.orders[-1] == (13049, [2])
    fake.writes.clear()
    with pytest.raises(LinkError):
        await say(link, HOLD)
    assert not fake.writes
    await link.close()


# ---- Sigenergy ------------------------------------------------------------------------


async def test_sigenergy_orders(start: Start) -> None:
    fake = await start(brands.sigenergy())
    link = await connect(fake)
    await say(link, CHARGE, 10)
    assert fake.orders == [(40032, [0, 10000]), (40031, [3]), (40029, [1])]
    fake.writes.clear()
    await say(link, EXPORT, 5)
    assert fake.orders == [(40034, [0, 5000]), (40031, [6]), (40029, [1])]
    fake.writes.clear()
    await say(link, HOLD)
    assert fake.orders == [(40031, [1]), (40029, [1])]
    fake.writes.clear()
    await say(link, SELF_USE)
    assert fake.orders == [(40031, [2]), (40029, [0])]
    await link.close()


async def test_sigenergy_as_holding_registers(start: Start) -> None:
    fake = brands.sigenergy()
    for unit in fake.units.values():
        unit.holding.update(unit.input)
        unit.input.clear()
    for address in (30194, 30284):
        fake.units[247].holding.put(address, 0x7FFF, 0xFFFF)
    link = await connect(await start(fake))
    assert await link.read() == reading(5.0, 0.4, 3.0, 72.0, 2.4)
    await link.close()


async def test_sigenergy_with_only_the_system_unit(start: Start) -> None:
    fake = brands.sigenergy()
    del fake.units[1]
    assert (await probe(to(await start(fake)))).model == "Sigenergy"


# ---- Victron -----------------------------------------------------------------------------


async def test_victron_orders(start: Start) -> None:
    fake = await start(brands.victron())
    link = await connect(fake)
    # The house uses 1.2 kW more than the sun gives.
    await say(link, CHARGE, 3)
    assert fake.orders == [(2702, [100]), (2700, [4200])]
    fake.writes.clear()
    await say(link, EXPORT, 2)
    assert fake.orders == [(2702, [100]), (2700, [near(-800)])]
    fake.writes.clear()
    await say(link, HOLD)
    assert fake.orders == [(2700, [50]), (2704, [0]), (2702, [0])]
    fake.writes.clear()
    await say(link, SELF_USE)
    assert fake.orders == [(2704, [500]), (2702, [100])]
    await say(link, CHARGE, 100)
    assert fake.orders[-1] == (2700, [32000])
    await link.close()


async def test_victron_after_a_restart(start: Start) -> None:
    fake = brands.victron()
    fake.units[100].holding.put(2700, 5000)
    link = await connect(await start(fake))
    await say(link, SELF_USE)
    assert fake.orders == [(2700, [50]), (2702, [100])]
    await link.close()
    fake.units[100].holding.put(2700, 20)  # the owner's own value is left alone
    fake.writes.clear()
    link = await connect(fake)
    await say(link, SELF_USE)
    assert fake.orders == [(2702, [100])]
    await link.close()


async def test_victron_gives_back_the_owners_discharge_limit(start: Start) -> None:
    fake = brands.victron()
    fake.units[100].holding.put(2702, 60)
    link = await connect(await start(fake))
    await say(link, HOLD)
    await say(link, HOLD)
    await say(link, SELF_USE)
    assert [v for a, v in fake.orders if a == 2702] == [[0], [0], [60]]
    await link.close()


async def test_victron_without_house_power(start: Start) -> None:
    fake = brands.victron()
    link = await connect(await start(fake))
    fake.units[100].holding.put(817, 0xFFFF, 0xFFFF, 0xFFFF)
    with pytest.raises(LinkError, match="house"):
        await say(link, CHARGE, 1)
    assert not fake.writes
    await link.close()


# ---- GoodWe ------------------------------------------------------------------------------


async def test_goodwe_orders(start: Start) -> None:
    fake = await start(brands.goodwe())
    link = await connect(fake)
    await say(link, CHARGE, 4)
    await say(link, HOLD)
    await say(link, SELF_USE)
    assert fake.orders == [
        (47512, [4000]), (47511, [2]),
        (47512, [0]), (47511, [2]),
        (47512, [0]), (47511, [1]),
    ]  # fmt: skip
    with pytest.raises(LinkError):
        await say(link, EXPORT, 1)
    await link.close()


async def test_an_unknown_model_is_not_taken_for_one_we_know(start: Start) -> None:
    fake = await start(brands.huawei(model="SOMETHING ELSE"))
    with pytest.raises(LinkError):
        await probe(to(fake, "huawei"))
    fake = brands.solax()
    fake.units[1].holding.put(0, words("ZZ0000TEST0001", 7))
    await start(fake)
    with pytest.raises(LinkError):
        await probe(to(fake, "solax"))
