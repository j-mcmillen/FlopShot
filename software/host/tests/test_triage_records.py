"""The first failed step of each record (``flopshot.triage.records``, issue #420): hand-made
sessions with one fault for each case."""

from __future__ import annotations

import builtins
import io
import json
import os
from pathlib import Path

import dataset_rig as rig
import pytest
import triage_rig as tr

from flopshot.analysis.quality import (
    BALL_BOUNCED,
    FLAG_NAMES,
    IMAGES_DISAGREE,
    LEFT_PICTURE_FLAG,
    NOT_EXPOSED_FLAG,
)
from flopshot.analysis.result import failed_json
from flopshot.storage.model import AppInfo
from flopshot.storage.reader import FormatError
from flopshot.triage import model as m
from flopshot.triage.conditions import evaluate
from flopshot.triage.records import FLAG_RULES, OLD_FLAGS, triage_session

pytestmark = pytest.mark.light


@pytest.fixture
def session(tmp_path: Path) -> Path:
    return rig.make_session(tmp_path)


def one(session: Path) -> m.RecordTriage:
    (record,) = triage_session(session).records
    assert tuple(s.step for s in record.steps) == m.STEPS
    assert record.readable, record.read_error
    return record


def states(record: m.RecordTriage) -> dict[str, str]:
    return {s.step: s.state for s in record.steps}


def fails(record: m.RecordTriage) -> list[str]:
    return [c.code for c in record.causes if c.severity == "fail"]


def warnings(record: m.RecordTriage) -> list[str]:
    return [c.code for c in record.causes if c.severity == "warning"]


# ---------------------------------------------------------------- facts


def test_a_good_record_passes_each_step(session):
    tr.good_shot(session)
    r = one(session)
    assert set(states(r).values()) == {m.PASS}
    assert r.ok and r.first_failed is None and r.causes == ()
    assert (r.attempt, r.real_shot, r.verdict, r.trigger) == (True, True, "pass", "radar")
    assert (r.club, r.ball, r.folder, r.kind) == ("7i", "normal", "0001_shot", "shot")


def test_the_facts_of_the_example_session(tmp_path):
    s = triage_session(tr.copy_example(tmp_path))
    assert (s.name, s.synthetic, s.partial, s.mic_distance_m) == ("example", False, 0, 1.0)
    assert s.events and s.events[0]["type"] == "session_start"
    (r,) = s.records
    assert r.ok
    assert warnings(r) == ["flag:movement_not_known", "flag:level_not_confirmed"]
    a, t = r.cameras["a"], r.times
    assert (a.frames_expected, a.frames_ok, a.frame_files) == (1, 1, ("cam_a_0.png",))
    assert (a.ball_images, a.club_images, a.rest_circle) == (3, 1, (600.0, 430.0, 47.6))
    assert a.flash_us == t.flash_us == (41205431, 41206931, 41208431)
    assert (t.radar_us, t.mic_us, t.camera_trigger_us) == (41203311, 41209731, (41203342,))
    assert t.mic_impact_us == pytest.approx(41209731 - 1e6 / 343)
    # The example has no check detection_before_impact: its rule gives the value.
    assert t.detection_lead_us == round(41209731 - 1e6 / 343 - 41203311)
    f = r.analysis
    assert f is not None
    assert (f.file, f.run, f.origin, f.result, f.duration_ms) == (
        "analysis.json",
        1,
        "live",
        "ok",
        412,
    )
    assert f.shot["ball_speed_mps"] == m.ValueFacts(52.3, 0.2, "measured", "stereo")
    assert f.radar["club_speed_mps"].value == 37.5
    assert f.mic_difference_us == pytest.approx(f.impact_us - t.mic_impact_us)
    assert (f.output_known, f.output_error) == (True, None)


def test_the_distance_to_the_microphone(session):
    record = tr.good_shot(session)
    tr.set_check_text(record, "detection_before_impact", "Before.", 5000)
    s = triage_session(session)
    assert s.records[0].times.detection_lead_us == 5000  # the value of the check
    assert any("another distance" in n for n in s.notes)
    s = triage_session(session, mic_distance_m=0.5)
    assert s.records[0].times.detection_lead_us == round(6420 - 0.5e6 / 343)
    assert s.mic_distance_m == 0.5
    assert s.notes == (  # the stored value has the distance of the recording
        "The capture check of 1 record(s) used another distance to the microphone than the page.",
    )
    with pytest.raises(ValueError):
        triage_session(session, mic_distance_m=-1.0)


# ---------------------------------------------------------------- one fault: the capture


def test_a_missed_shot(session):
    rig.add_missed(session, 1)
    r = one(session)
    assert (r.kind, r.first_failed, r.attempt, r.real_shot) == ("missed", m.TRIGGER, True, False)
    assert fails(r) == ["missed_shot"]
    assert set(list(states(r).values())[1:]) == {m.NOT_KNOWN}


def test_a_false_trigger_has_no_ball_to_find(session):
    tr.good_shot(session, false_trigger=True, failed=("ball_seen_a", "ball_seen_b"))
    r = one(session)
    assert r.first_failed == m.TRIGGER and r.false_trigger and not r.attempt
    assert fails(r) == ["label:false_trigger"]
    assert states(r)[m.FRAMES] == states(r)[m.EXPOSURE] == m.PASS
    assert set(list(states(r).values())[3:]) == {m.NOT_KNOWN}


def test_a_lost_controller_record_fails_the_frames(session):
    record = tr.good_shot(session, analysis=False)
    tr.lose_controller_record(record)
    r = one(session)
    assert states(r)[m.TRIGGER] == states(r)[m.EXPOSURE] == m.NOT_KNOWN
    assert r.first_failed == m.FRAMES and not r.controller_record and not r.attempt
    assert fails(r) == ["controller_record_lost", "check:flash_count", "check:radar_data"]
    assert "trigger_not_known" in warnings(r)
    assert r.times == m.Times()


def test_a_lost_controller_record_is_not_a_ball_that_is_not_found(session):
    """The analysis has no flash numbers, thus no moving ball image with one. The checks and the
    detector show the ball in the two cameras."""
    flags = tr.quality(tr.flag("ball_not_found"))
    record = tr.shot_with_result(session, result="failed", quality=flags)
    tr.lose_controller_record(record)
    r = one(session)
    assert r.first_failed == m.FRAMES
    assert states(r)[m.BALL_FOUND] == m.PASS and "flag:ball_not_found" in warnings(r)
    assert states(r)[m.ASSOCIATION] == states(r)[m.FIT] == m.NOT_KNOWN
    assert "no flash numbers" in r.step(m.ASSOCIATION).text


def test_a_manual_trigger_is_not_a_fail(session):
    tr.good_shot(session, trigger="manual")
    r = one(session)
    assert states(r)[m.TRIGGER] == m.NOT_KNOWN and r.first_failed is None and not r.attempt
    assert warnings(r) == ["manual_trigger"]
    assert states(r)[m.OUTPUT] == m.PASS


def test_the_second_trigger_is_a_warning(session):
    tr.good_shot(session, trigger="mic", failed=("detection_before_impact",))
    r = one(session)
    assert r.ok and r.attempt and warnings(r) == ["mic_trigger"]
    assert r.times.detection_lead_us is None


def test_a_late_detection_and_no_microphone_time_are_warnings(session):
    tr.good_shot(session, failed=("detection_before_impact", "impact_time"))
    r = one(session)
    assert r.ok and warnings(r) == ["check:detection_before_impact", "check:impact_time"]


def test_a_missing_frame(session):
    tr.lose_frame(tr.good_shot(session, analysis=False), "b")
    r = one(session)
    assert r.first_failed == m.FRAMES and fails(r) == ["check:frame_b"]
    assert states(r)[m.BALL_FOUND] == m.NOT_KNOWN  # camera B gave nothing to examine
    assert r.cameras["b"].frames_ok == 0 and r.cameras["b"].frame_files == ()


def test_a_missing_frame_explains_a_result_from_one_camera(session):
    """Camera A saw the ball in flight: the live output sends the shot of one camera."""
    record = tr.good_shot(session, analysis=False)
    tr.lose_frame(record, "b")
    rig.add_analysis(record, **rig.ONE_CAMERA_RESULT)
    r = one(session)
    assert r.first_failed == m.FRAMES and fails(r) == ["check:frame_b"]
    assert states(r)[m.OUTPUT] == m.PASS
    assert states(r)[m.ASSOCIATION] == m.NOT_KNOWN and states(r)[m.FIT] == m.PASS
    assert "flag:one_camera" in warnings(r)


@pytest.mark.parametrize("check", ["flash_count", "radar_data"])
def test_an_incomplete_set(session, check):
    record = tr.good_shot(session, analysis=False, failed=(check,))
    tr.set_check_text(record, check, "2 of 3.", 2)
    r = one(session)
    assert r.first_failed == m.FRAMES and fails(r) == [f"check:{check}"]
    assert (r.causes[0].text, r.causes[0].value) == ("2 of 3.", 2)
    assert r.step(m.FRAMES).text == "2 of 3."


def test_flashes_not_in_the_exposure(session):
    tr.good_shot(session, analysis=False, failed=("flashes_in_exposure",))
    r = one(session)
    assert r.first_failed == m.EXPOSURE and fails(r) == ["check:flashes_in_exposure"]


def test_the_exposure_is_not_known_in_the_stream_mode(session):
    """Protocol 8 (controller link 13.3): null with ``camera_sync`` ``delay`` passes the check, but
    nobody examined the exposure. A dark image is still a fail."""

    def change(data):
        data["controller_record"]["camera_sync"] = "delay"
        data["controller_record"]["flags"]["flashes_in_exposure"] = None

    record = tr.good_shot(session)
    tr.edit_json(record / "shot.json", change)
    r = one(session)
    assert r.checks["flashes_in_exposure"] and fails(r) == []
    assert states(r)[m.EXPOSURE] == m.NOT_KNOWN
    assert r.step(m.EXPOSURE).text.startswith("It is not known if the flashes were in the exposure")
    dark = tr.good_shot(session, 2, analysis=False, failed=("ball_seen_a",))
    tr.edit_json(dark / "shot.json", change)
    tr.write_image(dark, "a", 3)
    r = triage_session(session).records[1]
    assert r.first_failed == m.EXPOSURE and "dark_frame:a" in fails(r)


@pytest.mark.parametrize(("missing", "expected"), [(None, None), (0, 1), (7, 8)])
def test_the_missing_frames_of_a_stream_window(session, missing, expected):
    """Issue #532: the number can be unknown (null). The triage then does not fail."""

    def change(data):
        data["cameras"]["a"]["stream"] = {"frames_missing": missing}

    tr.edit_json(tr.good_shot(session) / "shot.json", change)
    assert one(session).cameras["a"].frames_expected == expected


@pytest.mark.parametrize(("level", "code"), [(3, "dark_frame:a"), (255, "white_frame:a")])
def test_a_dark_or_a_white_frame_fails_the_exposure(session, level, code):
    tr.write_image(tr.good_shot(session, analysis=False, failed=("ball_seen_a",)), "a", level)
    r = one(session)
    assert r.first_failed == m.EXPOSURE and fails(r) == [code, "check:ball_seen_a"]


@pytest.mark.parametrize(
    ("name", "group"),
    [
        ("saturated", m.EXPOSURE),
        ("flash_not_exposed", m.EXPOSURE),
        ("ball_left_picture", m.BALL_FOUND),  # the frames are good: the ball is not in them
    ],
)
def test_a_flag_that_limits_no_value_is_a_warning(session, name, group):
    tr.shot_with_result(session, quality=tr.quality(tr.flag(name, value=0.2)))
    r = one(session)
    assert r.ok and warnings(r) == [f"flag:{name}"]
    assert r.causes[0].step == group and r.causes[0].value == 0.2


def test_a_path_that_misses_the_ball_at_rest_fails_the_fit(session):
    tr.shot_with_result(session, quality=tr.quality(tr.flag("path_misses_rest", value=39.7)))
    r = one(session)
    assert r.first_failed == m.FIT and "flag:path_misses_rest" in fails(r)


@pytest.mark.parametrize("cam", ["a", "b"])
def test_an_image_with_light_and_without_a_ball(session, cam):
    record = tr.good_shot(session, analysis=False)
    tr.write_image(record, cam, tr.lit_mat())
    tr.set_checks(record)
    r = one(session)
    assert r.first_failed == m.BALL_FOUND and fails(r) == [f"check:ball_seen_{cam}"]
    assert states(r)[m.EXPOSURE] == m.PASS and not r.real_shot


def test_an_image_with_nothing_lit(session):
    """The tool cannot tell an empty view from a view without light: the text names the possible
    causes, and it tells that the other camera shows the ball."""
    record = tr.good_shot(session, analysis=False)
    tr.write_image(record, "b", tr.dark_noise())
    tr.set_checks(record)
    r = one(session)
    assert r.first_failed == m.EXPOSURE and fails(r) == ["dark_frame:b", "check:ball_seen_b"]
    text = r.causes[0].text
    for part in (
        "Nothing is lit in the image of camera B",
        "no light reached the view of this camera",
        "its lens is covered",
        "does not look at the region",
        "Camera A shows the ball of the same shot",
        "the cause is at camera B",
    ):
        assert part in text
    tr.write_image(record, "a", tr.dark_noise())
    tr.set_checks(record)
    r = one(session)
    assert fails(r)[:2] == ["dark_frame:a", "dark_frame:b"]
    assert not any("shows the ball" in c.text for c in r.causes)


def test_the_image_level_when_the_analysis_fails_for_a_camera(session):
    """The capture check passes, but the analysis or the association fails for camera B."""
    one_camera = rig.ONE_CAMERA_RESULT
    for number, (images, level, codes) in enumerate(
        (
            (0, 255, ["white_frame:b", "ball_images:b"]),
            (3, 255, ["white_frame:b", "flag:one_camera"]),
            (3, 3, ["dark_frame:b", "flag:one_camera"]),
            (3, tr.lit_mat(), ["flag:one_camera"]),
        ),
        start=1,
    ):
        changes = one_camera | {"cameras": tr.camera_facts(3, images)}
        record = tr.shot_with_result(session, number, **changes)
        tr.write_image(record, "b", level)
        r = triage_session(session).records[-1]
        assert fails(r) == codes
        assert states(r)[m.EXPOSURE] == (m.FAIL if len(codes) == 2 else m.PASS)


def test_the_image_level_when_the_flash_numbers_are_not_certain(session):
    """The fault can be in each camera, also in a camera that gave ball positions."""
    text = "The flash numbers of the ball images are not certain."
    flags = tr.quality(tr.flag("few_ball_images", text=text, value=3))
    shot = tr.estimated(*tr.BALL_KEYS)
    record = tr.shot_with_result(session, result="partial", shot=shot, quality=flags)
    assert one(session).first_failed == m.ASSOCIATION
    tr.write_image(record, "a", 255)
    r = one(session)
    assert r.first_failed == m.EXPOSURE
    assert fails(r) == ["white_frame:a", "flag:few_ball_images"]


def test_the_analysis_finds_a_ball_that_the_check_does_not_find(session):
    tr.good_shot(session, failed=("ball_seen_a",))
    r = one(session)
    assert states(r)[m.BALL_FOUND] == m.PASS and "check:ball_seen_a" in warnings(r)
    # A failed check does not stop the send: the result shows the ball with certainty.
    assert r.ok and fails(r) == [] and states(r)[m.OUTPUT] == m.PASS


def test_the_output_accepts_a_good_result_without_the_radar_record(session):
    tr.good_shot(session, failed=("radar_data",))
    r = one(session)
    assert r.verdict == "fail"
    assert r.first_failed == m.FRAMES and fails(r) == ["check:radar_data"]
    assert states(r)[m.OUTPUT] == m.PASS
    assert evaluate(triage_session(session))[-2].value == "1 of 1 accepted by the output"


BALL_SEEN = ("ball_seen_a", "ball_seen_b")


def few_positions() -> dict:
    return tr.quality(tr.flag("few_ball_images", value=2, text="The fit uses 2 ball positions."))


def test_a_practice_swing_is_not_sent(session):
    """The analysis took parts of the club for ball images: only the step "output" fails."""
    record = tr.good_shot(session, analysis=False, failed=BALL_SEEN)
    tr.add_result(record, quality=few_positions())
    r = one(session)
    assert r.first_failed == m.OUTPUT and fails(r) == ["output:practice_swing"]
    assert r.step(m.OUTPUT).text == (
        "The live output does not send the record: practice swing: the ball did not move "
        "(no ball image in camera A or B; analysis flags: few_ball_images)."
    )
    assert r.analysis.output_error is None  # the values alone are good
    assert evaluate(triage_session(session))[-2].value == "0 of 1 accepted by the output"


def test_a_practice_swing_with_the_ball_images_of_one_camera(session):
    record = tr.good_shot(session, analysis=False, failed=BALL_SEEN)
    rig.add_analysis(record, **rig.ONE_CAMERA_RESULT)
    r = one(session)
    assert states(r)[m.BALL_FOUND] == m.FAIL  # camera B: the earlier step stays the first
    assert r.first_failed != m.OUTPUT and fails(r)[-1] == "output:practice_swing"


def test_a_record_that_is_not_a_practice_swing(session):
    """The two parts of the rule are necessary, and another reason of the output comes first."""
    tr.good_shot(session, 1, failed=BALL_SEEN)  # no flag: the result shows the ball
    one_check = tr.good_shot(session, 2, analysis=False, failed=BALL_SEEN[:1])
    tr.add_result(one_check, quality=few_positions())
    failed = tr.good_shot(session, 3, analysis=False, failed=BALL_SEEN)
    tr.add_result(failed, result="failed", quality=few_positions())
    label = tr.good_shot(session, 4, analysis=False, failed=BALL_SEEN, bad_capture=True)
    tr.add_result(label, quality=few_positions())
    codes = [
        [c for c in fails(r) if c.startswith("output:")] for r in triage_session(session).records
    ]
    assert codes == [[], [], ["output:failed"], ["output:record"]]


def test_the_check_sees_objects_that_are_not_the_ball(session):
    flags = tr.quality(tr.flag("one_camera", value="a"))
    values = tr.estimated(*tr.BALL_KEYS)
    tr.shot_with_result(
        session,
        result="partial",
        cameras_used=["a"],
        cameras=tr.camera_facts(3, 1),
        shot=values,
        quality=flags,
    )
    r = one(session)
    assert r.first_failed == m.BALL_FOUND and fails(r) == ["ball_images:b"]
    assert states(r)[m.ASSOCIATION] == m.NOT_KNOWN


def test_the_flag_ball_not_found(session):
    numbers = tr.flag("few_ball_images", text="The flash numbers are not certain.")
    flags = tr.quality(tr.flag("ball_not_found", value=1), numbers)
    tr.shot_with_result(session, result="failed", quality=flags)
    r = one(session)
    assert r.first_failed == m.BALL_FOUND
    assert fails(r) == ["flag:ball_not_found", "output:failed"]
    assert states(r)[m.ASSOCIATION] == states(r)[m.FIT] == m.NOT_KNOWN
    assert states(r)[m.CALIBRATION] == m.PASS


def test_a_bad_capture_report(session):
    tr.good_shot(session, bad_capture=True)
    r = one(session)
    assert r.first_failed == m.BALL_FOUND and r.attempt
    assert fails(r) == ["label:bad_capture", "output:record"]


# ---------------------------------------------------------------- one fault: the analysis


def test_a_result_from_one_camera(session):
    result = rig.ONE_CAMERA_RESULT | {"cameras": tr.camera_facts(3, 3)}
    tr.shot_with_result(session, **result)
    r = one(session)
    assert r.first_failed == m.ASSOCIATION and fails(r) == ["flag:one_camera"]
    assert states(r)[m.FIT] == states(r)[m.CALIBRATION] == states(r)[m.OUTPUT] == m.PASS


def test_one_camera_for_the_club_only_is_a_warning(session):
    flags = tr.quality(tr.flag("one_camera", ["club_speed_mps"], value="a"))
    tr.shot_with_result(session, quality=flags)
    assert one(session).ok


@pytest.mark.parametrize(
    ("text", "fail"),
    [
        ("The flash numbers of the ball images are not certain.", True),
        (
            "The flash numbers of the ball images are not certain. The values do not depend "
            "on them.",
            False,
        ),
        ("The fit uses 2 ball positions.", False),
    ],
)
def test_the_flash_numbers(session, text, fail):
    shot = tr.estimated(*tr.BALL_KEYS) if fail else {}
    flags = tr.quality(tr.flag("few_ball_images", text=text))
    tr.shot_with_result(session, result="partial" if fail else "ok", shot=shot, quality=flags)
    r = one(session)
    assert r.first_failed == (m.ASSOCIATION if fail else None)
    assert [c.code for c in r.causes] == ["flag:few_ball_images"]


NOT_CERTAIN = (
    "The flash numbers of the ball images are not certain. The values do not depend on them."
)


@pytest.mark.parametrize("text", ["The fit uses 2 ball positions.", NOT_CERTAIN])
def test_too_few_ball_positions_are_the_first_cause_of_the_fit(session, text):
    """The uncertainty of 2 positions is large: the flag explains it, not the general text."""
    flags = tr.quality(tr.flag("few_ball_images", text=text, value=2))
    shot = tr.estimated("ball_speed_mps", "vla_deg")
    tr.shot_with_result(session, result="partial", shot=shot, quality=flags)
    r = one(session)
    assert r.first_failed == m.FIT and states(r)[m.ASSOCIATION] == m.PASS
    assert fails(r) == ["flag:few_ball_images", "value:ball_speed_mps", "value:vla_deg"]
    assert "only 2 ball position(s)" in r.causes[0].text and r.causes[0].value == 2
    assert "ball speed, vertical launch angle" in r.causes[0].text
    assert r.step(m.FIT).text == r.causes[0].text
    # The flash numbers are another fact: this warning stays.
    assert warnings(r) == (["flag:few_ball_images"] if text == NOT_CERTAIN else [])


def test_few_ball_images_without_an_effect_is_a_warning(session):
    # 3 positions are sufficient for the flag: another cause makes the uncertainty large.
    flags = tr.quality(tr.flag("few_ball_images", text=NOT_CERTAIN, value=3))
    shot = tr.estimated("ball_speed_mps")
    tr.shot_with_result(session, result="partial", shot=shot, quality=flags)
    # 2 positions, and the values are measured.
    flags = tr.quality(tr.flag("few_ball_images", text="The fit uses 2 ball positions.", value=2))
    tr.shot_with_result(session, 2, quality=flags)
    a, b = triage_session(session).records
    assert fails(a) == ["value:ball_speed_mps"] and warnings(a) == ["flag:few_ball_images"]
    assert b.ok and warnings(b) == ["flag:few_ball_images"]


def test_a_rejected_fit(session):
    flags = tr.quality(tr.flag("fit_rejected", value=20.0))
    tr.shot_with_result(session, result="failed", quality=flags)
    r = one(session)
    assert r.first_failed == m.FIT and fails(r) == ["flag:fit_rejected", "output:failed"]
    assert states(r)[m.ASSOCIATION] == m.PASS


@pytest.mark.parametrize(
    "name", ["radius_contradiction", "launch_outside_window", "mic_disagrees", "radar_disagrees"]
)
def test_a_contradiction_of_the_fit(session, name):
    flags = tr.quality(tr.flag(name, ["ball_speed_mps"]))
    shot = tr.estimated("ball_speed_mps")
    tr.shot_with_result(session, result="partial", shot=shot, quality=flags)
    r = one(session)
    assert r.first_failed == m.FIT and fails(r) == [f"flag:{name}"]


def test_a_value_that_no_flag_explains(session):
    tr.shot_with_result(session, result="partial", shot=tr.estimated("vla_deg"))
    r = one(session)
    assert r.first_failed == m.FIT and fails(r) == ["value:vla_deg"]


def test_a_value_that_is_missing_beside_a_value_that_exists(session):
    """The fit had ball images: it gave the launch angle. The ball speed is then a fail, not a
    step without data."""
    shot = tr.estimated("vla_deg") | {"ball_speed_mps": rig.value_object(None)}
    one_camera = {"cameras_used": ["a"], "quality": tr.quality(tr.flag("one_camera", value="a"))}
    no_radar = {"radar_ball_difference": None, "radar_club_difference": None}
    tr.shot_with_result(session, result="partial", shot=shot, comparison=no_radar, **one_camera)
    r = one(session)
    assert r.first_failed == m.ASSOCIATION and states(r)[m.FIT] == m.FAIL
    assert "value:ball_speed_mps" in fails(r)


def test_a_failed_result_that_no_flag_explains(session):
    tr.shot_with_result(session, result="failed", error="The analysis gave no value. Why.")
    r = one(session)
    assert r.first_failed == m.FIT and fails(r) == ["result_failed", "output:failed"]
    assert r.causes[0].text == "The analysis gave no value. Why."


def test_an_analysis_that_stopped_with_an_error(session):
    record = tr.good_shot(session, analysis=False)
    versions = {k: rig.ANALYSIS_JSON[k] for k in ("analysis_version", "settings_version")}
    error = "The analysis stopped with an error: ValueError: C:\\Users\\someone\\x\\cam.png is bad"
    data = failed_json(
        error,
        1,
        "live",
        record_number=1,
        session_id="id",
        created_utc="2026-12-20T19:30:36.238767Z",
        app=AppInfo("0.1.0", None),
        versions=versions | {"detector": "classic", "detector_version": "1.0.0"},
    )
    rig.write_json(record / "analysis.json", data)
    r = one(session)
    assert r.first_failed == m.FIT and fails(r) == ["analysis_error", "output:failed"]
    assert r.causes[0].text == "The analysis stopped with an error: ValueError: cam.png is bad"
    assert "someone" not in repr(r)
    assert states(r)[m.BALL_FOUND] == m.PASS  # from the capture checks
    assert states(r)[m.ASSOCIATION] == states(r)[m.CALIBRATION] == m.NOT_KNOWN
    # The counts of 0 in this file are no measurement: not known, not "0 ball images".
    assert {(c.ball_images, c.club_images) for c in r.cameras.values()} == {(None, None)}


def test_no_camera_calibration_is_the_cause_of_one_camera(session):
    flags = tr.quality(
        tr.flag("one_camera", value="a"),
        tr.flag("no_camera_calibration"),
        tr.flag("calibration_scale_not_known", ["ball_speed_mps"]),
    )
    tr.shot_with_result(
        session,
        result="partial",
        cameras_used=["a"],
        calibration_id=None,
        shot=tr.estimated(*tr.BALL_KEYS),
        quality=flags,
    )
    r = one(session)
    assert r.first_failed == m.CALIBRATION
    assert "flag:no_camera_calibration" in fails(r) and "flag:one_camera" in warnings(r)
    assert states(r)[m.ASSOCIATION] == states(r)[m.FIT] == m.PASS


def test_no_camera_calibration_is_a_possible_cause_of_an_earlier_step(session):
    """The sequence of the steps does not change: the earlier step tells the possible cause."""
    ids = {"calibration_id": None, "session_calibration_id": None}
    numbers = tr.flag("few_ball_images", text="The flash numbers are not certain.")
    cases = (
        (m.BALL_FOUND, {"cameras": tr.camera_facts(1, 3)}, [tr.flag("ball_not_found")]),
        (m.ASSOCIATION, {}, [numbers]),
        (m.FIT, {}, [tr.flag("fit_rejected")]),
    )
    for number, (_step, changes, flags) in enumerate(cases, start=1):
        quality = tr.quality(*flags, tr.flag("no_camera_calibration"))
        tr.shot_with_result(session, number, result="failed", quality=quality, **ids, **changes)
    tr.shot_with_result(session, 4, result="failed", quality=tr.quality(tr.flag("fit_rejected")))
    # The user gave the report: the lens is no cause.
    tr.add_result(tr.good_shot(session, 5, analysis=False, bad_capture=True), **ids)
    *records, calibrated, report = triage_session(session).records
    for (step, _, _), r in zip(cases, records, strict=True):
        assert r.first_failed == step and f"default_lens:{step}" in warnings(r)
        assert "No camera calibration applies" in r.step(step).text
        assert "possible cause" in r.step(step).text
        assert "flag:no_camera_calibration" in fails(r)  # the step "calibration" keeps its fail
    assert not any("default_lens" in c for c in (*warnings(calibrated), *warnings(report)))
    assert report.first_failed == m.BALL_FOUND


def test_no_calibration_without_a_flag(session):
    ids = {"calibration_id": None, "session_calibration_id": None}
    flags = tr.quality(tr.flag("ball_not_found"))
    tr.shot_with_result(session, result="failed", quality=flags, **ids)
    r = one(session)
    assert states(r)[m.CALIBRATION] == m.FAIL
    assert {"calibration_id", "session_calibration_id"} <= set(fails(r))


@pytest.mark.parametrize("name", ["no_session_calibration", "unit_moved"])
def test_the_session_calibration_does_not_apply(session, name):
    flags = tr.quality(tr.flag(name, ["vla_deg", "hla_deg"]))
    shot = tr.estimated("vla_deg", "hla_deg")
    tr.shot_with_result(session, result="partial", shot=shot, quality=flags)
    r = one(session)
    assert r.first_failed == m.CALIBRATION and fails(r) == [f"flag:{name}"]
    assert states(r)[m.FIT] == m.PASS


def test_the_output_refuses_the_result(session):
    tr.shot_with_result(session, shot={"spin_rate_rpm": rig.value_object(None)})
    r = one(session)
    assert r.first_failed == m.OUTPUT and fails(r) == ["output:spin_none"]
    assert "select a club" in r.analysis.output_error and r.analysis.output_known


def test_a_result_of_the_replay_tool_is_examined_by_its_values(session):
    tr.shot_with_result(session, origin="replay")
    assert one(session).ok


# ---------------------------------------------------------------- the files


def test_no_analysis_file(session):
    tr.good_shot(session, analysis=False)
    r = one(session)
    assert r.analysis is None and r.first_failed is None and r.causes == ()
    assert list(states(r).values()) == [m.PASS] * 4 + [m.NOT_KNOWN] * 4
    assert "did not examine" in r.step(m.FIT).text


def test_a_damaged_analysis_file_and_a_second_file(session):
    record = tr.good_shot(session, analysis=False)
    (record / "analysis.json").write_text("{", "utf-8")
    rig.add_analysis(record, 2, quality=tr.quality())
    s = triage_session(session)
    r = s.records[0]
    assert r.ok and r.analysis.file == "analysis_2.json"
    assert len(r.analysis.notes) == 1 and "analysis.json cannot be read" in r.analysis.notes[0]
    assert s.notes == (f"0001_shot: {r.analysis.notes[0]}",)


def test_only_a_damaged_analysis_file(session):
    (tr.good_shot(session, analysis=False) / "analysis.json").write_text("{", "utf-8")
    s = triage_session(session)
    assert s.records[0].analysis is None and len(s.notes) == 1
    assert "analysis.json cannot be read" in s.records[0].step(m.FIT).text


@pytest.mark.parametrize(
    "damage",
    [
        lambda r: (r / "shot.json").write_text("{", "utf-8"),
        lambda r: (r / "labels.json").unlink(),
        lambda r: (r / "radar.npy").write_bytes(b"x"),
        lambda r: (r / "shot.json").write_text("[" * 100_000, "utf-8"),
    ],
)
def test_a_record_that_cannot_be_read_does_not_stop_the_session(session, damage):
    damage(tr.good_shot(session, 1))
    tr.good_shot(session, 2)
    s = triage_session(session)
    bad, good = s.records
    assert not bad.readable and bad.read_error and good.ok
    assert {x.state for x in bad.steps} == {m.NOT_KNOWN} and bad.first_failed is None
    assert len(s.notes) == 1 and s.notes[0].startswith("0001_shot cannot be read")
    assert str(session.parent) not in repr(s)


def test_an_image_file_that_is_gone_is_a_warning(session):
    (tr.good_shot(session) / "cam_a_0.png").unlink()
    r = one(session)
    assert r.ok and warnings(r) == ["frame_file:a"]
    assert r.causes[0].text == "1 image file(s) of camera A are not in the record folder."


@pytest.mark.parametrize("damage", ["cut", "text", "empty"])
def test_an_image_file_that_is_damaged_is_a_warning(session, damage):
    path = tr.good_shot(session) / "cam_a_0.png"
    data = {"cut": path.read_bytes()[:3000], "text": b"no image", "empty": b""}[damage]
    path.write_bytes(data)
    r = one(session)
    assert r.ok and warnings(r) == ["frame_file:a"]
    text = "1 image file(s) of camera A cannot be used. cam_a_0.png: The file is not an image."
    assert (r.causes[0].step, r.causes[0].text) == (m.FRAMES, text)


def test_a_radar_file_that_is_gone_is_a_warning(session):
    (tr.good_shot(session) / "radar.npy").unlink()
    r = one(session)
    # The same as for an image file that is gone: the step passes, with a warning.
    assert r.ok and r.attempt and warnings(r) == ["radar_file"]
    text = "radar.npy is not in the record folder."
    assert (r.causes[0].step, r.causes[0].text) == (m.FRAMES, text)
    assert r.step(m.FRAMES).text == f"The frames and the flashes arrived. {text}"
    assert triage_session(session).notes == (f"0001_shot: {text}",)


def test_a_radar_file_and_all_the_results_of_the_analysis_are_gone(session):
    """The note of the radar file is not a reason for a result file that cannot be used."""
    (tr.good_shot(session, analysis=False) / "radar.npy").unlink()
    r = one(session)
    assert warnings(r) == ["radar_file"]
    assert "radar.npy" not in r.step(m.FIT).text


@pytest.mark.parametrize(
    ("gone", "codes"),
    [
        ((), []),
        (("radar.npy",), ["radar_file"]),
        (("detector.npy",), ["detector_file"]),
        (("radar.npy", "detector.npy"), ["radar_file", "detector_file"]),
    ],
)
def test_a_missed_shot_record_tells_its_files_that_are_gone(session, gone, codes):
    record = tr.missed_with_data(session)
    for name in gone:
        (record / name).unlink()
    r = one(session)
    assert r.attempt and r.first_failed == m.TRIGGER and fails(r) == ["missed_shot"]
    assert states(r)[m.FRAMES] == m.NOT_KNOWN and warnings(r) == codes
    texts = [f"{name} is not in the record folder." for name in gone]
    assert [c.text for c in r.causes[1:]] == texts
    assert triage_session(session).notes == tuple(f"0001_missed: {t}" for t in texts)


def test_a_record_with_no_radar_file_by_design_has_no_warning(session):
    shot = tr.good_shot(session, 1)
    (shot / "radar.npy").unlink()
    tr.edit_json(shot / "shot.json", lambda d: d["radar"].update(status="none", file=None))
    rig.add_missed(session, 2)  # it names no radar file and no detector file
    s = triage_session(session)
    assert [warnings(r) for r in s.records] == [[], []] and s.notes == ()


def test_the_truth_file_as_a_frame_is_not_opened(session, monkeypatch):
    record = tr.good_shot(session, failed=("ball_seen_a",))
    (record / "TRUTH.json").write_bytes((record / "cam_a_0.png").read_bytes())
    frame = {"file": "TRUTH.json"}
    tr.edit_json(record / "shot.json", lambda d: d["cameras"]["a"]["frames"][0].update(frame))
    opened: list[str] = []
    real = io.open

    def spy(file, *args, **kwargs):
        opened.append(str(file))
        return real(file, *args, **kwargs)

    monkeypatch.setattr(io, "open", spy)
    r = one(session)
    assert any(name.endswith("cam_b_0.png") for name in opened)
    assert not [name for name in opened if name.lower().endswith("truth.json")]
    (cause,) = [c for c in r.causes if c.code == "frame_file:a"]
    assert "not permitted" in cause.text


def test_no_path_of_a_user_folder_from_a_text_of_a_file(session):
    path = "/home/somebody/data/x.png and C:\\Users\\somebody"
    record = tr.good_shot(session, analysis=False, failed=("ball_seen_a", "radar_data"))
    tr.set_check_text(record, "ball_seen_a", path, path)
    tr.set_check_text(record, "radar_data", path)
    cameras = tr.camera_facts(3, 3)
    cameras["a"]["text"] = path
    flags = tr.quality(
        tr.flag("mic_disagrees", ["ball_speed_mps"], text=path, value=path),
        tr.flag("new_flag", text=path),
    )
    tr.add_result(record, cameras=cameras, quality=flags, result="failed", error=path)
    r = one(session)
    assert r.analysis is not None and "somebody" not in repr(r)
    assert r.check_texts["radar_data"] == r.cameras["a"].text == "x.png and (path)"


@pytest.mark.parametrize("number", [10**17, 10**400, float("inf"), float("nan")])
def test_a_number_that_is_not_possible_is_not_known(session, number):
    record = tr.good_shot(session)
    tr.edit_json(
        record / "shot.json", lambda d: d["controller_record"]["flash_us"].__setitem__(0, number)
    )
    r = one(session)
    assert len(r.times.flash_us) == 2 and number not in r.times.flash_us


def test_a_record_without_checks_is_not_known(session):
    record = tr.good_shot(session, analysis=False)
    tr.edit_json(record / "shot.json", lambda d: d.update(checks=None))
    r = one(session)
    assert r.checks == {} and r.first_failed is None
    assert [states(r)[s] for s in (m.FRAMES, m.EXPOSURE, m.BALL_FOUND)] == [m.NOT_KNOWN] * 3
    (line,) = [c for c in evaluate(triage_session(session)) if c.id == "3.1"]
    assert (line.state, line.value) == (m.NOT_KNOWN, "0 of 100")


def test_line_31_and_the_step_ball_found_agree(session):
    def line() -> str:
        return evaluate(triage_session(session))[0].value

    # The check fails, but the analysis measured the shot from the two cameras.
    record = tr.good_shot(session, failed=("ball_seen_a",))
    assert states(one(session))[m.BALL_FOUND] == m.PASS and line() == "1 of 100"
    # The check passes, but the analysis found no ball image.
    (record / "analysis.json").unlink()
    tr.set_checks(record)
    flags = tr.quality(tr.flag("ball_not_found"))
    tr.add_result(record, result="failed", cameras=tr.camera_facts(0, 0), quality=flags)
    r = one(session)
    assert r.real_shot and states(r)[m.BALL_FOUND] == m.FAIL and line() == "0 of 100"


def test_a_folder_that_is_not_a_session(tmp_path):
    with pytest.raises((OSError, FormatError)):
        triage_session(tmp_path)


# ---------------------------------------------------------------- the ranking, no write


def test_two_faults_give_the_earlier_step(session):
    record = tr.good_shot(session, analysis=False, failed=("radar_data",))
    flags = tr.quality(
        tr.flag("level_not_confirmed"), tr.flag("fit_rejected"), tr.flag("unit_moved")
    )
    tr.add_result(record, result="failed", quality=flags)
    r = one(session)
    assert r.first_failed == m.FRAMES
    assert [c.code for c in r.causes] == [
        "check:radar_data",
        "flag:fit_rejected",
        "flag:unit_moved",
        "output:failed",
        "flag:level_not_confirmed",
    ]


def test_the_table_has_each_flag_of_the_analysis():
    added = {NOT_EXPOSED_FLAG, LEFT_PICTURE_FLAG, BALL_BOUNCED, IMAGES_DISAGREE, *OLD_FLAGS}
    assert set(FLAG_RULES) == {*FLAG_NAMES, *added}


def test_an_unknown_flag_is_a_warning_with_its_text(session):
    tr.shot_with_result(session, quality=tr.quality(tr.flag("new_flag", text="New.")))
    r = one(session)
    assert r.ok and [(c.code, c.text) for c in r.causes] == [("flag:new_flag", "New.")]


def test_the_session_is_not_changed_and_the_truth_is_not_read(session, monkeypatch):
    for n in range(1, 4):
        tr.good_shot(session, n, failed=("ball_seen_a",) if n == 1 else ())
        (session / "records" / f"{n:04d}_shot" / "truth.json").write_text("{not JSON", "utf-8")
    rig.add_missed(session, 4)
    (session / "records" / "0005_shot.partial").mkdir()
    (session / "events.jsonl").write_text(
        json.dumps({"utc": "2026-12-20T19:30:05Z", "type": "session_start"}) + "\n{\n", "utf-8"
    )
    before, stats = tr.contents(session), rig.snapshot(session)
    opened: list[str] = []

    def spy(real):
        def call(file, *args, **kwargs):
            opened.append(os.fspath(file) if isinstance(file, str | os.PathLike) else "")
            return real(file, *args, **kwargs)

        return call

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "open", spy(builtins.open))
        patch.setattr(io, "open", spy(io.open))  # Path.open, read_text and read_bytes
        patch.setattr(os, "open", spy(os.open))
        s = triage_session(session)
    assert any(name.endswith("shot.json") for name in opened)  # the spy sees the reads
    assert not [name for name in opened if name.endswith("truth.json")]
    assert tr.contents(session) == before and rig.snapshot(session) == stats
    assert len(s.records) == 4 and s.partial == 1 and len(s.events) == 1
    assert len(s.notes) == 2
