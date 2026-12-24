# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Find my plan (Australia): the published plans, read without sending the postcode.

Every retailer, plan and price here is made up. The shapes follow the published
energy product data, as in tests/core/test_cdr.py. No test touches the network:
each answer comes from the mocked web session.
"""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.hecs import plan_lookup
from custom_components.hecs.const import (
    CDR_PLANS_PATH,
    CDR_REGISTER,
    CDR_USER_AGENT,
    DOMAIN,
)

from .common import BASE
from .test_config_flow import (  # noqa: F401  (the fixture keeps HECS from starting)
    EN,
    _do_not_start,
    part,
    settings,
    to_plan,
)

BASE_URI = "https://plans.example.com.au/test"
PLANS = BASE_URI + CDR_PLANS_PATH
POSTCODE = "4999"  # made up; must never leave the house
PLAN_ID = "TEST1@EME"
WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI"]
WEEKENDS = ["SAT", "SUN"]

REGISTER = {
    "data": [
        {
            "brandName": "Test Power",
            "productBaseUri": BASE_URI + "/",
            "industries": ["energy"],
        },
        {"brandName": "Plain Power", "productBaseUri": "http://plain.example.com.au"},
    ]
}


def listed(plan_id: str, name: str, postcodes: list[str]) -> dict[str, Any]:
    """One plan in a retailer's list."""
    return {
        "planId": plan_id,
        "displayName": name,
        "brand": "test-power",
        "brandName": "Test Power",
        "type": "MARKET",
        "fuelType": "ELECTRICITY",
        "customerType": "RESIDENTIAL",
        "geography": {"distributors": ["Grid Co"], "includedPostcodes": postcodes},
    }


def page(*plans: dict[str, Any], total: int = 1) -> dict[str, Any]:
    """One page of the list."""
    return {"data": {"plans": list(plans)}, "meta": {"totalPages": total}}


def rates(price: str) -> dict[str, Any]:
    """One price for every kWh."""
    return {"rates": [{"unitPrice": price, "measureUnit": "KWH"}], "period": "P1D"}


# Cheap on weekdays, dear all weekend: the weekend price has no times, so all day.
DETAIL = {
    "data": {
        "planId": PLAN_ID,
        "displayName": "Test Saver",
        "electricityContract": {
            "pricingModel": "TIME_OF_USE",
            "timeZone": "LOCAL",
            "tariffPeriod": [
                {
                    "startDate": "01-01",
                    "endDate": "12-31",
                    "dailySupplyCharge": "1.0",
                    "rateBlockUType": "timeOfUseRates",
                    "timeOfUseRates": [
                        {
                            "type": "OFF_PEAK",
                            **rates("0.2"),
                            "timeOfUse": [
                                {
                                    "days": WEEKDAYS,
                                    "startTime": "00:00",
                                    "endTime": "23:59",
                                }
                            ],
                        },
                        {
                            "type": "PEAK",
                            **rates("0.5"),
                            "timeOfUse": [{"days": WEEKENDS}],
                        },
                    ],
                }
            ],
            "solarFeedInTariff": [
                {
                    "displayName": "Feed-in",
                    "scheme": "CURRENT",
                    "payerType": "RETAILER",
                    "tariffUType": "singleTariff",
                    "singleTariff": rates("0.05"),
                }
            ],
        },
    }
}


@pytest.fixture
async def australia(hass: HomeAssistant, place: str) -> None:
    """A house in Australia."""
    await hass.config.async_update(country="AU")


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """HECS, already set up but not running."""
    made = MockConfigEntry(domain=DOMAIN, title="HECS", options=dict(BASE))
    made.add_to_hass(hass)
    return made


def published(mock: AiohttpClientMocker, *pages: dict[str, Any]) -> None:
    """The register, one retailer's list and one plan, as the web would answer."""
    mock.get(CDR_REGISTER, json=REGISTER)
    for number, body in reversed(list(enumerate(pages, 1))):
        mock.get(PLANS, params={"page": str(number)}, json=body)
    mock.get(f"{PLANS}/{PLAN_ID}", json=DETAIL)


def nothing_sent(mock: AiohttpClientMocker) -> None:
    """The postcode is in no address, header or body, and only our headers go."""
    for method, url, data, headers in mock.mock_calls:
        assert method == "GET"
        assert str(url).startswith("https://")
        assert POSTCODE not in str(url)
        assert POSTCODE not in str(data)
        assert POSTCODE not in str(headers)
        assert set(headers) == {"x-v", "x-min-v", "User-Agent"}
        assert headers["User-Agent"] == CDR_USER_AGENT


THE_PLANS = (
    listed(PLAN_ID, "Test Saver", [POSTCODE]),
    listed("FAR@EME", "Far Away", ["2000"]),
)


# ------------------------------------------------------------------ the wizard


async def test_find_my_plan_fills_the_prices(
    hass: HomeAssistant, australia: None, aioclient_mock: AiohttpClientMocker
) -> None:
    """Retailer and postcode, pick a plan, and its prices fill the normal form."""
    published(aioclient_mock, page(*THE_PLANS, total=2), page())
    walk = await to_plan(hass)
    await walk.answer("plan", template="find", price_unit="small")
    assert walk.step == "plan_find"
    await walk.answer("plan_find", retailer="Test Power", postcode=f" {POSTCODE} ")
    assert walk.step == "plan_pick"
    labels = walk.result["data_schema"].schema["plan"].config["options"]
    assert labels == [
        {"value": PLAN_ID, "label": "Test Saver (market offer, Grid Co)"}
    ]  # the plan sold elsewhere is not offered
    await walk.answer("plan_pick", plan=PLAN_ID)
    assert walk.step == "plan_rates"
    assert walk.offered()["base_rate"] == pytest.approx(22)  # with GST, in cents
    assert walk.offered()["export_rate"] == pytest.approx(5)
    await walk.answer("plan_rates")
    shown = walk.offered()
    assert (shown["start"], shown["end"], shown["days"]) == (
        "00:00",
        "00:00",
        "weekends",
    )
    await walk.answer("plan_window")  # 00:00 to 00:00 is all day, not a mistake
    assert walk.step == "house"
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    plan = walk.done["plan"]
    assert plan["plan_name"] == "Test Saver"
    (window,) = plan["windows"]
    assert (window["start"], window["end"]) == ("00:00", "00:00")
    assert window["rate"] == pytest.approx(0.55)
    # Register, two list pages and the plan: four requests, nothing else.
    assert len(aioclient_mock.mock_calls) == 4
    nothing_sent(aioclient_mock)


async def test_no_plans_at_the_postcode(
    hass: HomeAssistant, australia: None, aioclient_mock: AiohttpClientMocker
) -> None:
    """A wrong postcode gives an empty list and a plain line; a bad one is caught."""
    published(aioclient_mock, page(listed("FAR@EME", "Far Away", ["2000"])))
    walk = await to_plan(hass)
    await walk.answer("plan", template="find", price_unit="small")
    await walk.answer("plan_find", retailer="Test Power", postcode="40")
    assert walk.errors == {"postcode": "postcode_needed"}
    await walk.answer("plan_find", retailer="Test Power", postcode=POSTCODE)
    assert walk.step == "plan_find"
    assert walk.errors == {"base": "no_plans"}
    assert (
        EN["config"]["error"]["no_plans"]
        == "No plans found for this retailer and postcode"
    )
    nothing_sent(aioclient_mock)


async def test_only_https_retailers_are_listed(
    hass: HomeAssistant, australia: None, aioclient_mock: AiohttpClientMocker
) -> None:
    """A retailer at a plain http address is left out of the list."""
    published(aioclient_mock, page(*THE_PLANS))
    walk = await to_plan(hass)
    await walk.answer("plan", template="find", price_unit="small")
    names = [
        o["value"]
        for o in walk.result["data_schema"].schema["retailer"].config["options"]
    ]
    assert names == ["Test Power"]


@pytest.mark.parametrize(
    "answer",
    [
        {"exc": TimeoutError()},
        {"status": 500, "json": {}},
        {"status": 302, "headers": {"Location": "https://elsewhere.example.com.au/x"}},
        {"text": "not json"},
        {"json": {"data": []}},  # a register with no retailers
    ],
)
async def test_a_failed_register_changes_nothing(
    hass: HomeAssistant,
    australia: None,
    aioclient_mock: AiohttpClientMocker,
    answer: dict[str, Any],
) -> None:
    """No answer, a bad one or a redirect: one plain error, then by hand as before."""
    aioclient_mock.get(CDR_REGISTER, **answer)
    walk = await to_plan(hass)
    await walk.answer("plan", template="find", price_unit="small")
    assert walk.step == "plan"
    assert walk.errors == {"base": "lookup_failed"}
    await walk.answer("plan", template="own", price_unit="small")
    await walk.answer("plan_rates", base_rate=31)
    assert walk.step == "plan_window"
    assert len(aioclient_mock.mock_calls) == 1  # the redirect was not followed


async def test_a_failed_plan_list_or_plan(
    hass: HomeAssistant, australia: None, aioclient_mock: AiohttpClientMocker
) -> None:
    """A list that times out goes back to the plan step; the error shows once."""
    aioclient_mock.get(CDR_REGISTER, json=REGISTER)
    aioclient_mock.get(PLANS, exc=TimeoutError())
    walk = await to_plan(hass)
    await walk.answer("plan", template="find", price_unit="small")
    await walk.answer("plan_find", retailer="Test Power", postcode=POSTCODE)
    assert (walk.step, walk.errors) == ("plan", {"base": "lookup_failed"})
    await walk.answer("plan", template="find", price_unit="small")
    assert (walk.step, walk.errors) == ("plan_find", {})  # the register is kept
    assert len(aioclient_mock.mock_calls) == 2
    nothing_sent(aioclient_mock)


async def test_a_plan_without_prices_is_named(
    hass: HomeAssistant, australia: None, aioclient_mock: AiohttpClientMocker
) -> None:
    """A plan the reader cannot use says why, and the list stays."""
    aioclient_mock.get(CDR_REGISTER, json=REGISTER)
    aioclient_mock.get(PLANS, json=page(*THE_PLANS))
    aioclient_mock.get(f"{PLANS}/{PLAN_ID}", json={"data": {"planId": PLAN_ID}})
    walk = await to_plan(hass)
    await walk.answer("plan", template="find", price_unit="small")
    await walk.answer("plan_find", retailer="Test Power", postcode=POSTCODE)
    await walk.answer("plan_pick", plan=PLAN_ID)
    assert (walk.step, walk.errors) == ("plan_pick", {"base": "plan_unreadable"})
    assert "no electricity prices" in walk.result["description_placeholders"]["problem"]


async def test_only_offered_in_australia(
    hass: HomeAssistant, place: str, aioclient_mock: AiohttpClientMocker
) -> None:
    """Outside Australia the choice is not there, and nothing is fetched."""
    await hass.config.async_update(country="NZ")
    walk = await to_plan(hass)
    options = walk.result["data_schema"].schema["template"].config["options"]
    assert "find" not in options
    assert aioclient_mock.mock_calls == []


async def test_nothing_is_fetched_until_it_is_picked(
    hass: HomeAssistant, australia: None, aioclient_mock: AiohttpClientMocker
) -> None:
    """Australia sees the choice, but the plan step alone fetches nothing."""
    walk = await to_plan(hass)
    options = walk.result["data_schema"].schema["template"].config["options"]
    assert "find" in options
    await walk.answer("plan", template="own", price_unit="small")
    assert aioclient_mock.mock_calls == []


# ------------------------------------------- the settings menu and a second plan


async def test_find_from_the_settings(
    hass: HomeAssistant,
    australia: None,
    aioclient_mock: AiohttpClientMocker,
    entry: MockConfigEntry,
) -> None:
    """The settings menu offers the same path and saves the found plan."""
    published(aioclient_mock, page(*THE_PLANS))
    walk = await (await settings(hass, entry)).choose("init", "plan")
    await walk.answer("plan", template="find", price_unit="whole")
    await walk.answer("plan_find", retailer="Test Power", postcode=POSTCODE)
    await walk.answer("plan_pick", plan=PLAN_ID)
    assert walk.offered()["base_rate"] == pytest.approx(0.22)
    await walk.answer("plan_rates")
    await walk.answer("plan_window")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["plan"]["plan_name"] == "Test Saver"
    nothing_sent(aioclient_mock)


async def test_find_a_plan_to_compare(
    hass: HomeAssistant,
    australia: None,
    aioclient_mock: AiohttpClientMocker,
    entry: MockConfigEntry,
) -> None:
    """A second plan, found the same way, is added as a plan to compare."""
    published(aioclient_mock, page(*THE_PLANS))
    walk = await part(hass, entry, "plan")
    await walk.answer("plan", template="find", price_unit="small")
    await walk.answer("plan_find", retailer="Test Power", postcode=POSTCODE)
    await walk.answer("plan_pick", plan=PLAN_ID)
    await walk.answer("plan_rates")
    await walk.answer("plan_window")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert walk.result["title"] == "Test Saver"
    nothing_sent(aioclient_mock)


# ------------------------------------------------------------------ the fetcher


async def test_the_fetcher_refuses_bad_addresses_and_ids(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Plain http, a plan id with a slash, and an id that needs quoting."""
    session = async_get_clientsession(hass)
    with pytest.raises(plan_lookup.PlanLookupError):
        await plan_lookup.plan_pages(session, "http://plans.example.com.au/test")
    with pytest.raises(plan_lookup.PlanLookupError):
        await plan_lookup.plan_detail(session, BASE_URI, "A/../B")
    with pytest.raises(plan_lookup.PlanLookupError):
        await plan_lookup.plan_detail(session, BASE_URI, "")
    assert aioclient_mock.mock_calls == []
    aioclient_mock.get(f"{PLANS}/A%20B@EME", json=DETAIL)
    assert await plan_lookup.plan_detail(session, BASE_URI, "A B@EME") == DETAIL


async def test_the_list_stops_at_twenty_pages(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A list that claims a thousand pages is read for twenty at most."""
    aioclient_mock.get(PLANS, json=page(total=1000))
    pages = await plan_lookup.plan_pages(async_get_clientsession(hass), BASE_URI)
    assert len(pages) == 20
    assert len(aioclient_mock.mock_calls) == 20


async def test_an_answer_too_big_is_not_read(
    hass: HomeAssistant,
    australia: None,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A huge answer stops at the limit: one plain error, then by hand as before."""
    monkeypatch.setattr("custom_components.hecs.plan_lookup.CDR_MAX_BYTES", 100)
    aioclient_mock.get(CDR_REGISTER, json={"data": ["x" * 200]})
    walk = await to_plan(hass)
    await walk.answer("plan", template="find", price_unit="small")
    assert walk.errors == {"base": "lookup_failed"}
