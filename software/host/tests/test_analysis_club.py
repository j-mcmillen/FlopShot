"""Tests of step 6, the club speed from the images (vision-design.md section 8.6; task V6-T2,
issue #95): ``flopshot.analysis.club``, ``quality.with_club``, the pipeline calls and the rule
of the benchmark for the club speed.

1. Constructed cases, without a render: known club points in the unit frame, projected into
   the two cameras with ``geometry.to_pixels``; the association, the ball at rest and the fit
   are made by hand. The study flash pattern: 8 flashes 1750 us apart, 2 before the impact.
2. The Monte Carlo check of the reported uncertainty (2000 trials).
3. The oracle: rendered full-size records of the set ``club-cover`` (profiles ``study`` and
   ``study-7`` at 0.6 m). The detector of the test gives the truth club points of every flash
   in place of its own club observations; the rest of the pipeline is the real one, with the
   synthetic calibration. This is the best case that a club head detector can reach. These
   tests need the full size (the ci size cannot show the club head); the render takes about
   2 s for each record.
4. ``benchmark.compare``: a shot without ``objects.club`` in ``truth.json`` is not in M for the
   club speed.
"""

from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import flopshot.analysis.pipeline as pipeline
from flopshot.analysis import analyse_record, record_input
from flopshot.analysis.calibration import CameraCalibration, CameraModel
from flopshot.analysis.club import club, club_differences
from flopshot.analysis.detect import ClassicDetector, DetectContext
from flopshot.analysis.geometry import to_pixels
from flopshot.analysis.quality import quality, shot_value, with_club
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
    ClubImage,
    ClubObservation,
    Flash,
    FrameDetections,
    RadarValues,
)
from flopshot.benchmark.compare import RecordOutcome, compare_record
from flopshot.storage.model import AppInfo
from flopshot.storage.reader import read_session, read_shot
from flopshot.storage.results import check_analysis_object
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.sets.build import jobs, write_job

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
UTC = "2026-12-12T10:00:00.000000Z"


# ---------------------------------------------------------------- the constructed cases


def _pixel(cam: str, p_unit: np.ndarray) -> tuple[float, float]:
    p = np.asarray(p_unit, dtype=np.float64)
    if cam == "b":
        p = R_B.T @ (p - T_B)
    xy = to_pixels(MODEL, np.array([p[0] / p[2]]), np.array([p[1] / p[2]]))[0]
    return float(xy[0]), float(xy[1])


def _club_point(t_us: float, depth_offset_m: float = 0.0, direction=DIRECTION) -> np.ndarray:
    """The club point: it touches the back of the ball at the impact, then moves on."""
    start = REST - np.array([BALL_RADIUS_M, 0.0, 0.0]) + np.array([0.0, 0.0, depth_offset_m])
    return start + direction * SPEED * (t_us - IMPACT_US) * 1e-6


def _ball_obs(cam: str, p: np.ndarray, *, rest: bool) -> BallObservation:
    x, y = _pixel(cam, p)
    depth = float((R_B.T @ (p - T_B))[2]) if cam == "b" else float(p[2])
    r = MODEL.fx_px * BALL_RADIUS_M / depth
    return BallObservation(
        cam, 0, x, y, r, 0.9, 0.2, 0.2, 200.0 if rest else 120.0, 0.0, 360.0, False
    )


def _club_obs(cam: str, xy: tuple[float, float], confidence: float = 0.6) -> ClubObservation:
    x, y = xy
    return ClubObservation(cam, 0, x, y, x - 30.0, y - 15.0, x + 30.0, y + 15.0, confidence)


def _association(
    flashes_with_club: dict[str, list[int]] | None = None,
    *,
    extra: dict[str, list[ClubObservation]] | None = None,
    depth_offset_m: float = 0.0,
    direction=DIRECTION,
    noise: dict[str, np.ndarray] | None = None,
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
            xy = _pixel(cam, _club_point(FLASHES[k].t_us, depth_offset_m, direction))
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
        rejected=(),
        ambiguous=False,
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


def _run(association: Association, *, calibration=CAL, fit=None, radar=None, mic=None, **kw):
    return club(
        association,
        fit if fit is not None else _fit(),
        _at_rest(),
        calibration,
        None,
        image_sizes=SIZES,
        mic_impact_us=mic,
        radar=radar,
        settings=kw.pop("settings", SETTINGS),
    )


def _quality(res, *, nominal_lens=False, scale_known=True, radar=None, launch="measured"):
    q = quality(None, None, None, None)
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
    )
    return to_json(
        result, 1, "replay", record_number=1, session_id="s", created_utc=UTC, app=APP, radar=radar
    )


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
    assert res.impact_sigma_us == pytest.approx(math.hypot(20.0, 15.0))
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
    two = _run(replace(assoc, club={c: v[1:] for c, v in clubs.items()}), fit=late)
    assert len(two.positions) == 2
    assert res.club_speed_sigma_mps < two.club_speed_sigma_mps


def test_spacings_that_disagree_give_the_last_two_points_only() -> None:
    late = replace(_fit(), launch_us=LAUNCH_US + 2000.0)
    shift = 2000.0
    start = REST - np.array([BALL_RADIUS_M, 0.0, 0.0])
    p1 = start + DIRECTION * SPEED * (FLASHES[1].t_us - IMPACT_US - shift) * 1e-6
    p2 = start + DIRECTION * SPEED * (FLASHES[2].t_us - IMPACT_US - shift) * 1e-6
    # The first interval has twice the speed: not one straight line at one speed.
    p0 = p1 - DIRECTION * 2.0 * SPEED * (FLASHES[1].t_us - FLASHES[0].t_us) * 1e-6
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
    # camera calibration the step uses camera A and the depth of the ball at rest: the
    # displacement scales with z_rest / z_club.
    flat = np.array([1.0, -0.05, 0.0]) / np.linalg.norm([1.0, -0.05, 0.0])
    assoc = _association(depth_offset_m=0.020, direction=flat)
    res = _run(assoc, calibration=None)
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


def test_one_camera_with_club_images_gives_ball_depth_estimated() -> None:
    # Camera B shows no club head (for example the head outside its image).
    assoc = _association({"a": list(range(8)), "b": []})
    res = _run(assoc)
    assert res.method == "ball_depth" and res.camera == "a"
    assert dict(res.images_before) == {"a": 2, "b": 0}
    q = _quality(res)
    assert q.values["club_speed_mps"].status == "estimated"
    assert q.values["club_speed_mps"].method == "ball_depth"
    assert "one_camera" in {c.name for c in q.causes}
    # Camera B only: the ball depth of camera B (its pose comes from the calibration).
    res_b = _run(_association({"a": [], "b": list(range(8))}))
    assert res_b.method == "ball_depth" and res_b.camera == "b"
    # The club points are on the line of sight at the depth of the ball at rest in camera B.
    for p in res_b.positions:
        z = (R_B.T @ (p.p_unit_m - T_B))[2]
        assert z == pytest.approx((R_B.T @ (REST - T_B))[2], abs=1e-9)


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
    notes = pipeline._club_notes({"a": "x", "b": ""}, res)
    assert notes == {"a": "x", "b": ""}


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
    # With confidence 0.6 the same observation is selected (and the speed is wrong).
    extra = {"a": [_club_obs("a", near, 0.6)], "b": [_club_obs("b", near_b, 0.6)]}
    res = _run(_association(extra=extra))
    assert res.club_speed_mps != pytest.approx(SPEED, rel=1e-3)


def test_club_images_after_the_impact_are_not_selected() -> None:
    # Only the club images after the impact: no club image before the impact.
    assoc = _association({"a": [2, 3, 4, 5, 6, 7], "b": [2, 3, 4, 5, 6, 7]})
    res = _run(assoc)
    assert res.reason == "few_club_images" and dict(res.images_before) == {"a": 0, "b": 0}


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
        assoc = _association(noise=noise, depth_offset_m=offset, direction=direction)
        res = _run(assoc, calibration=calibration)
        if res.method != reported.method:
            # The epipolar gate (10 px) removes a stereo point with a large noise: the step
            # then uses "ball_depth". These trials are not in the spread of the stereo speed.
            other += 1
            continue
        speeds.append(res.club_speed_mps)
    print(f"\n{other} of {trials} trials with another method")
    assert other <= 0.10 * trials
    return reported, float(np.std(speeds, ddof=1)), float(np.mean(speeds))


def test_the_stereo_uncertainty_agrees_with_a_monte_carlo_of_2000_trials() -> None:
    reported, sd, mean = _monte_carlo(CAL, depth=False)
    print(f"\nstereo: reported {reported.club_speed_sigma_mps:.4f}, MC {sd:.4f} m/s")
    assert reported.method == "stereo"
    assert sd == pytest.approx(reported.club_speed_sigma_mps, rel=0.10)
    assert mean == pytest.approx(SPEED, rel=0.01)


def test_the_ball_depth_uncertainty_agrees_with_a_monte_carlo_of_2000_trials() -> None:
    # The noise of the image points and a random depth of the club (the error of A8).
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
            res = analyse_record(inp, _TruthImages(truth))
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
    for _profile, _distance, path, res, _truth in oracle:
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
        assert obj["analysis_version"] == "0.3.0" and obj["settings_version"] == "0.6.0"
        # The synthetic records have no sound delay (task V5-T1): no microphone difference.
        assert obj["times"]["mic_difference_us"] is None
        assert obj["times"]["impact_us"] is not None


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
