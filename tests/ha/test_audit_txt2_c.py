# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what the guides promise about restarts, first starts and house use."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.hecs import bootstrap, coordinator
from custom_components.hecs.const import CONF_POWER, KIND_AC
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.insight import Insight

from .common import CHARGING, NORMAL, House
from .test_audit_coord_life import charging, start_again, stop
from .test_audit_cstop_a import ignores
from .test_outside import orders

ROOT = Path(__file__).parents[2]


def _flat(name: str) -> str:
    return " ".join((ROOT / name).read_text(encoding="utf-8").split())


# ==== 1
def test_lead_22_air_conditioning_stays_in_the_always_on_load() -> None:
    """The meter of an air conditioner is not taken out, and the README says so."""
    aircon = SimpleNamespace(data={CONF_POWER: "sensor.aircon"}, kind=KIND_AC)
    assert Insight._load_kw(None, aircon, 3.0) == 0.0  # type: ignore[arg-type]
    text = _flat("README.md")
    start = text.index("**The always-on load.**")
    assert "Air conditioning" in text[start : text.index("**Sun lost", start)]


# ==== 2
@pytest.mark.parametrize("metered", [False, True])
def test_lead_27_a_car_without_a_power_sensor_is_learned_as_house_use(
    metered: bool,
) -> None:
    """History cannot show what such a car took, and the charger guide says so."""
    car = SimpleNamespace(
        controllable=True,
        has_timer=False,
        data={CONF_POWER: "sensor.car"} if metered else {},
        control=SimpleNamespace(
            spec=SimpleNamespace(max_amps=32, kw=lambda amps: amps * 0.23)
        ),
    )
    hub = SimpleNamespace(cars={"car": car}, loads={})
    row = HourRow(ts=3600, load=8.0, ev=0.0)
    # 7 kW of car in an 8 kWh hour: only the meter can show it.
    means = {"sensor.car": {3600: 7.0}}
    assert bootstrap.use_unknown(hub, means, row) is metered  # type: ignore[arg-type]
    assert "first start" in _flat("docs/chargers.md")


# ==== 3
@pytest.fixture
def _no_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(coordinator, "RELEASE_PAUSE_S", 0)


@pytest.mark.usefixtures("_no_pauses")
@pytest.mark.parametrize("watch_only", [False, True])
async def test_lead_76_a_charge_is_ended_again_after_a_restart(
    house: House, watch_only: bool
) -> None:
    """With Control off the order is sent again, in Watch only it is not."""
    await charging(house)
    ignores(house, 1000)
    await house.control(False)
    assert house.entry
    if watch_only:
        options: dict[str, Any] = {**house.entry.options, "watch_only": True}
        house.hass.config_entries.async_update_entry(house.entry, options=options)
        await house.hass.async_block_till_done(wait_background_tasks=True)
    await stop(house)
    assert house.mode == CHARGING
    ignores(house, 0)
    house.calls.clear()
    await start_again(house)
    await house.minutes(5)
    assert orders(house) == ([] if watch_only else [NORMAL])
    text = _flat("docs/safety.md")
    start = text.index("**While it runs**")
    assert "started by hand" in text[start : start + 1200]
