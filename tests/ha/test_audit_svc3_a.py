# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The what-if answer, a price service that breaks on tomorrow, and battery sizes."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError

from custom_components.hecs import price_feed
from custom_components.hecs.core import savings
from custom_components.hecs.link import Reading
from custom_components.hecs.links import Links

from .common import FLAT, TOU, House, at
from .test_audit_cmoney_a import BARE, measured
from .test_links import SAVED, Pretend
from .test_prices import LIVE, PRICE, curve, owned, rate, remember

# ------------------------------------------------- the what-if answer and a stop


# The best case is worked out day by day, 8 days here. A stop during a day lets that
# day end.
@pytest.mark.parametrize("stop_at", [0, 1, 3])
async def test_lead_108_a_stop_ends_the_what_if_answer(
    house: House, monkeypatch: pytest.MonkeyPatch, stop_at: int
) -> None:
    """When HECS stops, a long what-if question ends too and says why."""
    await house.start({"plan": TOU})
    remember(house, 8, None)
    hub = house.hub
    plan_day = savings.plan_battery
    planned = 0

    def spy(*args: Any, **kwargs: Any) -> Any:
        nonlocal planned
        planned += 1
        if planned == stop_at:
            hub._closing = True  # as async_close does before anything else
        return plan_day(*args, **kwargs)

    monkeypatch.setattr(savings, "plan_battery", spy)
    if stop_at:
        with pytest.raises(ServiceValidationError, match="HECS is stopping"):
            await house.call("hecs.what_if", days=9)
        assert planned == stop_at
    else:  # control: nobody stops HECS
        answer = await house.call("hecs.what_if", days=9)
        assert answer
        assert answer["days"] == 8.0
        assert planned == 8
    hub._closing = False
    assert house.written() == []


# 3 to 9 June are 168 hours of 1 kW, bought at 0.05. The plan of now says 0.30.
@pytest.mark.parametrize(
    ("live_until", "cost"),
    [
        # All of them came before the fixed plan: 168 x 0.30.
        pytest.param("2026-06-10T00:00", 50.40, id="live-all-week"),
        # 72 hours came before it, 96 are special prices: 72 x 0.30 + 96 x 0.05.
        pytest.param("2026-06-06T00:00", 26.40, id="live-for-three-days"),
        # The house never had a live plan: 168 x 0.05.
        pytest.param(None, 8.40, id="control-never-live"),
    ],
)
async def test_lead_55_what_if_takes_no_old_live_price_for_a_special_one(
    house: House, live_until: str | None, cost: float
) -> None:
    """Hours of a former live plan are replayed at the price of the plan of now."""
    await house.start({**BARE, "plan": FLAT})
    # Kept as they are when the selling price was not known: not marked as live.
    measured(house, at("2026-06-03T00:00"), 168, 0.05, kept=True)
    if live_until:
        house.hub.live_until = at(live_until).timestamp()
    answer = await house.call("hecs.what_if", days=8)
    assert answer
    assert answer["self_use_cost"] == pytest.approx(cost)


# ------------------------------------------------------------- lead-154, part (b)


@pytest.mark.parametrize("fault", ["odd", "slow", "refused"])
async def test_lead_154_todays_prices_survive_any_fault_for_tomorrow(
    hass: HomeAssistant,
    house: House,
    caplog: pytest.LogCaptureFixture,
    fault: str,
) -> None:
    """A price service that breaks on tomorrow does not cost the prices of today.

    The control is a service that refuses in a normal way.
    """
    broken = False
    never = asyncio.Event()

    async def answer(call: ServiceCall) -> dict[str, Any]:
        if broken and call.data["date"] == "2026-06-10":
            if fault == "odd":
                raise KeyError("odd")
            if fault == "refused":
                raise ServiceValidationError("Not yet")
            house.freezer.tick(price_feed.TIMEOUT_S + 1)  # so HECS stops waiting
            await never.wait()
        start = at(f"{call.data['date']}T00:00:00+02:00")
        rows = curve(start, 24)  # 1 cent, 2 cents, and so on
        return {
            "SE3": [
                {
                    "start": s.isoformat(),
                    "end": e.isoformat(),
                    "price": (p + (0.5 if broken else 0.0)) * 1000,
                }
                for s, e, p in rows
            ]
        }

    owned(hass, "nordpool", "SE3-current_price")
    hass.services.async_register(
        "nordpool",
        "get_prices_for_date",
        answer,
        supports_response=SupportsResponse.ONLY,
    )
    hass.states.async_set(PRICE, "0.18")
    await house.start({**BARE, "plan": LIVE})
    broken = True
    await house.jump(at("2026-06-10T02:05"))
    await house.jump(at("2026-06-10T02:16"))  # and a second try
    told = [
        r.getMessage()
        for r in caplog.records
        if r.name == price_feed.__name__ and r.levelname in ("WARNING", "ERROR")
    ]
    caplog.clear()
    # 05:30 here is 21:30 in Norway, the 22nd hour of the 9th: 0.22, now 0.72.
    assert rate(house, at("2026-06-10T05:30")) == pytest.approx(0.72)
    # 09:30 here is the 2nd hour of the 10th: 0.02 as before.
    assert rate(house, at("2026-06-10T09:30")) == pytest.approx(0.02)
    odd = ["Asking nordpool for prices went wrong"]
    assert told == (odd if fault == "odd" else [])  # told once, not at each try


# ---------------------------------------------------------------------- lead-173


def _three(typed: float | None, *levels: float) -> tuple[Links, list[Pretend]]:
    """A 10 kWh battery, and two that do not say how big they are."""
    silent = [{**SAVED, "host": f"10.0.0.{n}", "capacity": None} for n in (21, 22)]
    options: dict[str, Any] = {"links": [SAVED, *silent]}
    if typed is not None:
        options["capacity"] = typed
    house = Links(options)
    pretend = [Pretend(Reading(battery=0.0, soc=level)) for level in levels]
    house.links = list(pretend)
    return house, pretend


@pytest.mark.parametrize(
    ("levels", "lowest", "highest"),
    [
        # 10 kWh at 100 % and 20 kWh at 40 %: (10 + 8) / 30, whatever each of the two is.
        pytest.param((100.0, 40.0, 40.0), 60.0, 60.0, id="the-same"),
        # The 20 kWh is somewhere from 35 to 45 %: (10 + 7) / 30 to (10 + 9) / 30.
        pytest.param((100.0, 45.0, 35.0), 56.6, 63.4, id="close"),
    ],
)
async def test_lead_173_typing_the_size_of_all_brings_the_level_back(
    levels: tuple[float, ...], lowest: float, highest: float
) -> None:
    """The owner does what the message asks, and the level is known again."""
    before, _ = _three(None, *levels)
    reading = await before.async_read()
    assert reading is not None
    assert reading.soc is None
    assert "type the size of all your batteries together" in before.problem

    after, pretend = _three(30.0, *levels)
    reading = await after.async_read()
    assert reading is not None
    assert reading.soc is not None
    assert lowest <= round(reading.soc, 6) <= highest
    assert after.problem == ""
    # The size of each one is still not known, so an order is shared out evenly.
    await after.async_send("charge", 6.0, 90, 10, 20)
    assert [p.sent for p in pretend] == [[("charge", 2.0, 90, 10, 20)]] * 3


async def test_lead_173_far_apart_the_message_asks_for_nothing_in_vain() -> None:
    """With 80 and 20 % in 20 kWh of unknown parts, no typed size gives the level.

    Of 2 and 18 kWh it is (10 + 1.6 + 3.6) / 30 = 51 %, of 18 and 2 kWh
    (10 + 14.4 + 0.4) / 30 = 83 %.
    """
    house, _ = _three(30.0, 100.0, 80.0, 20.0)
    reading = await house.async_read()
    assert reading is not None
    assert reading.soc is None
    assert "type the size" not in house.problem
    assert "until they are closer" in house.problem


async def test_lead_173_a_silent_battery_without_a_level_keeps_it_unknown() -> None:
    """Control: 20 kWh over two batteries says nothing when only one shows a level.

    The one at 0 % can be 1 kWh or 19 kWh, so the level is 91 % or 34 %.
    """
    house, pretend = _three(30.0, 100.0, 0.0, 0.0)
    house.saved[2] = {**house.saved[2], "reads": ["battery"]}
    pretend[2].reading = Reading(battery=0.0)
    reading = await house.async_read()
    assert reading is not None
    assert reading.soc is None


@pytest.mark.parametrize("typed", [10.0, 10.4], ids=["only the first", "rounded"])
async def test_lead_173_a_typed_size_without_the_others_does_not_count(
    typed: float,
) -> None:
    """Control: a total that leaves nothing for the other two is not a total."""
    house, _ = _three(typed, 100.0, 40.0, 40.0)
    reading = await house.async_read()
    assert reading is not None
    assert reading.soc is None
    assert "type the size of all your batteries together" in house.problem
