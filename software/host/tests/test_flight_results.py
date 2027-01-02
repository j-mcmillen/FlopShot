"""The results of the flight fit (issue #627): the status, the flags, the notes, ``ball_path`` of
``analysis.json``, the texts of the screens and what the output sends.

The flight fit itself is not used: the tests make the ``BallFit`` by hand from the fit of a perfect
shot (the fixture ``shot`` of ``test_analysis_quality_flags``).
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from dataclasses import replace
from typing import Any, get_args

import pytest
import triage_rig as tr
from dataset_rig import make_session
from test_analysis_quality_flags import _flags, _named
from test_analysis_quality_flags import shot as shot  # the fixture
from test_analysis_result import APP, EXAMPLE, UTC
from test_ui_hit_state import NOW, inputs
from test_ui_shot_panel import shot as shot_object
from test_ui_shot_panel import written

from flopshot.analysis import quality as ql
from flopshot.analysis.club import club_differences
from flopshot.analysis.pipeline import _notes
from flopshot.analysis.result import NO_VALUE_ERROR, to_json
from flopshot.analysis.types import (
    SHOT_KEYS,
    AnalysisResult,
    BallFit,
    ClubResult,
    FitReason,
    ImageCheck,
    RadarValues,
    SpinResult,
)
from flopshot.benchmark.resultfile import analysis_object
from flopshot.core.analysis import summary_of
from flopshot.dataset import shotdata as sd
from flopshot.output import shotvalues as sv
from flopshot.output.session_send import SendRules, value_rules
from flopshot.storage.results import check_analysis_object, read_analysis_file
from flopshot.triage.records import triage_session
from flopshot.ui.hit_state import HitKind, LastResult, hit_state
from flopshot.ui.shot_entry import entry_of_event, missing_reason
from flopshot.ui.shot_panel import smash_content

BS, VLA, HLA, CS, SR, SA = SHOT_KEYS
MODEL = SpinResult(spin_rate_rpm=3000.0, spin_rate_sigma_rpm=300.0, method="model")
PATTERN = SpinResult(3000.0, 30.0, 2.0, 0.5, method="pattern", flashes_used=5)


def checks(*states: str, camera: str = "a") -> tuple[ImageCheck, ...]:
    """The images of one camera, one for each flash. ``a``: agrees, ``o``: off, ``n``: not
    measured."""
    names = {"a": "agrees", "o": "off", "n": "not_measured"}
    return tuple(
        ImageCheck(
            camera,  # type: ignore[arg-type]
            1,
            i,
            1000.0 * i,
            100.0 + 50 * i,
            200.0,
            20.0,
            names[s],  # type: ignore[arg-type]
            None if s == "n" else (9.0 if s == "o" else 0.4),
            s == "a",
        )
        for i, s in enumerate("".join(states))
    )


def straight(fit: BallFit, states: str = "aaaa") -> BallFit:
    return replace(
        fit, model="straight", image_checks=(*checks(states), *checks(states, camera="b"))
    )


def bounce(fit: BallFit, states: str = "aaaa", **changes: Any) -> BallFit:
    assert fit.launch_us is not None
    at = fit.launch_us + 2500.0
    return replace(straight(fit, states), model="bounce", bounce_us=at, t0_us=at, **changes)


def no_fit(fit: BallFit, reason: str, status: str = "none") -> BallFit:
    gone = dict.fromkeys(
        (
            "model",
            "t0_us",
            "p_unit_m",
            "v_unit_mps",
            "v_unit_cov",
            "ball_speed_mps",
            "ball_speed_sigma_mps",
        ),
        None,
    )
    gone |= {"image_checks": ()}
    return replace(fit, status=status, reason=reason, launch_us=None, launch_sigma_us=None, **gone)


def result_of(shot, fit: BallFit, spin: SpinResult | None = MODEL) -> AnalysisResult:  # noqa: F811
    """The last steps of ``analyse_record`` (quality to the result) for this fit."""
    assoc, pos, _, angles, _, _, session = shot
    angles = angles if fit.ok else None
    q = ql.with_spin(ql.quality(pos, fit, angles), spin if fit.ok else None)
    flags = _flags(shot, fit=fit, angles=angles)
    q = ql.with_flags(q, flags, ql.examined_flags(assoc, fit))
    return AnalysisResult(
        analysis_version="0.99.0",
        settings_version="0.1.0",
        detector="classic",
        detector_version="1.0.0",
        calibration_id="c",
        session_calibration_id="sc",
        level_reference=None,
        pointing_sigma_deg=None,
        quality=q,
        ball_at_rest=pos.at_rest,
        detections=(),
        association=assoc,
        positions=pos,
        fit=fit,
        angles=angles,
        cameras_used=("a", "b") if fit.ok else (),
        camera_text=_notes({}, [], assoc, pos, fit),
    )


def json_of(result: AnalysisResult, origin: str = "live") -> dict[str, Any]:
    obj = to_json(result, 1, origin, record_number=1, session_id="s", created_utc=UTC, app=APP)
    assert check_analysis_object(obj) == []
    return json.loads(json.dumps(obj, allow_nan=False))


def statuses(result: AnalysisResult) -> dict[str, str]:
    return {k: v.status for k, v in result.quality.values.items()}


# ---------------------------------------------------------------- the status and the flags


def test_a_result_without_a_fit_has_no_path(shot) -> None:  # noqa: F811
    """Only a result whose ball step did not run is without the field ``ball_path``."""
    res = result_of(shot, shot[2])
    assert json_of(res)["ball_path"]["reason"] is None
    assert "ball_path" not in json_of(replace(res, fit=None))


def test_a_straight_path_with_good_images_is_measured(shot) -> None:  # noqa: F811
    res = result_of(shot, straight(shot[2]))
    assert [statuses(res)[k] for k in (BS, VLA, HLA)] == ["measured"] * 3
    assert res.quality.flags == () and res.quality.launch_status == "measured"
    assert res.quality.examined == (*ql.FLAG_NAMES, ql.BALL_BOUNCED, ql.IMAGES_DISAGREE)


@pytest.mark.parametrize(
    ("states", "want"),
    [
        ("aaaa", (0, 0)),
        ("aoaa", (1, 0)),
        ("naaa", (0, 0)),  # the club can hide the first image
        ("aaan", (0, 0)),  # the last image can be dim
        ("anaa", (0, 1)),  # the camera saw the ball before it and after it
        ("onna", (1, 2)),
        ("annn", (0, 3)),  # the pictures do not confirm most of the path
        ("nn", (0, 2)),
        ("nnaa", (0, 0)),
        ("", (0, 0)),
    ],
)
def test_the_rule_of_the_images(shot, states: str, want: tuple[int, int]) -> None:  # noqa: F811
    fit = replace(shot[2], model="straight", image_checks=checks(states))
    assert ql.bad_images(fit) == want


def test_the_rule_of_the_images_is_for_each_camera(shot) -> None:  # noqa: F811
    """An image that camera A does not measure is not between two images of camera B."""
    images = (*checks("naaa"), *checks("aaaa", camera="b"))
    assert ql.bad_images(replace(shot[2], model="straight", image_checks=images)) == (0, 0)


@pytest.mark.parametrize(("states", "text"), [("aoaa", "not on"), ("anaa", "cannot be measured")])
def test_images_that_disagree_give_estimated_values(shot, states: str, text: str) -> None:  # noqa: F811
    res = result_of(shot, straight(shot[2], states))
    assert [statuses(res)[k] for k in (BS, VLA, HLA)] == ["estimated"] * 3
    (flag,) = res.quality.flags
    assert (flag.name, flag.value, flag.keys) == (ql.IMAGES_DISAGREE, 2, (BS, VLA, HLA))
    assert text in flag.text and "2 of 8" in flag.text
    assert res.quality.values[BS].confidence < ql.GOOD_CONFIDENCE


def test_a_bounce_gives_estimated_values_and_no_model_spin(shot) -> None:  # noqa: F811
    res = result_of(shot, bounce(shot[2]))
    want = {BS: "estimated", VLA: "estimated", HLA: "estimated", CS: "none", SR: "none", SA: "none"}
    assert statuses(res) == want
    (flag,) = res.quality.flags
    assert (flag.name, flag.value, flag.text) == (ql.BALL_BOUNCED, 2.5, ql.BOUNCE_TEXT)
    assert all(ql.BOUNCE_TEXT in res.camera_text[c] for c in ("a", "b"))
    both = result_of(shot, bounce(shot[2], "aoaa"))
    assert [f.name for f in both.quality.flags] == [ql.BALL_BOUNCED, ql.IMAGES_DISAGREE]


def test_a_measured_spin_after_a_bounce_is_estimated(shot) -> None:  # noqa: F811
    assert [statuses(result_of(shot, straight(shot[2]), PATTERN))[k] for k in (SR, SA)] == [
        "measured",
        "measured",
    ]
    after = statuses(result_of(shot, bounce(shot[2]), PATTERN))
    assert (after[SR], after[SA]) == ("estimated", "estimated")


def test_the_radar_check_does_not_apply_after_a_bounce(shot) -> None:  # noqa: F811
    """The radar can see the ball before the bounce."""
    wrong = replace(shot[2].checks, radar_contradiction=True)
    names = [f.name for f in _flags(shot, fit=bounce(shot[2], checks=wrong))]
    assert names == [ql.BALL_BOUNCED]
    names = [f.name for f in _flags(shot, fit=replace(straight(shot[2]), checks=wrong))]
    assert names == ["radar_disagrees"]


def test_one_camera_is_estimated(shot) -> None:  # noqa: F811
    fit = replace(straight(shot[2]), method="radius", radius_camera="a", image_checks=checks("aaa"))
    res = result_of(shot, fit)
    assert [statuses(res)[k] for k in (BS, VLA, HLA)] == ["estimated"] * 3


def test_the_club_cover_after_a_bounce_starts_at_the_bounce(shot) -> None:  # noqa: F811
    """The flashes between the impact and the bounce are not on the path of the fit."""
    from test_analysis_quality_flags import S

    from flopshot.analysis.geometry import ball_circles
    from flopshot.analysis.lenses import camera_lenses
    from flopshot.analysis.types import ClubObservation, Flash, FrameDetections

    _, _, fit, _, flashes, cal, session = shot
    fit = bounce(fit)
    lenses = camera_lenses(cal, session, None)
    before = Flash(**{**_fields(flashes[0]), "t_us": fit.t0_us - 1000.0})
    after = Flash(**{**_fields(flashes[0]), "t_us": fit.t0_us + 1.0})
    x, y, r = ball_circles(*lenses["a"], fit.p_unit_m[None, :])[0]
    big = 40 * r
    club = ClubObservation("a", before.frame, x, y, x - big, y - big, x + big, y + big, 0.9)
    seen = [FrameDetections("a", before.frame, "ok", (), (club,), 0.0, "classic", "1")]
    assert ql.club_overlap_flashes(fit, (before,), seen, lenses, S) == 0
    assert ql.club_overlap_flashes(fit, (after,), seen, lenses, S) == 1


def _fields(flash: Any) -> dict[str, Any]:
    return {n: getattr(flash, n) for n in type(flash).__dataclass_fields__}


# ---------------------------------------------------------------- no value, with the reason


def test_each_reason_has_its_texts() -> None:
    assert set(sd.NO_PATH_TEXTS) == set(get_args(FitReason))
    assert set(ql.FLIGHT_REASON_TEXT) == set(get_args(FitReason))
    assert (sd.BALL_BOUNCED, sd.IMAGES_DISAGREE) == (ql.BALL_BOUNCED, ql.IMAGES_DISAGREE)
    assert sv.FLAG_BOUNCED == ql.BALL_BOUNCED


@pytest.mark.parametrize("status", ["none", "rejected"])
@pytest.mark.parametrize("reason", get_args(FitReason))
def test_a_fit_without_a_value_tells_the_reason(shot, reason: str, status: str) -> None:  # noqa: F811
    res = result_of(shot, no_fit(shot[2], reason, status))
    assert set(statuses(res).values()) == {"none"}
    obj = json_of(res)
    assert obj["result"] == "failed" and obj["error"].startswith(NO_VALUE_ERROR)
    text = ql.FLIGHT_REASON_TEXT[reason]
    assert obj["error"].count(text) == 1  # not one time for each camera
    assert all(text in obj["cameras"][c]["text"] for c in ("a", "b"))
    assert obj["ball_path"]["reason"] == reason and obj["ball_path"]["model"] is None
    if status == "rejected":
        assert _named(_flags(shot, fit=res.fit), "fit_rejected").text == text


# ---------------------------------------------------------------- analysis.json


def test_the_file_has_the_path_and_the_images(shot) -> None:  # noqa: F811
    obj = json_of(result_of(shot, bounce(shot[2], "aon")))
    path = obj["ball_path"]
    assert (path["status"], path["reason"], path["model"]) == ("ok", None, "bounce")
    assert path["bounce_us"] == pytest.approx(shot[2].launch_us + 2500.0, abs=0.06)
    assert [c["state"] for c in path["image_checks"]] == ["agrees", "off", "not_measured"] * 2
    assert path["image_checks"][1] == {
        "camera": "a",
        "frame": 1,
        "flash": 1,
        "t_us": 1000.0,
        "x": 150.0,
        "y": 200.0,
        "r": 20.0,
        "state": "off",
        "distance_px": 9.0,
        "used": False,
    }


def test_an_image_that_is_not_finite_is_left_out(shot) -> None:  # noqa: F811
    good, bad, other = checks("aaa")
    images = (good, replace(bad, x=float("nan")), replace(other, distance_px=float("inf")))
    fit = replace(shot[2], model="straight", image_checks=images)
    found = json_of(result_of(shot, fit))["ball_path"]["image_checks"]
    assert [c["flash"] for c in found] == [0, 2] and found[1]["distance_px"] is None


def test_the_benchmark_writes_the_same_path(shot) -> None:  # noqa: F811
    class Record:
        number, session_id, clock = 1, "s", None

    res = result_of(shot, straight(shot[2], "aoa"))
    obj = analysis_object(
        res,
        run=1,
        origin="benchmark",
        record=Record(),
        created_utc=UTC,
        app=APP,  # type: ignore[arg-type]
    )
    assert obj["ball_path"] == json_of(res)["ball_path"]
    assert check_analysis_object(obj) == []


@pytest.mark.light
@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"status": "good"}, "ball_path.status"),
        ({"reason": 4}, "ball_path.reason"),
        ({"model": "roll"}, "ball_path.model"),
        ({"bounce_us": 5.0}, "ball_path.bounce_us"),
        ({"image_checks": None}, "ball_path.image_checks"),
        ({"image_checks": [{}]}, "ball_path.image_checks[0].camera"),
    ],
)
def test_the_check_of_the_path(change: dict[str, Any], problem: str) -> None:
    """The example is a file of an analysis before issue #627: it has no ``ball_path``."""
    data = read_analysis_file(EXAMPLE)
    assert "ball_path" not in data and check_analysis_object(data) == []
    good = {
        "status": "ok",
        "reason": None,
        "model": "straight",
        "bounce_us": None,
        "image_checks": [],
    }
    assert check_analysis_object({**data, "ball_path": good}) == []
    bad = check_analysis_object({**data, "ball_path": {**good, **change}})
    assert bad and any(p.startswith(problem) for p in bad)


@pytest.mark.light
@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"created_utc": "today"}, "session_calibration_by_hand.created_utc"),
        ({"after_record": "yes"}, "session_calibration_by_hand.after_record"),
        ({"other_session": None}, "session_calibration_by_hand.other_session"),
    ],
)
def test_the_check_of_a_session_calibration_by_hand(change: dict[str, Any], problem: str) -> None:
    """The optional object of issue #693."""
    data = read_analysis_file(EXAMPLE)
    good = {"created_utc": UTC, "after_record": None, "other_session": False}
    assert check_analysis_object({**data, "session_calibration_by_hand": good}) == []
    bad = check_analysis_object({**data, "session_calibration_by_hand": {**good, **change}})
    assert bad and bad[0].startswith(problem)


# ---------------------------------------------------------------- the users of the ball values


def test_the_radar_difference_is_null_after_a_bounce(shot) -> None:  # noqa: F811
    radar = RadarValues(ball_speed_mps=50.0, ball_speed_sigma_mps=0.5)
    club = ClubResult(radar_ball_difference=-0.4)
    for fit, want in ((straight(shot[2]), -0.4), (bounce(shot[2]), None)):
        q = result_of(shot, fit).quality
        assert club_differences(club, q, fit, radar).radar_ball_difference == want


@pytest.mark.parametrize(
    "rules",
    [
        *(sv.ValueRules(spin_if_none=policy) for policy in sv.SPIN_IF_NONE_POLICIES),
        value_rules(SendRules(allow_estimated=True)),
        value_rules(SendRules(allow_estimated=True, spin_if_none_rpm=2500.0)),
    ],
    ids=["refuse", "default", "zero", "command", "command-spin"],
)
@pytest.mark.parametrize("status", ["none", "estimated", "measured"])
def test_opengolfsim_gets_a_shot_after_a_bounce(shot, rules: sv.ValueRules, status: str) -> None:  # noqa: F811
    """Owner decision of 31 December 2026: always the spin 0 after a bounce, also if the result
    has a spin."""
    obj = json_of(result_of(shot, bounce(shot[2])))
    if status != "none":
        for key, value in ((SR, 4000.0), (SA, -12.0)):
            obj["shot"][key].update(value=value, status=status, method="pattern")
    d = sv.decide_shot(obj, rules)
    assert d.sent and (d.result.spin_rate_rpm, d.result.spin_axis_deg) == (0.0, 0.0)
    assert d.result.ball_speed_mps == obj["shot"][BS]["value"]
    assert d.notes == (sv.NOTE_BOUNCE, sv.NOTE_SPIN_BOUNCE) and d.debug_notes == ()


def test_opengolfsim_keeps_its_rules_for_a_bounce(shot) -> None:  # noqa: F811
    obj = json_of(result_of(shot, bounce(shot[2])))
    d = sv.decide_shot(obj, sv.ValueRules(allow_estimated=False))
    assert not d.sent and d.reason == "the ball speed is estimated"
    # A straight shot without a spin rate is refused as before.
    obj = json_of(result_of(shot, straight(shot[2]), None))
    assert sv.decide_shot(obj).refusal == sv.REFUSE_SPIN_NONE


# ---------------------------------------------------------------- the screens


def bounced_object() -> dict[str, Any]:
    none = {"value": None, "uncertainty": None, "status": "none", "confidence": None}
    obj = copy.deepcopy(shot_object())
    for key in (BS, VLA, HLA):
        obj[key]["status"] = "estimated"
    for key in (SR, SA):
        obj[key] = {**none, "method": None}
    return obj


@pytest.mark.light
def test_the_screens_tell_a_bounce() -> None:
    event = replace(written(3, bounced_object(), "partial"), flags=(ql.BALL_BOUNCED,))
    entry = entry_of_event(event)
    data = entry.data
    assert data is not None
    assert data.headline == "Shot data: partial, after a bounce on the mat"
    for key in (SR, SA):
        assert missing_reason(entry, key, "normal") == sd.BOUNCED_REASON
    assert smash_content(data).mark == f"not available: {sd.BOUNCED_REASON}"
    # Also two measured speeds give no smash factor after a bounce.
    measured = sd.shot_data_from_shot(shot_object(), "ok", flags=[ql.BALL_BOUNCED])
    assert smash_content(measured).number == "-"
    assert smash_content(sd.shot_data_from_shot(shot_object(), "ok")).number == "1.47"
    state = hit_state(inputs(result=LastResult(3, NOW, data)))
    assert state.kind is HitKind.RESULT and "(after a bounce on the mat)" in state.action


@pytest.mark.light
def test_the_screens_tell_images_that_disagree() -> None:
    data = sd.shot_data_from_shot(shot_object(), "partial", flags=[ql.IMAGES_DISAGREE])
    assert data.headline == "Shot data: partial, some ball pictures do not fit the path"


@pytest.mark.light
def test_the_tiles_tell_why_there_is_no_ball_speed() -> None:
    """The club speed gives the result "partial": the tiles of the ball tell the reason."""
    none = {"value": None, "status": "none"}
    obj = {**shot_object(), **dict.fromkeys((BS, VLA, HLA, SR, SA), none)}
    event = replace(written(3, obj, "partial"), path_reason="left_view")
    entry = entry_of_event(event)
    for key in (BS, VLA, HLA):
        assert missing_reason(entry, key, None) == "the ball left the pictures too early"
    assert missing_reason(entry, SR, None) == "no ball speed"
    assert entry.data is not None and entry.data.headline.endswith(
        "no ball speed: the ball left the pictures too early"
    )
    unknown = sd.shot_data_from_shot(obj, "partial", path_reason="a_new_reason")
    assert unknown.remarks == ()  # a file of a later analysis


def test_the_live_summary_has_the_flags_and_the_reason(shot) -> None:  # noqa: F811
    s = summary_of(json_of(result_of(shot, bounce(shot[2]))))
    assert s.flags == (ql.BALL_BOUNCED,) and s.path_reason is None
    assert s.text().endswith("; after a bounce on the mat")
    s = summary_of(json_of(result_of(shot, no_fit(shot[2], "no_path"))))
    assert s.path_reason == "no_path" and "No ball path agrees" in s.text()


# ---------------------------------------------------------------- the triage report


def _causes(session: Any) -> Mapping[str, Any]:
    (record,) = triage_session(session).records
    return {c.code: c for c in record.causes}


@pytest.mark.light
@pytest.mark.parametrize("name", [ql.BALL_BOUNCED, ql.IMAGES_DISAGREE])
def test_the_triage_shows_the_two_flags(tmp_path, name: str) -> None:
    session = make_session(tmp_path)
    flag = tr.flag(name, [BS, VLA, HLA], text="In words.")
    tr.shot_with_result(
        session, quality=tr.quality(flag), shot=tr.estimated(BS, VLA, HLA), result="partial"
    )
    cause = _causes(session)[f"flag:{name}"]
    assert (cause.step, cause.severity, cause.text) == ("fit", "fail", "In words.")
