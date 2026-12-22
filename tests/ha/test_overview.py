# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Exercise the actual service responses with and without a browser frontend."""

from __future__ import annotations

import pytest
import yaml

from custom_components.hecs.dashboard import VISUAL

from .common import FLAT, House, part
from .test_cars import CAR


@pytest.mark.parametrize("watch", [True, False])
async def test_visual_cards_preserve_permissions_and_routes(
    house: House, watch: bool
) -> None:
    await house.start(
        {"plan": FLAT, "watch_only": watch}, [part("car", "car", "Test car", CAR)]
    )
    house.hass.data[VISUAL] = True
    for kind in ("energy", "cars", "control"):
        action = "hecs.get_control_card" if kind == "control" else "hecs.get_dashboard"
        params = {} if kind == "control" else {"view": kind}
        view = yaml.safe_load((await house.call(action, **params))["yaml"])
        classic = yaml.safe_load(
            (await house.call(action, classic=True, **params))["yaml"]
        )
        if kind == "control":
            assert classic["type"] == "vertical-stack"
            card = view
        else:
            assert view["type"] == "panel"
            assert classic["type"] == "sections"
            assert view["path"] == classic["path"]
            card = view["cards"][0]
        assert card["type"] == "custom:hecs-overview"
        assert card["page"] == kind
        ids = card["entities"]
        assert ids["why"] == house.entity("sensor", "why")
        assert ids["car_soc"] == CAR["soc"]
        assert ("control" in ids) is not watch
        assert ("car_car_mode" in ids) is not watch
        assert all(
            not v.startswith("button.") or k == "send_test_alert"
            for k, v in ids.items()
            if watch
        )
        assert not any("entity_picture" in key or "token" in key for key in ids)
        assert card["groups"]
        for group in card["groups"]:
            for item in group["items"]:
                if "key" in item:
                    assert item["key"] in ids
                    assert all(
                        c["entity"] in ids.values() for c in item.get("when", [])
                    )
        if kind == "cars":
            assert card["groups"][0]["title"] == "Test car"
            assert card["groups"][-1]["title"] == "Cars"
        else:
            assert any(
                item.get("key") == "price"
                for g in card["groups"]
                for item in g["items"]
            )
    assert house.sent() == []


async def test_no_frontend_uses_standard_layout_and_dynamic_wiring(
    house: House,
) -> None:
    await house.start({"has_battery": False})
    view = yaml.safe_load((await house.call("hecs.get_dashboard"))["yaml"])
    assert view["type"] == "sections"
    house.hass.data[VISUAL] = True
    view = yaml.safe_load((await house.call("hecs.get_dashboard"))["yaml"])
    card = view["cards"][0]
    assert card["battery"] is False
    assert "level" not in card["entities"]
    assert "charge_battery" not in card["entities"]
