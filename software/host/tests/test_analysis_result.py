"""The JSON object of ``analysis.json`` (task V4-T6, issue #88): ``flopshot.analysis.result`` and
the check of the fields ``flopshot.storage.results.check_analysis_object`` (shot record format,
sections 12.3 to 12.7; vision-design.md section 8.9).

The reference result comes from ``analyse_record`` on one record of a small synthetic session
(images at scale 0.25, 320 x 200), with the synthetic calibration provider.
"""

from __future__ import annotations

import copy
import json
import math
from dataclasses import replace
from datetime import UTC as dt_utc
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from flopshot.analysis import ANALYSIS_VERSION, SETTINGS_VERSION, analyse_record, record_input
from flopshot.analysis.detect.classic import DETECTOR_VERSION
from flopshot.analysis.quality import BALL_BOUNCED, FLAG_NAMES, IMAGES_DISAGREE
from flopshot.analysis.result import (
    NO_VALUE_ERROR,
    current_versions,
    failed_json,
    result_word,
    to_json,
    value_object,
)
from flopshot.analysis.types import SHOT_KEYS, AnalysisResult, RadarValues, ShotValue
from flopshot.storage.fileio import json_text
from flopshot.storage.model import AppInfo, ClockInfo
from flopshot.storage.reader import read_session, read_shot
from flopshot.storage.results import (
    METHODS,
    RADAR_KEYS,
    SHOT_DATA_KEYS,
    check_analysis_object,
    version_key,
)
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.cli import full_swing_session
from flopshot.synth.session import write_session

UTC = "2026-12-11T10:00:00.000000Z"
APP = AppInfo("0.1.0", None)
EXAMPLE = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "examples"
    / "shot-record"
    / "2026-12-20_143005_example"
    / "records"
    / "0001_shot"
    / "analysis.json"
)

#: The fields of section 12.3, in the sequence of the table.
TOP_FIELDS = [
    "format",
    "format_version",
    "record",
    "session_id",
    "run",
    "origin",
    "created_utc",
    "app",
    "analysis_version",
    "settings_version",
    "detector",
    "detector_version",
    "calibration_id",
    "session_calibration_id",
    "level_reference",
    "pointing_sigma_deg",
    "result",
    "error",
    "cameras_used",
    "cameras",
    "times",
    "ball_at_rest",
    "ball_path",
    "shot",
    "radar",
    "comparison",
    "club_speed_sources",
    "club",
    "quality",
]


@pytest.fixture(scope="module")
def analysed(tmp_path_factory: pytest.TempPathFactory) -> tuple[Any, AnalysisResult, Any]:
    root = tmp_path_factory.mktemp("result-json")
    session = write_session(
        full_swing_session(seed=21, shots=1, scale=0.25, distance_m=0.6, name="result"), root
    )
    data = read_session(session.folder)
    ref = data.records[0]
    record = read_shot(ref.path)
    inp = record_input(data, ref.path, record, SyntheticCalibrationProvider())
    return record, analyse_record(inp), inp


def _obj(record: Any, result: AnalysisResult, **kw: Any) -> dict[str, Any]:
    return to_json(
        result,
        kw.pop("run", 1),
        kw.pop("origin", "replay"),
        record_number=record.number,
        session_id=record.session_id,
        created_utc=UTC,
        app=APP,
        clock=record.clock,
        duration_ms=kw.pop("duration_ms", 123),
        **kw,
    )


def _no_nan_text(obj: Any) -> str:
    text = json.dumps(obj, allow_nan=False)  # ValueError for NaN or infinity
    assert "NaN" not in text and "Infinity" not in text
    return text


# ---------------------------------------------------------------- the object of a real result


def test_the_object_of_a_real_result_agrees_with_the_format(analysed) -> None:
    record, result, _inp = analysed
    obj = _obj(record, result)
    assert check_analysis_object(obj) == []
    assert list(obj) == TOP_FIELDS
    _no_nan_text(obj)


def test_the_head_fields_come_from_the_caller_and_the_result(analysed) -> None:
    record, result, _inp = analysed
    obj = _obj(record, result, run=3)
    assert obj["format"] == "flopshot-analysis" and obj["format_version"] == 1
    assert obj["record"] == record.number == 1
    assert obj["session_id"] == record.session_id
    assert obj["run"] == 3 and obj["origin"] == "replay" and obj["created_utc"] == UTC
    assert obj["app"] == {"version": "0.1.0", "commit": None}
    assert obj["analysis_version"] == ANALYSIS_VERSION
    assert obj["settings_version"] == SETTINGS_VERSION
    assert obj["detector"] == "classic" and obj["detector_version"] == DETECTOR_VERSION
    assert current_versions() == {
        k: obj[k] for k in ("analysis_version", "settings_version", "detector", "detector_version")
    }


def test_the_calibration_fields_tell_the_synthetic_calibration(analysed) -> None:
    record, result, _inp = analysed
    obj = _obj(record, result)
    assert obj["calibration_id"] == "synthetic"
    assert obj["session_calibration_id"] == "synthetic"
    assert obj["level_reference"] == "mat"
    assert obj["pointing_sigma_deg"] == pytest.approx(0.4)


def test_the_shot_values_are_the_values_of_the_quality_step(analysed) -> None:
    record, result, _inp = analysed
    obj = _obj(record, result)
    assert list(obj["shot"]) == list(SHOT_KEYS) == list(SHOT_DATA_KEYS)
    for key in SHOT_KEYS:
        v = result.quality.values[key]
        out = obj["shot"][key]
        assert list(out) == ["value", "uncertainty", "status", "confidence", "method"]
        assert out["status"] == v.status
        if v.status == "none":
            assert out == {
                "value": None,
                "uncertainty": None,
                "status": "none",
                "confidence": None,
                "method": None,
            }
        else:
            assert out["value"] == pytest.approx(v.value)
            assert out["uncertainty"] == pytest.approx(v.uncertainty)
            assert out["confidence"] == pytest.approx(v.confidence)
            assert out["method"] == v.method and out["method"] in METHODS
    # The spin rate comes from the spin model (task V4-T8), the spin axis has no value.
    assert obj["shot"]["spin_rate_rpm"]["method"] == "model"
    assert obj["shot"]["spin_rate_rpm"]["status"] == "estimated"
    assert obj["shot"]["spin_rate_rpm"]["value"] == pytest.approx(result.spin.spin_rate_rpm)
    assert obj["shot"]["spin_axis_deg"]["status"] == "none"
    assert obj["result"] == result.quality.result == result_word(obj["shot"])
    assert obj["error"] is None


def test_the_cameras_times_and_ball_at_rest_come_from_the_steps(analysed) -> None:
    record, result, inp = analysed
    obj = _obj(record, result)
    assert obj["cameras_used"] == list(result.cameras_used) == ["a", "b"]
    for cam in ("a", "b"):
        mine = [d for d in result.detections if d.camera == cam]
        assert obj["cameras"][cam] == {
            "frames": [0],
            "ball_images": sum(len(d.balls) for d in mine),
            "club_images": 0,
            "text": result.camera_text.get(cam, ""),
        }
    times = obj["times"]
    flashes = {(f.frame, f.flash): f.start_us for f in result.association.flashes}
    expected = sorted(flashes[(p.frame, p.flash)] for p in result.positions.moving)
    assert times["flash_us"] == expected and len(expected) >= 2
    assert all(isinstance(t, int) for t in times["flash_us"])
    # One picture with all the flashes: launch times one flash period apart are possible for this
    # fast shot (issue #627). Then there is no launch time, no impact time and no difference from
    # the microphone. With a launch time: test_analysis_club and test_analysis_pipeline.
    assert result.fit.launch_us is None and times["launch_us"] is None
    assert result.club.impact_us is None and times["impact_us"] is None
    assert times["impact_utc"] is None
    assert inp.sound_delay_us is not None and times["mic_difference_us"] is None
    assert times["duration_ms"] == 123
    rest = obj["ball_at_rest"]
    b = result.ball_at_rest
    assert rest["status"] == b.status == "measured" and rest["method"] == "stereo"
    assert rest["position_unit_m"] == pytest.approx(list(b.p_unit_m))
    assert rest["position_fixture_m"] == pytest.approx(list(b.p_fixture_m))
    assert rest["uncertainty_m"] == pytest.approx(b.uncertainty_m)
    for cam in ("a", "b"):
        c = b.circles[cam]
        assert rest["cameras"][cam] == pytest.approx({"x": c.x, "y": c.y, "r": c.r})


def test_radar_comparison_and_quality_without_their_steps(analysed) -> None:
    record, result, _inp = analysed
    obj = _obj(record, result)
    assert list(obj["radar"]) == list(RADAR_KEYS)
    for key in RADAR_KEYS:
        assert obj["radar"][key]["status"] == "none"
    assert obj["comparison"] == {"radar_ball_difference": None, "radar_club_difference": None}
    # Task V4-T5: each flag of section 10.1 is examined; the flags that apply are in "flags",
    # with the fields of section 12.6, and each is in "examined".
    assert obj["quality"]["examined"] == [*FLAG_NAMES, BALL_BOUNCED, IMAGES_DISAGREE]
    flags = obj["quality"]["flags"]
    assert flags == [
        {"name": f.name, "keys": list(f.keys), "value": f.value, "text": f.text}
        for f in result.quality.flags
    ]
    names = [f["name"] for f in flags]
    # The synthetic calibration: a session calibration on the mat, no movement check.
    assert "movement_not_known" in names and "level_not_confirmed" in names
    assert names == [n for n in FLAG_NAMES if n in names]
    assert check_analysis_object(obj) == []


def test_a_radar_value_of_the_input_is_measured_without_confidence(analysed) -> None:
    record, result, _inp = analysed
    radar = RadarValues(ball_speed_mps=50.0, ball_speed_sigma_mps=0.9)
    obj = _obj(record, replace(result, radar=radar))
    assert obj["radar"]["ball_speed_mps"] == {
        "value": 50.0,
        "uncertainty": 0.9,
        "status": "measured",
        "confidence": None,
        "method": "radar",
    }
    assert obj["radar"]["club_speed_mps"]["status"] == "none"
    assert check_analysis_object(obj) == []


def test_the_impact_time_goes_to_computer_time_with_the_clock(analysed) -> None:
    record, result, _inp = analysed

    class Club:
        impact_us = 1_000_000.4
        mic_difference_us = 12.0
        radar_ball_difference = None
        radar_club_difference = None

    clock = ClockInfo(offset_us=1_798_000_000_000_000, rtt_us=100, measured_utc=UTC)
    obj = to_json(
        replace(result, club=Club()),
        1,
        "replay",
        record_number=1,
        session_id="s",
        created_utc=UTC,
        app=APP,
        clock=clock,
    )
    assert obj["times"]["impact_us"] == pytest.approx(1_000_000.4)
    # 1 798 000 000 s after 1970-01-01 is 2026-12-23T04:26:40Z; the impact is 1 s later.
    assert datetime(1970, 1, 1, tzinfo=dt_utc) + timedelta(seconds=1_798_000_000) == datetime(
        2026, 12, 23, 4, 26, 40, tzinfo=dt_utc
    )
    assert obj["times"]["impact_utc"] == "2026-12-23T04:26:41.000000Z"
    assert obj["times"]["mic_difference_us"] == 12.0
    assert check_analysis_object(obj) == []


# ---------------------------------------------------------------- numbers that are not finite


def test_a_value_that_is_not_finite_gets_the_status_none(analysed) -> None:
    record, result, _inp = analysed
    values = dict(result.quality.values)
    values["ball_speed_mps"] = replace(values["ball_speed_mps"], value=math.nan)
    values["vla_deg"] = replace(values["vla_deg"], uncertainty=math.inf, confidence=math.nan)
    bad = replace(result, quality=replace(result.quality, values=values))
    obj = _obj(record, bad)
    assert obj["shot"]["ball_speed_mps"]["status"] == "none"
    assert obj["shot"]["ball_speed_mps"]["value"] is None
    assert obj["shot"]["vla_deg"]["uncertainty"] is None
    # The result follows the values of the file: no measured ball speed, thus not "ok".
    assert obj["result"] == "partial"
    _no_nan_text(obj)


def test_no_number_that_is_not_finite_reaches_the_object(analysed) -> None:
    record, result, _inp = analysed
    rest = replace(
        result.ball_at_rest,
        p_unit_m=np.array([math.nan, 0.0, 0.6]),
        p_fixture_m=np.array([0.0, math.inf, 0.0]),
    )
    bad = replace(result, ball_at_rest=rest, pointing_sigma_deg=math.nan)
    obj = _obj(record, bad, duration_ms=math.inf)
    _no_nan_text(obj)
    assert obj["ball_at_rest"]["status"] == "none"
    assert obj["ball_at_rest"]["position_unit_m"] is None
    assert obj["pointing_sigma_deg"] is None and obj["times"]["duration_ms"] is None
    assert check_analysis_object(obj) == []


def test_value_object_rules() -> None:
    assert value_object(None)["status"] == "none"
    assert value_object(ShotValue("vla_deg", 1.0, 0.1, "bad", 1.0, "stereo"))["status"] == "none"
    assert value_object(ShotValue("vla_deg", None, 0.1, "measured", 1.0, "stereo")) == (
        value_object(None)
    )
    good = value_object(ShotValue("vla_deg", 12.5, 0.2, "measured", 0.9, "stereo"))
    assert good == {
        "value": 12.5,
        "uncertainty": 0.2,
        "status": "measured",
        "confidence": 0.9,
        "method": "stereo",
    }


# ---------------------------------------------------------------- a failed result


def test_a_result_without_values_is_failed_with_the_notes_of_the_cameras(analysed) -> None:
    record, result, _inp = analysed
    values = {k: ShotValue(k) for k in SHOT_KEYS}
    empty = replace(
        result,
        quality=replace(result.quality, values=values, result="failed"),
        camera_text={"a": "No ball image in the frame.", "b": "No usable frame."},
    )
    obj = _obj(record, empty)
    assert obj["result"] == "failed"
    assert obj["error"] == (
        f"{NO_VALUE_ERROR} Camera A: No ball image in the frame. Camera B: No usable frame."
    )
    assert check_analysis_object(obj) == []


def test_the_failed_object_after_an_exception_agrees_with_the_format() -> None:
    obj = failed_json(
        "RuntimeError: boom",
        2,
        "replay",
        record_number=7,
        session_id="abc",
        created_utc=UTC,
        app=APP,
        versions=current_versions(),
        duration_ms=5,
    )
    assert check_analysis_object(obj) == []
    # The steps did not run: there is no "ball_path", "club_speed_sources" or "club".
    missing = ("ball_path", "club_speed_sources", "club")
    assert list(obj) == [name for name in TOP_FIELDS if name not in missing]
    assert obj["result"] == "failed" and obj["error"] == "RuntimeError: boom"
    assert obj["run"] == 2 and obj["record"] == 7
    assert obj["analysis_version"] == ANALYSIS_VERSION
    assert all(v["status"] == "none" for v in obj["shot"].values())
    assert obj["cameras_used"] == [] and obj["times"]["flash_us"] == []


def test_a_bad_origin_or_run_is_refused(analysed) -> None:
    record, result, _inp = analysed
    with pytest.raises(ValueError, match="origin"):
        _obj(record, result, origin="later")
    with pytest.raises(ValueError, match="run"):
        _obj(record, result, run=0)


# ---------------------------------------------------------------- the check of the fields


def test_the_example_file_of_the_format_passes_the_check() -> None:
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert "_example" in data  # a field that the format does not know is permitted
    assert check_analysis_object(data) == []


def _mutations() -> list[tuple[str, Any, str]]:
    """(path, new value or the marker DELETE, part of the expected problem)."""
    return [
        ("format", "flopshot-record", "format"),
        ("format_version", 2, "format_version"),
        ("record", 0, "record"),
        ("run", True, "run"),
        ("origin", "later", "origin"),
        ("created_utc", "yesterday", "created_utc"),
        ("app.commit", 5, "app.commit"),
        ("analysis_version", None, "analysis_version"),
        ("level_reference", "floor", "level_reference"),
        ("pointing_sigma_deg", -1.0, "pointing_sigma_deg"),
        ("result", "good", "result"),
        ("cameras_used", ["a", "a"], "cameras_used"),
        ("cameras.b.frames", [-1], "cameras.b.frames"),
        ("cameras.a.ball_images", 1.5, "cameras.a.ball_images"),
        ("times.flash_us", [1.5], "times.flash_us"),
        ("times.impact_utc", "2026-12-20 19:30", "times.impact_utc"),
        ("ball_at_rest.position_unit_m", [1.0, 2.0], "ball_at_rest.position_unit_m"),
        ("ball_at_rest.method", "guess", "ball_at_rest.method"),
        ("shot.vla_deg.status", "good", "shot.vla_deg.status"),
        ("shot.ball_speed_mps.value", -3.0, "shot.ball_speed_mps.value"),
        ("shot.hla_deg.confidence", 1.5, "shot.hla_deg.confidence"),
        ("shot.spin_axis_deg.value", 1.0, "shot.spin_axis_deg.value"),
        ("shot.club_speed_mps", "DELETE", "shot.club_speed_mps"),
        ("radar.ball_speed_mps.confidence", 0.5, "radar.ball_speed_mps.confidence"),
        ("comparison.radar_ball_difference", "x", "comparison.radar_ball_difference"),
        ("quality.flags", [{"name": "x", "keys": ["bad"], "value": None, "text": ""}], "keys"),
        ("quality", "DELETE", "quality"),
        ("times.launch_us", math.nan, "times.launch_us"),
    ]


@pytest.mark.parametrize(("path", "value", "problem"), _mutations())
def test_the_check_finds_each_bad_field(path: str, value: Any, problem: str) -> None:
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    bad = copy.deepcopy(data)
    *parents, last = path.split(".")
    target = bad
    for p in parents:
        target = target[p]
    if value == "DELETE":
        del target[last]
    else:
        target[last] = value
    problems = check_analysis_object(bad)
    assert problems and any(problem in p for p in problems), problems


FORMAT_DOC = Path(__file__).resolve().parents[2] / "docs" / "shot-record-format.md"


def _examples_of_12_11() -> list[dict[str, Any]]:
    """The JSON examples of section 12.11 of the format document."""
    text = FORMAT_DOC.read_text(encoding="utf-8")
    section = text.split("### 12.11 Examples", 1)[1].split("\n## ", 1)[0]
    blocks = [b.split("```", 1)[0] for b in section.split("```json\n")[1:]]
    return [json.loads(b) for b in blocks]


def test_the_two_examples_of_section_12_11_pass_the_check() -> None:
    examples = _examples_of_12_11()
    assert [e["cameras_used"] for e in examples] == [["a", "b"], ["a"]]
    for data in examples:
        assert check_analysis_object(data) == []


def test_a_comparison_value_needs_the_two_values_with_a_status() -> None:
    # Section 12.7: the difference is null if one of the two values has the status "none".
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["radar"]["ball_speed_mps"] = {
        "value": None,
        "uncertainty": None,
        "status": "none",
        "confidence": None,
        "method": None,
    }
    problems = check_analysis_object(data)
    assert any(p.startswith("comparison.radar_ball_difference") for p in problems), problems
    assert not any("radar_club_difference" in p for p in problems)
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["shot"]["club_speed_mps"] = data["shot"]["spin_axis_deg"]  # status "none"
    problems = check_analysis_object(data)
    assert any(p.startswith("comparison.radar_club_difference") for p in problems), problems
    data["comparison"]["radar_club_difference"] = None
    assert check_analysis_object(data) == []


def test_an_impact_utc_needs_an_impact_us() -> None:
    # Section 12.6: impact_utc is the same time as impact_us, in computer time.
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["times"]["impact_us"] = None
    assert any(p.startswith("times.impact_utc") for p in check_analysis_object(data))
    data["times"]["impact_utc"] = None
    assert check_analysis_object(data) == []


def test_one_camera_gives_no_measured_horizontal_launch_angle() -> None:
    # Section 12.8: with one camera, shot.hla_deg is "estimated" or "none".
    one = _examples_of_12_11()[1]
    one["shot"]["hla_deg"]["status"] = "measured"
    one["shot"]["hla_deg"]["uncertainty"] = 0.2
    assert any(p.startswith("shot.hla_deg.status") for p in check_analysis_object(one))
    two = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    two["shot"]["hla_deg"]["status"] = "measured"
    assert check_analysis_object(two) == []  # two cameras: a measured HLA is permitted


def _one_camera(version: Any, *measured: str) -> dict[str, Any]:
    """The one-camera example of section 12.11 with an ``analysis_version`` and with the given
    ball values as ``measured``. ``result`` follows the values (section 12.3)."""
    one = _examples_of_12_11()[1]
    assert one["cameras_used"] == ["a"]
    if version is None:
        del one["analysis_version"]
    else:
        one["analysis_version"] = version
    for key in measured:
        one["shot"][key]["status"] = "measured"
        one["shot"][key]["uncertainty"] = 0.2
    if "ball_speed_mps" in measured and "vla_deg" in measured:
        one["result"] = "ok"
    return one


def _status_problems(data: dict[str, Any]) -> list[str]:
    """The keys of ``shot`` whose status the check refuses."""
    problems = check_analysis_object(data)
    return sorted(p.split(".")[1] for p in problems if p.startswith("shot.") and ".status" in p)


@pytest.mark.parametrize(
    "version", ["0.4.0", "0.4", "0.4.1", "0.6.0", "0.10.0", "1.0.0", " 0.6.0 "]
)
def test_one_camera_gives_no_measured_ball_value_from_analysis_0_4_0(version: str) -> None:
    # Section 12.8: from analysis 0.4.0 the ball speed, the VLA and the HLA of a result from
    # one camera are "estimated" at best. "0.10.0" is later than "0.4.0": numbers, not text.
    assert check_analysis_object(_one_camera(version)) == []
    for key in ("ball_speed_mps", "vla_deg", "hla_deg"):
        data = _one_camera(version, key)
        assert _status_problems(data) == [key]
        assert len(check_analysis_object(data)) == 1  # no second problem, for example result
    data = _one_camera(version, "ball_speed_mps", "vla_deg", "hla_deg")
    assert _status_problems(data) == ["ball_speed_mps", "hla_deg", "vla_deg"]
    assert any("0.4.0 or later" in p for p in check_analysis_object(data))


@pytest.mark.parametrize("version", ["0.3.0", "0.3.9", "0.3.10", "0.2.0", "0.0.1", "0"])
def test_a_one_camera_file_before_analysis_0_4_0_stays_valid(version: str) -> None:
    # Owner decision (issue #252): an analysis before 0.4.0 permitted a measured ball speed
    # and a measured VLA from one camera. The rule for the HLA applies to each version.
    assert check_analysis_object(_one_camera(version, "ball_speed_mps", "vla_deg")) == []
    assert check_analysis_object(_one_camera(version, "vla_deg")) == []
    assert _status_problems(_one_camera(version, "hla_deg")) == ["hla_deg"]
    data = _one_camera(version, "ball_speed_mps", "vla_deg", "hla_deg")
    assert _status_problems(data) == ["hla_deg"]


@pytest.mark.parametrize("version", ["", "dev", "0.4.0-rc1", "v0.6.0", None, 6])
def test_a_version_that_is_not_a_number_gets_the_rule_of_all_versions(version: Any) -> None:
    # The check cannot tell the version, thus only the rule for the HLA applies. A missing
    # analysis_version, or one that is not text, is a problem of that field as before.
    data = _one_camera(version, "ball_speed_mps", "vla_deg")
    assert _status_problems(data) == []
    assert all(p.startswith("analysis_version") for p in check_analysis_object(data))
    assert _status_problems(_one_camera(version, "hla_deg")) == ["hla_deg"]


@pytest.mark.parametrize("version", ["9" * 5000, "0." + "9" * 5000, "0.4." + "0" * 10000])
def test_a_very_long_version_text_gives_no_exception(version: str) -> None:
    # Python refuses to change more than 4300 digits into a number. Such a text is not a
    # version number: the check gives a list, and only the rule for the HLA applies.
    assert version_key(version) is None
    assert check_analysis_object(_one_camera(version)) == []
    assert check_analysis_object(_one_camera(version, "ball_speed_mps", "vla_deg")) == []
    assert _status_problems(_one_camera(version, "hla_deg")) == ["hla_deg"]
    assert version_key("0.4." + "0" * 4000) == (0, 4, 0)


@pytest.mark.parametrize("version", ["0.3.0", "0.4.0", "0.6.0"])
def test_two_cameras_permit_each_measured_ball_value(version: str) -> None:
    two = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    assert two["cameras_used"] == ["a", "b"]
    two["analysis_version"] = version
    for key in ("ball_speed_mps", "vla_deg", "hla_deg"):
        two["shot"][key]["status"] = "measured"
    assert check_analysis_object(two) == []


@pytest.mark.parametrize("used", [["a"], ["b"]])
def test_the_one_camera_rule_follows_cameras_used_not_the_flag(used: list[str]) -> None:
    # Section 12.8 and vision design, section 10.1: the flag one_camera also applies when only
    # the club points come from one camera. Then cameras_used has the two cameras and the ball
    # values can be measured.
    one = _one_camera("0.6.0", "vla_deg")
    one["cameras_used"] = used
    one["quality"]["flags"] = []
    assert _status_problems(one) == ["vla_deg"]  # one camera, also without the flag
    two = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    flag = {"name": "one_camera", "keys": ["club_speed_mps"], "value": "a", "text": "club"}
    two["quality"]["flags"].append(flag)
    if "one_camera" not in two["quality"]["examined"]:
        two["quality"]["examined"].append("one_camera")
    assert check_analysis_object(two) == []


def test_a_flag_that_applies_is_in_examined() -> None:
    # Section 12.6: a flag that is not in examined was not examined; a flag in flags applies.
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["quality"]["examined"].remove("level_not_confirmed")
    problems = check_analysis_object(data)
    assert any("level_not_confirmed" in p and "examined" in p for p in problems), problems


@pytest.mark.parametrize(
    "value",
    ["9999-99-99T99:99:99Z", "2026-02-30T10:00:00Z", "2026-12-20T24:00:00.000000Z"],
)
def test_created_utc_is_a_real_date_and_time(value: str) -> None:
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["created_utc"] = value
    assert any(p.startswith("created_utc") for p in check_analysis_object(data))
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["created_utc"] = "2026-12-20T19:30:36Z"  # without the fraction: permitted
    assert check_analysis_object(data) == []


def test_a_flash_time_is_not_negative() -> None:
    # Section 4.2: a controller time is a value of esp_timer, which starts at 0.
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["times"]["flash_us"] = [-1500, 0, 1500]
    assert any(p.startswith("times.flash_us") for p in check_analysis_object(data))
    data["times"]["flash_us"] = [0, 1500]
    assert check_analysis_object(data) == []


def test_the_check_finds_a_result_that_does_not_agree_with_the_values() -> None:
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["shot"]["vla_deg"]["status"] = "estimated"
    assert any("result" in p for p in check_analysis_object(data))
    data["result"] = "failed"
    data["error"] = None
    problems = check_analysis_object(data)
    assert any(p.startswith("error") for p in problems)


def test_the_text_of_the_writer_has_no_nan(analysed) -> None:
    record, result, _inp = analysed
    text = json_text(_obj(record, result))
    assert "NaN" not in text and "Infinity" not in text
    assert check_analysis_object(json.loads(text)) == []
