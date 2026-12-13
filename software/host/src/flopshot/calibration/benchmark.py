"""Synthetic calibration and movement benchmark (V3-T8, issue #82).

The rows of ``calibration.csv`` of the benchmark report (``flopshot-benchmark
--calibration-cases``; software/host/README.md gives the columns, vision-design.md section 12.5
the design):

- ``fixture_exact_d<d>``: the fixture solver with the exact camera calibration of the synthetic
  rig (no lens distortion), the images with the blur and the exposure of the camera study.
- ``fixture_charuco_d<d>``: the camera calibration error included (calibration-fixture-spec.md
  section 15, "The synthetic tests include these errors"): the rig of ``synth.camcal`` (a wide
  lens with distortion, camera B with a small pitch and roll), its camera calibration
  calculated by the ChArUco tool (``calibration.solve.calibrate_images``) from rendered board
  pictures, and the fixture images rendered with the true lens.
- ``fixture_scale_0.5pct``: a baseline 0.5 percent too long: the check must find it.
- ``movement_*``: the movement check finds a turn of 0.5 degrees with a background, and gives
  ``"not_known"`` without a background.

Each fixture row compares the directions and the positions with the truth: the aim (column 1
of ``R_unit_fixture``), the level (column 3), the +Y axis (column 2), the reference point
(``t_unit_fixture``) and each fixture ball in the unit frame, the distance and the scale. It
also gives the uncertainties that the solver reported.
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from flopshot.analysis.calibration import CameraCalibration
from flopshot.calibration.fixture_solver import FixtureSolveResult, solve_fixture
from flopshot.calibration.movement import check_movement
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.flash import FlashPattern
from flopshot.synth.flight import ShotSpec
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects import (
    BackgroundOptions,
    make_background,
    make_fixture,
    render_calibration_frames,
)
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition
from flopshot.synth.render import RenderSettings
from flopshot.synth.scene import Strobe
from flopshot.synth.sets.build import moved_geometry
from flopshot.synth.shot import build_scene, render_frames
from flopshot.synth.study.arrangement import Arrangement, place, place_rig
from flopshot.synth.study.optics import F_NUMBER_SELLER, psf_sigma_px
from flopshot.synth.study.rendered import blur_and_expose, strobe_position

#: The limits of issue #82 ("Complete when" of V3-T8, vision-plan.md section 5): aim and level
#: 0.2 degrees, distance 5 mm. The same limits apply to the +Y axis (a direction) and to the
#: positions (the reference point and each ball).
AIM_LIMIT_DEG = 0.2
LEVEL_LIMIT_DEG = 0.2
DISTANCE_LIMIT_MM = 5.0
POSITION_LIMIT_MM = 5.0
#: Without a scale error in the input, the scale that the solver finds must be below this.
SCALE_FREE_LIMIT_PCT = 0.3
#: The camera calibrations of the fixture rows.
CAMERA_CALIBRATIONS = ("exact", "charuco")
#: The board pictures of the ChArUco camera calibration (the poses and seeds of the tests of
#: the tool, tests/test_calibration_camera.py).
CHARUCO_POSES = 20
CHARUCO_POSE_SEED = 3
CHARUCO_PICTURE_SEED = 1


@dataclass(frozen=True, slots=True)
class CalibrationBenchmarkRow:
    """One synthetic benchmark case for V3-T8."""

    case: str
    kind: str  # "fixture" or "movement"
    passed: bool
    aim_err_deg: float | None = None
    level_err_deg: float | None = None
    distance_err_mm: float | None = None
    scale_err_pct: float | None = None
    movement_got: str | None = None
    movement_expected: str | None = None
    detail: str = ""
    #: ``"exact"`` or ``"charuco"`` (fixture rows).
    camera_calibration: str = ""
    #: The angle between the +Y axis of the fixture (column 2 of ``R_unit_fixture``) and the
    #: truth.
    y_axis_err_deg: float | None = None
    #: ``|t_unit_fixture - truth|``.
    position_err_mm: float | None = None
    #: The largest ``|p_unit - truth|`` of the fixture balls that the solver matched.
    ball_position_err_max_mm: float | None = None
    #: The uncertainties that the solver reported.
    aim_sigma_deg: float | None = None
    level_sigma_deg: float | None = None
    distance_sigma_mm: float | None = None
    scale_sigma_pct: float | None = None


def _angle_deg(a: np.ndarray, b: np.ndarray) -> float:
    return math.degrees(math.acos(float(np.clip(np.dot(a, b), -1.0, 1.0))))


def charuco_camera_calibration(
    rig: object,
    *,
    poses: int = CHARUCO_POSES,
    pose_seed: int = CHARUCO_POSE_SEED,
    picture_seed: int = CHARUCO_PICTURE_SEED,
) -> CameraCalibration:
    """The camera calibration that the ChArUco tool calculates from rendered board pictures of
    ``rig`` (the fast board renderer of ``synth.camcal``; no uncertainty calculation)."""
    from flopshot.calibration.board import DEFAULT_BOARD
    from flopshot.calibration.solve import calibrate_images
    from flopshot.synth.camcal import FastBoardRenderer, board_poses

    pictures = FastBoardRenderer(rig).pictures(  # type: ignore[arg-type]
        board_poses(poses, seed=pose_seed), seed=picture_seed
    )
    result = calibrate_images(pictures, DEFAULT_BOARD, jackknife=False)
    return result.camera_calibration()


def fixture_row(
    case: str,
    res: FixtureSolveResult,
    geometry: SessionGeometry,
    fdef: FixtureDefinition,
    camera_calibration: str,
) -> CalibrationBenchmarkRow:
    """The row of one fixture solve against the truth of ``geometry``."""
    sc = res.calibration
    r_true = geometry.R_unit_fixture
    aim_err = _angle_deg(sc.R_unit_fixture[:, 0], r_true[:, 0])
    lvl_err = _angle_deg(sc.R_unit_fixture[:, 2], r_true[:, 2])
    y_err = _angle_deg(sc.R_unit_fixture[:, 1], r_true[:, 1])
    dist_err_mm = abs(sc.distance_m - geometry.distance_m) * 1000.0
    pos_err_mm = float(np.linalg.norm(sc.t_unit_fixture - geometry.t_unit_fixture)) * 1000.0
    truth_pos = fdef.positions_m()
    ball_errs = [
        float(np.linalg.norm(b.p_unit_m - geometry.fixture_to_unit(truth_pos[b.name]))) * 1000.0
        for b in res.matched_balls
        if b.name in truth_pos
    ]
    ball_max = max(ball_errs) if ball_errs else None
    scale_err_pct = abs(sc.scale_error_ratio) * 100.0
    passed = (
        sc.status != "fail"
        and aim_err < AIM_LIMIT_DEG
        and lvl_err < LEVEL_LIMIT_DEG
        and y_err < AIM_LIMIT_DEG
        and dist_err_mm < DISTANCE_LIMIT_MM
        and pos_err_mm < POSITION_LIMIT_MM
        and ball_max is not None
        and ball_max < POSITION_LIMIT_MM
        and scale_err_pct <= SCALE_FREE_LIMIT_PCT
    )
    return CalibrationBenchmarkRow(
        case=case,
        kind="fixture",
        passed=passed,
        aim_err_deg=aim_err,
        level_err_deg=lvl_err,
        distance_err_mm=dist_err_mm,
        scale_err_pct=scale_err_pct,
        detail=f"status={sc.status} balls={len(res.matched_balls)}",
        camera_calibration=camera_calibration,
        y_axis_err_deg=y_err,
        position_err_mm=pos_err_mm,
        ball_position_err_max_mm=ball_max,
        aim_sigma_deg=sc.aim_sigma_deg,
        level_sigma_deg=sc.level_sigma_deg,
        distance_sigma_mm=res.distance_sigma_m * 1000.0,
        scale_sigma_pct=(
            None if sc.scale_error_ratio_sigma is None else sc.scale_error_ratio_sigma * 100.0
        ),
    )


def _exact_rows(
    distances_m: Sequence[float], fdef: FixtureDefinition
) -> list[CalibrationBenchmarkRow]:
    rows = []
    arr = Arrangement(0.25, "toed")
    for d in distances_m:
        p = place(arr, d)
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
        psf = psf_sigma_px(d, 0.60, F_NUMBER_SELLER)
        fa = blur_and_expose(cal.electrons["a"], psf, p, "a", 101)
        fb = blur_and_expose(cal.electrons["b"], psf, p, "b", 202)
        res = solve_fixture([fa], [fb], cam_cal, fdef)
        rows.append(fixture_row(f"fixture_exact_d{d:.1f}", res, p.geometry, fdef, "exact"))
    return rows


def charuco_rows(
    distances_m: Sequence[float],
    fdef: FixtureDefinition,
    *,
    frames: int = 1,
    camera_calibration: CameraCalibration | None = None,
) -> list[CalibrationBenchmarkRow]:
    """The fixture rows with the camera calibration of the ChArUco tool (module text).
    ``camera_calibration``: a calibration of the rig ``synth.camcal.calibration_rig()`` that
    the caller calculated before (``charuco_camera_calibration``); None: calculate it."""
    from flopshot.synth.camcal import calibration_rig

    rig = calibration_rig()
    cam_cal = camera_calibration or charuco_camera_calibration(rig)
    rows = []
    for d in distances_m:
        geometry = place_rig(rig, d)
        fixture = make_fixture(geometry, fdef)
        cal = render_calibration_frames(
            fixture, rig, first_us=1_000_000, frames=frames, count=1, width_us=16, seed=5
        )
        res = solve_fixture(
            [f.images["a"] for f in cal], [f.images["b"] for f in cal], cam_cal, fdef
        )
        rows.append(fixture_row(f"fixture_charuco_d{d:.1f}", res, geometry, fdef, "charuco"))
    return rows


def run_calibration_benchmark(
    *,
    distances_m: Sequence[float] = (0.5, 0.6, 0.7),
    camera_calibrations: Sequence[str] = CAMERA_CALIBRATIONS,
) -> list[CalibrationBenchmarkRow]:
    """Run synthetic V3-T8 calibration and movement cases against first targets.

    ``camera_calibrations``: the camera calibrations of the fixture rows (``"exact"``,
    ``"charuco"``; module text)."""
    unknown = set(camera_calibrations) - set(CAMERA_CALIBRATIONS)
    if unknown:
        raise ValueError(f"unknown camera calibration: {', '.join(sorted(unknown))}")
    rows: list[CalibrationBenchmarkRow] = []
    arr = Arrangement(0.25, "toed")
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)

    if "exact" in camera_calibrations:
        rows += _exact_rows(distances_m, fdef)
    if "charuco" in camera_calibrations:
        rows += charuco_rows(distances_m, fdef)

    # Scale check case (+0.5% baseline error on camera calibration at d=0.6).
    p = place(arr, 0.6)
    cam_cal = synthetic_camera_calibration(p.rig)
    cam_scaled = replace(cam_cal, t_unit_cam_b=cam_cal.t_unit_cam_b * 1.005)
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
    psf = psf_sigma_px(0.6, 0.60, F_NUMBER_SELLER)
    fa = blur_and_expose(cal.electrons["a"], psf, p, "a", 303)
    fb = blur_and_expose(cal.electrons["b"], psf, p, "b", 404)
    res_s = solve_fixture([fa], [fb], cam_scaled, fdef)
    sc_s = res_s.calibration
    rows.append(
        CalibrationBenchmarkRow(
            case="fixture_scale_0.5pct",
            kind="fixture",
            passed=(
                sc_s.status == "warning"
                and "scale_corrected" in sc_s.reasons
                and abs(sc_s.scale_error_ratio - 0.005) < 0.0025
            ),
            scale_err_pct=sc_s.scale_error_ratio * 100.0,
            detail=f"status={sc_s.status} reasons={','.join(sc_s.reasons)}",
            camera_calibration="exact, baseline +0.5 %",
            scale_sigma_pct=(
                None
                if sc_s.scale_error_ratio_sigma is None
                else sc_s.scale_error_ratio_sigma * 100.0
            ),
        )
    )

    # Movement checks: turned unit with background vs plain background.
    rig = p.rig
    geom0 = p.geometry
    bg0 = make_background(geom0, BackgroundOptions())
    fix0 = make_fixture(geom0, fdef)
    ref_cal = render_calibration_frames(
        fix0,
        rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=10,
        extra=(bg0,),
        settings=RenderSettings(),
    )[0]
    refs_bg = {"a": ref_cal.images["a"], "b": ref_cal.images["b"]}

    geom_turn = moved_geometry(geom0, "turn", 0.5)
    shot_obj = ShotSpec(ball_speed_mps=45.0, vla_deg=15.0, hla_deg=0.0, launch_us=1_000_000.0)
    bg_turn = make_background(geom_turn, BackgroundOptions())
    sc_turn = build_scene(shot_obj, geom_turn, extra=(bg_turn,))
    pat = FlashPattern(first_us=1_000_000, count=1, width_us=16)
    turn_fr = render_frames(sc_turn, rig, pat.flashes(), seed=20, settings=RenderSettings())
    mv_turn = check_movement(refs_bg, turn_fr.images, session_calibration_id="sc-bench")
    rows.append(
        CalibrationBenchmarkRow(
            case="movement_turn_0.5deg_background",
            kind="movement",
            passed=(mv_turn.status.movement == "moved"),
            movement_got=mv_turn.status.movement,
            movement_expected="moved",
            detail=f"shift={mv_turn.shift_px_by_cam}",
        )
    )

    ref_plain = render_calibration_frames(
        fix0,
        rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=11,
        settings=RenderSettings(),
    )[0]
    sc_plain = build_scene(shot_obj, geom_turn)
    plain_fr = render_frames(sc_plain, rig, pat.flashes(), seed=21, settings=RenderSettings())
    mv_plain = check_movement(ref_plain.images, plain_fr.images, session_calibration_id="sc-bench")
    rows.append(
        CalibrationBenchmarkRow(
            case="movement_turn_0.5deg_plain",
            kind="movement",
            passed=(mv_plain.status.movement == "not_known"),
            movement_got=mv_plain.status.movement,
            movement_expected="not_known",
        )
    )

    return rows


#: The columns of ``calibration.csv`` (software/host/README.md).
CALIBRATION_HEADER = (
    "case",
    "kind",
    "camera_calibration",
    "passed",
    "aim_err_deg",
    "level_err_deg",
    "y_axis_err_deg",
    "distance_err_mm",
    "position_err_mm",
    "ball_position_err_max_mm",
    "scale_err_pct",
    "aim_sigma_deg",
    "level_sigma_deg",
    "distance_sigma_mm",
    "scale_sigma_pct",
    "movement_got",
    "movement_expected",
    "detail",
)


def _num(v: float | None, decimals: int) -> str:
    return "" if v is None else f"{v:.{decimals}f}"


def calibration_cells(r: CalibrationBenchmarkRow) -> list[str]:
    """The cells of one row, in the order of ``CALIBRATION_HEADER``."""
    return [
        r.case,
        r.kind,
        r.camera_calibration,
        "yes" if r.passed else "no",
        _num(r.aim_err_deg, 4),
        _num(r.level_err_deg, 4),
        _num(r.y_axis_err_deg, 4),
        _num(r.distance_err_mm, 3),
        _num(r.position_err_mm, 3),
        _num(r.ball_position_err_max_mm, 3),
        _num(r.scale_err_pct, 4),
        _num(r.aim_sigma_deg, 4),
        _num(r.level_sigma_deg, 4),
        _num(r.distance_sigma_mm, 3),
        _num(r.scale_sigma_pct, 4),
        r.movement_got or "",
        r.movement_expected or "",
        r.detail,
    ]


def calibration_csv(rows: Sequence[CalibrationBenchmarkRow]) -> str:
    """Serialize V3-T8 calibration benchmark rows as CSV."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CALIBRATION_HEADER)
    for r in rows:
        w.writerow(calibration_cells(r))
    return buf.getvalue()


def calibration_lines(rows: Sequence[CalibrationBenchmarkRow]) -> list[str]:
    """One line for each row, for the output of the command."""
    out = []
    for r in rows:
        if r.kind == "fixture" and r.aim_err_deg is not None:
            text = (
                f"aim {r.aim_err_deg:.3f} deg, level {r.level_err_deg:.3f} deg, distance "
                f"{r.distance_err_mm:.2f} mm, position {r.position_err_mm:.2f} mm, scale "
                f"{r.scale_err_pct:.3f} %"
            )
        elif r.kind == "fixture":
            text = f"scale found {r.scale_err_pct:.3f} %"
        else:
            text = f"movement {r.movement_got} (expected {r.movement_expected})"
        out.append(f"calibration {r.case}: {text}: {'pass' if r.passed else 'fail'}")
    return out


def write_calibration_report(rows: Sequence[CalibrationBenchmarkRow], out_dir: Path) -> Path:
    """Write standalone ``calibration.csv`` under ``out_dir``."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "calibration.csv"
    path.write_text(calibration_csv(rows), encoding="utf-8")
    return path
