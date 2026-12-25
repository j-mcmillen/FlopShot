"""The difference FlopShot minus reference and its texts (issue #144). The values are made for the
tests. They are not from a device."""

from __future__ import annotations

from typing import Any

import pytest
from dataset_rig import value_object

from flopshot.dataset import reference_view as view
from flopshot.dataset.shotdata import KEY_NAMES, no_shot_data, shot_data_from_shot
from flopshot.storage import reference as ref
from flopshot.storage.reference import CALCULATED, MEASURED, ReferenceValue, State


def state(**values: ReferenceValue) -> State:
    return State(ref.VALUES, "manual", values=values)


def data(status: str = "measured", **values: float) -> Any:
    return shot_data_from_shot({k: value_object(v, status) for k, v in values.items()}, "ok")


MORE, LESS = "+2.2 mph (+1.0 m/s)", "-2.2 mph (-1.0 m/s)"


def test_the_six_keys_have_a_field() -> None:
    assert set(view.REFERENCE_FIELDS) == set(KEY_NAMES)
    assert view.REFERENCE_FIELDS["vla_deg"] == "launch_angle"


@pytest.mark.parametrize(
    ("key", "flopshot", "value", "difference", "text"),
    [
        (
            "ball_speed_mps",
            45.704,
            ReferenceValue(100, "mph", MEASURED),
            1.0,
            "+2.2 mph (+1.0 m/s)",
        ),
        (
            "club_speed_mps",
            39.0,
            ReferenceValue(144, "km/h", MEASURED),
            -1.0,
            "-2.2 mph (-1.0 m/s)",
        ),
        ("vla_deg", 12.0, ReferenceValue(13.5, "deg", MEASURED), -1.5, "-1.5°"),
        # Positive right: the device tells 2 L (-2); FlopShot tells 1 to the right.
        ("hla_deg", 1.0, ReferenceValue(2.0, "deg", MEASURED, "L"), 3.0, "+3.0°"),
        ("hla_deg", 1.0, ReferenceValue(2.0, "deg", MEASURED, "R"), -1.0, "-1.0°"),
        ("hla_deg", 1.0, ReferenceValue(-2.0, "deg", MEASURED), 3.0, "+3.0°"),
        # FlopShot is positive to the left; a number of the device is positive to the right.
        ("spin_axis_deg", 5.0, ReferenceValue(4.0, "deg", MEASURED), 9.0, "+9.0°"),
        ("spin_axis_deg", 5.0, ReferenceValue(-4.0, "deg", MEASURED), 1.0, "+1.0°"),
        ("spin_axis_deg", 5.0, ReferenceValue(4.0, "deg", MEASURED, "L"), 1.0, "+1.0°"),
        ("spin_axis_deg", 5.0, ReferenceValue(4.0, "deg", MEASURED, "R"), 9.0, "+9.0°"),
        ("spin_rate_rpm", 7100.0, ReferenceValue(7350, "rpm", MEASURED), -250.0, "-250 rpm"),
    ],
)
def test_the_difference_is_flopshot_minus_reference(
    key: str, flopshot: float, value: ReferenceValue, difference: float, text: str
) -> None:
    found = view.pair(key, data(**{key: flopshot}), state(**{view.REFERENCE_FIELDS[key]: value}))
    assert found.difference == pytest.approx(difference) and found.reason == view.COUNTS
    assert view.signed_text(key, difference) == text


def test_the_difference_of_two_angles_goes_the_short_way() -> None:
    assert view.difference("spin_axis_deg", 170.0, -170.0) == -20.0
    assert view.difference("spin_axis_deg", -170.0, 170.0) == 20.0
    assert view.difference("spin_axis_deg", -90.0, 90.0) == 180.0
    assert view.difference("spin_rate_rpm", 7000.0, 5000.0) == 2000.0
    assert view.signed_text("vla_deg", -0.04) == "0.0°"


def test_the_reason_why_a_difference_does_not_count() -> None:
    measured = state(ball_speed=ReferenceValue(100, "mph", MEASURED))
    calculated = state(ball_speed=ReferenceValue(100, "mph", CALCULATED))
    key = "ball_speed_mps"
    good, guess = data(ball_speed_mps=45.0), data("estimated", ball_speed_mps=45.0)

    def reason(shot: Any, reference: State) -> str:
        return view.pair(key, shot, reference).reason

    assert reason(good, measured) == view.COUNTS
    assert reason(guess, measured) == view.ESTIMATED
    assert reason(good, calculated) == view.REFERENCE_CALCULATED
    assert reason(guess, calculated) == view.ESTIMATED
    assert reason(no_shot_data(), measured) == view.NO_FLOPSHOT_VALUE
    assert reason(good, state()) == reason(no_shot_data(), state()) == view.NO_REFERENCE_VALUE
    unknown = state(ball_speed=ReferenceValue(100, "knots", MEASURED))
    assert reason(good, unknown) == view.NO_REFERENCE_VALUE


def test_the_rows_of_a_record() -> None:
    values = {
        "new_field": ReferenceValue(1, "x", MEASURED),
        "carry": ReferenceValue(150, "yd", CALCULATED),
        "ball_speed": ReferenceValue(100, "knots", MEASURED),
        "launch_direction": ReferenceValue(2.0, "deg", MEASURED, "L"),
    }
    rows = view.reference_rows(state(**values), data(hla_deg=1.0, ball_speed_mps=45.0))
    assert [(r.key, r.device, r.flopshot, r.difference, r.counts) for r in rows] == [
        ("ball_speed", "100 knots", "100.7 mph", "-", False),
        ("launch_direction", "2° L", "1.0° R", "+3.0°", True),
        ("carry", "150 yd", "", "", False),
        ("new_field", "1 x", "", "", False),
    ]
    assert "cannot change this value" in rows[0].tip
    assert "FlopShot minus reference: +3.0° (FlopShot: more to the right)" in rows[1].tip
    assert view.entry_text(State()) == ""
    assert view.reference_rows(State(), no_shot_data()) == []
