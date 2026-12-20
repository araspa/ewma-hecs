# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The anonymous report: enough to compare houses, nothing that tells whose."""

from __future__ import annotations

import json
import re

from custom_components.hecs.core.hindsight import Hindsight

from .common import TOU, House, part
from .test_cars import CAR

ENTITY = re.compile(r"\b[a-z_]+\.[a-z][a-z0-9_]+\b")


async def test_a_new_house_reports_itself(house: House) -> None:
    await house.start({"plan": TOU})
    found = await house.call("hecs.get_report")
    assert found is not None
    assert found["version"].count(".") == 2
    assert found["house"]["solar"] is True
    assert found["house"]["cars"] == 0
    assert found["house"]["loads"] == {}
    assert found["plan"]["priced_periods"] == len(TOU["windows"])
    assert found["plan"]["live_price"] is False
    assert found["running"]["in_control"] is False
    assert found["running"]["problems"] == []
    assert found["hindsight"]["days_judged"] == 0
    assert found["hindsight"]["score_percent"] is None
    assert found["hindsight"]["lean"] == 1.0
    assert found["ai"]["set_up"] is False
    assert found["ai"]["say_percent"] == 0


async def test_the_report_names_nothing(house: House) -> None:
    load = {
        "name": "Zebra pump",
        "kind": "pool",
        "entity": "switch.test_pump",
        "kw": 1.0,
    }
    parts = [
        part("car", "car", "Marigold", {**CAR, "name": "Marigold"}),
        part("load", "pump", "Zebra pump", load),
    ]
    await house.start({"plan": TOU}, parts)
    hub = house.hub
    hub.hindsight = [
        Hindsight(
            "2026-06-01", paid=3.0, perfect=2.0, simple=4.0, short=0.8, spare=0.2
        ),
        Hindsight(
            "2026-06-02", paid=2.0, perfect=2.0, simple=4.0, short=0.0, spare=0.0
        ),
    ]
    hub.data.problems["car_car"] = "Marigold: the charger does not answer"
    hub.data.problems["price"] = "There is no live price"
    found = await house.call("hecs.get_report")
    assert found is not None
    assert found["house"]["cars"] == 1
    assert found["house"]["loads"] == {"pool": 1}
    assert found["running"]["problems"] == ["car", "price"]
    assert found["hindsight"]["days_judged"] == 2
    assert found["hindsight"]["score_percent"] == 75
    assert found["hindsight"]["days_with_a_gap"] == 1
    assert found["hindsight"]["ran_short_days"] == 1
    text = json.dumps(found)
    for secret in (
        "Marigold",
        "Zebra",
        "Test plan",
        "test_pump",
        hub.config_entry.title,
    ):
        assert secret not in text
    assert ENTITY.findall(text.replace(found["home_assistant"], "")) == []
    assert "3.0" not in text.replace(found["version"], "")  # no money
