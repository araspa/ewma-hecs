# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import math
from datetime import UTC, datetime, timedelta, timezone

import pytest

from custom_components.hecs.core import storm
from custom_components.hecs.core.storm import (
    StormWatch,
    gust_ahead,
    storm_in,
    warning_texts,
)

PERTH = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 21, 10, 0, tzinfo=PERTH)  # a Monday


# warning_texts


def test_binary_sensor_on_gives_its_name_and_text_attributes():
    texts = warning_texts(
        "binary_sensor",
        "on",
        {
            "friendly_name": "Severe weather warning",
            "Headline": "  Damaging winds for Perth  ",
            "event_type": "Wind",
            "severity": "Severe",
            "awareness_level": "Orange",
            "icon": "mdi:alert",
            "description": 5,
        },
    )
    assert texts == [
        "Severe weather warning",
        "Damaging winds for Perth",
        "Wind",
        "Severe",
        "Orange",
    ]


@pytest.mark.parametrize("state", ["off", "unknown", "unavailable", None, "OFF"])
def test_binary_sensor_not_on_gives_nothing(state):
    attrs = {"friendly_name": "Thunderstorm warning", "headline": "Thunderstorms"}
    assert warning_texts("binary_sensor", state, attrs) == []


def test_sensor_reads_its_state_attributes_and_lists():
    texts = warning_texts(
        "sensor",
        "Severe Thunderstorm Warning",
        {
            "friendly_name": "Perth warnings",
            "title": "Severe Thunderstorm Warning for Perth",
            "warnings": [
                "Flood Watch",
                {
                    "warning_group_type": "major",
                    "short_title": "Severe Weather",
                    "phase": "new",
                    "id": "IDW21033",
                    "expiry_time": "2026-12-21T12:00:00+08:00",
                    "count": 3,
                },
                7,
            ],
            "areas": ("Perth Metro",),
            "unit_of_measurement": "warnings",
        },
    )
    assert texts == [
        "Severe Thunderstorm Warning",
        "Severe Thunderstorm Warning for Perth",
        "Flood Watch",
        "major",
        "Severe Weather",
        "new",
        "Perth Metro",
    ]


@pytest.mark.parametrize(
    "state", ["3", "0", "1.5", "unknown", "unavailable", "none", "None", "", "  "]
)
def test_sensor_count_alone_gives_nothing(state):
    attrs = {"friendly_name": "Thunderstorm warnings", "unit_of_measurement": "x"}
    assert warning_texts("sensor", state, attrs) == []


def test_sensor_count_with_text_gives_the_text():
    attrs = {"warnings": [{"type": "Severe Thunderstorm Warning"}]}
    assert warning_texts("sensor", "1", attrs) == ["Severe Thunderstorm Warning"]


def test_weather_gives_the_state_word_only():
    attrs = {"friendly_name": "Home", "forecast": ["thunderstorms"], "title": "x"}
    assert warning_texts("weather", "lightning-rainy", attrs) == ["lightning-rainy"]
    assert warning_texts("weather", "unavailable", attrs) == []


def test_other_domains_give_the_state_text():
    assert warning_texts("input_text", " Cyclone watch ", {}) == ["Cyclone watch"]
    assert warning_texts("input_text", "", {}) == []
    assert warning_texts("input_text", "Unknown", {}) == []


def test_texts_are_cut_and_capped():
    long = "x" * 400
    attrs = {"warnings": [long] * 80}
    texts = warning_texts("sensor", "Storm", attrs)
    assert len(texts) == 50
    assert texts[0] == "Storm"
    assert all(len(t) <= 300 for t in texts)
    assert len(texts[1]) == 300


def test_bad_attributes_are_ignored():
    assert warning_texts("sensor", "Hail", None) == ["Hail"]  # type: ignore[arg-type]
    assert warning_texts("sensor", "Hail", {3: "title", "title": None}) == ["Hail"]


# storm_in


@pytest.mark.parametrize(
    "text",
    [
        "Severe Weather Warning for damaging winds",
        "Severe Thunderstorm Warning for Perth",
        "Tropical Cyclone Advice",
        "Tornado warning",
        "Hurricane watch",
        "Typhoon",
        "Destructive winds possible",
        "Gale force winds inland",
        "Storm force winds",
        "Large hailstones",
        "Lightning nearby",
        "Blizzard warning for the Alps",
        "Ice storm",
        "lightning",
        "Lightning-Rainy",
        "hail",
        "exceptional",
        "SEVERE THUNDERSTORMS",
        "Tornadoes possible this afternoon",
        "Damaging gales over inland parts",
        "Hailstorms likely, no flooding expected",
        "Lightning Ridge: severe thunderstorm warning",
        "No hail, thunderstorms later",
        "No rain or thunderstorms until the evening gales",
        "No hail and thunderstorms developing",
        "Severe Weather Warning for damaging winds and damaging surf",
    ],
)
def test_storm_words_count(text):
    assert storm_in([text]) == text


@pytest.mark.parametrize(
    "text",
    [
        "No warnings",
        "No current warnings",
        "Severe Thunderstorm Warning - cancelled",
        "Severe Thunderstorm Warning canceled",
        "Cancellation of Severe Weather Warning",
        "Thunderstorms no longer expected",
        "Severe weather warning expired",
        "All clear: cyclone has passed",
        "Final warning for Tropical Cyclone Ilsa",
        "Stormwater works on Main Street",
        "Storm season tips",
        "Nightingale Road closed",
        "Flood Watch for Lightning Ridge and the Barwon River",
        "Minor flood warning for the Hailey Creek",
        "Heat wave warning: no thunderstorms expected",
        "Fire weather warning for Galeville district",
        "Hail is not expected",
        "Showers, no hail or thunderstorms",
        "No gales, hail or severe thunderstorms today",
        "Fine, without damaging winds nor hail",
        "Thunderstorms are not expected today",
        "Stormy Point jetty repairs",
        "Marine Wind Warning",
        "Strong Wind Warning for Perth Local Waters",
        "Gale Warning for coastal waters",
        "Storm Force Wind Warning for Leeuwin Coast waters",
        "Hazardous Surf Warning",
        "Flood Watch",
        "rainy",
        "exceptionally hot",
        "",
    ],
)
def test_not_a_storm(text):
    assert storm_in([text]) is None


def test_storm_in_returns_the_first_storm_and_cuts_it():
    long = "Severe Thunderstorm Warning " + "for many places " * 20
    found = storm_in(["No warnings", "Flood Watch", long, "Tornado"])
    assert found == long[:120]
    assert storm_in([]) is None
    assert storm_in([None, 3, "  hail  "]) == "hail"  # type: ignore[list-item]


def test_warning_texts_feed_storm_in():
    attrs = {"warnings": [{"short_title": "Severe Thunderstorm Warning - cancelled"}]}
    assert storm_in(warning_texts("sensor", "1", attrs)) is None
    attrs = {"warnings": [{"short_title": "Severe Weather Warning"}]}
    assert storm_in(warning_texts("sensor", "1", attrs)) == "Severe Weather Warning"


# gust_ahead


def point(hours, gust=None, condition=None):
    return (NOW + timedelta(hours=hours), gust, condition)


def test_gust_at_or_above_the_limit_is_found():
    forecast = [point(1, 60, "windy"), point(28, 90.4, "windy"), point(30, 120)]
    assert (
        gust_ahead(forecast, NOW) == "Gusts of 90 km/h are forecast for Tuesday 14:00"
    )


def test_storm_condition_is_found():
    assert gust_ahead([point(4, 20, "lightning-rainy")], NOW) == (
        "Thunderstorms are forecast for Monday 14:00"
    )
    assert gust_ahead([point(4, None, "lightning")], NOW) == (
        "Thunderstorms are forecast for Monday 14:00"
    )
    assert gust_ahead([point(4, None, "Hail")], NOW) == (
        "Hail is forecast for Monday 14:00"
    )
    assert gust_ahead([point(4, None, "exceptional")], NOW) == (
        "Exceptional weather is forecast for Monday 14:00"
    )


def test_gust_wins_on_the_same_point():
    assert gust_ahead([point(2, 100, "lightning")], NOW) == (
        "Gusts of 100 km/h are forecast for Monday 12:00"
    )


def test_the_earliest_point_wins_whatever_the_order():
    forecast = [point(20, 100), point(5, None, "hail")]
    assert gust_ahead(forecast, NOW) == "Hail is forecast for Monday 15:00"


def test_the_time_is_the_points_own():
    utc = datetime(2026, 12, 22, 6, 0, tzinfo=UTC)  # Tuesday 14:00 in Perth
    assert gust_ahead([(utc, 95.0, None)], NOW) == (
        "Gusts of 95 km/h are forecast for Tuesday 06:00"
    )


def test_window_edges():
    assert gust_ahead([point(36, 95)], NOW) is not None
    assert gust_ahead([point(36.01, 95)], NOW) is None
    assert gust_ahead([point(-1, 95)], NOW) is not None
    assert gust_ahead([point(-1.01, 95)], NOW) is None
    assert gust_ahead([point(10, 95)], NOW, hours=6) is None
    assert gust_ahead([point(5, 70)], NOW, gust_kmh=70) is not None


def test_nothing_ahead_gives_none():
    forecast = [
        point(1, 89.9, "windy"),
        point(2, None, None),
        point(3, math.nan, "sunny"),
        point(4, math.inf, "rainy"),
        point(5, "95", "pouring"),
    ]
    assert gust_ahead(forecast, NOW) is None
    assert gust_ahead([], NOW) is None


def test_odd_times_are_skipped():
    naive = datetime(2026, 12, 21, 12, 0)
    forecast = [(naive, 120.0, None), ("tomorrow", 120.0, None)]
    assert gust_ahead(forecast, NOW) is None  # type: ignore[arg-type]
    plain_now = datetime(2026, 12, 21, 10, 0)
    assert gust_ahead([(naive, 120.0, None)], plain_now) == (
        "Gusts of 120 km/h are forecast for Monday 12:00"
    )


# StormWatch


def test_watch_turns_on_at_once_and_lingers_an_hour():
    watch = StormWatch()
    assert not watch.on(0)
    assert watch.reason(0) is None
    watch.update(0, None)
    assert not watch.on(0)
    watch.update(100, "Severe Weather Warning")
    assert watch.on(100)
    assert watch.reason(100) == "Severe Weather Warning"
    watch.update(200, None)
    assert watch.on(100 + storm.LINGER_S - 1)
    assert not watch.on(100 + storm.LINGER_S)
    assert watch.reason(100 + storm.LINGER_S) is None


def test_watch_keeps_the_last_sentence_and_restarts_the_hour():
    watch = StormWatch()
    watch.update(0, "Thunderstorms are forecast for Monday 14:00")
    watch.update(3000, "Severe Thunderstorm Warning")
    watch.update(3100, "   ")
    assert watch.on(6000)
    assert watch.reason(6000) == "Severe Thunderstorm Warning"
    assert not watch.on(6600)


def test_watch_survives_a_restart():
    watch = StormWatch()
    watch.update(100, "Cyclone warning")
    again = StormWatch()
    again.load(watch.dump())
    assert again.on(200)
    assert again.reason(200) == "Cyclone warning"
    assert not again.on(100 + storm.LINGER_S)


@pytest.mark.parametrize(
    "data",
    [
        None,
        "junk",
        {},
        {"found_at": 100.0},
        {"found_at": math.nan, "text": "Hail"},
        {"found_at": True, "text": "Hail"},
        {"found_at": 100.0, "text": 5},
        {"found_at": 100.0, "text": "  "},
    ],
)
def test_watch_load_survives_garbage(data):
    watch = StormWatch()
    watch.load(data)
    assert not watch.on(150)
    assert watch.reason(150) is None


def test_watch_load_garbage_dict_clears_old_state():
    watch = StormWatch()
    watch.update(100, "Hail")
    watch.load({"found_at": "x"})
    assert not watch.on(150)


def test_watch_dump_is_plain_data():
    watch = StormWatch()
    assert watch.dump() == {"found_at": None, "text": None}
    watch.update(5.0, "Hail")
    assert watch.dump() == {"found_at": 5.0, "text": "Hail"}


def test_sentences_follow_the_house_style():
    texts = [
        gust_ahead([point(2, 100)], NOW),
        gust_ahead([point(2, None, "lightning")], NOW),
        gust_ahead([point(2, None, "hail")], NOW),
        gust_ahead([point(2, None, "exceptional")], NOW),
    ]
    for text in texts:
        assert text is not None
        assert "!" not in text
        assert "—" not in text
        assert "->" not in text
