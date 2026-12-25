# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a price service that fails, and special prices over complete days."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .common import FLAT, House, at
from .test_audit_cmoney_a import BARE, measured, offer
from .test_prices import LIVE, PRICE, amber, curve, owned, rate

FEED = "custom_components.hecs.price_feed"


def two_halves(start: str, price: float) -> list[dict[str, Any]]:
    """One hour of prices, in the words of all three integrations."""
    step = timedelta(minutes=30)
    first = at(start)
    return [
        {
            "start_time": (first + i * step).isoformat(),
            "end_time": (first + (i + 1) * step).isoformat(),
            "price": price,
            "per_kwh": price,
        }
        for i in range(2)
    ]


class Prices:
    """A made-up price service of one company, which can be lost."""

    def __init__(self, hass: HomeAssistant, company: str) -> None:
        """Offer the company's action and the entity that goes with it."""
        self.company = company
        self.rows = two_halves("2026-06-10T01:00", 0.12)
        self.error: Exception | None = None
        self.lost_at: list[str] = []
        if company == "amberelectric":
            amber(hass)
        else:
            owned(hass, company, "SE3-current_price")
        action = {
            "nordpool": "get_prices_for_date",
            "tibber": "get_prices",
            "amberelectric": "get_forecasts",
        }[company]
        hass.services.async_register(
            company, action, self.answer, supports_response=SupportsResponse.ONLY
        )

    async def answer(self, call: ServiceCall) -> dict[str, Any]:
        """The prices in the company's own form, or the error."""
        if self.error is not None:
            self.lost_at.append(dt_util.now().strftime("%H:%M:%S"))
            raise self.error
        if self.company == "tibber":
            return {"prices": {"Home": self.rows}}
        if self.company == "amberelectric":
            return {"forecasts": self.rows}
        if call.data["date"] != "2026-06-09":  # 01:00 here is still the 9th in Norway
            return {"SE3": []}
        keys = ("start_time", "end_time")
        return {
            "SE3": [
                {**{k: r[k] for k in keys}, "price": r["price"] * 1000}
                for r in self.rows
            ]
        }


@pytest.mark.parametrize(
    ("company", "error"),
    [
        ("nordpool", HomeAssistantError("No")),  # these two are controls
        ("nordpool", TimeoutError()),
        ("nordpool", ConnectionError("The price service is away")),
        ("tibber", ConnectionError("The price service is away")),
        ("amberelectric", ConnectionError("The price service is away")),
        ("nordpool", KeyError("odd")),
    ],
    ids=lambda x: x if isinstance(x, str) else type(x).__name__,
)
async def test_lead_101_a_lost_price_service_costs_the_live_price_only(
    hass: HomeAssistant,
    house: House,
    caplog: pytest.LogCaptureFixture,
    company: str,
    error: Exception,
) -> None:
    """Whatever a price service raises, HECS goes on with the usual price."""
    service = Prices(hass, company)
    hass.states.async_set(PRICE, "0.12")
    house.battery = 0.0  # no battery, so all the power is bought
    await house.start({**BARE, "plan": LIVE})
    assert house.state("sensor", "price") == "0.12"

    # The last known price ends at 02:00, and then the service is lost.
    service.error = error
    hass.states.async_set(PRICE, "unavailable")
    await house.jump(at("2026-06-10T02:05"))
    seen = set()
    for _ in range(22):  # to 02:16:30
        seen.add((house.state("sensor", "price"), house.state("sensor", "house_power")))
        await house.tick()
    assert seen == {("0.3", "0.5")}  # the usual price of the plan, and the meters
    assert house.hub.last_update_success
    # It is tried again after ten minutes, not at every update. Amber's action answers
    # from memory, so it is not asked while Amber's own sensor gives no price.
    silent = company == "amberelectric"
    assert service.lost_at == ([] if silent else ["02:05:00", "02:15:00"])
    # An error nobody expects is told once, and not again at the second try.
    loud = [
        r
        for r in caplog.records
        if "hecs" in r.name and r.levelname in ("WARNING", "ERROR")
    ]
    told = [(r.name, r.levelname) for r in loud]
    if isinstance(error, KeyError):
        assert told == [(FEED, "ERROR")]
        assert company in loud[0].getMessage()
        caplog.clear()
    else:
        assert told == []

    # The service is back, and so is the live price.
    service.error = None
    service.rows = two_halves("2026-06-10T02:00", 0.15)
    if silent:
        hass.states.async_set(PRICE, "0.15")
    await house.jump(at("2026-06-10T02:25"))
    assert house.state("sensor", "price") == "0.15"
    assert house.sent() == []


@pytest.mark.parametrize(
    "error",
    [HomeAssistantError("Not yet"), ConnectionError("lost")],
    ids=lambda error: type(error).__name__,
)
async def test_lead_101_todays_prices_are_kept_when_tomorrow_fails(
    hass: HomeAssistant, house: House, error: Exception
) -> None:
    """An error in the answer for tomorrow does not throw today's prices away."""
    broken = False

    async def answer(call: ServiceCall) -> dict[str, Any]:
        if broken and call.data["date"] == "2026-06-10":
            raise error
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
    # 05:30 here is 21:30 in Norway, the 22nd hour of the 9th: 0.22, now 0.72.
    # 09:30 here is 01:30 in Norway, the 2nd hour of the 10th: 0.02 as before.
    assert rate(house, at("2026-06-10T05:30")) == pytest.approx(0.72)
    assert rate(house, at("2026-06-10T09:30")) == pytest.approx(0.02)


# 9 June: 21 hours of 1 kW at 0.30 are 6.30. Three hours of 5 kW are 15 kWh.
# Free, they cost nothing: 6.30 + 1.00 = 7.30. At 0.30 they add 4.50: 11.80.
# On the offer, 36 kWh x 0.25 + 1.00 = 10.00 in both cases.
@pytest.mark.parametrize(("free", "own"), [(False, 11.80), (True, 7.30)])
async def test_lead_54_complete_days_show_what_a_free_session_cost(
    house: House, free: bool, own: float
) -> None:
    """The cost over complete days holds the special price that was paid."""
    await house.start({**BARE, "plan": FLAT}, [offer("Offer", 0.25)])
    measured(house, at("2026-06-09T00:00"), 11, 0.30)
    measured(house, at("2026-06-09T11:00"), 3, 0.0 if free else 0.30, kw=5.0, kept=free)
    measured(house, at("2026-06-09T14:00"), 10, 0.30)
    await house.jump(at("2026-06-11T01:00"))  # a new day: the periods are made again
    shown = house.attributes("sensor", "cheapest_plan")["complete_periods"]
    period = shown["this_month"]
    assert period["days"] == 1
    costs = {p["name"]: p["cost"] for p in period["costs"]}
    assert costs["Offer"] == pytest.approx(10.0)
    assert costs["Test plan"] == pytest.approx(own)
