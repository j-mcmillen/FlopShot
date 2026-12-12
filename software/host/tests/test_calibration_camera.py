"""Tests of the camera calibration in the calibration store, the provider of the analysis, the
core and the calibration window (task V3-T1, issue #75, on top of the store of pull request
#202; software/docs/calibration.md section 10).

The store keeps the files of ``flopshot.calibration.result`` by their identifier; the values
for the analysis come from ``CalibrationResult.camera_calibration(rotations, sizes)``. These
tests replace the tests of the chessboard and circle grid tool of #202 (``camera.py``, removed).
No real camera; each test uses its own temporary calibration root.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from flopshot.analysis.calibration import SessionCalibration
from flopshot.analysis.pipeline import analyse_record, record_input
from flopshot.calibration import cli
from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.capture import PictureFolder, capture_info
from flopshot.calibration.result import (
    CalibrationFileError,
    CalibrationMismatch,
    Optics,
    Reason,
    read_calibration,
)
from flopshot.calibration.store import (
    ACTIVE_FILE,
    CAMERA_CAL_FORMAT,
    RealCalibrationProvider,
    get_active_calibration_result,
    get_active_camera_calibration,
    link_session_camera_calibration,
    list_camera_calibrations,
    load_calibration_result,
    load_camera_calibration,
    record_frames,
    save_camera_calibration,
    save_session_calibration,
    set_active_camera_calibration,
)
from flopshot.link.clock import format_utc_us
from flopshot.storage.model import (
    AppInfo,
    CameraDevice,
    CameraRecord,
    ClockInfo,
    ControllerInfo,
    FrameRecord,
    Labels,
    ShotRecord,
)
from flopshot.storage.reader import read_session
from flopshot.storage.session import Session
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import FastBoardRenderer, board_poses, calibration_rig, exact_result
from flopshot.synth.camera import stereo_rig
from flopshot.synth.geometry import place_unit

T0 = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)


def _exact(created: str = "2026-12-20T10:00:00.000000Z", rotation=None):
    return exact_result(
        synthetic_camera_calibration(stereo_rig(0.25), calibration_id="truth"),
        rotation=rotation,
        created_utc=created,
    )


def _shot(number: int, minutes: float, *, rotation: int | None = 0, width: int = 1280):
    """A shot record at ``T0 + minutes`` with one frame of each camera (``rotation`` None: the
    settings have no field ``rotation``)."""
    settings = {} if rotation is None else {"rotation": rotation}
    cams = {
        c: CameraRecord(
            "ok", CameraDevice(c, None, None), [FrameRecord(0, "ok", "png-gray8", width, 800)]
        )
        for c in ("a", "b")
    }
    return ShotRecord(
        number=number,
        session_id="s",
        created_utc=format_utc_us(int((T0 + timedelta(minutes=minutes)).timestamp() * 1e6)),
        app=AppInfo.current(),
        controller=ControllerInfo("0.4.0", 2, 1, 1),
        trigger="radar",
        clock=ClockInfo(0, 0, "2026-12-20T12:00:00.000000Z"),
        labels=Labels(),
        camera_settings={"a": dict(settings), "b": dict(settings)},
        cameras=cams,
    )


# ---------------------------------------------------------------------------- store


def test_the_store_keeps_each_calibration_by_its_identifier(tmp_path: Path) -> None:
    root = tmp_path / "cals"
    first, second = _exact(), _exact("2026-12-20T11:00:00.000000Z")
    assert first.calibration_id != second.calibration_id
    assert first.calibration_id.startswith("cam-") and len(first.calibration_id) == 20

    p1 = save_camera_calibration(first, root, active=True)
    assert p1 == root / f"{first.calibration_id}.json"
    raw = json.loads(p1.read_text(encoding="utf-8"))
    assert raw["format"] == CAMERA_CAL_FORMAT == "flopshot-camera-calibration"
    assert raw["rotation"] == {"a": 0, "b": 0} and raw["optics"]["state"] == "provisional"
    assert json.loads((root / ACTIVE_FILE).read_text()) == {"calibration_id": first.calibration_id}

    save_camera_calibration(second, root, active=False)
    assert get_active_calibration_result(root).calibration_id == first.calibration_id
    set_active_camera_calibration(second.calibration_id, root)
    assert get_active_calibration_result(root).calibration_id == second.calibration_id
    assert [r.calibration_id for r in list_camera_calibrations(root)] == [
        second.calibration_id,
        first.calibration_id,
    ]
    cal = load_camera_calibration(first.calibration_id, root)
    assert cal.calibration_id == first.calibration_id
    assert np.allclose(cal.t_unit_cam_b, stereo_rig(0.25).t_unit_cam_b)


def test_the_store_refuses_a_changed_file_a_wrong_name_and_a_refused_result(
    tmp_path: Path,
) -> None:
    root = tmp_path / "cals"
    res = _exact()
    path = save_camera_calibration(res, root)

    # A refused calibration is not kept, and the active one does not change.
    refused = dataclasses.replace(
        _exact("2026-12-20T11:00:00.000000Z"),
        status="refused",
        reasons=(Reason("refuse", "few_pictures", "camera A has 5 usable pictures"),),
    )
    with pytest.raises(CalibrationMismatch, match="5 usable pictures"):
        save_camera_calibration(refused, root)
    assert len(list(root.glob("cam-*.json"))) == 1

    # An identifier that is not of the form cam-<16 hex> is never a file name.
    for bad in ("cam-../../x", "cam-2026-12-20-1", "active"):
        with pytest.raises(CalibrationFileError):
            set_active_camera_calibration(bad, root)
    with pytest.raises(CalibrationFileError, match="not in the store"):
        set_active_camera_calibration("cam-0123456789abcdef", root)

    # A changed file is refused on read; the list leaves it out.
    data = json.loads(path.read_text(encoding="utf-8"))
    data["cameras"]["a"]["fx_px"] += 1.0
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(CalibrationFileError, match="changed"):
        load_calibration_result(res.calibration_id, root)
    with pytest.raises(CalibrationFileError):
        get_active_calibration_result(root)
    assert list_camera_calibrations(root) == []

    # A valid file under another name is refused.
    other = _exact("2026-12-20T12:00:00.000000Z")
    p_other = save_camera_calibration(other, root, active=False)
    p_other.rename(root / "cam-0123456789abcdef.json")
    with pytest.raises(CalibrationFileError, match="has the identifier"):
        load_calibration_result("cam-0123456789abcdef", root)


def test_the_store_gives_the_values_only_for_the_rotation_and_size_of_the_calibration(
    tmp_path: Path,
) -> None:
    root = tmp_path / "cals"
    res = _exact(rotation={"a": 180, "b": 180})
    save_camera_calibration(res, root)
    ok = get_active_camera_calibration(
        root, rotations={"a": 180, "b": 180}, sizes={"a": (1280, 800), "b": (1280, 800)}
    )
    assert ok is not None and ok.calibration_id == res.calibration_id
    with pytest.raises(CalibrationMismatch, match="rotation 180 degrees, the frames have the"):
        get_active_camera_calibration(root, rotations={"a": 0, "b": 180})
    with pytest.raises(CalibrationMismatch, match="1280 x 800 px, the frames are 640 x 400"):
        load_camera_calibration(res.calibration_id, root, sizes={"b": (640, 400)})


def test_the_rotation_and_size_of_a_record() -> None:
    assert record_frames(_shot(1, 0, rotation=180)) == (
        {"a": 180, "b": 180},
        {"a": (1280, 800), "b": (1280, 800)},
    )
    # A record without the field rotation has rotation 0 (shot-record-format.md 5.4).
    assert record_frames(_shot(1, 0, rotation=None))[0] == {"a": 0, "b": 0}
    empty = dataclasses.replace(_shot(1, 0), camera_settings={}, cameras={})
    assert record_frames(empty) == ({}, {})


# ---------------------------------------------------------------------------- provider


def _session_with_two_calibrations(tmp_path: Path, cal_id: str, t_unit_cam_b) -> Path:
    sess = Session.create(tmp_path / "sessions", "real-session")
    for k, (minutes, dist, along) in enumerate(((0, 0.60, 0.0), (10, 0.62, 0.02)), start=1):
        geom = place_unit(distance_m=dist, height_m=0.10, along_m=along)
        save_session_calibration(
            sess.folder,
            SessionCalibration(
                session_calibration_id=f"sc-2026-12-20-{k}",
                calibration_id=cal_id,
                fixture_id="fix-1",
                created_utc=T0 + timedelta(minutes=minutes),
                status="ok",
                R_unit_fixture=geom.R_unit_fixture,
                t_unit_fixture=geom.t_unit_fixture,
                t_unit_cam_b=t_unit_cam_b,
                distance_m=dist,
                aim_sigma_deg=0.04,
                level_sigma_deg=0.04,
                level_reference="mat",
                scale_error_ratio_sigma=0.0005,
            ),
        )
    link_session_camera_calibration(sess.folder, cal_id)
    sess.end()
    return sess.folder


def test_the_provider_gives_the_stored_calibration_and_the_session_calibration_by_time(
    tmp_path: Path,
) -> None:
    root = tmp_path / "cals"
    res = _exact()
    save_camera_calibration(res, root)
    folder = _session_with_two_calibrations(tmp_path, res.calibration_id, res.stereo.t_unit_cam_b)
    sdata = read_session(folder)
    prov = RealCalibrationProvider(root)
    rdir = tmp_path / "record"
    rdir.mkdir()
    first = prov.calibration(sdata, rdir, _shot(1, 2))
    second = prov.calibration(sdata, rdir, _shot(2, 12))
    assert first.camera_calibration.calibration_id == res.calibration_id
    assert first.session_calibration.session_calibration_id == "sc-2026-12-20-1"
    assert second.session_calibration.session_calibration_id == "sc-2026-12-20-2"

    bare = dataclasses.replace(_shot(2, 12), camera_settings={}, cameras={})
    result = analyse_record(record_input(sdata, rdir, bare, prov))
    assert result.calibration_id == res.calibration_id
    assert result.session_calibration_id == "sc-2026-12-20-2"


def test_the_provider_refuses_frames_of_another_rotation(tmp_path: Path) -> None:
    """The cameras of the owner are mounted with a rotation of 180 degrees: a calibration of
    upright frames must not be used for turned frames. The analysis of the record then stops
    with the message (it writes a failed result) and never uses the wrong lens data."""
    root = tmp_path / "cals"
    res = _exact()  # rotation 0
    save_camera_calibration(res, root)
    folder = _session_with_two_calibrations(tmp_path, res.calibration_id, res.stereo.t_unit_cam_b)
    sdata = read_session(folder)
    prov = RealCalibrationProvider(root)
    with pytest.raises(CalibrationMismatch, match="Do the calibration again with this rotation"):
        prov.calibration(sdata, tmp_path, _shot(1, 2, rotation=180))
    with pytest.raises(CalibrationMismatch, match="the frames are 640 x 800 px"):
        prov.calibration(sdata, tmp_path, _shot(1, 2, width=640))
    # A changed file stops the analysis too; a file that is not there gives no calibration.
    path = root / f"{res.calibration_id}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["optics"]["state"] = "final"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(CalibrationFileError):
        RealCalibrationProvider(root).calibration(sdata, tmp_path, _shot(1, 2))
    path.unlink()
    missing = RealCalibrationProvider(root).calibration(sdata, tmp_path, _shot(1, 2))
    assert missing.camera_calibration is None


# ---------------------------------------------------------------------------- core


def test_the_core_refuses_a_session_calibration_with_a_calibration_of_another_rotation(
    tmp_path: Path,
) -> None:
    import core_rig

    from flopshot.cameras.service import CameraEvent
    from flopshot.core import commands as cmd
    from flopshot.core.calibration import CalibrationManager
    from flopshot.synth.objects import (
        BackgroundOptions,
        make_background,
        make_fixture,
        render_calibration_frames,
    )
    from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition
    from flopshot.synth.study.arrangement import Arrangement, place

    p = place(Arrangement(0.25, "toed"), 0.60)
    res = exact_result(synthetic_camera_calibration(p.rig, calibration_id="truth"))  # rotation 0
    root = tmp_path / "cal_root"
    save_camera_calibration(res, root)
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    frames = render_calibration_frames(
        make_fixture(p.geometry, fdef),
        p.rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=10,
        extra=(make_background(p.geometry, BackgroundOptions()),),
    )[0]

    rig = core_rig.Rig(tmp_path / "rig")
    rig.ready()
    for c in ("a", "b"):
        # The camera service reports the settings of the layer (rotation 180) at the connect.
        settings = {**(rig.frames.settings(c) or {}), "rotation": 180}
        detail = {"device": {"name": c, "path": c, "serial": None}, "settings": settings}
        rig.core.handle(CameraEvent(c, "connected", 5, f"Camera {c} is connected.", detail))
    rig.run_jobs()
    manager = CalibrationManager(rig.core, calibration_root=root)
    rig.core.calibration = manager
    assert manager.camera_result.calibration_id == res.calibration_id
    assert manager.frame_rotations() == {"a": 180, "b": 180}

    rig.core.handle(
        cmd.RunSessionCalibration(
            level_reference="mat", frames_a=(frames.images["a"],), frames_b=(frames.images["b"],)
        )
    )
    rig.run_jobs()
    assert manager.session_calibration is None
    warnings = [m for m in rig.messages("warning") if "does not apply" in m]
    assert warnings and "rotation 0 degrees, the frames have the rotation 180" in warnings[0]
    assert not (rig.session.folder / "calibrations").exists()

    # The same frames with the rotation of the calibration: the solve runs.
    for c in ("a", "b"):
        rig.core._camera_settings[c] = {**(rig.core._camera_settings[c] or {}), "rotation": 0}
    rig.core.handle(
        cmd.RunSessionCalibration(
            level_reference="mat", frames_a=(frames.images["a"],), frames_b=(frames.images["b"],)
        )
    )
    rig.run_jobs()
    assert manager.session_calibration is not None
    assert manager.session_calibration.calibration_id == res.calibration_id
    rig.session.end()


# ---------------------------------------------------------------------------- command and window


@pytest.fixture(scope="module")
def rendered():
    """20 pairs of pictures of the fast board renderer (about 10 s)."""
    return FastBoardRenderer(calibration_rig()).pictures(board_poses(20, seed=3), seed=1)


def _write_pictures(folder: Path, pictures) -> Path:
    f = PictureFolder(folder, capture_info(DEFAULT_BOARD, {"a": 180, "b": 180}, Optics()))
    for name, images in pictures:
        f.write_picture(name, images, {c: 0 for c in images})
    return folder


def test_the_command_keeps_a_result_in_the_store(rendered, tmp_path: Path, capsys) -> None:
    root = tmp_path / "store"
    folder = _write_pictures(tmp_path / "pics", rendered)
    code = cli.main(
        ["solve", str(folder), "--no-uncertainty", "--store", "--store-root", str(root)]
    )
    out = capsys.readouterr().out
    assert code == 0, out
    # The result file in the folder (its name has the identifier after review U8 of #201).
    (result_file,) = sorted(folder.glob("camera_calibration*.json"))
    in_folder = read_calibration(result_file)
    active = get_active_calibration_result(root)
    assert active.calibration_id == in_folder.calibration_id
    assert active.rotation == {"a": 180, "b": 180}
    assert f"store: {root / (active.calibration_id + '.json')}" in out

    # A refused result: an exit status that is not 0 and not 1 (1 is an input error; the
    # value is that of calibration.md section 10), and the store does not change.
    few = _write_pictures(tmp_path / "few", rendered[:5])
    code = cli.main(["solve", str(few), "--no-uncertainty", "--store", "--store-root", str(root)])
    out = capsys.readouterr().out
    assert code not in (0, 1) and "The calibration store is not changed." in out
    assert [r.calibration_id for r in list_camera_calibrations(root)] == [active.calibration_id]


def test_the_window_calculates_in_a_worker_and_shows_the_result(rendered, tmp_path: Path) -> None:
    """The camera tab: a folder of pairs gives the result (numbers, optics state, identifier)
    without work in the GUI thread; a folder without the board gives the refusal reasons; a
    folder that does not exist gives a message. No exception goes out of a slot."""
    import cv2
    from ui_rig import UiRig

    from flopshot.ui.calibration_window import CalibrationWindow

    root = tmp_path / "store"
    rig = UiRig(tmp_path / "ui")
    win = CalibrationWindow(rig.proxy, calibration_root=root)
    try:
        assert "No camera calibration exists" in win.cam_active_label.text()
        win.uncertainty_check.setChecked(False)

        win.pair_dir_edit.setText(str(_write_pictures(tmp_path / "pics", rendered)))
        win.run_camera_calibration_from_dir()
        assert not win.run_cam_btn.isEnabled()  # the job runs in the worker
        assert win.jobs.wait_idle(120.0)
        active = get_active_calibration_result(root)
        assert active is not None and active.optics.state == "provisional"
        assert win.run_cam_btn.isEnabled()
        assert f"WARNING: {active.calibration_id} (optics provisional)" in (
            win.cam_result_label.text()
        )
        report = win.cam_report.toPlainText()
        assert "camera B: baseline" in report and "error RMS" in report
        assert "Provisional" in win.cam_active_label.text()
        assert win.cam_list.count() == 1 and "[ACTIVE]" in win.cam_list.item(0).text()

        # 4 pairs without a board (the case of review F8 of #202): refused, with the reasons.
        blank = tmp_path / "blank"
        blank.mkdir()
        grey = np.full((400, 640), 90, np.uint8)
        for k in range(4):
            for c in ("a", "b"):
                cv2.imwrite(str(blank / f"pair_{k:04d}_{c}.png"), grey)
        win.pair_dir_edit.setText(str(blank))
        win.run_camera_calibration_from_dir()
        assert win.jobs.wait_idle(60.0)
        assert win.cam_result_label.text().startswith("REFUSED")
        assert "REFUSED:" in win.cam_report.toPlainText()
        assert get_active_calibration_result(root).calibration_id == active.calibration_id

        # A final calibration needs the filters and the locked focus; a folder must exist.
        win.optics_combo.setCurrentIndex(1)
        win.run_camera_calibration_from_dir()
        assert "needs the IR filters" in win.cam_result_label.text()
        win.pair_dir_edit.setText(str(tmp_path / "missing"))
        win.run_camera_calibration_from_dir()
        assert "Folder not found" in win.cam_result_label.text()

        # A bad board file: the job error is a message, not an exception.
        win.optics_combo.setCurrentIndex(0)
        win.pair_dir_edit.setText(str(blank))
        bad_board = tmp_path / "board.json"
        bad_board.write_text("{}", encoding="utf-8")
        win.board_edit.setText(str(bad_board))
        win.run_camera_calibration_from_dir()
        assert win.jobs.wait_idle(60.0)
        assert win.cam_result_label.text().startswith("The calculation stopped:")
        assert win.run_cam_btn.isEnabled()
    finally:
        win.jobs.close()
        win.close()
        rig.close()
