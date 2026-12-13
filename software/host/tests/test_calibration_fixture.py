"""Tests for V3-T4 fixture solver, V3-T6 movement check, and V3-T8 synthetic benchmark."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from flopshot.calibration.benchmark import (
    run_calibration_benchmark,
    write_calibration_report,
)
from flopshot.calibration.fixture_solver import fixture_presence, solve_fixture
from flopshot.calibration.movement import check_movement
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.flash import FlashPattern
from flopshot.synth.flight import ShotSpec
from flopshot.synth.objects import (
    BackgroundOptions,
    make_background,
    make_fixture,
    render_calibration_frames,
)
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition
from flopshot.synth.scene import Strobe
from flopshot.synth.sets.build import moved_geometry
from flopshot.synth.shot import build_scene, render_frames
from flopshot.synth.study.arrangement import Arrangement, place
from flopshot.synth.study.optics import F_NUMBER_SELLER, psf_sigma_px
from flopshot.synth.study.rendered import blur_and_expose, strobe_position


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
