"""The picture of the plan."""

from __future__ import annotations

from datetime import timedelta
from xml.etree import ElementTree as ET

import pytest
from homeassistant.components.image import async_get_image
from homeassistant.core import HomeAssistant

from custom_components.hecs.chart import draw
from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE, PlanSlot

from .common import House, at

SVG = "{http://www.w3.org/2000/svg}"


def read(svg: str | bytes) -> ET.Element:
    """Fails when it is not valid XML."""
    return ET.fromstring(svg)  # noqa: S314 - our own picture


def slot(index: int, **values: float | str) -> PlanSlot:
    """One slot of half an hour."""
    data = {
        "start": at("2026-06-10T18:00") + timedelta(minutes=30 * index),
        "hours": 0.5,
        "action": SELF_USE,
        "soc": 50.0,
        "pv": 0.0,
        "load": 0.5,
        "buy": 0.3,
        "flex": 0.0,
        **values,
    }
    names = PlanSlot.__dataclass_fields__
    for name, field in names.items():
        if name not in data and field.default is field.default_factory:
            data[name] = 0.0
    return PlanSlot(**{k: v for k, v in data.items() if k in names})


async def test_the_picture_of_a_real_plan(hass: HomeAssistant, house: House) -> None:
    await house.start()
    entity = house.entity("image", "plan")
    picture = await async_get_image(hass, entity)
    assert picture.content_type == "image/svg+xml"
    root = read(picture.content)
    assert root.tag == f"{SVG}svg"
    words = " ".join(t.text or "" for t in root.iter(f"{SVG}text"))
    for title in ("Battery", "Price per kWh", "Sun and house (kW)", "Now"):
        assert title in words
    assert not list(root.iter(f"{SVG}script"))
    state = hass.states.get(entity)
    assert state
    drawn = state.state
    await house.minutes(10)
    later = hass.states.get(entity)
    assert later
    assert later.state > drawn  # so dashboards fetch the new one


async def test_a_house_without_a_battery(hass: HomeAssistant, house: House) -> None:
    await house.start({"has_battery": False})
    picture = await async_get_image(hass, house.entity("image", "plan"))
    root = read(picture.content)
    assert "Battery" not in [t.text for t in root.iter(f"{SVG}text")]


def test_every_colour_has_a_dark_twin() -> None:
    """The same file is used on light and dark dashboards."""
    slots = [slot(i, action=a) for i, a in enumerate((CHARGE, HOLD, EXPORT, SELF_USE))]
    root = read(draw(slots, has_battery=True))
    css = next(root.iter(f"{SVG}style")).text or ""
    light, _, dark = css.partition("@media (prefers-color-scheme:dark)")
    assert dark
    used = {
        name for element in root.iter() for name in (element.get("class") or "").split()
    }
    coloured = {n for n in used if f".{n}{{" in light and n not in ("line", "soft")}
    assert {"bg", "charge", "hold", "export", "price", "battery"} <= coloured
    for name in coloured:
        assert f".{name}{{" in dark, name
    # No colour is written outside the style sheet, where dark mode cannot reach it.
    assert not [e for e in root.iter() if e.get("fill") or e.get("stroke")]


@pytest.mark.parametrize("price", [-0.10, 0.0, 0.004, 0.3, 20.0, 400.0])
def test_odd_prices_still_draw(price: float) -> None:
    slots = [slot(i, buy=price if i % 2 else 0.1, pv=40.0 * (i % 3)) for i in range(60)]
    root = read(draw(slots, has_battery=True))
    for bar in root.iter(f"{SVG}rect"):
        assert float(bar.get("height") or 0) > 0
        assert float(bar.get("width") or 0) > 0
        assert "nan" not in (bar.get("y") or "")


def test_nothing_to_draw_yet() -> None:
    for slots in ([], [slot(0)]):
        root = read(draw(slots, has_battery=True))
        assert "not ready" in " ".join(t.text or "" for t in root.iter(f"{SVG}text"))


@pytest.mark.parametrize("begin", [9, 10, 11, 21, 22, 23])
def test_now_is_never_written_over(begin: int) -> None:
    """An hour that comes too soon stays out, the others are there."""
    slots = [slot(2 * (begin - 18) + n) for n in range(60)]
    words = list(read(draw(slots, has_battery=True)).iter(f"{SVG}text"))
    now = next(t for t in words if t.text == "Now")
    row = [t for t in words if t.get("y") == now.get("y") and t is not now]
    assert len(row) >= 4
    for word in row:
        assert float(word.get("x") or 0) - 4 * len(word.text or "") > 84
