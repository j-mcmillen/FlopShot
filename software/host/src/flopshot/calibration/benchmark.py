"""Synthetic calibration and movement benchmark (V3-T8, issue #82)."""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from flopshot.calibration.fixture_solver import solve_fixture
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
from flopshot.synth.render import RenderSettings
from flopshot.synth.scene import Strobe
from flopshot.synth.sets.build import moved_geometry
from flopshot.synth.shot import build_scene, render_frames
from flopshot.synth.study.arrangement import Arrangement, place
from flopshot.synth.study.optics import F_NUMBER_SELLER, psf_sigma_px
from flopshot.synth.study.rendered import blur_and_expose, strobe_position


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


def _angle_deg(a: np.ndarray, b: np.ndarray) -> float:
    return math.degrees(math.acos(float(np.clip(np.dot(a, b), -1.0, 1.0))))


def run_calibration_benchmark(
    *,
    distances_m: Sequence[float] = (0.5, 0.6, 0.7),
) -> list[CalibrationBenchmarkRow]:
    """Run synthetic V3-T8 calibration and movement cases against first targets."""
    rows: list[CalibrationBenchmarkRow] = []
    arr = Arrangement(0.25, "toed")
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)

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
        sc = res.calibration
        aim_err = _angle_deg(sc.R_unit_fixture[:, 0], p.geometry.R_unit_fixture[:, 0])
        lvl_err = _angle_deg(sc.R_unit_fixture[:, 2], p.geometry.R_unit_fixture[:, 2])
        dist_err_mm = abs(sc.distance_m - p.geometry.distance_m) * 1000.0
        scale_err_pct = abs(sc.scale_error_ratio) * 100.0
        passed = (
            sc.status != "fail"
            and aim_err < 0.2
            and lvl_err < 0.2
            and dist_err_mm < 5.0
            and scale_err_pct <= 0.3
        )
        rows.append(
            CalibrationBenchmarkRow(
                case=f"fixture_d{d:.1f}",
                kind="fixture",
                passed=passed,
                aim_err_deg=aim_err,
                level_err_deg=lvl_err,
                distance_err_mm=dist_err_mm,
                scale_err_pct=scale_err_pct,
                detail=f"status={sc.status}",
            )
        )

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


def calibration_csv(rows: Sequence[CalibrationBenchmarkRow]) -> str:
    """Serialize V3-T8 calibration benchmark rows as CSV."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(
        [
            "case",
            "kind",
            "passed",
            "aim_err_deg",
            "level_err_deg",
            "distance_err_mm",
            "scale_err_pct",
            "movement_got",
            "movement_expected",
            "detail",
        ]
    )
    for r in rows:
        w.writerow(
            [
                r.case,
                r.kind,
                "yes" if r.passed else "no",
                "" if r.aim_err_deg is None else f"{r.aim_err_deg:.4f}",
                "" if r.level_err_deg is None else f"{r.level_err_deg:.4f}",
                "" if r.distance_err_mm is None else f"{r.distance_err_mm:.3f}",
                "" if r.scale_err_pct is None else f"{r.scale_err_pct:.4f}",
                r.movement_got or "",
                r.movement_expected or "",
                r.detail,
            ]
        )
    return buf.getvalue()


def write_calibration_report(rows: Sequence[CalibrationBenchmarkRow], out_dir: Path) -> Path:
    """Write standalone ``calibration.csv`` under ``out_dir``."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "calibration.csv"
    path.write_text(calibration_csv(rows), encoding="utf-8")
    return path
