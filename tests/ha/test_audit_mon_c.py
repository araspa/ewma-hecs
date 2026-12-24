# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Find my plan: an answer nobody can read leads back to typing the plan by hand."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.hecs.const import CDR_REGISTER

from .test_config_flow import (  # noqa: F401  (the fixture keeps HECS from starting)
    _do_not_start,
    to_plan,
)
from .test_plan_lookup import (  # noqa: F401
    DETAIL,
    PLAN_ID,
    PLANS,
    POSTCODE,
    REGISTER,
    THE_PLANS,
    australia,
    page,
)

DEEP = '{"data":' + "[" * 200_000 + "]" * 200_000 + "}"  # valid, but absurd


@pytest.mark.parametrize("answer", [DEEP, "not json"], ids=["deep", "control"])
@pytest.mark.parametrize("which", ["register", "list", "plan"])
async def test_security_06_any_unreadable_answer_leads_back_to_typing_by_hand(
    hass: HomeAssistant,
    australia: None,  # noqa: F811
    aioclient_mock: AiohttpClientMocker,
    which: str,
    answer: str,
) -> None:
    """An answer nobody can read gives one plain error, and set-up goes on by hand."""
    replies: dict[str, dict[str, Any]] = {
        "register": {"json": REGISTER},
        "list": {"json": page(*THE_PLANS)},
        "plan": {"json": DETAIL},
    }
    replies[which] = {"text": answer}
    aioclient_mock.get(CDR_REGISTER, **replies["register"])
    aioclient_mock.get(PLANS, **replies["list"])
    aioclient_mock.get(f"{PLANS}/{PLAN_ID}", **replies["plan"])
    walk = await to_plan(hass)
    await walk.answer("plan", template="find", price_unit="small")
    if which != "register":
        await walk.answer("plan_find", retailer="Test Power", postcode=POSTCODE)
    if which == "plan":
        await walk.answer("plan_pick", plan=PLAN_ID)
    assert (walk.step, walk.errors) == ("plan", {"base": "lookup_failed"})
    await walk.answer("plan", template="own", price_unit="small")
    assert walk.step == "plan_rates"


@pytest.mark.parametrize(
    "address", ["https://[broken", "http://plans.example.test"], ids=["bad", "control"]
)
async def test_security_06_one_broken_retailer_address_does_not_end_set_up(
    hass: HomeAssistant,
    australia: None,  # noqa: F811
    aioclient_mock: AiohttpClientMocker,
    address: str,
) -> None:
    """A retailer whose address cannot be used is left out; the others can be picked."""
    odd = {
        "brandName": "Broken Power",
        "industries": ["energy"],
        "productBaseUri": address,
    }
    aioclient_mock.get(CDR_REGISTER, json={"data": [odd, *REGISTER["data"]]})
    walk = await to_plan(hass)
    await walk.answer("plan", template="find", price_unit="small")
    assert walk.step == "plan_find"
    schema = walk.result["data_schema"].schema
    listed = [o["value"] for o in schema["retailer"].config["options"]]
    assert "Test Power" in listed
    assert "Broken Power" not in listed
