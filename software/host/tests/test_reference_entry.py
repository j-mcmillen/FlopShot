"""The typed text of the reference data (issue #140). The values are made for the tests."""

from __future__ import annotations

import pytest

from flopshot.dataset import reference_entry as entry
from flopshot.storage import reference as ref
from flopshot.storage.reference import (
    CALCULATED,
    FIELD_KEYS,
    FIELDS,
    MEASURED,
    Device,
    ReferenceSettings,
    ReferenceValue,
    State,
)

UNITS = ReferenceSettings().units


def parsed(key: str, text: str) -> tuple[object, str | None, str | None]:
    result = entry.parse_field(key, text, UNITS)
    assert result.error is None and result.value is not None, result
    return result.value.value, result.value.side, result.value.unit


@pytest.mark.parametrize(
    ("key", "text", "expected"),
    [
        ("ball_speed", "125.3", (125.3, None, "mph")),
        ("ball_speed", " 125,3 ", (125.3, None, "mph")),
        ("ball_speed", "+125", (125.0, None, "mph")),
        ("ball_speed", ".5", (0.5, None, "mph")),
        ("spin_rate", "7100", (7100.0, None, "rpm")),
        ("smash_factor", "1.45", (1.45, None, None)),
        ("launch_angle", "-1.5", (-1.5, None, "deg")),
        ("launch_direction", "3.2", (3.2, None, "deg")),
        ("launch_direction", "-3.2", (-3.2, None, "deg")),
        ("launch_direction", "\u22123.2", (-3.2, None, "deg")),
        ("launch_direction", "3.2L", (3.2, "L", "deg")),
        ("launch_direction", "3.2 r", (3.2, "R", "deg")),
        ("spin_axis", "L3.2", (3.2, "L", "deg")),
        ("side_carry", "r 12,5", (12.5, "R", "yd")),
        ("apex", "30", (30.0, None, "yd")),
        ("shot_type", "  Push   Fade ", ("Push Fade", None, None)),
    ],
)
def test_the_accepted_texts(key: str, text: str, expected: tuple[object, ...]) -> None:
    assert parsed(key, text) == expected


@pytest.mark.parametrize("key", FIELD_KEYS)
@pytest.mark.parametrize("text", ["", "   ", "\t"])
def test_an_empty_text_is_no_value(key: str, text: str) -> None:
    assert entry.parse_field(key, text, UNITS) == entry.ParseResult()


@pytest.mark.parametrize(
    ("key", "text", "part"),
    [
        ("ball_speed", "abc", "is not a number"),
        ("ball_speed", "12 5", "is not a number"),
        ("ball_speed", "1.2.3", "is not a number"),
        ("ball_speed", "1e3", "is not a number"),
        ("ball_speed", "nan", "is not a number"),
        ("ball_speed", "\u0661\u0662", "is not a number"),
        ("ball_speed", "-3", "less than 0"),
        ("ball_speed", "3 L", "no side letter"),
        ("launch_angle", "3 R", "no side letter"),
        ("spin_axis", "-3 L", "a sign or a side letter"),
        ("spin_axis", "R +3", "a sign or a side letter"),
        ("spin_axis", "L 3 R", "one side letter only"),
        ("spin_axis", "L", "is not a number"),
        ("spin_rate", "7,100", "without the comma"),
        ("side_carry", "1,250 L", "without the comma"),
        ("ball_speed", "9" * 400, "too large"),
        ("shot_type", "x" * 41, "more than 40"),
    ],
)
def test_the_refused_texts(key: str, text: str, part: str) -> None:
    result = entry.parse_field(key, text, UNITS)
    assert result.value is None and result.error is not None
    assert part in result.error and result.error.startswith(FIELDS[key].title)


def test_the_unit_and_the_kind_come_from_the_settings() -> None:
    units = {"speed": "km/h", "distance": "m", "apex": "ft"}
    for key, unit in (("ball_speed", "km/h"), ("carry", "m"), ("apex", "ft"), ("club_path", "deg")):
        value = entry.parse_field(key, "10", units).value
        assert value is not None and value.unit == unit
    for ball, kind in ((None, CALCULATED), ("other", CALCULATED), ("rpt", MEASURED)):
        value = entry.parse_field("spin_rate", "7100", UNITS, ball).value
        assert value is not None and value.kind == kind


@pytest.mark.parametrize("key", FIELD_KEYS)
def test_each_parsed_value_is_accepted_by_the_storage(key: str) -> None:
    text = "Draw" if key == "shot_type" else "10"
    value = entry.parse_field(key, text, UNITS).value
    assert value is not None
    ref.set_values(
        ref.EMPTY,
        {key: value},
        utc="2026-12-27T15:04:05.000000Z",
        source="manual",
        device=Device(),
        ball=None,
    )
    again = entry.parse_field(key, entry.value_text(value), UNITS).value
    assert again == value
    assert entry.SHORT_TITLES[key] and entry.field_title(key, value.unit)
    assert (key in entry.RANGES) is (key != "shot_type")


def test_the_range_warnings_use_the_flopshot_value_and_show_the_unit_of_the_user() -> None:
    def warning(key: str, number: float, unit: str | None, side: str | None = None) -> str | None:
        return entry.range_warning(key, ReferenceValue(number, unit, MEASURED, side))

    assert warning("ball_speed", 125.3, "mph") is None
    text = warning("ball_speed", 1253.0, "mph")
    assert text is not None and "1253 mph" in text and "11 to 224 mph" in text
    assert warning("ball_speed", 300.0, "km/h") is None
    assert warning("ball_speed", 300.0, "mph") is not None
    assert warning("spin_rate", 71.0, "rpm") is not None
    assert warning("smash_factor", 1.45, None) is None
    text = warning("smash_factor", 14.5, None)
    assert text is not None and "(0.5 to 1.6)" in text
    for side in ("L", "R"):
        assert warning("spin_axis", 12.0, "deg", side) is None
        assert warning("spin_axis", 120.0, "deg", side) is not None
    assert warning("ball_speed", 5000.0, "knots") is None  # no conversion: no check
    assert entry.range_warning("shot_type", ReferenceValue("Draw", None, MEASURED)) is None


def test_the_text_of_a_reading() -> None:
    values = {
        "carry": ReferenceValue(140.0, "yd", CALCULATED),
        "ball_speed": ReferenceValue(100.5, "mph", MEASURED),
        "launch_direction": ReferenceValue(1.5, "deg", MEASURED, "R"),
    }
    state = State(ref.VALUES, values=values)
    assert entry.reading_text(state) == (
        "ball speed 100.5 mph, launch direction 1.5° R, carry distance 140 yd"
    )
    assert entry.reading_text(state, limit=1) == "ball speed 100.5 mph and 2 more"
    assert entry.reading_text(State(ref.NO_READING)) == "no reading"
    assert entry.reading_text(None) == entry.reading_text(State()) == "no reference data"


@pytest.mark.parametrize(
    ("number", "text"),
    [
        (0.00001, "0.00001"),
        (1.25e-7, "0.000000125"),
        (317000000000000001.0, "317000000000000000"),
        (1e22, "10000000000000000000000"),
        (-2.5e-6, "-0.0000025"),
        (125.0, "125"),
        (-0.0, "0"),
        (100, "100"),
        (0.1, "0.1"),
        (5e-324, None),
        (1.7976931348623157e308, None),
    ],
)
def test_the_text_of_a_stored_number_has_no_exponent(number: float, text: str | None) -> None:
    """The user can type the shown text again (review R13)."""
    value = ReferenceValue(number, "deg", MEASURED)
    shown = entry.value_text(value)
    assert "e" not in shown.lower() and (text is None or shown == text)
    again = entry.parse_field("launch_direction", shown, UNITS)
    assert again.error is None and again.value == value


# ---------------------------------------------------------------- one entry


def test_collect_keeps_the_stored_values_that_did_not_change() -> None:
    """``set_values`` replaces all the known fields: an entry must not lose a field that the
    panel does not show, the unit of a stored value, or its unknown JSON fields."""
    stored = {
        "ball_speed": ReferenceValue(200.0, "km/h", MEASURED, extra={"note": 1}),
        "club_speed": ReferenceValue(150.0, "km/h", MEASURED),
        "carry": ReferenceValue(140.0, "yd", CALCULATED),
        "apex": ReferenceValue(9.0, "cubits", CALCULATED),
        "new_field": ReferenceValue(3.0, "x", CALCULATED),
    }
    state = State(ref.VALUES, ball="rpt", values=stored)
    settings = ReferenceSettings(fields=("ball_speed", "club_speed", "spin_rate", "apex"))
    starts = {k: entry.entry_field(k, state, settings.units) for k in settings.fields}
    texts = {k: s.text for k, s in starts.items()}
    assert texts == {"ball_speed": "200", "club_speed": "150", "spin_rate": "", "apex": "9"}
    assert starts["ball_speed"].unit == "km/h" and starts["spin_rate"].unit == "rpm"
    result = entry.collect(starts, texts, state, settings)
    assert result.values == {k: v for k, v in stored.items() if k != "new_field"}
    texts |= {"club_speed": "151", "spin_rate": "7000", "apex": "10"}
    result = entry.collect(starts, texts, state, settings, ball="rpt")
    assert result.values["club_speed"] == ReferenceValue(151.0, "km/h", MEASURED)
    assert result.values["spin_rate"].kind == MEASURED
    assert result.values["apex"] == ReferenceValue(10.0, "yd", CALCULATED)  # a known unit
    assert result.values["carry"] is stored["carry"]


def test_collect_gives_the_errors_and_the_warnings_of_the_fields() -> None:
    settings = ReferenceSettings()
    starts = {k: entry.entry_field(k, None, settings.units) for k in settings.fields}
    result = entry.collect(starts, {}, None, settings)
    assert not result.typed and not result.values and not result.errors
    result = entry.collect(
        starts, {"ball_speed": "1253", "carry": "x", "spin_rate": "7000"}, None, settings
    )
    assert result.typed and set(result.values) == {"ball_speed", "spin_rate"}
    assert set(result.errors) == {"carry"} and set(result.warnings) == {"ball_speed"}


# ---------------------------------------------------------------- the valid part of an entry


def test_the_valid_part_of_an_entry() -> None:
    """Issue #691: the next ball closes the panel, and the app saves what is correct."""
    settings = ReferenceSettings(fields=("ball_speed", "spin_rate", "carry"))
    carry = ReferenceValue(140.0, "yd", "calculated")
    apex = ReferenceValue(30.0, "yd", "calculated")  # the panel does not show it
    state = State("values", "manual", values={"carry": carry, "apex": apex})

    def part(state: State | None, **texts: str) -> entry.PartResult:
        starts = {k: entry.entry_field(k, state, settings.units) for k in settings.fields}
        shown = {k: start.text for k, start in starts.items()} | texts
        return entry.collect_valid(starts, shown, state, settings)

    assert part(None) == entry.PartResult(None, {}, {})
    only_bad = part(None, ball_speed="abc")
    assert only_bad.values is None and only_bad.refused == {"ball_speed": "abc"}
    some = part(None, ball_speed="abc", carry="150")
    assert some.values is not None and set(some.values) == {"carry"}
    assert part(state).values is None  # the stored values: no change
    kept = part(state, carry="14O", ball_speed="100")
    assert kept.values is not None and kept.refused == {"carry": "14O"}
    assert kept.values["carry"] == carry and kept.values["apex"] == apex
    assert part(state, carry="").values is None
    # The ball comes while the user corrects a value: an empty field keeps the stored one.
    corrected = part(state, carry="", ball_speed="100")
    assert corrected.values is not None and corrected.values["carry"] == carry
