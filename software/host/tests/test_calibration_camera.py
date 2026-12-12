"""Tests for V3-T1 camera calibration tool, CLI, and V3-T2 store + RealCalibrationProvider."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import cv2
import numpy as np

from flopshot.analysis.calibration import SessionCalibration
from flopshot.analysis.pipeline import analyse_record, record_input
from flopshot.calibration.camera import (
    ChessboardTarget,
    CircleGridTarget,
    calibrate_stereo_cameras,
)
from flopshot.calibration.cli import main as cal_cli_main
from flopshot.calibration.store import (
    CAMERA_CAL_FORMAT,
    RealCalibrationProvider,
    allocate_calibration_id,
    get_active_camera_calibration,
    link_session_camera_calibration,
    list_camera_calibrations,
    load_camera_calibration,
    save_camera_calibration,
    save_session_calibration,
    set_active_camera_calibration,
)
from flopshot.link.clock import format_utc_us
from flopshot.storage.model import AppInfo, ClockInfo, ControllerInfo, Labels, ShotRecord
from flopshot.storage.reader import read_session
from flopshot.storage.session import Session
from flopshot.synth.camera import stereo_rig
from flopshot.synth.flash import Flash
from flopshot.synth.geometry import place_unit
from flopshot.synth.objects.target import (
    Chessboard,
    CircleGrid,
    make_target,
    render_target_frame,
    target_pose,
)
from flopshot.synth.render import RenderSettings
from flopshot.synth.scene import Strobe
from flopshot.synth.study.arrangement import Arrangement, place


def _target_pairs(
    layout: Chessboard | CircleGrid, rig=None, *, count: int = 8
) -> list[tuple[np.ndarray, np.ndarray]]:
    use_rig = rig or place(Arrangement(0.25, "toed"), 0.60).rig
    poses = [
        (0.55, (0.00, 0.00), 0.0, 0.0, 0.0),
        (0.58, (-0.04, 0.02), 12.0, -8.0, 4.0),
        (0.62, (0.05, -0.02), -10.0, 14.0, -5.0),
        (0.66, (0.02, 0.03), 16.0, 10.0, 8.0),
        (0.54, (-0.05, -0.03), -14.0, -12.0, -6.0),
        (0.68, (-0.03, 0.04), 8.0, -15.0, 12.0),
        (0.60, (0.04, 0.01), -12.0, 10.0, -10.0),
        (0.64, (0.00, -0.04), 18.0, 4.0, 2.0),
    ][:count]
    flashes = (Flash(frame=0, flash=0, start_us=1_000_000, t_us=1_000_000, width_us=25),)
    strobe = Strobe(position_unit_m=np.array([0.05, -0.05, 0.0]), e_per_us_at_ref=1400.0)
    out: list[tuple[np.ndarray, np.ndarray]] = []
    for k, (dist, off, tx, ty, roll) in enumerate(poses):
        r, t = target_pose(
            dist, offset_m=off, tilt_x_deg=tx, tilt_y_deg=ty, roll_deg=roll, layout=layout
        )
        target = make_target(layout, r, t)
        tf = render_target_frame(
            target, use_rig, flashes, seed=500 + k, strobe=strobe, settings=RenderSettings()
        )
        out.append((tf.images["a"], tf.images["b"]))
    return out


def test_camera_calibration_chessboard_and_circle_grid(tmp_path: Path) -> None:
    rig = place(Arrangement(0.25, "toed"), 0.60).rig
    chess_pairs = _target_pairs(Chessboard(cols=9, rows=6, square_m=0.025), rig, count=8)
    res = calibrate_stereo_cameras(
        chess_pairs,
        ChessboardTarget(cols=8, rows=5, square_m=0.025),
        calibration_id="cam-2026-12-20-1",
    )
    assert res.quality_ok
    assert res.pairs_used == 8
    assert res.calibration.rms_px["a"] < 0.5
    assert res.calibration.rms_px["b"] < 0.5
    assert res.epipolar_rms_px < 0.5
    assert abs(res.baseline_m - 0.25) < 0.002

    # Circle grid calibration on the same rig.
    circle_pairs = _target_pairs(
        CircleGrid(cols=7, rows=5, spacing_m=0.030, radius_m=0.008), rig, count=7
    )
    res_cg = calibrate_stereo_cameras(
        circle_pairs,
        CircleGridTarget(cols=7, rows=5, spacing_m=0.030, asymmetric=False),
        calibration_id="cam-2026-12-20-2",
    )
    assert res_cg.quality_ok
    assert res_cg.pairs_used == 7
    assert abs(res_cg.baseline_m - 0.25) < 0.003

    # CLI writes active calibration JSON and refuses insufficient quality without --force.
    pair_dir = tmp_path / "pairs"
    pair_dir.mkdir()
    for idx, (im_a, im_b) in enumerate(chess_pairs):
        cv2.imwrite(str(pair_dir / f"cam_a_{idx}.png"), im_a)
        cv2.imwrite(str(pair_dir / f"cam_b_{idx}.png"), im_b)
    out_dir = tmp_path / "cals"
    rc = cal_cli_main(["-i", str(pair_dir), "--out-dir", str(out_dir), "--id", "cam-cli-1"])
    assert rc == 0
    loaded = get_active_camera_calibration(out_dir)
    assert loaded is not None
    assert loaded.calibration_id == "cam-cli-1"

    few_dir = tmp_path / "few_pairs"
    few_dir.mkdir()
    for idx, (im_a, im_b) in enumerate(chess_pairs[:3]):
        cv2.imwrite(str(few_dir / f"cam_a_{idx}.png"), im_a)
        cv2.imwrite(str(few_dir / f"cam_b_{idx}.png"), im_b)
    assert cal_cli_main(["-i", str(few_dir), "--out-dir", str(out_dir)]) != 0


def test_store_and_real_calibration_provider(tmp_path: Path) -> None:
    cal_root = tmp_path / "cals"
    rig = stereo_rig(0.25)
    from flopshot.synth.calibration import synthetic_camera_calibration

    cam1 = synthetic_camera_calibration(rig, calibration_id=allocate_calibration_id(cal_root))
    assert cam1.calibration_id.startswith("cam-")
    p1 = save_camera_calibration(cam1, cal_root, active=True, created_utc="2026-12-20T10:00:00Z")
    raw = json.loads(p1.read_text(encoding="utf-8"))
    assert raw["format"] == CAMERA_CAL_FORMAT

    cam2 = synthetic_camera_calibration(rig, calibration_id=allocate_calibration_id(cal_root))
    assert cam2.calibration_id != cam1.calibration_id
    save_camera_calibration(cam2, cal_root, active=False, created_utc="2026-12-20T11:00:00Z")
    assert get_active_camera_calibration(cal_root).calibration_id == cam1.calibration_id
    set_active_camera_calibration(cam2.calibration_id, cal_root)
    assert get_active_camera_calibration(cal_root).calibration_id == cam2.calibration_id
    assert len(list_camera_calibrations(cal_root)) == 2
    assert (
        load_camera_calibration(cam1.calibration_id, cal_root).calibration_id == cam1.calibration_id
    )

    # Session linking & time-ordered RealCalibrationProvider.
    data_root = tmp_path / "sessions"
    sess = Session.create(data_root, "real-session")
    t0 = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
    geom1 = place_unit(distance_m=0.60, height_m=0.10, along_m=0.0)
    geom2 = place_unit(distance_m=0.62, height_m=0.10, along_m=0.02)
    sc1 = SessionCalibration(
        session_calibration_id="sc-2026-12-20-1",
        calibration_id=cam2.calibration_id,
        fixture_id="fix-1",
        created_utc=t0,
        status="ok",
        R_unit_fixture=geom1.R_unit_fixture,
        t_unit_fixture=geom1.t_unit_fixture,
        t_unit_cam_b=cam2.t_unit_cam_b,
        distance_m=0.60,
        aim_sigma_deg=0.04,
        level_sigma_deg=0.04,
        level_reference="mat",
        scale_error_ratio_sigma=0.0005,
    )
    sc2 = SessionCalibration(
        session_calibration_id="sc-2026-12-20-2",
        calibration_id=cam2.calibration_id,
        fixture_id="fix-1",
        created_utc=t0 + timedelta(minutes=10),
        status="ok",
        R_unit_fixture=geom2.R_unit_fixture,
        t_unit_fixture=geom2.t_unit_fixture,
        t_unit_cam_b=cam2.t_unit_cam_b,
        distance_m=0.62,
        aim_sigma_deg=0.04,
        level_sigma_deg=0.04,
        level_reference="spirit_level_adjusted",
        scale_error_ratio_sigma=0.0005,
    )
    save_session_calibration(sess.folder, sc1)
    save_session_calibration(sess.folder, sc2)
    link_session_camera_calibration(sess.folder, cam2.calibration_id)
    sess.end()

    sdata = read_session(sess.folder)
    prov = RealCalibrationProvider(cal_root)
    shot1_rec = ShotRecord(
        number=1,
        session_id=sess.session_id,
        created_utc=format_utc_us(int((t0 + timedelta(minutes=2)).timestamp() * 1_000_000)),
        app=AppInfo.current(),
        controller=ControllerInfo("0.4.0", 2, 1, 1),
        trigger="radar",
        clock=ClockInfo(0, 0, "2026-12-20T12:02:00.000000Z"),
        labels=Labels(),
    )
    shot2_rec = ShotRecord(
        number=2,
        session_id=sess.session_id,
        created_utc=format_utc_us(int((t0 + timedelta(minutes=12)).timestamp() * 1_000_000)),
        app=AppInfo.current(),
        controller=ControllerInfo("0.4.0", 2, 1, 1),
        trigger="radar",
        clock=ClockInfo(0, 0, "2026-12-20T12:12:00.000000Z"),
        labels=Labels(),
    )
    rdir1 = tmp_path / "dummy1"
    rdir1.mkdir()
    cal_in_1 = prov.calibration(sdata, rdir1, shot1_rec)
    cal_in_2 = prov.calibration(sdata, rdir1, shot2_rec)
    assert cal_in_1.camera_calibration is not None
    assert cal_in_1.session_calibration is not None
    assert cal_in_1.session_calibration.session_calibration_id == sc1.session_calibration_id
    assert cal_in_2.session_calibration is not None
    assert cal_in_2.session_calibration.session_calibration_id == sc2.session_calibration_id

    # Analysis consumes RealCalibrationProvider without error.
    inp = record_input(sdata, rdir1, shot2_rec, prov)
    res = analyse_record(inp)
    assert res.calibration_id in (cam2.calibration_id, None)
    assert res.session_calibration_id == sc2.session_calibration_id
    assert not math.isnan(res.pointing_sigma_deg or 0.0)
