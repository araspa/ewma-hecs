# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Several forecasts of the sun, when one of them does not answer."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs import providers

from .common import House, at
from .test_forecasts import flat_day, forecaster

T = at("2026-06-10T01:00").timestamp()


def tomorrow(house: House) -> float | None:
    """The sun of tomorrow in kWh as the owner sees it, or None when not known."""
    shown = house.state("sensor", "solar_tomorrow")
    return None if shown == "unknown" else float(shown)


def fails(err: Exception) -> Any:
    """A forecaster that raises this error each time it is asked."""

    def ask() -> None:
        raise err

    return ask


def made(hass: HomeAssistant, names: list[str]) -> providers.Forecasts:
    """The forecasts of a home with panels that asks only these forecasters."""
    return providers.Forecasts(
        hass, {"open_meteo": False, "has_solar": True, "forecast_entries": names}
    )


def total(forecasts: providers.Forecasts, domain: str) -> float:
    """All the kWh known from one forecaster."""
    return sum(forecasts.solar.get(domain, {}).values())


# ------------------------------------------ lead-229: one forecaster that raises


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(None, id="control-empty"),
        fails(HomeAssistantError("The service answered 500")),
        fails(ValueError("no such roof")),
        pytest.param({"wh_hours": {"2026-06-11T07:00:00+00:00": "?"}}, id="nonsense"),
    ],
)
async def test_lead_229_an_error_of_one_forecaster_keeps_the_other(
    hass: HomeAssistant, house: House, bad: Any
) -> None:
    """The good forecaster went from 10 to 20 kWh, whatever the other one does."""
    wh = 1000.0
    good = forecaster(hass, "test_solar", {"good": lambda: flat_day(wh)})
    other = forecaster(hass, "other_solar", {"other": bad})
    await house.start({"open_meteo": False, "forecast_entries": [*good, *other]})
    assert tomorrow(house) == pytest.approx(10)  # 10 hours of 1 kWh
    wh = 2000.0
    await house.jump(at("2026-06-10T02:10"))
    await house.minutes(6)
    assert tomorrow(house) == pytest.approx(20)
    forecasts = house.hub.forecasts
    assert list(forecasts.solar) == ["test_solar"]
    assert "No forecast from other" in forecasts.problems["solar_forecasts"]


async def test_lead_229_the_order_of_the_forecasters_does_not_matter(
    hass: HomeAssistant,
) -> None:
    """The one that raises is asked first, and the good one is still asked."""
    names = forecaster(hass, "other_solar", {"other": fails(ValueError("no"))})
    names += forecaster(hass, "test_solar", {"good": flat_day(1000)})
    forecasts = made(hass, names)
    await forecasts.async_refresh(T)
    assert total(forecasts, "test_solar") == pytest.approx(10)
    assert forecasts.good_at == T
    assert forecasts.problems == {
        "solar_forecasts": "No forecast from other (unexpected answer (ValueError))"
    }


async def test_lead_229_a_forecaster_that_hangs_does_not_take_the_other_along(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second one never answers, and the answer of the first one is kept."""
    monkeypatch.setattr(providers, "ANSWER_WITHIN_S", 0.2)

    async def never(_hass: HomeAssistant, _entry_id: str) -> None:
        await asyncio.Event().wait()

    names = forecaster(hass, "test_solar", {"good": flat_day(1000)})
    names += forecaster(hass, "other_solar", {"other": None})
    platforms = {"test_solar": answer_of(flat_day(1000)), "other_solar": never}

    async def known(_hass: HomeAssistant) -> dict[str, Any]:
        return platforms

    monkeypatch.setattr(
        "homeassistant.components.energy.websocket_api.async_get_energy_platforms",
        known,
    )
    forecasts = made(hass, names)
    await forecasts.async_refresh(T)
    assert total(forecasts, "test_solar") == pytest.approx(10)
    assert set(forecasts.problems) == {"solar_forecasts"}


def answer_of(answer: Any) -> Any:
    """A forecaster that always gives this answer."""

    async def ask(_hass: HomeAssistant, _entry_id: str) -> Any:
        return answer

    return ask


async def test_lead_229_too_many_requests_only_rests_that_forecaster(
    hass: HomeAssistant,
) -> None:
    """The one that said 429 is left alone for 3 hours, the other is asked each time."""
    asked: list[str] = []

    def good() -> Any:
        asked.append("good")
        return flat_day(1000)

    def busy() -> Any:
        asked.append("busy")
        raise HomeAssistantError("The service answered 429")

    names = forecaster(hass, "test_solar", {"good": good})
    names += forecaster(hass, "other_solar", {"other": busy})
    forecasts = made(hass, names)
    await forecasts.async_refresh(T)
    assert asked == ["good", "busy"]
    await forecasts.async_refresh(T + 3 * 3600 - 1)
    assert asked == ["good", "busy", "good"]
    assert "other" in forecasts.problems["solar_forecasts"]
    await forecasts.async_refresh(T + 3 * 3600)
    assert asked == ["good", "busy", "good", "good", "busy"]


# ---------------------------------------- lead-230: one of two roofs is missing


@pytest.mark.parametrize(
    "missing",
    [
        None,
        {"wh_hours": {}},
        {"wh_hours": {"soon": 500}},
        fails(HomeAssistantError("The service answered 500")),
    ],
)
async def test_lead_230_a_roof_that_does_not_answer_is_not_counted_as_zero(
    hass: HomeAssistant, house: House, missing: Any
) -> None:
    """Two roofs of 10 and 5 kWh: while the second is silent the sum stays 15."""
    west: Any = flat_day(500)
    names = forecaster(
        hass,
        "test_solar",
        {
            "east": flat_day(1000),
            "west": lambda: west() if callable(west) else west,
        },
    )
    await house.start({"open_meteo": False, "forecast_entries": names})
    assert tomorrow(house) == pytest.approx(15)
    west = missing
    await house.jump(at("2026-06-10T02:10"))
    await house.minutes(6)
    assert "west" in house.hub.forecasts.problems["solar_forecasts"]
    assert tomorrow(house) == pytest.approx(15)
    # Control: once both answer again, the sum is the new one.
    west = flat_day(800)
    await house.jump(at("2026-06-10T03:20"))
    await house.minutes(6)
    assert house.hub.forecasts.problems == {}
    assert tomorrow(house) == pytest.approx(18)


async def test_lead_230_half_a_roof_is_never_taken_for_the_whole(
    hass: HomeAssistant,
) -> None:
    """The second roof never answered, so the sum is not known, not 10 kWh."""
    west: Any = None
    names = forecaster(
        hass, "test_solar", {"east": flat_day(1000), "west": lambda: west}
    )
    forecasts = made(hass, names)
    await forecasts.async_refresh(T)
    assert forecasts.solar == {}
    # Control: a roof that says it makes nothing has answered.
    west = flat_day(0)
    await forecasts.async_refresh(T + 900)
    assert total(forecasts, "test_solar") == pytest.approx(10)
    assert forecasts.good_at == T + 900


async def test_lead_230_a_removed_forecast_does_not_silence_the_rest(
    hass: HomeAssistant,
) -> None:
    """Control: a forecast the owner took out is told, and the others still count."""
    names = forecaster(hass, "test_solar", {"roof": flat_day(1000)})
    forecasts = made(hass, [*names, "gone"])
    await forecasts.async_refresh(T)
    assert total(forecasts, "test_solar") == pytest.approx(10)
    assert "a removed forecast" in forecasts.problems["solar_forecasts"]
