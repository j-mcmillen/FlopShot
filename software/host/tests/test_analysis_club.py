"""Tests of step 6, the club speed from the images (vision-design.md section 8.6; task V6-T2,
issue #95): ``flopshot.analysis.club``, ``quality.with_club``, the pipeline calls and the rule
of the benchmark for the club speed.

1. Constructed cases, without a render: known club points in the unit frame, projected into
   the two cameras with ``geometry.to_pixels``; the association, the ball at rest and the fit
   are made by hand. The study flash pattern: 8 flashes 1750 us apart, 2 before the impact.
2. The Monte Carlo check of the reported uncertainty (2000 trials).
3. The oracle: rendered full-size records of the set ``club-cover`` (profiles ``study`` and
   ``study-7`` at 0.6 m). The detector of the test gives the truth club points of every flash
   in place of its own club observations, and the ball step of the test gives the true ball; the
   rest of the pipeline is the real one, with the synthetic calibration. This is the best case
   that a club head detector can reach. These tests need the full size (the ci size cannot show
   the club head); the render takes about 2 s for each record.
4. ``benchmark.compare``: a shot without ``objects.club`` in ``truth.json`` is not in M for the
   club speed.
5. The radar call of ``record_input`` (integration, contract section 5 B test 3): an oracle
   record with the radar data of the test generator ``radar_signal.py`` gives ``radar.*``
   measured and finite comparison values.
"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass, replace
from datetime import UTC as TIME_ZONE_UTC
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import radar_signal as gen

import flopshot.analysis.pipeline as pipeline
from flopshot.analysis import ANALYSIS_VERSION, SETTINGS_VERSION, analyse_record, record_input
from flopshot.analysis.calibration import CameraCalibration, CameraModel, SessionCalibration
from flopshot.analysis.club import club, club_differences, epipolar_limit_px
from flopshot.analysis.default_lens import DEFAULT_LENS
from flopshot.analysis.detect import ClassicDetector, DetectContext
from flopshot.analysis.flashes import record_flashes
from flopshot.analysis.flight import FlightResult
from flopshot.analysis.geometry import to_pixels
from flopshot.analysis.lenses import NOMINAL_R_UNIT_FIXTURE
from flopshot.analysis.quality import quality, shot_value, with_club
from flopshot.analysis.radar import RadarGeometry, radar_geometry
from flopshot.analysis.result import to_json
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    BALL_RADIUS_M,
    AnalysisResult,
    Association,
    BallAtRest,
    BallFit,
    BallImage,
    BallObservation,
    BallPositions,
    ClubImage,
    ClubObservation,
    ClubResult,
    Flash,
    FrameDetections,
    RadarValues,
)
from flopshot.benchmark.compare import RecordOutcome, compare_record
from flopshot.storage.model import AppInfo, RadarInfo
from flopshot.storage.reader import read_session, read_shot
from flopshot.storage.results import check_analysis_object
from flopshot.synth.calibration import (
    SyntheticCalibrationProvider,
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.objects.club import ClubHead, club_truth
from flopshot.synth.sets.build import jobs, write_job
from flopshot.synth.shot import shot_truth

SETTINGS = AnalysisSettings()
LAUNCH_US = 1_000_000.0
IMPACT_US = LAUNCH_US - SETTINGS.impact_before_launch_us
WIDTH_US = 20
#: The study pattern: 8 flashes 1750 us apart, 2 before the impact.
STARTS = [int(LAUNCH_US - 3000 + 1750 * k) for k in range(8)]
FLASHES = tuple(Flash(0, k, s, s + WIDTH_US / 2.0, WIDTH_US) for k, s in enumerate(STARTS))
#: The ball at rest in the unit frame (camera frame A), 0.6 m in front of camera A.
REST = np.array([0.0, 0.05, 0.6])
#: The club speed and the direction of the club path (unit frame).
SPEED = 40.0
DIRECTION = np.array([1.0, -0.05, 0.12]) / np.linalg.norm([1.0, -0.05, 0.12])
#: Camera B: 0.25 m to the right of camera A, turned 20 degrees toward it (about +y), as the
#: study arrangement.
ANGLE = math.radians(-20.0)
R_B = np.array(
    [
        [math.cos(ANGLE), 0.0, math.sin(ANGLE)],
        [0.0, 1.0, 0.0],
        [-math.sin(ANGLE), 0.0, math.cos(ANGLE)],
    ]
)
T_B = np.array([0.25, 0.0, 0.0])
MODEL = CameraModel()
CAL = CameraCalibration("test", {"a": MODEL, "b": MODEL}, R_B, T_B)
SIZES = {"a": (1280, 800), "b": (1280, 800)}
APP = AppInfo("0.1.0", None)
#: A session calibration of the constructed rig: the fixture frame of the nominal orientation
#: (the target line along unit x), the reference point at the ball at rest.
SESSION = SessionCalibration(
    "test-session",
    "test",
    "fixture",
    datetime(2026, 12, 1, tzinfo=TIME_ZONE_UTC),
    "ok",
    NOMINAL_R_UNIT_FIXTURE,
    REST.copy(),
    T_B.copy(),
    0.6,
    0.1,
    0.1,
)
UTC = "2026-12-12T10:00:00.000000Z"


# ---------------------------------------------------------------- the constructed cases


def _pixel(cam: str, p_unit: np.ndarray) -> tuple[float, float]:
    p = np.asarray(p_unit, dtype=np.float64)
    if cam == "b":
        p = R_B.T @ (p - T_B)
    xy = to_pixels(MODEL, np.array([p[0] / p[2]]), np.array([p[1] / p[2]]))[0]
    return float(xy[0]), float(xy[1])


def _club_point(
    t_us: float, depth_offset_m: float = 0.0, direction=DIRECTION, depth_slope: float = 0.0
) -> np.ndarray:
    """The club point: it touches the back of the ball at the impact, then moves on. The
    point is moved in depth (unit z) by ``depth_offset_m + depth_slope x distance from the
    ball``: the error of the plane of the method ``"ball_depth"``."""
    start = REST - np.array([BALL_RADIUS_M, 0.0, 0.0])
    p = start + direction * SPEED * (t_us - IMPACT_US) * 1e-6
    offset = depth_offset_m + depth_slope * float(np.linalg.norm(p - REST))
    return p + np.array([0.0, 0.0, offset])


def _ball_obs(cam: str, p: np.ndarray, *, rest: bool) -> BallObservation:
    x, y = _pixel(cam, p)
    depth = float((R_B.T @ (p - T_B))[2]) if cam == "b" else float(p[2])
    r = MODEL.fx_px * BALL_RADIUS_M / depth
    return BallObservation(
        cam, 0, x, y, r, 0.9, 0.2, 0.2, 200.0 if rest else 120.0, 0.0, 360.0, False
    )


def _club_obs(cam: str, xy: tuple[float, float], confidence: float = 0.6) -> ClubObservation:
    x, y = xy
    # The point is the face point: a small box around it (its leading edge is the face).
    return ClubObservation(cam, 0, x, y, x - 3.0, y - 3.0, x + 3.0, y + 3.0, confidence)


def _association(
    flashes_with_club: dict[str, list[int]] | None = None,
    *,
    extra: dict[str, list[ClubObservation]] | None = None,
    depth_offset_m: float = 0.0,
    direction=DIRECTION,
    noise: dict[str, np.ndarray] | None = None,
    depth_slope: float = 0.0,
    flashes_at_rest: int | None = 2,
) -> Association:
    """The association of the constructed shot. ``flashes_with_club``: the flashes (all 8 by
    default) with a club image in each camera."""
    flashes_with_club = flashes_with_club or {"a": list(range(8)), "b": list(range(8))}
    ball_v = np.array([60.0, -10.0, 4.0])
    at_rest, moving, clubs = {}, {}, {}
    for cam in ("a", "b"):
        at_rest[cam] = BallImage(_ball_obs(cam, REST, rest=True), True, None, None)
        p2 = REST + ball_v * (FLASHES[2].t_us - LAUNCH_US) * 1e-6
        moving[cam] = (BallImage(_ball_obs(cam, p2, rest=False), False, 2, FLASHES[2].t_us),)
        images = []
        for i, k in enumerate(flashes_with_club.get(cam, [])):
            xy = _pixel(cam, _club_point(FLASHES[k].t_us, depth_offset_m, direction, depth_slope))
            if noise is not None:
                xy = (xy[0] + noise[cam][i, 0], xy[1] + noise[cam][i, 1])
            images.append(ClubImage(_club_obs(cam, xy), None, None))
        for obs in (extra or {}).get(cam, []):
            images.append(ClubImage(obs, None, None))
        clubs[cam] = tuple(images)
    return Association(
        flashes=FLASHES,
        at_rest=at_rest,
        flashes_at_rest=flashes_at_rest,
        moving=moving,
        pairs=(),
        club=clubs,
    )


def _at_rest() -> BallAtRest:
    return BallAtRest(
        p_unit_m=REST.copy(),
        p_unit_cov=np.eye(3) * 1e-8,
        p_fixture_m=None,
        status="measured",
        method="stereo",
        circles={},
        flashes_at_rest=2,
    )


def _fit(launch: bool = True) -> BallFit:
    return BallFit(
        t0_us=LAUNCH_US,
        p_unit_m=REST.copy(),
        v_unit_mps=np.array([60.0, -10.0, 4.0]),
        v_unit_cov=np.eye(3) * 0.01,
        ball_speed_mps=61.0,
        ball_speed_sigma_mps=0.2,
        launch_us=LAUNCH_US if launch else None,
        launch_sigma_us=20.0 if launch else None,
        n_positions=6,
        removed=(),
        chi2_per_dof=1.0,
        gravity=False,
        status="ok",
        method="stereo",
    )


def _run(
    association: Association, *, calibration=CAL, fit=None, radar=None, mic=None, session=None, **kw
):
    return club(
        association,
        fit if fit is not None else _fit(),
        _at_rest(),
        calibration,
        session,
        image_sizes=SIZES,
        mic_impact_us=mic,
        radar=radar,
        settings=kw.pop("settings", SETTINGS),
    )


def _quality(res, *, nominal_lens=False, scale_known=True, radar=None, launch="measured"):
    q = quality(None, None, None)
    values = dict(q.values)
    values["ball_speed_mps"] = shot_value("ball_speed_mps", 61.0, 0.2, "stereo")
    q = replace(q, values=values, launch_status=launch)
    return with_club(
        q,
        res,
        nominal_lens=nominal_lens,
        scale_known=scale_known,
        settings=SETTINGS,
        radar=radar,
    )


def _json(res, q, association, radar=None) -> dict[str, Any]:
    result = AnalysisResult(
        analysis_version=pipeline.ANALYSIS_VERSION,
        settings_version=SETTINGS.version,
        detector="classic",
        detector_version="1.2.0",
        calibration_id="test",
        session_calibration_id=None,
        level_reference=None,
        pointing_sigma_deg=None,
        quality=q,
        ball_at_rest=_at_rest(),
        detections=(),
        association=association,
        positions=None,
        fit=_fit(),
        angles=None,
        club=res,
        cameras_used=("a", "b"),
        radar=radar,
    )
    return to_json(result, 1, "replay", record_number=1, session_id="s", created_utc=UTC, app=APP)


def test_exact_stereo_points_give_the_exact_club_speed() -> None:
    assoc = _association()
    res = _run(assoc)
    assert res.method == "stereo" and res.reason is None
    assert res.club_speed_mps == pytest.approx(SPEED, rel=1e-9)
    np.testing.assert_allclose(res.v_unit_mps, SPEED * DIRECTION, rtol=1e-9, atol=1e-9)
    # The two flashes before the impact, in each camera; the club images after the impact
    # (6 of 8, ahead of the ball or within one radius behind it) are not selected.
    assert dict(res.images_before) == {"a": 2, "b": 2}
    assert [p.flash for p in res.positions] == [0, 1]
    for p in res.positions:
        np.testing.assert_allclose(p.p_unit_m, _club_point(p.t_us), atol=1e-9)
        assert p.p_unit_cov is not None and p.p_unit_cov.shape == (3, 3)
    assert res.impact_us == pytest.approx(IMPACT_US)
    assert res.impact_sigma_us == pytest.approx(math.hypot(20.0, 17.0))
    # With 3 px for each club point the uncertainty is about 3 % here (1.5 % is the limit of
    # "measured", section 10.2): "estimated". With 1 px it is "measured".
    q = _quality(res)
    sigma_ratio = res.club_speed_sigma_mps / res.club_speed_mps
    assert q.values["club_speed_mps"].status == (
        "measured" if sigma_ratio <= 0.015 else "estimated"
    )
    assert check_analysis_object(_json(res, q, assoc)) == []
    fine = _run(assoc, settings=replace(SETTINGS, club_point_sigma_px=1.0))
    assert fine.club_speed_sigma_mps == pytest.approx(res.club_speed_sigma_mps / 3.0, rel=1e-6)
    q = _quality(fine)
    assert q.values["club_speed_mps"].status == "measured"
    assert q.values["club_speed_mps"].method == "stereo"
    assert check_analysis_object(_json(fine, q, assoc)) == []


def test_three_club_points_give_the_line_fit_and_the_exact_speed() -> None:
    # The impact later: 3 flashes before it (the third flash is 1750 us after the second).
    late = replace(_fit(), launch_us=LAUNCH_US + 2000.0)
    shift = 2000.0

    def point(t_us: float) -> np.ndarray:
        return (
            REST
            - np.array([BALL_RADIUS_M, 0, 0])
            + DIRECTION * SPEED * (t_us - IMPACT_US - shift) * 1e-6
        )

    clubs = {}
    for cam in ("a", "b"):
        clubs[cam] = tuple(
            ClubImage(_club_obs(cam, _pixel(cam, point(FLASHES[k].t_us))), None, None)
            for k in range(3)
        )
    assoc = replace(_association(), club=clubs, flashes_at_rest=3)
    res = _run(assoc, fit=late)
    assert res.method == "stereo" and len(res.positions) == 3
    assert res.club_speed_mps == pytest.approx(SPEED, rel=1e-9)
    # The line fit of 3 points has a smaller uncertainty than the last 2 points.
    two = _run(assoc, fit=late, settings=replace(SETTINGS, club_spacing_tolerance=0.0))
    assert "last 2" in two.text and two.club_speed_mps == pytest.approx(SPEED, rel=1e-9)
    assert res.club_speed_sigma_mps < two.club_speed_sigma_mps


def test_spacings_that_disagree_give_the_last_two_points_only() -> None:
    late = replace(_fit(), launch_us=LAUNCH_US + 2000.0)
    shift = 2000.0
    start = REST - np.array([BALL_RADIUS_M, 0.0, 0.0])
    p1 = start + DIRECTION * SPEED * (FLASHES[1].t_us - IMPACT_US - shift) * 1e-6
    p2 = start + DIRECTION * SPEED * (FLASHES[2].t_us - IMPACT_US - shift) * 1e-6
    # The first interval has 1.6 times the speed: not one straight line at one speed.
    p0 = p1 - DIRECTION * 1.6 * SPEED * (FLASHES[1].t_us - FLASHES[0].t_us) * 1e-6
    clubs = {
        cam: tuple(ClubImage(_club_obs(cam, _pixel(cam, p)), None, None) for p in (p0, p1, p2))
        for cam in ("a", "b")
    }
    res = _run(replace(_association(), club=clubs, flashes_at_rest=3), fit=late)
    assert res.method == "stereo"
    assert res.club_speed_mps == pytest.approx(SPEED, rel=1e-9)
    assert "last 2" in res.text


def test_ball_depth_with_a_known_depth_error_gives_the_predicted_bias() -> None:
    # The club moves at a constant depth, 20 mm farther than the ball at rest. Without a
    # camera calibration that applies to the two cameras, the step uses camera A and the depth
    # of the ball at rest: the displacement scales with z_rest / z_club.
    # The calibration has the lens of camera A, and another image size for camera B: it does
    # not apply (section 11.4), and camera A keeps its lens. With no calibration at all,
    # camera A gets the default lens (the measured lens of one unit, issue #230), which is
    # not the lens of these constructed images.
    flat = np.array([1.0, -0.05, 0.0]) / np.linalg.norm([1.0, -0.05, 0.0])
    assoc = _association(depth_offset_m=0.020, direction=flat)
    lens_a_only = replace(
        CAL, cameras={"a": MODEL, "b": replace(MODEL, width_px=640, height_px=400)}
    )
    res = _run(assoc, calibration=lens_a_only)
    assert res.method == "ball_depth" and res.camera == "a"
    z_club = REST[2] + 0.020
    assert res.club_speed_mps == pytest.approx(SPEED * REST[2] / z_club, rel=1e-9)
    # The depth term (20 mm of 600 mm: 3.3 %) is in the uncertainty.
    assert res.club_speed_sigma_mps > 0.033 * res.club_speed_mps
    q = _quality(res, nominal_lens=True, scale_known=False)
    value = q.values["club_speed_mps"]
    assert value.status in ("estimated", "none") and value.status != "measured"
    names = {c.name for c in q.causes}
    assert {"one_camera", "no_camera_calibration", "calibration_scale_not_known"} <= names
    assert check_analysis_object(_json(res, q, assoc)) == []


def test_ball_depth_without_a_calibration_uses_the_default_lens_of_camera_a(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Issue #230 (vision design, section 11.4): without a calibration, camera A gets the default
    # lens. The constructed images here have that lens (with its distortion), thus the club
    # speed is the predicted value of the depth error, as with a calibration.
    flat = np.array([1.0, -0.05, 0.0]) / np.linalg.norm([1.0, -0.05, 0.0])
    nominal = _run(_association(depth_offset_m=0.020, direction=flat), calibration=None)
    monkeypatch.setattr(sys.modules[__name__], "MODEL", DEFAULT_LENS["a"])
    res = _run(_association(depth_offset_m=0.020, direction=flat), calibration=None)
    assert res.method == "ball_depth" and res.camera == "a"
    predicted = SPEED * REST[2] / (REST[2] + 0.020)
    assert res.club_speed_mps == pytest.approx(predicted, rel=1e-9)
    # The images of the nominal lens give another value: the test sees the lens.
    assert abs(nominal.club_speed_mps / predicted - 1.0) > 1e-3


def test_one_camera_with_club_images_gives_ball_depth_estimated() -> None:
    # Camera B shows no club head (for example the head outside its image).
    assoc = _association({"a": list(range(8)), "b": []})
    # With the session calibration: the plane of the target line is known (without it the
    # aim of the nominal orientation adds to the uncertainty: 6.3 % here, status none).
    res = _run(assoc, session=SESSION)
    assert res.method == "ball_depth" and res.camera == "a"
    assert "session calibration" in res.text
    assert dict(res.images_before) == {"a": 2, "b": 0}
    q = _quality(res)
    assert q.values["club_speed_mps"].status == "estimated"
    assert q.values["club_speed_mps"].method == "ball_depth"
    assert "one_camera" in {c.name for c in q.causes}
    # Camera B only: the ball depth of camera B (its pose comes from the calibration).
    res_b = _run(_association({"a": [], "b": list(range(8))}))
    assert res_b.method == "ball_depth" and res_b.camera == "b"
    # The club points are on the vertical plane through the ball at rest along the target line
    # (the nominal orientation of this rig: the plane z = z of the ball in camera frame A).
    for p in res_b.positions:
        assert p.p_unit_m[2] == pytest.approx(REST[2], abs=1e-9)


def test_one_club_image_per_camera_gives_none_and_the_camera_note() -> None:
    assoc = _association({"a": [1, 2, 3], "b": [1, 2, 3]})
    res = _run(assoc)
    assert res.method == "none" and res.reason == "few_club_images"
    assert res.club_speed_mps is None
    assert dict(res.images_before) == {"a": 1, "b": 1}
    q = _quality(res)
    assert q.values["club_speed_mps"].status == "none"
    cause = [c for c in q.causes if c.name == "few_club_images"]
    assert len(cause) == 1 and cause[0].best == "none"
    assert cause[0].keys == ("club_speed_mps",)
    assert cause[0].text.startswith("Fewer than 2 club head images before the impact")
    notes = pipeline._club_notes({"a": "", "b": "Fewer than 2 stereo positions."}, res)
    assert notes["a"] == "club: 1 club head image(s) before the impact (2 needed)"
    assert notes["b"] == (
        "Fewer than 2 stereo positions.; club: 1 club head image(s) before the impact (2 needed)"
    )
    # The impact time does not need the club images.
    assert res.impact_us == pytest.approx(IMPACT_US)
    assert check_analysis_object(_json(res, q, assoc)) == []


def test_without_a_launch_time_the_count_at_rest_selects_and_impact_is_none() -> None:
    no_launch = replace(_fit(launch=False))
    res = _run(_association(), fit=no_launch)
    assert res.method == "stereo"
    assert res.club_speed_mps == pytest.approx(SPEED, rel=1e-9)
    assert res.impact_us is None and res.impact_sigma_us is None
    assert res.mic_difference_us is None
    # Without the launch time and without the count of the flashes at rest: no club speed.
    res = _run(_association(flashes_at_rest=None), fit=no_launch)
    assert res.method == "none" and res.reason == "no_launch"


def test_no_ball_at_rest_gives_no_club_speed() -> None:
    res = club(
        _association(),
        _fit(),
        None,
        CAL,
        None,
        image_sizes=SIZES,
        mic_impact_us=None,
        radar=None,
        settings=SETTINGS,
    )
    assert res.method == "none" and res.reason == "no_ball_at_rest"
    # The frame has club images: the cameras tell why there is no club speed.
    notes = pipeline._club_notes({"a": "x", "b": ""}, res)
    text = "club: No ball at rest: no club speed from the images."
    assert notes == {"a": "x; " + text, "b": text}
    # A shot without a club (no club observation): no note and no cause.
    bare = club(
        replace(_association(), club={"a": (), "b": ()}),
        _fit(),
        None,
        CAL,
        None,
        image_sizes=SIZES,
        mic_impact_us=None,
        radar=None,
        settings=SETTINGS,
    )
    assert pipeline._club_notes({"a": "x", "b": ""}, bare) == {"a": "x", "b": ""}
    assert not [c for c in _quality(bare).causes if "club" in c.name]


def test_the_microphone_difference_and_the_null_rules_of_the_comparison() -> None:
    assoc = _association()
    radar = RadarValues(SPEED * 1.02, 0.5, 60.0, 0.6)
    res = _run(assoc, radar=radar, mic=IMPACT_US - 40.0)
    assert res.mic_impact_us == pytest.approx(IMPACT_US - 40.0)
    assert res.mic_difference_us == pytest.approx(40.0)
    assert res.radar_club_difference == pytest.approx((SPEED - SPEED * 1.02) / (SPEED * 1.02))
    assert res.radar_ball_difference == pytest.approx((61.0 - 60.0) / 60.0)
    q = _quality(res, radar=radar)
    done = club_differences(res, q, _fit(), radar)
    assert done.radar_club_difference == pytest.approx(res.radar_club_difference)
    obj = _json(done, q, assoc, radar)
    assert obj["comparison"]["radar_club_difference"] == pytest.approx(res.radar_club_difference)
    assert obj["times"]["mic_difference_us"] == pytest.approx(40.0)
    assert check_analysis_object(obj) == []

    # The launch time with the status none: no impact time and no microphone difference.
    q_none = replace(q, launch_status="none")
    done = club_differences(res, q_none, _fit(), radar)
    assert done.impact_us is None and done.mic_difference_us is None
    # The club speed none: no radar club difference. The ball speed none: no ball difference.
    values = dict(q.values)
    values["club_speed_mps"] = shot_value("club_speed_mps", None, None, None)
    values["ball_speed_mps"] = shot_value("ball_speed_mps", None, None, None)
    done = club_differences(res, replace(q, values=values), _fit(), radar)
    assert done.radar_club_difference is None and done.radar_ball_difference is None
    obj = _json(done, replace(q, values=values), assoc, radar)
    assert obj["comparison"] == {"radar_ball_difference": None, "radar_club_difference": None}
    assert check_analysis_object(obj) == []
    # No radar values: no differences.
    done = club_differences(res, q, _fit(), None)
    assert done.radar_club_difference is None and done.radar_ball_difference is None


def test_a_club_speed_that_disagrees_with_the_radar_is_estimated() -> None:
    assoc = _association()
    fine = replace(SETTINGS, club_point_sigma_px=1.0)  # "measured" without the radar
    agree = RadarValues(SPEED, 0.4, None, None)
    res = _run(assoc, radar=agree, settings=fine)
    q = _quality(res, radar=agree)
    assert q.values["club_speed_mps"].status == "measured"
    assert "radar_disagrees" not in {c.name for c in q.causes}
    # 10 % less than the image speed, with small uncertainties: more than 5 % and 3 sigma.
    far = RadarValues(SPEED / 1.10, 0.2, None, None)
    res = _run(assoc, radar=far, settings=fine)
    q = _quality(res, radar=far)
    assert q.values["club_speed_mps"].status == "estimated"
    assert "radar_disagrees" in {c.name for c in q.causes}
    # 10 % but a large radar uncertainty: less than 3 sigma, no cause.
    vague = RadarValues(SPEED / 1.10, 3.0, None, None)
    q = _quality(_run(assoc, radar=vague, settings=fine), radar=vague)
    assert "radar_disagrees" not in {c.name for c in q.causes}
    # 4 % (less than 5 %) with small uncertainties: no cause.
    near = RadarValues(SPEED / 1.04, 0.05, None, None)
    q = _quality(_run(assoc, radar=near, settings=fine), radar=near)
    assert "radar_disagrees" not in {c.name for c in q.causes}


def test_club_observations_with_a_small_confidence_are_ignored() -> None:
    # A merged region (confidence 0.1) nearer to the ball than the real last club image: it
    # must not take the last flash before the impact.
    near = _pixel("a", REST - np.array([2.0 * BALL_RADIUS_M, 0.0, 0.0]))
    near_b = _pixel("b", REST - np.array([2.0 * BALL_RADIUS_M, 0.0, 0.0]))
    extra = {"a": [_club_obs("a", near, 0.1)], "b": [_club_obs("b", near_b, 0.1)]}
    res = _run(_association(extra=extra))
    assert res.club_speed_mps == pytest.approx(SPEED, rel=1e-9)
    # With confidence 0.6 the observation is a candidate: 3 images for 2 flashes before the
    # impact, and it is nearer than the impact time permits for the last image. The step
    # gives no wrong value: no value (the flash numbers are not certain).
    extra = {"a": [_club_obs("a", near, 0.6)], "b": [_club_obs("b", near_b, 0.6)]}
    res = _run(_association(extra=extra))
    assert res.club_speed_mps is None and res.reason == "ambiguous"


def test_club_images_after_the_impact_are_not_selected() -> None:
    # Only the club images after the impact: no club image before the impact.
    assoc = _association({"a": [2, 3, 4, 5, 6, 7], "b": [2, 3, 4, 5, 6, 7]})
    res = _run(assoc)
    assert res.reason == "few_club_images" and dict(res.images_before) == {"a": 0, "b": 0}


def _head_box(cam: str, centre: np.ndarray, back_m: float, front_m: float) -> ClubObservation:
    """A club head image: the centroid at ``centre`` (unit frame), the box from ``back_m``
    behind it to ``front_m`` ahead of it along unit x, 20 mm high."""
    x, y = _pixel(cam, centre)
    x0, _ = _pixel(cam, centre - np.array([back_m, 0.0, 0.0]))
    x1, _ = _pixel(cam, centre + np.array([front_m, 0.0, 0.0]))
    _, y0 = _pixel(cam, centre - np.array([0.0, 0.01, 0.0]))
    _, y1 = _pixel(cam, centre + np.array([0.0, 0.01, 0.0]))
    return ClubObservation(cam, 0, x, y, min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1), 0.6)


def test_an_after_impact_head_with_its_centroid_behind_the_margin_is_not_selected() -> None:
    # Review finding B1: the centroid of a long head after the impact is 2 radii behind the
    # centre of the ball, but its face (the leading edge of the box) is ahead of the back of
    # the ball. The old rule (the centroid) took it as the last image before the impact and
    # gave a club speed far too small.
    after = REST - np.array([2.0 * BALL_RADIUS_M, 0.0, 0.0])
    extra = {cam: [_head_box(cam, after, 0.05, 0.035)] for cam in ("a", "b")}
    res = _run(_association(extra=extra))
    assert res.method == "stereo"
    assert res.club_speed_mps == pytest.approx(SPEED, rel=1e-9)
    assert [p.flash for p in res.positions] == [0, 1]


def test_a_head_part_around_the_ball_at_rest_is_not_selected() -> None:
    # Review of the integration, J6: with detector 1.4.0 a head part can go round the ball at
    # rest of step 11, with its club point inside the circle and a confidence of 0.6. Its
    # leading edge is ahead of the back of the ball: the step does not select it.
    around = REST + np.array([-0.005, 0.0, 0.0])
    extra = {cam: [_head_box(cam, around, 0.06, 0.03)] for cam in ("a", "b")}
    res = _run(_association(extra=extra))
    assert res.method == "stereo"
    assert res.club_speed_mps == pytest.approx(SPEED, rel=1e-9)
    assert [p.flash for p in res.positions] == [0, 1]


@pytest.mark.parametrize("missing", ["a", "b"])
def test_a_camera_that_misses_the_last_image_gives_no_wrong_stereo_pair(missing: str) -> None:
    # Review finding B2: 3 flashes before the impact; one camera misses the image of the last
    # one. The old rule gave its nearest image the last flash number: a wrong stereo pair with
    # an error of -22 % or +39 % and a small sigma. The impact time shows that the nearest
    # image of that camera is too far from the ball for the last flash: its numbers are not
    # certain, and the other camera gives "ball_depth".
    late = replace(_fit(), launch_us=LAUNCH_US + 2000.0)
    shift = 2000.0

    def point(t_us: float) -> np.ndarray:
        start = REST - np.array([BALL_RADIUS_M, 0.0, 0.0])
        return start + DIRECTION * SPEED * (t_us - IMPACT_US - shift) * 1e-6

    clubs = {}
    for cam in ("a", "b"):
        flashes = [0, 1] if cam == missing else [0, 1, 2]
        clubs[cam] = tuple(
            ClubImage(_club_obs(cam, _pixel(cam, point(FLASHES[k].t_us))), None, None)
            for k in flashes
        )
    assoc = replace(_association(), club=clubs, flashes_at_rest=3)
    res = _run(assoc, fit=late, session=SESSION)
    other = "a" if missing == "b" else "b"
    assert res.method == "ball_depth" and res.camera == other
    # The path of this case leaves the plane of the target line (a slope of 0.12): the error
    # of "ball_depth" is large, but inside its reported uncertainty.
    error = res.club_speed_mps - SPEED
    assert abs(error) < 2.0 * res.club_speed_sigma_mps
    # With 2 flashes before the impact the same camera has 1 image: also "ball_depth".
    two = _association({missing: [1, 2, 3], other: list(range(8))})
    res = _run(two, session=SESSION)
    assert res.method == "ball_depth" and res.camera == other


def test_a_failure_of_the_club_step_gives_a_cause_and_a_camera_note() -> None:
    # Review finding B10: the failures epipolar, no_lens and non_finite give a cause with the
    # text of the result, and a note in each camera, when the frame has club images.
    for reason in ("epipolar", "no_lens", "non_finite", "ambiguous"):
        text = f"The text of {reason}."
        res = ClubResult(
            reason=reason,
            text=text,
            images_before={"a": 2, "b": 2},
            club_images={"a": 3, "b": 3},
        )
        q = _quality(res)
        cause = [c for c in q.causes if c.name == f"club_{reason}"]
        assert len(cause) == 1 and cause[0].best == "none" and cause[0].text == text
        notes = pipeline._club_notes({"a": "", "b": ""}, res)
        if reason == "ambiguous":
            note = "club: 2 club head image(s) before the impact, flash numbers not certain"
            assert notes == {"a": note, "b": note}
        else:
            assert notes == {"a": f"club: {text}", "b": f"club: {text}"}
        # Without a club observation in the frame: no cause and no note.
        bare = replace(res, club_images={"a": 0, "b": 0})
        assert not [c for c in _quality(bare).causes if c.name.startswith("club_")]
        assert pipeline._club_notes({"a": "", "b": ""}, bare) == {"a": "", "b": ""}


def test_the_epipolar_gate_scales_with_the_point_uncertainty() -> None:
    # Review finding B6.
    assert epipolar_limit_px(SETTINGS) == pytest.approx(4.0 * math.sqrt(2.0) * 3.0)
    assert epipolar_limit_px(replace(SETTINGS, club_point_sigma_px=1.0)) == 10.0


# ---------------------------------------------------------------- Monte Carlo


def _monte_carlo(calibration, *, depth: bool, trials: int = 2000, seed: int = 9501):
    rng = np.random.default_rng(seed)
    sigma = SETTINGS.club_point_sigma_px
    flat = np.array([1.0, -0.05, 0.0]) / np.linalg.norm([1.0, -0.05, 0.0])
    direction = flat if depth else DIRECTION
    reported = _run(_association(direction=direction), calibration=calibration)
    speeds = []
    other = 0
    for _ in range(trials):
        noise = {c: rng.normal(0.0, sigma, size=(8, 2)) for c in ("a", "b")}
        offset = float(rng.normal(0.0, SETTINGS.club_depth_sigma_m)) if depth else 0.0
        # Without a session calibration the slope has the aim of the nominal orientation too.
        slope_sigma = math.hypot(
            SETTINGS.club_depth_slope_sigma,
            math.tan(math.radians(SETTINGS.club_nominal_aim_sigma_deg)),
        )
        slope = float(rng.normal(0.0, slope_sigma)) if depth else 0.0
        assoc = _association(
            noise=noise, depth_offset_m=offset, direction=direction, depth_slope=slope
        )
        res = _run(assoc, calibration=calibration)
        if res.method != reported.method:
            # The epipolar gate removes a stereo point with a large noise: the step then uses
            # "ball_depth". These trials are not in the spread of the stereo speed.
            other += 1
            continue
        speeds.append(res.club_speed_mps)
    print(f"\n{other} of {trials} trials with another method")
    # The gate scales with the point uncertainty (4 sqrt(2) sigma): almost no trial changes
    # the method (with the fixed gate of 10 px: 49 of 2000 at 3 px, 241 at 4 px).
    assert other <= 0.005 * trials
    return reported, float(np.std(speeds, ddof=1)), float(np.mean(speeds))


def test_the_stereo_uncertainty_agrees_with_a_monte_carlo_of_2000_trials() -> None:
    reported, sd, mean = _monte_carlo(CAL, depth=False)
    print(f"\nstereo: reported {reported.club_speed_sigma_mps:.4f}, MC {sd:.4f} m/s")
    assert reported.method == "stereo"
    assert sd == pytest.approx(reported.club_speed_sigma_mps, rel=0.10)
    assert mean == pytest.approx(SPEED, rel=0.01)


def test_the_ball_depth_uncertainty_agrees_with_a_monte_carlo_of_2000_trials() -> None:
    # The noise of the image points and a random offset and slope of the club depth from the
    # plane of the method (the error of A8).
    reported, sd, _ = _monte_carlo(None, depth=True)
    print(f"\nball_depth: reported {reported.club_speed_sigma_mps:.4f}, MC {sd:.4f} m/s")
    assert reported.method == "ball_depth"
    assert sd == pytest.approx(reported.club_speed_sigma_mps, rel=0.10)


# ---------------------------------------------------------------- the oracle

ORACLE_PROFILES = ("study", "study-7")


class _TruthImages(ClassicDetector):
    """The oracle detector: the truth club points of every flash (confidence 0.6) and the truth
    ball circles (the ball at rest and each visible moving ball image) in place of the
    observations of the classic detector. The classic detector 1.2.0 finds no ball image in
    most full-size frames of ``club-cover`` (the club head and the shaft join the regions of
    the balls): the oracle measures the steps after the detector."""

    def __init__(self, truth: dict[str, Any]) -> None:
        super().__init__()
        self.truth = truth

    def detect(self, image: np.ndarray, context: DetectContext) -> FrameDetections:
        cam, frame = context.camera, context.frame
        balls = []
        rest = (self.truth["ball_at_rest"].get("cameras") or {}).get(cam)
        exposures = 0
        for f in self.truth["flashes"]:
            img = (f.get("cameras") or {}).get(cam)
            if f["frame"] != frame or not img or not img.get("visible"):
                continue
            near = rest is not None and (
                math.hypot(img["x"] - rest["x"], img["y"] - rest["y"]) < rest["r"]
            )
            if f["at_rest"] or near:
                # The ball at rest, and an image of the contact phase that is in one region
                # with it: one bright observation (the brightness counts the exposures).
                exposures += 1
                continue
            balls.append(
                BallObservation(
                    cam,
                    frame,
                    img["x"],
                    img["y"],
                    img["r"],
                    0.9,
                    0.25,
                    0.25,
                    80.0,
                    0.0,
                    360.0,
                    False,
                )
            )
        if rest and rest.get("visible", True) and exposures:
            balls.append(
                BallObservation(
                    cam,
                    frame,
                    rest["x"],
                    rest["y"],
                    rest["r"],
                    0.9,
                    0.25,
                    0.25,
                    80.0 * exposures,
                    0.0,
                    360.0,
                    False,
                )
            )
        clubs = []
        if frame == 0:
            for f in self.truth["objects"]["club"]["flashes"]:
                img = f["cameras"][cam]
                if img["in_image"] and img["x_px"] is not None and img["y_px"] is not None:
                    xy = (float(img["x_px"]), float(img["y_px"]))
                    clubs.append(replace(_club_obs(cam, xy), frame=frame))
        return FrameDetections(
            cam, frame, "ok", tuple(balls), tuple(clubs), 10.0, self.name, self.version
        )


def true_flight(truth: dict[str, Any], calibration: CameraCalibration) -> FlightResult:
    """The result of the flight fit for a perfect fit. In the pictures of ``club-cover`` the club
    head covers parts of the ball images, thus the real fit gives most of these shots no speed:
    the tests of the club step must not depend on it."""
    flashes = truth["flashes"]
    launch = float(truth["times"]["launch_us"])
    size = calibration.cameras["a"]

    def image(f: dict[str, Any], cam: str) -> BallImage:
        c = f["cameras"][cam]
        obs = BallObservation(
            cam, 0, c["x"], c["y"], c["r"], 0.9, 0.25, 0.25, 60.0, 0.0, 360.0, False
        )
        still = bool(f["at_rest"])
        return BallImage(obs, still, None if still else f["flash"], None if still else f["t_us"])

    rest = [f for f in flashes if f["at_rest"]]
    # The ball leaves the club after ``launch_us``: no image of the contact phase.
    free = [f for f in flashes if not f["at_rest"] and f["t_us"] > launch + 600.0]
    moving = {
        cam: tuple(
            image(f, cam)
            for f in free
            if f["cameras"][cam]["r"]
            <= f["cameras"][cam]["x"]
            <= size.width_px - f["cameras"][cam]["r"]
        )
        for cam in ("a", "b")
    }
    place = np.asarray(rest[0]["p_unit_m"], dtype=float)
    first = np.asarray(free[0]["p_unit_m"], dtype=float)
    second = np.asarray(free[1]["p_unit_m"], dtype=float)
    v = (second - first) / ((free[1]["t_us"] - free[0]["t_us"]) * 1e-6)
    cov = np.eye(3) * 1e-6
    fit = replace(
        _fit(), t0_us=launch, launch_us=launch, launch_sigma_us=5.0, p_unit_m=place, v_unit_mps=v,
        ball_speed_mps=float(truth["shot"]["ball_speed_mps"]), ball_speed_sigma_mps=0.05,
        n_positions=len(free), method="stereo", model="straight",
    )  # fmt: skip
    at_rest = BallAtRest(place, cov, None, "measured", "stereo", {"a": None, "b": None}, len(rest))
    association = Association(
        tuple(Flash(0, f["flash"], f["start_us"], f["t_us"], f["width_us"]) for f in flashes),
        {cam: image(rest[0], cam) for cam in ("a", "b")},
        len(rest),
        moving,
        (),
        {"a": (), "b": ()},
    )
    return FlightResult(association, BallPositions((), at_rest, "stereo", None), fit)


def analyse_with_truth(inp, truth: dict[str, Any]) -> AnalysisResult:
    """``analyse_record`` with the true ball and the true club points."""
    with pytest.MonkeyPatch.context() as patch:
        given = true_flight(truth, inp.camera_calibration)
        patch.setattr(pipeline, "fit_flight", lambda *_a, **_k: given)
        return analyse_record(inp, _TruthImages(truth))


def oracle_results(root: Path, profiles, distances, count: int = 2):
    """Render the club-cover records and analyse them with the truth club points."""
    provider = SyntheticCalibrationProvider()
    out = []
    for job in jobs(
        sets=["club-cover"],
        profiles=list(profiles),
        distances=list(distances),
        size="full",
        count=count,
    ):
        folder = write_job(job, root).folder
        session = read_session(folder)
        for ref in session.records:
            truth = json.loads((ref.path / "truth.json").read_text(encoding="utf-8"))
            record = read_shot(ref.path, load_images=True)
            inp = record_input(session, ref.path, record, provider)
            res = analyse_with_truth(inp, truth)
            out.append((job.profile, job.distance_m, ref.path, res, truth))
    return out


@pytest.fixture(scope="module")
def oracle(tmp_path_factory: pytest.TempPathFactory):
    return oracle_results(tmp_path_factory.mktemp("club-oracle"), ORACLE_PROFILES, [0.6])


def test_the_oracle_gives_the_club_speed_within_one_percent(oracle) -> None:
    assert len(oracle) == 2 * len(ORACLE_PROFILES)
    for profile, _distance, path, res, truth in oracle:
        cs = truth["objects"]["club"]["club_speed_mps"]
        c = res.club
        assert c is not None, path
        error = (c.club_speed_mps - cs) / cs
        print(
            f"\n{profile} {path.parent.parent.name}/{path.name}: CS {c.club_speed_mps:.3f} "
            f"truth {cs:.3f} ({100 * error:+.3f} %), sigma {c.club_speed_sigma_mps:.3f}, "
            f"{res.quality.values['club_speed_mps'].status}"
        )
        assert c.method == "stereo", (path, c.reason, c.text)
        assert abs(error) < 0.01, path
        value = res.quality.values["club_speed_mps"]
        assert value.status != "none" and value.method == "stereo"
        # The selected flashes are the last two before the impact of the truth.
        before = [f[("flash")] for f in truth["objects"]["club"]["flashes"] if f["before_impact"]]
        assert [p.flash for p in c.positions] == before[-2:]


def test_the_oracle_result_is_a_valid_analysis_object(oracle) -> None:
    for _profile, distance, path, res, _truth in oracle:
        record = read_shot(path)
        obj = to_json(
            res,
            1,
            "replay",
            record_number=record.number,
            session_id=record.session_id,
            created_utc=UTC,
            app=APP,
            clock=record.clock,
        )
        assert check_analysis_object(obj) == [], path
        assert obj["shot"]["club_speed_mps"]["method"] == "stereo"
        assert obj["analysis_version"] == ANALYSIS_VERSION
        assert obj["settings_version"] == SETTINGS_VERSION
        # The impact time comes from the launch time of the fit.
        impact_us = obj["times"]["impact_us"]
        assert impact_us is not None and obj["times"]["launch_us"] is not None
        # The sound delay comes from the distance of the session calibration (issue #335).
        mic_impact_us = record.controller_record["mic_us"] - distance / 343.0 * 1e6
        assert obj["times"]["mic_difference_us"] == pytest.approx(impact_us - mic_impact_us)


def _physical_radar(record, truth: dict[str, Any], g: RadarGeometry) -> RadarInfo:
    """Radar data of the test generator (``radar_signal.py``, section 8.10) for the swing of the
    truth: the club on an arc that ends at the ball at the impact of the truth, the ball from
    the launch of the truth, the flash artefacts at the flashes of the record. The simulated
    controller gives a toy signal (no value); this replaces it."""
    impact = float(truth["objects"]["club"]["contact_us"])
    launch = float(truth["times"]["launch_us"])
    shot = truth["shot"]
    cs = float(truth["objects"]["club"]["club_speed_mps"])
    bs = float(shot["ball_speed_mps"])
    head_kg = 0.2
    club_path = gen.club_arc(
        impact_us=impact,
        ball_m=gen.BALL_AT_REST_M,
        speed_mps=cs,
        speed_after_mps=cs - bs * gen.BALL_MASS_KG / head_kg,
        radius_m=1.7,
        plane_deg=55.0,
    )
    ball_path = gen.ball_line(
        launch_us=launch,
        ball_m=gen.BALL_AT_REST_M,
        speed_mps=bs,
        vla_deg=float(shot["vla_deg"]),
        hla_deg=float(shot["hla_deg"]),
    )
    first_us = int(impact - 60_000.0)
    starts = [float(f.start_us) for f in record_flashes(record)]
    samples = gen.radar_signal(
        first_us=first_us,
        n=7200,
        paths=[
            gen.Path(impact - 45_000.0, impact + 30_000.0, club_path, 60_000.0),
            gen.Path(launch, launch + 75_000.0, ball_path, 90_000.0),
        ],
        radar_pos=gen.BALL_AT_REST_M - np.array([g.along_m, g.across_m, g.up_m]),
        flash_starts_us=starts,
        seed=2061,
    )
    return RadarInfo("ok", fs=48000, first_us=first_us, n=7200, missing=0, samples=samples)


def test_radar_data_of_a_record_give_the_radar_values_and_the_comparison(oracle) -> None:
    # The analysis calculates the radar values from the record; they go to radar.* of analysis.json
    # and give the comparison value. There is no ball speed from the radar (issue #627).
    provider = SyntheticCalibrationProvider()
    profile, _distance, path, first, truth = oracle[0]
    session = read_session(path.parent.parent)
    record = read_shot(path, load_images=True)
    calibration = provider.calibration(session, path, record).camera_calibration
    geometry = radar_geometry(first.ball_at_rest.p_unit_m, calibration)
    record.radar = _physical_radar(record, truth, geometry)
    # The sign of the test generator.
    record.controller_record["settings"] = {
        **(record.controller_record.get("settings") or {}),
        "radar_direction": 1,
    }
    inp = record_input(session, path, record, provider)
    assert inp.radar is None
    res = analyse_with_truth(inp, truth)
    radar = res.radar
    cs = truth["objects"]["club"]["club_speed_mps"]
    assert radar is not None
    assert radar.club_speed_mps == pytest.approx(cs, rel=0.07)
    assert radar.ball_speed_mps is None
    assert res.club is not None and res.club.method == "stereo", (profile, path)
    obj = to_json(
        res,
        1,
        "replay",
        record_number=record.number,
        session_id=record.session_id,
        created_utc=UTC,
        app=APP,
        clock=record.clock,
    )
    assert check_analysis_object(obj) == [], path
    assert obj["radar"]["club_speed_mps"]["status"] == "measured"
    assert obj["radar"]["club_speed_mps"]["method"] == "radar"
    assert obj["radar"]["ball_speed_mps"]["status"] == "none"
    comparison = obj["comparison"]
    assert comparison["radar_ball_difference"] is None
    # The comparison is between the two sources; the club speed of the shot is their fusion.
    sources = obj["club_speed_sources"]
    assert sources["rule"] == "merged" and obj["shot"]["club_speed_mps"]["method"] == "fusion"
    image_cs = sources["images"]["value"]
    assert image_cs == pytest.approx(res.club.club_speed_mps)
    assert comparison["radar_club_difference"] == pytest.approx(
        (image_cs - radar.club_speed_mps) / radar.club_speed_mps
    )
    # Both are near the truth: the difference is small.
    assert abs(comparison["radar_club_difference"]) < 0.07


# ---------------------------------------------------------------- planned records, no render


@dataclass(frozen=True, eq=False)
class Planned:
    """One planned record of a club set, without a render: the rig, the geometry, the shot
    truth, the club head and the club truth of ``truth.json``."""

    name: str
    rig: Any
    geometry: Any
    truth: Any
    head: Any
    club_truth: dict[str, Any]


def planned_records(sets, profiles, distances, count: int) -> list[Planned]:
    """The planned records of the sets at full size (``synth.sets``), with the club head of the
    synthetic club model. Nothing is rendered."""
    out = []
    for job in jobs(
        sets=list(sets),
        profiles=list(profiles),
        distances=list(distances),
        size="full",
        count=count,
    ):
        spec = job.spec()
        for k, item in enumerate(spec.items):
            heads = [o for o in item.extra if isinstance(o, ClubHead)]
            if not heads:
                continue
            geometry = item.geometry or spec.geometry
            truth = shot_truth(item.shot, geometry, spec.rig, item.pattern)
            out.append(
                Planned(
                    f"{job.set_name}/{job.profile}/{job.distance_m:.1f}/{k}",
                    spec.rig,
                    geometry,
                    truth,
                    heads[0],
                    club_truth(heads[0], truth, spec.rig),
                )
            )
    return out


def head_observation(p: Planned, cam: str, t_us: float, step_px: float = 1.0):
    """The club head image of one flash as a detector of section 7.3.2 gives it: the centroid
    and the box of the pixels of the head solids (the shaft and the hosel removed), without
    the pixels within the radius of the ball at rest + 2 px (section 7.3.2, step 3). ``None``
    if the head is not in the image."""
    head = p.head
    parts = head.parts
    bare = replace(head, shaft=False)
    object.__setattr__(bare, "parts", replace(parts, head=parts.head[:-1], shaft=None))
    rect = bare.bounds(p.rig, cam, t_us, t_us)
    if rect is None:
        return None
    x0, y0, x1, y1 = rect
    xs, ys = np.meshgrid(np.arange(x0, x1, step_px), np.arange(y0, y1, step_px))
    xs, ys = xs.ravel(), ys.ravel()
    origin = p.rig.pose(cam)[1]
    hit = bare.intersect(origin, p.rig.rays_unit(cam, xs, ys), np.full(xs.size, t_us))
    mask = np.isfinite(hit.dist_m)
    rest = p.truth.at_rest_images[cam]
    near = np.hypot(xs - rest.outline_x_px, ys - rest.outline_y_px) <= rest.outline_r_px + 2.0
    mask &= ~near
    if np.count_nonzero(mask) < 20:
        return None
    hx, hy = xs[mask], ys[mask]
    return ClubObservation(
        cam,
        0,
        float(hx.mean()),
        float(hy.mean()),
        float(hx.min()) - 0.5,
        float(hy.min()) - 0.5,
        float(hx.max()) + 0.5,
        float(hy.max()) + 0.5,
        0.6,
    )


def face_observation(p: Planned, cam: str, k: int) -> ClubObservation | None:
    """The truth face point of flash ``k`` as an observation (a box of 2 px)."""
    img = p.club_truth["flashes"][k]["cameras"][cam]
    if not img["in_image"] or img["x_px"] is None:
        return None
    x, y = float(img["x_px"]), float(img["y_px"])
    return ClubObservation(cam, 0, x, y, x - 1.0, y - 1.0, x + 1.0, y + 1.0, 0.6)


def planned_inputs(p: Planned, clubs: dict[str, list[ClubObservation]]):
    """The association, the ball at rest, the fit and the calibrations of a planned record,
    with the given club observations. The ball images are the truth circles: an image that
    is within 1 radius of the ball at rest is in its region (not a moving image)."""
    at_rest, moving = {}, {}
    for cam in ("a", "b"):
        rest = p.truth.at_rest_images[cam]
        at_rest[cam] = BallImage(
            BallObservation(
                cam,
                0,
                rest.outline_x_px,
                rest.outline_y_px,
                rest.outline_r_px,
                0.9,
                0.25,
                0.25,
                240.0,
                0.0,
                360.0,
                False,
            ),
            True,
            None,
            None,
        )
        items = []
        for f in p.truth.flashes:
            img = f.images[cam]
            near = (
                math.hypot(
                    img.outline_x_px - rest.outline_x_px, img.outline_y_px - rest.outline_y_px
                )
                < rest.outline_r_px
            )
            if f.at_rest or near or not img.visible:
                continue
            obs = BallObservation(
                cam,
                0,
                img.outline_x_px,
                img.outline_y_px,
                img.outline_r_px,
                0.9,
                0.25,
                0.25,
                80.0,
                0.0,
                360.0,
                False,
            )
            items.append(BallImage(obs, False, f.flash.flash, f.flash.t_us))
        moving[cam] = tuple(items)
    flashes = tuple(
        Flash(0, f.flash.flash, f.flash.start_us, f.flash.t_us, f.flash.width_us)
        for f in p.truth.flashes
    )
    association = Association(
        flashes=flashes,
        at_rest=at_rest,
        flashes_at_rest=sum(1 for f in p.truth.flashes if f.at_rest),
        moving=moving,
        pairs=(),
        club={c: tuple(ClubImage(o, None, None) for o in clubs.get(c, [])) for c in ("a", "b")},
    )
    ball = BallAtRest(
        p_unit_m=np.asarray(p.truth.p0_unit_m, dtype=np.float64),
        p_unit_cov=np.eye(3) * 1e-8,
        p_fixture_m=None,
        status="measured",
        method="stereo",
        circles={},
        flashes_at_rest=association.flashes_at_rest,
    )
    fit = replace(_fit(), launch_us=float(p.truth.launch_us), t0_us=float(p.truth.launch_us))
    sizes = {c: (p.rig.model(c).width_px, p.rig.model(c).height_px) for c in ("a", "b")}
    cal = synthetic_camera_calibration(p.rig)
    session = synthetic_session_calibration(p.geometry, p.rig)
    return association, ball, fit, cal, session, sizes


def planned_club(p: Planned, clubs, settings=SETTINGS):
    association, ball, fit, cal, session, sizes = planned_inputs(p, clubs)
    return club(
        association,
        fit,
        ball,
        cal,
        session,
        image_sizes=sizes,
        mic_impact_us=None,
        radar=None,
        settings=settings,
    )


@pytest.fixture(scope="module")
def planned() -> Planned:
    """The first planned record of club-cover, study, 0.6 m (a driver; no render)."""
    return planned_records(["club-cover"], ["study"], [0.6], 1)[0]


def _sources(p: Planned, obs_of) -> tuple[dict[str, list[ClubObservation]], dict]:
    clubs: dict[str, list[ClubObservation]] = {"a": [], "b": []}
    source = {}
    for cam in ("a", "b"):
        for k, f in enumerate(p.club_truth["flashes"]):
            o = obs_of(cam, k, float(f["t_us"]))
            if o is not None:
                clubs[cam].append(o)
                source[(cam, o.x, o.y)] = k
    return clubs, source


def test_head_centroids_of_a_real_head_select_only_images_before_the_impact(planned) -> None:
    # Review finding B1 with the head solids of the club model (the centroid and the box of
    # the head pixels, as a detector gives them): the old rule selected the image of the
    # first flash after the impact in 8 of 10 records of this group.
    clubs, source = _sources(planned, lambda cam, k, t: head_observation(planned, cam, t))
    before = [k for k, f in enumerate(planned.club_truth["flashes"]) if f["before_impact"]]
    res = planned_club(planned, clubs)
    assert res.method != "none", res.text
    for pos in res.positions:
        for cam, (x, y) in pos.image_points.items():
            assert source[(cam, x, y)] == pos.flash  # the flash of the image is the truth
            assert pos.flash in before
    # The last image before the impact is used.
    assert res.positions[-1].flash == before[-1]


@pytest.mark.parametrize("camera", ["a", "b"])
def test_ball_depth_of_each_camera_is_inside_its_uncertainty(planned, camera: str) -> None:
    # Review finding B3: with the truth face points of one camera, the plane of the target
    # line through the ball at rest. The old model (the camera-frame depth of the ball) gave
    # -5.9 % to -10.6 % for camera B (|z| up to 3.8) and +1.9 % to +2.9 % for camera A.
    clubs, _ = _sources(planned, lambda cam, k, t: face_observation(planned, cam, k))
    one = {c: (v if c == camera else []) for c, v in clubs.items()}
    res = planned_club(planned, one)
    truth = planned.club_truth["club_speed_mps"]
    assert res.method == "ball_depth" and res.camera == camera
    error = res.club_speed_mps - truth
    # Measured on this record: camera A +0.04 % (old model +1.3 %), camera B -1.2 % (old -7.0 %).
    assert abs(error) / truth < (0.01 if camera == "a" else 0.02)
    assert abs(error) < res.club_speed_sigma_mps


# ---------------------------------------------------------------- the benchmark rule


def test_a_shot_without_a_club_object_is_not_in_m_for_the_club_speed() -> None:
    shot = {"ball_speed_mps": 60.0, "vla_deg": 12.0, "hla_deg": 1.0, "club_speed_mps": 42.0}
    without = RecordOutcome("full-driver", "s", "id", 1, "DR", 0.6, {"shot": shot}, None)
    rows = {r.key: r for r in compare_record(without)}
    assert not rows["club_speed_mps"].in_m and rows["club_speed_mps"].truth is None
    assert rows["ball_speed_mps"].in_m
    with_club_truth = replace(
        without, truth={"shot": shot, "objects": {"club": {"club_speed_mps": 42.0}}}
    )
    rows = {r.key: r for r in compare_record(with_club_truth)}
    assert rows["club_speed_mps"].in_m and rows["club_speed_mps"].truth == 42.0
