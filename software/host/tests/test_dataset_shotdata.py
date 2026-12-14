"""The texts of the shot data for the screens (``flopshot.dataset.shotdata``; issues #91, #92)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from flopshot.analysis import quality
from flopshot.dataset import shotdata as sd

EXAMPLE = (
    Path(__file__).resolve().parents[2]
    / "docs/examples/shot-record/2026-12-20_143005_example/records/0001_shot/analysis.json"
)


def _obj(value, status="measured", confidence=0.95, method="stereo", uncertainty=0.1):
    return {
        "value": value,
        "uncertainty": uncertainty,
        "status": status,
        "confidence": confidence,
        "method": method,
    }


def test_the_low_confidence_limit_is_the_good_confidence_of_the_analysis():
    assert sd.LOW_CONFIDENCE_BELOW == quality.GOOD_CONFIDENCE


def test_a_speed_shows_mph_first_and_m_per_s_second():
    v = sd.shot_value("ball_speed_mps", _obj(56.0))
    assert v.text == "125.3"
    assert v.unit == "mph"
    assert v.second_text == "56.0 m/s"
    assert v.marks == ("measured",)
    assert v.line == "125.3 mph (56.0 m/s), measured"


def test_an_estimated_value_with_a_low_confidence_has_both_marks():
    v = sd.shot_value("vla_deg", _obj(11.84, "estimated", 0.37, "radius"))
    assert v.text == "11.8"
    assert v.low_confidence
    assert v.marks == ("estimated", "low confidence")
    assert v.line == "11.8°, estimated, low confidence"


def test_the_limit_itself_is_not_low():
    assert not sd.shot_value("vla_deg", _obj(1.0, confidence=0.8)).low_confidence
    assert sd.shot_value("vla_deg", _obj(1.0, confidence=0.79)).low_confidence
    assert not sd.shot_value("vla_deg", _obj(1.0, confidence=None)).low_confidence


@pytest.mark.parametrize(
    ("key", "value", "text", "line"),
    [
        ("hla_deg", 2.14, "2.1 R", "2.1° R, measured"),
        ("hla_deg", -2.14, "2.1 L", "2.1° L, measured"),
        ("hla_deg", -0.04, "0.0", "0.0°, measured"),
        ("spin_axis_deg", 3.0, "3.0 L", "3.0° L, measured"),
        ("spin_axis_deg", -3.0, "3.0 R", "3.0° R, measured"),
        ("spin_rate_rpm", 2903.4, "2903", "2903 rpm, measured"),
    ],
)
def test_the_text_of_each_kind_of_key(key, value, text, line):
    v = sd.shot_value(key, _obj(value))
    assert v.text == text
    assert v.line == line


@pytest.mark.parametrize(
    "obj",
    [
        None,
        "x",
        {"value": None, "status": "none", "confidence": None, "method": None},
        {"value": 5.0, "status": "unknown"},
        {"value": float("nan"), "status": "measured"},
        {"value": True, "status": "measured"},
    ],
)
def test_no_value_shows_a_dash_and_no_mark(obj):
    v = sd.shot_value("club_speed_mps", obj)
    assert v.status == "none"
    assert (v.text, v.unit, v.second_text, v.status_text, v.marks, v.line) == (
        "-",
        "",
        "",
        "",
        (),
        "-",
    )
    assert not v.low_confidence


def test_the_example_result_of_the_format_document():
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    shot = sd.shot_data_from_result(data, "analysis.json")
    assert shot.result == data["result"]
    assert [v.key for v in shot.values] == list(sd.KEY_NAMES)
    assert shot.cameras_used == tuple(data["cameras_used"])
    assert shot.one_camera == (len(data["cameras_used"]) == 1)
    assert shot.run == data["run"]
    assert shot.file == "analysis.json"
    for v in shot.values:
        assert v.status == data["shot"][v.key]["status"]
    assert shot.headline.startswith(f"Shot data: {data['result']}")


def test_a_result_from_one_camera():
    shot = sd.shot_data_from_shot(
        {"ball_speed_mps": _obj(50.0, "estimated", 0.5, "radius")},
        "partial",
        cameras_used=["b"],
        flags=["one_camera"],
    )
    assert shot.one_camera
    assert shot.headline == "Shot data: partial, one camera (b)"
    assert shot.value("hla_deg").text == "-"
    # Without cameras_used (the event of the core before issue #91): the flag and the method.
    again = sd.shot_data_from_shot(
        {"ball_speed_mps": _obj(50.0, "estimated", 0.5, "radius")}, "partial", flags=["one_camera"]
    )
    assert again.one_camera
    assert again.headline == "Shot data: partial, one camera"


def test_a_failed_result_and_no_result():
    failed = sd.shot_data_from_result(
        {"result": "failed", "error": "no ball image", "shot": {}, "cameras_used": []}
    )
    assert failed.headline == "Shot data: failed: no ball image"
    assert all(v.text == "-" for v in failed.values)
    none = sd.no_shot_data()
    assert not none.has_result
    assert none.headline == "No shot data"
    assert sd.no_shot_data("the live analysis is off").headline == (
        "No shot data: the live analysis is off"
    )
    assert not sd.shot_data_from_result([1, 2]).has_result


def test_the_main_window_keys_are_shot_data_keys():
    assert set(sd.MAIN_WINDOW_KEYS) <= set(sd.KEY_NAMES)
    with pytest.raises(KeyError):
        sd.no_shot_data().value("no_such_key")


@pytest.mark.parametrize(
    ("key", "value", "text", "second", "line"),
    [
        ("vla_deg", -0.04, "0.0", "", "0.0°, measured"),
        ("vla_deg", -0.0, "0.0", "", "0.0°, measured"),
        ("hla_deg", -0.04, "0.0", "", "0.0°, measured"),
        ("spin_axis_deg", -0.04, "0.0", "", "0.0°, measured"),
        ("spin_rate_rpm", -0.4, "0", "", "0 rpm, measured"),
        ("ball_speed_mps", -0.001, "0.0", "0.0 m/s", "0.0 mph (0.0 m/s), measured"),
        ("club_speed_mps", -0.001, "0.0", "0.0 m/s", "0.0 mph (0.0 m/s), measured"),
        # -0.03 m/s is -0.07 mph: the mph text keeps its sign, the m/s text rounds to zero.
        ("ball_speed_mps", -0.03, "-0.1", "0.0 m/s", "-0.1 mph (0.0 m/s), measured"),
    ],
)
def test_a_number_that_rounds_to_zero_has_no_sign(key, value, text, second, line):
    v = sd.shot_value(key, _obj(value))
    assert v.text == text
    assert v.second_text == second
    assert v.line == line


def test_a_negative_number_that_does_not_round_to_zero_keeps_its_sign():
    assert sd.shot_value("vla_deg", _obj(-0.06)).text == "-0.1"
    assert sd.shot_value("vla_deg", _obj(-3.21)).line == "-3.2°, measured"
    assert sd.shot_value("spin_rate_rpm", _obj(-0.6)).text == "-1"
    assert sd.shot_value("ball_speed_mps", _obj(-2.0)).second_text == "-2.0 m/s"


def test_a_number_that_is_too_large_for_a_float_gives_the_status_none():
    huge = "1" + "0" * 400
    text = (
        '{"result": "ok", "cameras_used": ["a", "b"], "shot": {'
        f'"ball_speed_mps": {{"value": {huge}, "status": "measured", "confidence": 0.9}},'
        f'"vla_deg": {{"value": 12.5, "status": "measured", "confidence": {huge},'
        f' "uncertainty": -{huge}}},'
        f'"hla_deg": {{"value": -{huge}, "status": "estimated"}}'
        "}}"
    )
    data = json.loads(text)
    assert isinstance(data["shot"]["ball_speed_mps"]["value"], int)
    shot = sd.shot_data_from_result(data, "analysis.json")  # does not raise
    assert shot.result == "ok"
    for key in ("ball_speed_mps", "hla_deg"):
        v = shot.value(key)
        assert (v.status, v.value, v.text, v.line) == ("none", None, "-", "-")
    vla = shot.value("vla_deg")
    assert (vla.status, vla.value) == ("measured", 12.5)
    assert vla.confidence is None
    assert vla.uncertainty is None
    assert not vla.low_confidence
    assert vla.line == "12.5°, measured"
