# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Fixtures for the tests that run inside Home Assistant."""

from __future__ import annotations

import logging
from collections.abc import Generator
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.hecs import care
from custom_components.hecs.providers import OPEN_METEO_URL

from .common import House, sun_payload

# Home Assistant's camera helper reports a missing system library on a bare machine.
NOT_OURS = {"homeassistant.components.camera.img_util"}


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item,
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """Keep the captured log of a step that failed, not that of one that passed.

    Home Assistant logs a lot. With workers, one process holds every report until the
    end: the whole suite would need more memory than a hosted machine has. The report of
    a step that fails still holds the text of all steps before it.
    """
    report = yield
    if report.passed and not {"P", "A"} & set(item.config.getoption("reportchars")):
        report.sections.clear()
    return report


@pytest.fixture(autouse=True)
def _our_integration(enable_custom_integrations: None) -> None:
    """Let Home Assistant load custom_components from this repository."""


@pytest.fixture(autouse=True)
def _no_wait_for_a_stopped_car(monkeypatch: pytest.MonkeyPatch) -> None:
    """HECS that goes does not wait here: the clock of a test stands still.

    A test about this wait sets its own value.
    """
    monkeypatch.setattr(care, "STOP_SHOWN_S", 0.0)


@pytest.fixture(autouse=True)
def _clean_log(caplog: pytest.LogCaptureFixture) -> Generator[None]:
    """No test may leave an error, a traceback or a deprecation from HECS behind."""
    yield
    bad = [
        r.getMessage()
        for when in ("setup", "call", "teardown")
        for r in caplog.get_records(when)  # type: ignore[arg-type]
        if r.name not in NOT_OURS
        and (
            r.levelno >= logging.ERROR
            or (
                r.levelno >= logging.WARNING
                and (
                    "deprecat" in r.getMessage().lower() or "Detected" in r.getMessage()
                )
                and "hecs" in r.getMessage().lower()
            )
        )
    ]
    assert not bad, "\n".join(bad)


class Sky:
    """The pretend Open-Meteo. Change its fields to change the weather."""

    def __init__(self, mocker: AiohttpClientMocker) -> None:
        """Answer every request."""
        self.peak = 800.0
        self.warm = 25.0
        self.status = 200
        self.mocker = mocker
        mocker.get(OPEN_METEO_URL, side_effect=self._answer)

    async def _answer(
        self, method: str, url: object, _data: object
    ) -> AiohttpClientMockResponse:
        return AiohttpClientMockResponse(
            method=method,
            url=url,
            status=self.status,
            json=sun_payload(dt_util.now(), self.peak, self.warm),
        )

    @property
    def asked(self) -> int:
        """How many requests were made."""
        return self.mocker.call_count


@pytest.fixture
def sky(aioclient_mock: AiohttpClientMocker) -> Sky:
    """Weather without the internet."""
    return Sky(aioclient_mock)


@pytest.fixture
async def place(hass: HomeAssistant) -> str:
    """The time zone. Queensland has no clock changes."""
    zone = "Australia/Brisbane"
    await hass.config.async_update(
        time_zone=zone, latitude=-20.0, longitude=147.0, currency="AUD"
    )
    return zone


@pytest.fixture
async def house(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, place: str, sky: Sky
) -> House:
    """A quiet Wednesday at one in the morning."""
    freezer.move_to(datetime(2026, 6, 10, 1, 0, 10, tzinfo=ZoneInfo(place)))
    return House(hass, freezer)
