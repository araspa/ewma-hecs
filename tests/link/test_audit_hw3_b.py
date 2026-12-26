# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A Sungrow battery without a direction, and odd answers to a Huawei login."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from custom_components.hecs.link import LinkAuthError

from . import brands
from .conftest import Start
from .fake import Fake
from .helpers import connect


# Register 13000 says what the power flows do: 0x01 solar gives power, 0x02 the battery
# charges, 0x04 it discharges, 0x08 the house uses power. 13021 is the battery power in W.
@pytest.mark.parametrize(
    ("flows", "watts", "power"),
    [
        pytest.param(0x01, 2000, None, id="2_kW_and_no_direction"),
        pytest.param(0x09, -2000, None, id="a_sign_is_no_direction"),
        pytest.param(0x0F, 2000, None, id="both_directions_at_once"),
        pytest.param(0x0B, 2000, 2.0, id="control_charging"),
        pytest.param(0x0D, 2000, -2.0, id="control_discharging"),
        pytest.param(0x01, 0, 0.0, id="control_at_rest"),
        pytest.param(0x01, 30, 0.0, id="control_standby_noise"),
    ],
)
async def test_gaplink_05_battery_power_without_a_direction_is_unknown(
    start: Start, flows: int, watts: int, power: float | None
) -> None:
    """Power that flows, nobody knows which way, is unknown and not zero."""
    fake = brands.sungrow()
    fake.units[1].input.put(13000, flows).put(13021, watts)
    link = await connect(await start(fake), "sungrow")
    now = await link.read()
    await link.close()
    assert now.battery == power
    # The rest of the reading does not depend on it: 45.5 % and a house of 1.2 kW.
    assert (now.soc, now.load) == (45.5, 1.2)


class Curt(Fake):
    """An inverter that ends the login with a chosen answer."""

    ending = b""

    def login(
        self, writer: asyncio.StreamWriter, state: dict[str, Any], pdu: bytes
    ) -> bytes:
        good = super().login(writer, state, pdu)
        return bytes([0x41]) + self.ending if pdu[1] == 0x25 else good


def locked(fake: Fake, user: str = "installer") -> Fake:
    """Let nobody in without this name and a made up password."""
    fake.user, fake.password, fake.lock_reads = user, "made-up-word", True
    return fake


@pytest.mark.parametrize(
    ("ending", "says"),
    [
        pytest.param([0x25, 1, 0], "could not prove", id="yes_without_a_proof"),
        pytest.param([0x25, 2, 0, 32], "could not prove", id="control_empty_proof"),
        pytest.param([0x25, 1, 1], "refused this name", id="control_no"),
        pytest.param([0x25, 1], "refused this name", id="control_two_bytes"),
    ],
)
async def test_gaplink_06_a_login_answer_that_is_too_short(
    start: Start, ending: list[int], says: str
) -> None:
    """A login that ends in an odd way gives a plain message, not a program error."""
    fake = Curt(brands.huawei().units)
    fake.ending = bytes(ending)
    await start(locked(fake))
    with pytest.raises(LinkAuthError, match=says):
        await connect(fake, "huawei", user="installer", password="made-up-word")
    assert fake.writes == []


# The length of the whole answer has to fit in one byte. Beside the name it holds 16
# bytes of our own, two lengths and a proof of 32 bytes: 255 - 16 - 2 - 32 = 205.
@pytest.mark.parametrize(
    "name",
    ["i" * 206, "i" * 256, "\u00e9" * 103],
    ids=["206_letters", "256_letters", "103_letters_of_two_bytes"],
)
async def test_gaplink_06_a_name_that_does_not_fit(start: Start, name: str) -> None:
    """A name that is too long is a wrong login, and nothing is sent for it."""
    fake = await start(locked(brands.huawei(), name))
    with pytest.raises(LinkAuthError, match="name is too long"):
        await connect(fake, "huawei", user=name, password="made-up-word")
    assert fake.logins == 0
    assert fake.writes == []


@pytest.mark.parametrize(
    "name", ["installer", "i" * 205], ids=["installer", "205_letters"]
)
async def test_gaplink_06_a_name_that_fits_logs_in(start: Start, name: str) -> None:
    """The longest name that fits still gets in."""
    fake = await start(locked(brands.huawei(), name))
    link = await connect(fake, "huawei", user=name, password="made-up-word")
    assert (await link.read()).soc == 55.5
    assert fake.logins == 1
    await link.close()
