"""Tests for V3-T4 fixture solver, V3-T6 movement check, and V3-T8 synthetic benchmark."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import core_set
import cv2
import numpy as np
import pytest

from flopshot.analysis.calibration import SessionCalibration
from flopshot.analysis.types import BALL_RADIUS_M
from flopshot.calibration import presence
from flopshot.calibration.benchmark import (
    run_calibration_benchmark,
    write_calibration_report,
)
from flopshot.calibration.fixture_solver import solve_fixture
from flopshot.calibration.movement import check_movement
from flopshot.calibration.presence import (
    _non_tee_ball_names,
    _quick_ball_centres,
    fixture_presence,
)
from flopshot.synth.arrangement import Arrangement, place, strobe_position
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.flash import FlashPattern
from flopshot.synth.flight import ShotSpec
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.lens_blur import F_NUMBER_SELLER, blur_and_expose, psf_sigma_px
from flopshot.synth.objects import (
    BackgroundOptions,
    make_background,
    make_fixture,
    render_calibration_frames,
)
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition
from flopshot.synth.objects.shapes import Composite, Disc
from flopshot.synth.scene import Mat, Scene, Strobe, Tee
from flopshot.synth.sets import profiles
from flopshot.synth.sets.build import moved_geometry
from flopshot.synth.shot import build_scene, render_frames


def _angle_deg(a: np.ndarray, b: np.ndarray) -> float:
    return math.degrees(math.acos(float(np.clip(np.dot(a, b), -1.0, 1.0))))


@pytest.mark.parametrize("distance_m", [0.50, 0.60, 0.70])
def test_fixture_solver_study_arrangement_limits(distance_m: float) -> None:
    arr = Arrangement(0.25, "toed")
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    p = place(arr, distance_m)
    cam_cal = synthetic_camera_calibration(p.rig)
    fixture = make_fixture(p.geometry, fdef)
    st = Strobe(position_unit_m=strobe_position(p, "centre"), e_per_us_at_ref=1200.0)
    cal = render_calibration_frames(
        fixture,
        p.rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=None,
        strobe=st,
    )[0]
    psf = psf_sigma_px(distance_m, 0.60, F_NUMBER_SELLER)
    fa = [blur_and_expose(cal.electrons["a"], psf, p, "a", 10 + k) for k in range(4)]
    fb = [blur_and_expose(cal.electrons["b"], psf, p, "b", 20 + k) for k in range(4)]

    res = solve_fixture(fa, fb, cam_cal, fdef, level_reference="spirit_level_adjusted")
    sc = res.calibration
    assert sc.status == "ok"
    assert not sc.reasons
    assert _angle_deg(sc.R_unit_fixture[:, 0], p.geometry.R_unit_fixture[:, 0]) < 0.1
    assert _angle_deg(sc.R_unit_fixture[:, 2], p.geometry.R_unit_fixture[:, 2]) < 0.1
    assert abs(sc.distance_m - p.geometry.distance_m) * 1000.0 < 5.0
    assert abs(sc.scale_error_ratio) * 100.0 <= 0.3
    assert len(res.matched_balls) == 4
    # Directions and positions against the truth (issue #82; review of #202, F11): the +Y
    # axis, the reference point and each fixture ball in the unit frame.
    assert _angle_deg(sc.R_unit_fixture[:, 1], p.geometry.R_unit_fixture[:, 1]) < 0.1
    assert np.linalg.norm(sc.t_unit_fixture - p.geometry.t_unit_fixture) * 1000.0 < 5.0
    truth = fdef.positions_m()
    for ball in res.matched_balls:
        err_mm = np.linalg.norm(ball.p_unit_m - p.geometry.fixture_to_unit(truth[ball.name]))
        assert err_mm * 1000.0 < 5.0, ball.name


def test_fixture_solver_scale_correction_mirror_and_range() -> None:
    arr = Arrangement(0.25, "toed")
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    p = place(arr, 0.60)
    cam_cal = synthetic_camera_calibration(p.rig)
    fixture = make_fixture(p.geometry, fdef)
    st = Strobe(position_unit_m=strobe_position(p, "centre"), e_per_us_at_ref=1200.0)
    cal = render_calibration_frames(
        fixture,
        p.rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=None,
        strobe=st,
    )[0]
    psf = psf_sigma_px(0.60, 0.60, F_NUMBER_SELLER)
    fa = blur_and_expose(cal.electrons["a"], psf, p, "a", 51)
    fb = blur_and_expose(cal.electrons["b"], psf, p, "b", 52)

    # +0.5% baseline error triggers scale_corrected warning and restores true baseline.
    scaled_cal = replace(cam_cal, t_unit_cam_b=cam_cal.t_unit_cam_b * 1.005)
    res_sc = solve_fixture([fa], [fb], scaled_cal, fdef)
    assert res_sc.calibration.status == "warning"
    assert "scale_corrected" in res_sc.calibration.reasons
    assert abs(res_sc.calibration.scale_error_ratio - 0.005) < 0.002
    assert (
        abs(np.linalg.norm(res_sc.calibration.t_unit_cam_b) - np.linalg.norm(cam_cal.t_unit_cam_b))
        < 0.001
    )

    # Mirrored fixture definition fails with "mirror".
    mirrored_dict = dict(DEFAULT_FIXTURE_DEFINITION)
    mirrored_dict["measured_positions_m"] = {
        k: [v[0], -v[1], v[2]]
        for k, v in DEFAULT_FIXTURE_DEFINITION["measured_positions_m"].items()
    }
    fdef_mirror = FixtureDefinition.from_json(mirrored_dict)
    res_mir = solve_fixture([fa], [fb], cam_cal, fdef_mirror)
    assert res_mir.calibration.status == "fail"
    assert "mirror" in res_mir.calibration.reasons

    # Out-of-range placement fails distance check.
    p_far = place(arr, 0.80)
    cam_far = synthetic_camera_calibration(p_far.rig)
    fix_far = make_fixture(p_far.geometry, fdef)
    cal_far = render_calibration_frames(
        fix_far, p_far.rig, first_us=1_000_000, frames=1, count=1, width_us=16, seed=99
    )[0]
    res_far = solve_fixture([cal_far.images["a"]], [cal_far.images["b"]], cam_far, fdef)
    assert res_far.calibration.status == "fail"
    assert "distance_out_of_range" in res_far.calibration.reasons


def test_fixture_presence_rules() -> None:
    arr = Arrangement(0.25, "toed")
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    p = place(arr, 0.60)
    cam_cal = synthetic_camera_calibration(p.rig)
    fixture = make_fixture(p.geometry, fdef)
    cal = render_calibration_frames(
        fixture, p.rig, first_us=1_000_000, frames=1, count=1, width_us=16, seed=11
    )[0]
    res = solve_fixture([cal.images["a"]], [cal.images["b"]], cam_cal, fdef)

    assert (
        fixture_presence(
            [cal.images["a"]] * 10, [cal.images["b"]] * 10, res, camera_calibration=cam_cal
        )
        == "present"
    )
    # Fewer than 10 lit frames -> "unknown".
    assert (
        fixture_presence(
            [cal.images["a"]] * 5, [cal.images["b"]] * 10, res, camera_calibration=cam_cal
        )
        == "unknown"
    )
    # Dark frames -> "unknown".
    dark = np.zeros_like(cal.images["a"])
    assert fixture_presence([dark] * 10, [dark] * 10, res, camera_calibration=cam_cal) == "unknown"

    # Normal golf ball shot frame (single ball on tee) -> "absent".
    sc_shot = build_scene(
        ShotSpec(ball_speed_mps=40.0, vla_deg=12.0, hla_deg=0.0, launch_us=1_000_000.0),
        p.geometry,
    )
    fr_shot = render_frames(
        sc_shot, p.rig, FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes(), seed=12
    )
    assert (
        fixture_presence(
            [fr_shot.images["a"]] * 10,
            [fr_shot.images["b"]] * 10,
            res,
            camera_calibration=cam_cal,
        )
        == "absent"
    )


def _rot_z(deg: float) -> np.ndarray:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)


def test_fixture_presence_stricter_moved_and_rotated_f5d() -> None:
    """Issue #247 (finding F5 d): moving or turning a calibrated fixture must keep
    ``fixture_presence`` returning ``"present"``, both with a valid ``last_result`` and
    with ``None`` or a failed result."""
    arr = Arrangement(0.25, "toed")
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    p = place(arr, 0.60)
    cam_cal = synthetic_camera_calibration(p.rig)
    fix0 = make_fixture(p.geometry, fdef)
    cal0 = render_calibration_frames(
        fix0, p.rig, first_us=1_000_000, frames=1, count=1, width_us=16, seed=10
    )[0]
    res = solve_fixture([cal0.images["a"]], [cal0.images["b"]], cam_cal, fdef)
    assert res.calibration.status != "fail"
    failed_scal = SessionCalibration(
        session_calibration_id="sc-fail",
        calibration_id=res.calibration.calibration_id,
        fixture_id=res.calibration.fixture_id,
        created_utc=res.calibration.created_utc,
        status="fail",
        reasons=("fit_residual_high",),
        R_unit_fixture=res.calibration.R_unit_fixture,
        t_unit_fixture=res.calibration.t_unit_fixture,
        t_unit_cam_b=res.calibration.t_unit_cam_b,
        distance_m=res.calibration.distance_m,
        aim_sigma_deg=5.0,
        level_sigma_deg=5.0,
        pointing_sigma_deg=0.4,
        level_reference="mat",
        scale_error_ratio=0.0,
        scale_error_ratio_sigma=None,
    )

    # Core set F5 d scenes (shift6, shift10, turn5) with valid calibrated last_result, None, fail.
    for pose in ("shift6", "shift10", "turn5"):
        sc = core_set.scene(f"fixture-room-{pose}")
        for result in (res, None, failed_scal):
            assert (
                fixture_presence(
                    [sc.images["a"]] * 10,
                    [sc.images["b"]] * 10,
                    result,
                    camera_calibration=cam_cal,
                )
                == "present"
            ), f"expected present for {pose} with {type(result).__name__}"

    # Fixture moved 6 cm and 12 cm along the target line (+X and -X).
    for shift_m in (-0.12, -0.06, 0.06, 0.12):
        geom_shifted = SessionGeometry(
            p.geometry.R_unit_fixture,
            p.geometry.t_unit_fixture + p.geometry.R_unit_fixture[:, 0] * shift_m,
        )
        cal_s = render_calibration_frames(
            make_fixture(geom_shifted, fdef),
            p.rig,
            first_us=1_000_000,
            frames=1,
            count=1,
            width_us=16,
            seed=11,
        )[0]
        for result in (res, None, failed_scal):
            assert (
                fixture_presence(
                    [cal_s.images["a"]] * 10,
                    [cal_s.images["b"]] * 10,
                    result,
                    camera_calibration=cam_cal,
                )
                == "present"
            ), f"expected present for shift {shift_m:+.2f} m"


def test_fixture_presence_non_tee_ball_and_partial_visibility() -> None:
    """With a valid ``last_result``, a single ball near a non-tee fixture ball (B2, B3, B4)
    gives ``"present"`` even if the other balls are off-frame or occluded, while a single
    ball on the tee near B1 gives ``"absent"``."""
    arr = Arrangement(0.25, "toed")
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    p = place(arr, 0.60)
    cam_cal = synthetic_camera_calibration(p.rig)
    cal0 = render_calibration_frames(
        make_fixture(p.geometry, fdef),
        p.rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=10,
    )[0]
    res = solve_fixture([cal0.images["a"]], [cal0.images["b"]], cam_cal, fdef)
    assert res.calibration.status != "fail"

    flashes = FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes()
    empty = render_frames(Scene((Mat(p.geometry),), Strobe()), p.rig, flashes, seed=12)

    # Single ball placed at B2, B3, and B4 (the non-tee fixture positions): "present".
    pos_map = fdef.positions_m()
    for name in ("B2", "B3", "B4"):
        shot_only = ShotSpec(
            ball_speed_mps=45.0,
            vla_deg=15.0,
            hla_deg=0.0,
            launch_us=1_000_000.0,
            ball_fixture_m=tuple(float(v) for v in pos_map[name]),
        )
        fr_only = render_frames(build_scene(shot_only, p.geometry), p.rig, flashes, seed=12)
        # Visible in camera A only (empty mat in camera B): still "present".
        assert (
            fixture_presence(
                [fr_only.images["a"]] * 10,
                [empty.images["b"]] * 10,
                res,
                camera_calibration=cam_cal,
                fixture_definition=fdef,
            )
            == "present"
        ), name
        # Visible in camera B only (empty mat in camera A): still "present".
        assert (
            fixture_presence(
                [empty.images["a"]] * 10,
                [fr_only.images["b"]] * 10,
                res,
                camera_calibration=cam_cal,
                fixture_definition=fdef,
            )
            == "present"
        ), name

    # A single frame out of 10 in one camera with 2 balls -> "present".
    assert (
        fixture_presence(
            [empty.images["a"]] * 9 + [cal0.images["a"]],
            [empty.images["b"]] * 10,
            res,
            camera_calibration=cam_cal,
        )
        == "present"
    )


def test_fixture_presence_overlapping_balls_and_single_ball_across_distances() -> None:
    """Touching or overlapping balls (``merged`` region) give ``"present"``, whereas an empty
    mat or a single normal ball on a tee at 0.5 m, 0.6 m, and 0.7 m gives ``"absent"``."""
    arr = Arrangement(0.25, "toed")
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    p = place(arr, 0.60)
    cam_cal = synthetic_camera_calibration(p.rig)

    # 1. Fixture turned -70 deg so balls merge in 2D -> "present".
    geom_turn = SessionGeometry(
        p.geometry.R_unit_fixture @ _rot_z(-70.0), p.geometry.t_unit_fixture
    )
    cal_turn = render_calibration_frames(
        make_fixture(geom_turn, fdef),
        p.rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=11,
    )[0]
    assert (
        fixture_presence(
            [cal_turn.images["a"]] * 10,
            [cal_turn.images["b"]] * 10,
            None,
            camera_calibration=cam_cal,
        )
        == "present"
    )

    # 2. Only two overlapping balls in camera A (single merged region), none in B -> "present".
    d_two = dict(DEFAULT_FIXTURE_DEFINITION)
    d_two["ball_names"] = ["B1", "B2", "B3"]
    d_two["design_positions_m"] = {
        "B1": [0.0, 0.0, 0.032],
        "B2": [0.015, 0.055, 0.055],
        "B3": [1.5, 0.0, 0.032],
    }
    d_two["measured_positions_m"] = None
    d_two["measurement"] = None
    cal_two = render_calibration_frames(
        make_fixture(p.geometry, FixtureDefinition.from_json(d_two)),
        p.rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=11,
    )[0]
    flashes = FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes()
    empty6 = render_frames(Scene((Mat(p.geometry),), Strobe()), p.rig, flashes, seed=12)
    assert (
        fixture_presence(
            [cal_two.images["a"]] * 10,
            [empty6.images["b"]] * 10,
            None,
            camera_calibration=cam_cal,
        )
        == "present"
    )

    # 3. Two flat overlapping or touching discs forming a single merged region -> "present".
    for cx1, cx2 in ((500, 560), (500, 590)):
        flat = np.full((800, 1280), 12, dtype=np.uint8)
        cv2.circle(flat, (cx1, 400), 45, 220, -1)
        cv2.circle(flat, (cx2, 400), 45, 220, -1)
        assert fixture_presence([flat] * 10, [empty6.images["b"]] * 10, None) == "present"

    # 4. Empty mat and single golf ball on tee (normal and tall tee) at 0.5..0.7 m -> "absent".
    flashes_12 = FlashPattern(first_us=1_000_000, count=1, width_us=12).flashes()
    for prof_name in ("study", "default"):
        prof = profiles.PROFILES[prof_name]
        for dist_m in (0.50, 0.60, 0.70):
            rig, geom = profiles.unit(prof, dist_m)
            cc = synthetic_camera_calibration(rig)
            fr_empty = render_frames(Scene((Mat(geom),), Strobe()), rig, flashes, seed=12)
            assert (
                fixture_presence(
                    [fr_empty.images["a"]] * 10,
                    [fr_empty.images["b"]] * 10,
                    None,
                    camera_calibration=cc,
                )
                == "absent"
            ), f"empty {prof_name} {dist_m}"

            for tee_z in (0.032, 0.055 + 0.021335):
                shot = ShotSpec(
                    ball_speed_mps=45.0,
                    vla_deg=15.0,
                    hla_deg=0.0,
                    launch_us=1_000_000.0,
                    ball_fixture_m=(0.0, 0.0, tee_z),
                )
                fr_ball = render_frames(build_scene(shot, geom), rig, flashes_12, seed=12)
                assert (
                    fixture_presence(
                        [fr_ball.images["a"]] * 10,
                        [fr_ball.images["b"]] * 10,
                        None,
                        camera_calibration=cc,
                    )
                    == "absent"
                ), f"single ball {prof_name} {dist_m} z={tee_z}"


def test_fixture_presence_overlapping_side_lit_balls_f1() -> None:
    """F1: side-lit overlapping balls at d=0.50 m (rms > 1 px) are kept via shading."""
    for prof_name, b2_list in (
        ("study", ([0.015, 0.055, 0.055],)),
        ("measured", ([0.015, 0.055, 0.055], [0.03, 0.04, 0.045])),
    ):
        rig, geom = profiles.unit(profiles.PROFILES[prof_name], 0.50)
        cc = synthetic_camera_calibration(rig)
        flashes_16 = FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes()
        empty = render_frames(Scene((Mat(geom),), Strobe()), rig, flashes_16, seed=12)
        for b2_pos in b2_list:
            d_two = dict(DEFAULT_FIXTURE_DEFINITION)
            d_two["ball_names"] = ["B1", "B2", "B3"]
            d_two["design_positions_m"] = {
                "B1": [0.0, 0.0, 0.032],
                "B2": b2_pos,
                "B3": [1.5, 0.0, 0.032],
            }
            d_two["measured_positions_m"] = None
            d_two["measurement"] = None
            cal_two = render_calibration_frames(
                make_fixture(geom, FixtureDefinition.from_json(d_two)),
                rig,
                first_us=1_000_000,
                frames=1,
                count=1,
                width_us=16,
                seed=11,
            )[0]
            balls_a = _quick_ball_centres("a", cal_two.images["a"], cc.cameras["a"])
            balls_b = _quick_ball_centres("b", cal_two.images["b"], cc.cameras["b"])
            assert len(balls_a) == 2, f"{prof_name} {b2_pos} camA: {balls_a}"
            assert len(balls_b) == 2, f"{prof_name} {b2_pos} camB: {balls_b}"
            assert (
                fixture_presence(
                    [cal_two.images["a"]] * 10,
                    [empty.images["b"]] * 10,
                    None,
                    camera_calibration=cc,
                )
                == "present"
            )


def test_fixture_presence_rejects_glare_wide_tee_and_bright_bar_f2() -> None:
    """F2: wall glare discs, 0.9 R bright tees, touching glare, and bright bars give absent."""
    flashes_12 = FlashPattern(first_us=1_000_000, count=1, width_us=12).flashes()
    flashes_16 = FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes()
    shot = ShotSpec(ball_speed_mps=45.0, vla_deg=15.0, hla_deg=0.0, launch_us=1_000_000.0)

    # 1. BackgroundOptions(glare=True) across study & measured at 0.50, 0.60, 0.70 m.
    for prof_name in ("study", "measured"):
        for dist_m in (0.50, 0.60, 0.70):
            rig, geom = profiles.unit(profiles.PROFILES[prof_name], dist_m)
            cc = synthetic_camera_calibration(rig)
            bg = make_background(geom, BackgroundOptions(glare=True))
            fr = render_frames(build_scene(shot, geom, extra=(bg,)), rig, flashes_12, seed=12)
            assert (
                fixture_presence(
                    [fr.images["a"]] * 10,
                    [fr.images["b"]] * 10,
                    None,
                    camera_calibration=cc,
                )
                == "absent"
            ), f"glare=True {prof_name} {dist_m}"

    # 2. Wide 0.9 R bright tee stem and touching glare dot at 0.60 and 0.70 m.
    for dist_m in (0.60, 0.70):
        rig, geom = profiles.unit(profiles.PROFILES["study"], dist_m)
        cc = synthetic_camera_calibration(rig)
        sc0 = build_scene(shot, geom)
        tee_r = 0.45 * BALL_RADIUS_M
        top = 0.032 - math.sqrt(BALL_RADIUS_M**2 - tee_r**2)
        wide_tee = Tee(geom, 0.0, 0.0, top, radius_m=tee_r, albedo=0.95)
        fr_tee = render_frames(
            Scene((sc0.objects[0], wide_tee, sc0.objects[2]), Strobe()), rig, flashes_16, seed=12
        )
        assert (
            fixture_presence(
                [fr_tee.images["a"]] * 10,
                [fr_tee.images["b"]] * 10,
                None,
                camera_calibration=cc,
            )
            == "absent"
        ), f"wide tee {dist_m}"

        glare_dot = Disc(np.array([0.028, 0.0, 0.032]), np.array([0.0, -1.0, 0.0]), 0.011, 4.0)
        fr_dot = render_frames(
            Scene(
                (
                    sc0.objects[0],
                    sc0.objects[1],
                    sc0.objects[2],
                    Composite(geom, (glare_dot,), "g"),
                ),
                Strobe(),
            ),
            rig,
            flashes_16,
            seed=12,
        )
        assert (
            fixture_presence(
                [fr_dot.images["a"]] * 10,
                [fr_dot.images["b"]] * 10,
                None,
                camera_calibration=cc,
            )
            == "absent"
        ), f"touching glare {dist_m}"

    # 3. Flat 40 px bright bar.
    rig6, geom6 = profiles.unit(profiles.PROFILES["study"], 0.60)
    empty6 = render_frames(Scene((Mat(geom6),), Strobe()), rig6, flashes_16, seed=12)
    bar = np.full((800, 1280), 12, dtype=np.uint8)
    cv2.rectangle(bar, (450, 380), (650, 420), 220, -1)
    assert fixture_presence([bar] * 10, [empty6.images["b"]] * 10, None) == "absent"


def test_fixture_presence_non_tee_fallback_without_camera_calibration_f3() -> None:
    """F3: FixtureSolveResult.matched_balls supplies non-tee targets without cam_cal."""
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    p = place(Arrangement(0.25, "toed"), 0.60)
    cam_cal = synthetic_camera_calibration(p.rig)
    cal0 = render_calibration_frames(
        make_fixture(p.geometry, fdef),
        p.rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=10,
    )[0]
    res = solve_fixture([cal0.images["a"]], [cal0.images["b"]], cam_cal, fdef)
    flashes = FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes()
    empty = render_frames(Scene((Mat(p.geometry),), Strobe()), p.rig, flashes, seed=12)
    b4_pos = fdef.positions_m()["B4"]
    shot_b4 = ShotSpec(
        ball_speed_mps=45.0,
        vla_deg=15.0,
        hla_deg=0.0,
        launch_us=1_000_000.0,
        ball_fixture_m=tuple(float(v) for v in b4_pos),
    )
    fr_b4 = render_frames(build_scene(shot_b4, p.geometry), p.rig, flashes, seed=12)

    assert (
        fixture_presence(
            [empty.images["a"]] * 10,
            [fr_b4.images["b"]] * 10,
            res,
            camera_calibration=None,
            fixture_definition=fdef,
        )
        == "present"
    )
    small_cc = replace(
        cam_cal,
        cameras={
            "a": replace(cam_cal.cameras["a"], width_px=640, height_px=400),
            "b": replace(cam_cal.cameras["b"], width_px=640, height_px=400),
        },
    )
    assert (
        fixture_presence(
            [empty.images["a"]] * 10,
            [fr_b4.images["b"]] * 10,
            res,
            camera_calibration=small_cc,
            fixture_definition=fdef,
        )
        == "present"
    )


def test_fixture_presence_other_image_size_has_no_non_tee_targets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue #341: a ``SessionCalibration`` with a camera calibration of a different image size.

    The specification (calibration-fixture-spec.md section 14.6) gives no positions of the
    balls ``B2``, ``B3``, ``B4`` in this case: the check runs as with no result.
    """
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    p = place(Arrangement(0.25, "toed"), 0.60)
    cam_cal = synthetic_camera_calibration(p.rig)
    cal0 = render_calibration_frames(
        make_fixture(p.geometry, fdef),
        p.rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=10,
    )[0]
    scal = solve_fixture([cal0.images["a"]], [cal0.images["b"]], cam_cal, fdef).calibration
    assert scal.status != "fail"
    small_cc = replace(
        cam_cal,
        cameras={c: replace(cam_cal.cameras[c], width_px=640, height_px=400) for c in ("a", "b")},
    )
    flashes = FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes()
    empty = render_frames(Scene((Mat(p.geometry),), Strobe()), p.rig, flashes, seed=12)
    shot_b4 = ShotSpec(
        ball_speed_mps=45.0,
        vla_deg=15.0,
        hla_deg=0.0,
        launch_us=1_000_000.0,
        ball_fixture_m=tuple(float(v) for v in fdef.positions_m()["B4"]),
    )
    fr_b4 = render_frames(build_scene(shot_b4, p.geometry), p.rig, flashes, seed=12)

    targets: list[int] = []
    real = presence._quick_ball_centres

    def spy(*args, non_tee_targets=(), **kwargs):
        targets.append(len(non_tee_targets))
        return real(*args, non_tee_targets=non_tee_targets, **kwargs)

    monkeypatch.setattr(presence, "_quick_ball_centres", spy)

    # One ball at the position of B4, in one camera only.
    def check(last, cc) -> tuple[str, set[int]]:
        targets.clear()
        out = fixture_presence(
            [fr_b4.images["a"]] * 10,
            [empty.images["b"]] * 10,
            last,
            camera_calibration=cc,
            fixture_definition=fdef,
        )
        return out, set(targets)

    # The size agrees: the three balls are targets, and the ball at B4 is one of them.
    assert check(scal, cam_cal) == ("present", {3})
    # The size does not agree, or there is no camera calibration: no targets, as with no result.
    for cc in (small_cc, None):
        assert check(scal, cc) == ("absent", {0})
        assert check(None, cc) == ("absent", {0})


def test_fixture_presence_default_12us_empty_mat_and_dark_noise_f5() -> None:
    """F5: empty mat under default 12 us flash gives absent; dark/noisy frames give unknown."""
    flashes_12 = FlashPattern(first_us=1_000_000, count=1, width_us=12).flashes()
    for dist_m in (0.50, 0.60, 0.70):
        rig, geom = profiles.unit(profiles.PROFILES["study"], dist_m)
        cc = synthetic_camera_calibration(rig)
        empty_12 = render_frames(Scene((Mat(geom),), Strobe()), rig, flashes_12, seed=12)
        assert (
            fixture_presence(
                [empty_12.images["a"]] * 10,
                [empty_12.images["b"]] * 10,
                None,
                camera_calibration=cc,
            )
            == "absent"
        ), f"12us empty study {dist_m}"

    rng = np.random.default_rng(123)
    dark_zero = np.zeros((800, 1280), dtype=np.uint8)
    dark_noisy = np.clip(np.rint(rng.normal(2.0, 2.0, (800, 1280))), 0, 255).astype(np.uint8)
    assert fixture_presence([dark_zero] * 10, [dark_zero] * 10, None) == "unknown"
    assert fixture_presence([dark_noisy] * 10, [dark_noisy] * 10, None) == "unknown"


@pytest.mark.parametrize("name", ["fixture-room", "fixture-room-shift6"])
def test_fixture_presence_dim_light_is_never_absent(name: str) -> None:
    """Review of pull request 529: with less light than the ball finder needs, the fixture gave
    "absent". Now no light gives "absent" with the fixture in the picture."""
    images = core_set.scene(name).images
    rng = np.random.default_rng(529)

    def dimmed(camera: str, factor: float, room: float) -> list[np.ndarray]:
        image = images[camera] * factor + room  # type: ignore[index]
        noisy = [image + rng.normal(0.0, 1.0, image.shape) for _ in range(3)]
        return [np.clip(np.rint(i), 0, 255).astype(np.uint8) for i in noisy]

    found = {}
    for room in (0.0, 4.0, 10.0):
        for factor in (0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0):
            a, b = (dimmed(c, factor, room) for c in ("a", "b"))
            found[room, factor] = fixture_presence(a, b, None, min_frames=3)
    assert "absent" not in found.values(), found
    assert all(v == "present" for (_, factor), v in found.items() if factor >= 0.4), found


def test_fixture_presence_dim_light_without_the_fixture() -> None:
    """A golf ball on the tee and no fixture, with half and a quarter of the light: "absent"."""
    images = core_set.scene("room-no-fixture").images
    for factor in (0.5, 0.25):
        a, b = ([(images[c] * factor).astype(np.uint8)] * 3 for c in ("a", "b"))  # type: ignore[index]
        assert fixture_presence(a, b, None, min_frames=3) == "absent"


def test_fixture_presence_geometric_tee_fallback_and_mixed_sizes_f6() -> None:
    """F6: geometric tee fallback without 'B1' and mixed frame size handling."""
    custom_dict = dict(DEFAULT_FIXTURE_DEFINITION)
    pos = DEFAULT_FIXTURE_DEFINITION["design_positions_m"]
    custom_dict["ball_names"] = ["B2_far", "B1_tee", "B3_far", "B4_far"]
    custom_dict["design_positions_m"] = {
        "B2_far": pos["B2"],
        "B1_tee": pos["B1"],
        "B3_far": pos["B3"],
        "B4_far": pos["B4"],
    }
    custom_dict["measured_positions_m"] = None
    custom_dict["measurement"] = None
    fdef_custom = FixtureDefinition.from_json(custom_dict)
    assert _non_tee_ball_names(fdef_custom) == ("B2_far", "B3_far", "B4_far")

    p = place(Arrangement(0.25, "toed"), 0.60)
    cc = synthetic_camera_calibration(p.rig)
    flashes_12 = FlashPattern(first_us=1_000_000, count=1, width_us=12).flashes()
    cal_c = render_calibration_frames(
        make_fixture(p.geometry, fdef_custom),
        p.rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=10,
    )[0]
    res_c = solve_fixture([cal_c.images["a"]], [cal_c.images["b"]], cc, fdef_custom)
    shot = ShotSpec(
        ball_speed_mps=45.0,
        vla_deg=15.0,
        hla_deg=0.0,
        launch_us=1_000_000.0,
        ball_fixture_m=tuple(float(v) for v in pos["B1"]),
    )
    fr_tee = render_frames(build_scene(shot, p.geometry), p.rig, flashes_12, seed=12)
    assert (
        fixture_presence(
            [fr_tee.images["a"]] * 10,
            [fr_tee.images["b"]] * 10,
            res_c,
            camera_calibration=cc,
            fixture_definition=fdef_custom,
        )
        == "absent"
    )

    small_lit = np.full((400, 640), 30, dtype=np.uint8)
    assert (
        fixture_presence(
            [small_lit] + [fr_tee.images["a"]] * 9,
            [fr_tee.images["b"]] * 10,
            res_c,
            camera_calibration=cc,
            fixture_definition=fdef_custom,
        )
        == "absent"
    )


def test_movement_check_background_and_plain() -> None:
    p = place(Arrangement(0.25, "toed"), 0.60)
    rig = p.rig
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    geom0 = p.geometry
    bg0 = make_background(geom0, BackgroundOptions())
    fix0 = make_fixture(geom0, fdef)
    ref_bg = render_calibration_frames(
        fix0, rig, first_us=1_000_000, frames=1, count=1, width_us=16, seed=10, extra=(bg0,)
    )[0]
    pat = FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes()
    shot = ShotSpec(ball_speed_mps=45.0, vla_deg=15.0, hla_deg=0.0, launch_us=1_000_000.0)

    # Stationary background -> "not_moved" (even with golf ball & tee on mat).
    shot_same = render_frames(build_scene(shot, geom0, extra=(bg0,)), rig, pat, seed=15)
    mv_same = check_movement(ref_bg.images, shot_same.images, session_calibration_id="sc-1")
    assert mv_same.status.movement == "not_moved"

    # 0.5 deg turn and 0.5 deg tilt with background -> "moved".
    for kind, deg in (("turn", 0.5), ("turn", 2.0), ("tilt", 0.5)):
        g_mv = moved_geometry(geom0, kind, deg)
        bg_mv = make_background(g_mv, BackgroundOptions())
        fr_mv = render_frames(build_scene(shot, g_mv, extra=(bg_mv,)), rig, pat, seed=25)
        mv = check_movement(ref_bg.images, fr_mv.images, session_calibration_id="sc-1")
        assert mv.status.movement == "moved", f"expected moved for {kind} {deg} deg"

    # Plain scene without background -> "not_known".
    ref_plain = render_calibration_frames(
        fix0, rig, first_us=1_000_000, frames=1, count=1, width_us=16, seed=30
    )[0]
    g_mv = moved_geometry(geom0, "turn", 1.0)
    fr_plain = render_frames(build_scene(shot, g_mv), rig, pat, seed=31)
    mv_plain = check_movement(ref_plain.images, fr_plain.images, session_calibration_id="sc-1")
    assert mv_plain.status.movement == "not_known"


def test_v3_t8_calibration_benchmark_passes_and_writes_report(tmp_path: Path) -> None:
    rows = run_calibration_benchmark(distances_m=(0.5, 0.7), camera_calibrations=("exact",))
    assert rows
    assert all(r.passed for r in rows), f"benchmark rows failed: {rows}"
    for r in rows:
        if r.case.startswith("fixture_exact"):
            # The directions and the positions are compared with the truth (issue #82).
            assert r.y_axis_err_deg is not None and r.y_axis_err_deg < 0.2
            assert r.position_err_mm is not None and r.position_err_mm < 5.0
            assert r.ball_position_err_max_mm is not None and r.ball_position_err_max_mm < 5.0
            assert r.aim_sigma_deg is not None and r.distance_sigma_mm is not None
    csv_path = write_calibration_report(rows, tmp_path / "bench_out")
    text = csv_path.read_text(encoding="utf-8")
    assert "fixture_exact_d0.5" in text
    assert "ball_position_err_max_mm" in text.splitlines()[0]
    assert "fixture_scale_0.5pct" in text
    assert "movement_turn_0.5deg_background" in text
