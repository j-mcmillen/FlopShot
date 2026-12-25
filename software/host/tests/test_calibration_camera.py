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
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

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
    check_camera_id,
    get_active_calibration_result,
    get_active_camera_calibration,
    link_session_camera_calibration,
    list_camera_calibrations,
    load_calibration_result,
    load_camera_calibration,
    record_frames,
    save_camera_calibration,
    save_session_calibration,
    scan_camera_calibrations,
    set_active_camera_calibration,
    update_session_calibration_info,
)
from flopshot.cameras.identity import CameraIdentity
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


class FakeStore:
    """The part of the preference store (``QSettings``) that the rotation needs: the stored
    rotation of each camera. The tests never read the real settings file of the app."""

    def __init__(self, rotations: dict[str, str]) -> None:
        self.values = {f"cameras/{c}/rotation": v for c, v in rotations.items()}

    def value(self, key: str, defaultValue: object = None) -> object:  # noqa: N803 (Qt name)
        return self.values.get(key, defaultValue)


def _exact(created: str = "2026-12-20T10:00:00.000000Z", rotation=None, devices=None):
    return exact_result(
        synthetic_camera_calibration(stereo_rig(0.25), calibration_id="truth"),
        rotation=rotation,
        created_utc=created,
        devices=devices,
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


@pytest.fixture
def home_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The calibration store of the core of ``core_rig.Rig(tmp_path / "rig")``: the folder
    ``calibrations`` of its temporary data root (review F9 of #202). The store of the user
    home is blocked: no test reads or writes the real store."""
    from flopshot.calibration import store

    def blocked() -> Path:
        raise AssertionError("a test must not use the store of the user home")

    monkeypatch.setattr(store, "default_calibration_root", blocked)
    return store.calibration_root_for(tmp_path / "rig")


def test_the_core_refuses_a_session_calibration_with_a_calibration_of_another_rotation(
    tmp_path: Path, home_store: Path
) -> None:
    import core_rig

    from flopshot.cameras.service import CameraEvent
    from flopshot.core import commands as cmd
    from flopshot.core.calibration import CalibrationManager
    from flopshot.synth.arrangement import Arrangement, place
    from flopshot.synth.objects import (
        BackgroundOptions,
        make_background,
        make_fixture,
        render_calibration_frames,
    )
    from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition

    p = place(Arrangement(0.25, "toed"), 0.60)
    res = exact_result(synthetic_camera_calibration(p.rig, calibration_id="truth"))  # rotation 0
    root = tmp_path / "cal_root"
    save_camera_calibration(res, root)
    # The example of the spec as the fixture file of the test store (test data only).
    (root / "fixture.json").write_text(json.dumps(DEFAULT_FIXTURE_DEFINITION), encoding="utf-8")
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
    # The stored rotation of the cameras (a fake of the preference store, never the real file).
    win = CalibrationWindow(
        rig.proxy, calibration_root=root, store=FakeStore({"a": "180", "b": "180"})
    )
    try:
        assert "No camera calibration exists" in win.cam_active_label.text()
        win.uncertainty_check.setChecked(False)

        win.pair_dir_edit.setText(str(_write_pictures(tmp_path / "pics", rendered)))
        # capture.json of the folder gives the rotation: no confirmation is necessary.
        assert win.rotations() == {"a": 180, "b": 180}
        assert not win.rotation_needs_confirmation()
        assert win.rotation_source_label.text() == "From capture.json of the folder."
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
        # The result file in the folder has the identifier in its name (review U8).
        assert (tmp_path / "pics" / f"camera_calibration_{active.calibration_id}.json").is_file()

        # 4 pairs without a board (the case of review F8 of #202): refused, with the reasons.
        blank = tmp_path / "blank"
        blank.mkdir()
        grey = np.full((400, 640), 90, np.uint8)
        for k in range(4):
            for c in ("a", "b"):
                cv2.imwrite(str(blank / f"pair_{k:04d}_{c}.png"), grey)
        win.pair_dir_edit.setText(str(blank))
        # Review I6: no capture.json, so the stored rotation of the cameras, and the user must
        # confirm it: never a silent calculation at 0.
        assert win.rotations() == {"a": 180, "b": 180}
        assert win.rotation_needs_confirmation()
        assert "no rotation information" in win.rotation_source_label.text()
        win.run_camera_calibration_from_dir()
        assert win.cam_result_label.text().startswith("Check the rotation of each camera")
        assert not win.jobs.busy()
        win.rotation_confirm_check.setChecked(True)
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
        win.rotation_confirm_check.setChecked(True)
        win.run_camera_calibration_from_dir()
        assert win.jobs.wait_idle(60.0)
        assert win.cam_result_label.text().startswith("The calculation stopped:")
        assert win.run_cam_btn.isEnabled()
    finally:
        win.jobs.close()
        win.close()
        rig.close()


# ---------------------------------------------------------------------------- review of #201


def test_the_identifier_check_refuses_paths_line_ends_upper_case_and_wrong_lengths(
    tmp_path: Path,
) -> None:
    """Review I5: one check for identifiers (``fullmatch``); the store reads only identifiers."""
    assert check_camera_id("cam-0123456789abcdef") == "cam-0123456789abcdef"
    outside = tmp_path / "outside" / "cam-0123456789abcdef.json"
    for bad in (
        "cam-0123456789abcdef\n",
        "cam-0123456789ABCDEF",
        "cam-0123456789abcde",
        "cam-0123456789abcdef0",
        "../cam-0123456789abcdef",
        str(outside),
        outside,
        None,
        12,
    ):
        with pytest.raises(CalibrationFileError, match="not the identifier"):
            check_camera_id(bad)
        with pytest.raises(CalibrationFileError):
            load_calibration_result(bad, tmp_path / "cals")  # type: ignore[arg-type]

    # An active.json that names an absolute path outside the store is refused: the valid
    # file at that path is not read.
    root = tmp_path / "cals"
    res = _exact()
    save_camera_calibration(res, root)
    outside.parent.mkdir(parents=True)
    outside.write_bytes((root / f"{res.calibration_id}.json").read_bytes())
    for value in (str(outside), res.calibration_id + "\n", res.calibration_id.upper()):
        (root / ACTIVE_FILE).write_text(json.dumps({"calibration_id": value}), encoding="utf-8")
        with pytest.raises(CalibrationFileError, match="active.json of the store is not valid"):
            get_active_calibration_result(root)


def test_the_provider_refuses_an_identifier_of_session_json_that_is_not_valid(
    tmp_path: Path,
) -> None:
    """Review I5: the identifier of session.json goes through the same check: the analysis of
    the record stops with the message; it never reads a file outside the store."""
    root = tmp_path / "cals"
    res = _exact()
    save_camera_calibration(res, root)
    sess = Session.create(tmp_path / "sessions", "real-session")
    update_session_calibration_info(sess, str(root / f"{res.calibration_id}.json"))
    sess.end()
    sdata = read_session(sess.folder)
    with pytest.raises(CalibrationFileError, match="not the identifier"):
        RealCalibrationProvider(root).calibration(sdata, tmp_path, _shot(1, 2))


def test_the_store_names_a_changed_newest_file_that_it_does_not_use(tmp_path: Path) -> None:
    """Review I7: without active.json the newest valid calibration (by created_utc in the
    file) is active; a changed newest file is not used, and the caller gets a text for it."""
    root = tmp_path / "cals"
    old, new = _exact(), _exact("2026-12-20T11:00:00.000000Z")
    save_camera_calibration(old, root, active=False)
    p_new = save_camera_calibration(new, root, active=False)
    assert get_active_calibration_result(root).calibration_id == new.calibration_id
    data = json.loads(p_new.read_text(encoding="utf-8"))
    data["optics"]["note"] = "changed by hand"
    p_new.write_text(json.dumps(data), encoding="utf-8")
    skipped: list[str] = []
    assert get_active_calibration_result(root, skipped=skipped).calibration_id == (
        old.calibration_id
    )
    assert len(skipped) == 1 and p_new.name in skipped[0] and "changed" in skipped[0]
    assert scan_camera_calibrations(root)[1] == skipped


def _connect(rig, camera: str, settings: dict | None) -> None:
    """The connect event of the camera service with these settings (None: no settings)."""
    from flopshot.cameras.service import CameraEvent

    detail = {"device": {"name": camera, "path": camera, "serial": None}, "settings": settings}
    rig.core.handle(CameraEvent(camera, "connected", 5, f"Camera {camera} is connected.", detail))


def _session_json(rig) -> dict:
    rig.writer.flush()
    return json.loads((rig.session.folder / "session.json").read_text(encoding="utf-8"))


def test_the_core_checks_the_rotation_at_the_connect_and_links_only_a_calibration_that_applies(
    tmp_path: Path, home_store: Path
) -> None:
    """Review I1 and I8: the rotation of the active calibration is compared with the rotation
    that each camera reports at the connect. A mismatch gives the warning with the text of
    the analysis, the status event shows it, and session.json is not linked. A camera without
    settings counts as rotation 0."""
    import core_rig

    from flopshot.core import outputs as out

    save_camera_calibration(_exact(rotation={"a": 180, "b": 180}), home_store)
    rig = core_rig.Rig(tmp_path / "rig")
    manager = rig.core.calibration
    assert manager.camera_result is not None and manager.camera_problem is None
    assert "calibration_id" not in _session_json(rig)  # no camera reported yet

    _connect(rig, "a", None)  # no settings: rotation 0, the calibration has 180
    warnings = [m for m in rig.messages("warning") if "does not apply" in m]
    assert len(warnings) == 1
    assert (
        "the calibration was made with the rotation 180 degrees, the frames have the "
        in (warnings[0])
    )
    assert "the session is not linked to it" in warnings[0]
    assert manager.camera_calibration is None
    event = rig.of(out.CalibrationStatusEvent)[-1]
    assert "does not apply" in event.camera_problem and event.camera_optics == "provisional"
    assert "calibration_id" not in _session_json(rig)

    # The same settings again: no second warning.
    rig.core._write_session_cameras()
    assert len([m for m in rig.messages("warning") if "does not apply" in m]) == 1


def test_the_core_links_the_calibration_when_the_rotation_agrees(
    tmp_path: Path, home_store: Path
) -> None:
    import core_rig

    devices = {c: CameraIdentity("usb-path", c) for c in ("a", "b")}  # those of _connect
    res = _exact(rotation={"a": 180, "b": 180}, devices=devices)
    save_camera_calibration(res, home_store)
    rig = core_rig.Rig(tmp_path / "rig")
    _connect(rig, "a", {**(rig.frames.settings("a") or {}), "rotation": 180})
    assert rig.core.calibration.camera_calibration.calibration_id == res.calibration_id
    assert _session_json(rig)["calibration_id"] == res.calibration_id
    assert not [m for m in rig.messages("warning") if "calibration" in m.lower()]

    # Camera B connects later with another rotation: the warning says that the link stays
    # and what the live analysis and flopshot-analyse do with the records of the other
    # rotation (issue #411).
    _connect(rig, "b", {**(rig.frames.settings("b") or {}), "rotation": 0})
    (warning,) = [m for m in rig.messages("warning") if "does not apply" in m]
    assert "camera B" in warning and "the link stays" in warning
    assert "live analysis uses the nominal calibration" in warning
    assert "flopshot-analyse gives a failed result" in warning


def test_the_core_gives_the_reason_when_the_active_calibration_cannot_be_read(
    tmp_path: Path, home_store: Path
) -> None:
    """Review I2: an active calibration that cannot be read is not "No camera calibration
    stored": the start warning and the status event keep the reason."""
    import core_rig

    from flopshot.core import outputs as out

    res = _exact()
    path = save_camera_calibration(res, home_store)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["cameras"]["a"]["fx_px"] += 1.0
    path.write_text(json.dumps(data), encoding="utf-8")

    rig = core_rig.Rig(tmp_path / "rig")
    manager = rig.core.calibration
    manager.warn_at_start()
    manager.publish()
    warnings = rig.messages("warning")
    assert any(m.startswith("The active camera calibration cannot be read: ") for m in warnings)
    assert any("changed" in m for m in warnings)
    assert not any("No camera calibration stored" in m for m in warnings)
    assert "cannot be read" in rig.of(out.CalibrationStatusEvent)[-1].camera_problem

    # The session calibration gives the same reason.
    from flopshot.core import commands as cmd

    rig.core.handle(cmd.RunSessionCalibration(level_reference="mat"))
    assert rig.messages("warning")[-1].startswith("The active camera calibration cannot be read")


def test_a_rotation_mismatch_does_not_lock_the_ball_gate(tmp_path: Path, home_store: Path) -> None:
    """Review I3: the rotation check runs before the ball gate is locked."""
    import core_rig

    from flopshot.core import commands as cmd

    save_camera_calibration(_exact(), home_store)  # rotation 0
    rig = core_rig.Rig(tmp_path / "rig")
    rig.ready()
    for c in ("a", "b"):
        _connect(rig, c, {**(rig.frames.settings(c) or {}), "rotation": 180})
    rig.run_jobs()
    before = rig.core.tee_may_open()
    sent_before = list(rig.link.commands)
    rig.core.handle(cmd.RunSessionCalibration(level_reference="mat"))
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False
    assert rig.core.tee_may_open() == before
    assert rig.link.commands == sent_before
    assert rig.messages("warning")[-1].startswith("Session calibration not started.")


def test_the_reload_from_the_window_checks_the_rotation(tmp_path: Path, home_store: Path) -> None:
    """Review I1: a calibration that becomes active in the window (ReloadCameraCalibration)
    is checked against the cameras before the session is linked to it."""
    import core_rig

    from flopshot.core import commands as cmd

    upright = _exact()
    turned = _exact("2026-12-20T11:00:00.000000Z", rotation={"a": 180, "b": 180})
    save_camera_calibration(upright, home_store)
    rig = core_rig.Rig(tmp_path / "rig")
    for c in ("a", "b"):
        _connect(rig, c, {**(rig.frames.settings(c) or {}), "rotation": 0})
    assert _session_json(rig)["calibration_id"] == upright.calibration_id

    save_camera_calibration(turned, home_store)  # active now, as the window does
    rig.core.handle(cmd.ReloadCameraCalibration(turned.calibration_id))
    assert "does not apply" in rig.messages("warning")[-1]
    assert _session_json(rig)["calibration_id"] == upright.calibration_id
    assert rig.core.calibration.camera_calibration is None


def test_the_badge_shows_the_optics_state_and_a_problem() -> None:
    """Review I4: a provisional camera calibration is used, and the badge says so."""
    from flopshot.core.outputs import CalibrationStatusEvent
    from flopshot.ui.status import calibration_text

    base = {
        "t_ns": 1,
        "camera_calibration_id": "cam-0123456789abcdef",
        "session_cal_active": False,
        "session_calibration_id": "sc-1",
        "status": "ok",
        "distance_m": 0.60,
    }
    text, _, tip = calibration_text(CalibrationStatusEvent(**base, camera_optics="provisional"))
    assert text == "Cal ok 0.60 m (provisional)" and "analysis uses it" in tip
    assert calibration_text(CalibrationStatusEvent(**base, camera_optics="final"))[0] == (
        "Cal ok 0.60 m"
    )
    no_sc = {**base, "session_calibration_id": None, "camera_optics": "provisional"}
    assert calibration_text(CalibrationStatusEvent(**no_sc))[0] == "No sess cal (provisional)"
    text, _, tip = calibration_text(
        CalibrationStatusEvent(**base, camera_problem="The camera calibration x does not apply")
    )
    assert text == "Cam cal problem" and "does not apply" in tip


def test_a_second_window_does_not_start_a_second_calculation(rendered, tmp_path: Path) -> None:
    """Review I6: one camera calculation at a time in the app. A window that is closed during
    its calculation is shown again by open_calibration."""
    from ui_rig import UiRig

    from flopshot.ui import calibration_window as cw

    root = tmp_path / "store"
    folder = _write_pictures(tmp_path / "pics", rendered[:8])
    rig = UiRig(tmp_path / "ui")
    first = cw.CalibrationWindow(rig.proxy, calibration_root=root, store=FakeStore({}))
    second = cw.CalibrationWindow(rig.proxy, calibration_root=root, store=FakeStore({}))
    old_dialog = cw._DIALOG
    try:
        first.uncertainty_check.setChecked(False)
        first.pair_dir_edit.setText(str(folder))
        first.run_camera_calibration_from_dir()
        assert first.camera_job_running
        second.pair_dir_edit.setText(str(folder))
        second.run_camera_calibration_from_dir()
        assert "is being calculated" in second.cam_result_label.text()
        assert not second.jobs.busy()

        # The window is closed during the job: open_calibration shows the same window.
        cw._DIALOG = first
        first.close()
        assert cw.open_calibration(None, rig.proxy) is first

        assert first.jobs.wait_idle(120.0)
        assert not first.camera_job_running
        second.run_camera_calibration_from_dir()
        assert second.camera_job_running
        assert second.jobs.wait_idle(120.0)
    finally:
        cw._DIALOG = old_dialog
        for win in (first, second):
            win.jobs.close()
            win.close()
        rig.close()


# ---------------------------------------------------------------------------- issue #345


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
def test_a_closed_calibration_window_is_released(tmp_path: Path) -> None:
    """Issue #345: a closed window is disconnected, its job runner is closed and the window is
    deleted. Open and close some times: only one window object stays."""
    import shiboken6
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    from ui_rig import UiRig

    from flopshot.ui import calibration_window as cw

    def live_windows() -> list[cw.CalibrationWindow]:
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        return [w for w in QApplication.allWidgets() if isinstance(w, cw.CalibrationWindow)]

    root = tmp_path / "store"
    rig = UiRig(tmp_path / "ui")
    old_dialog = cw._DIALOG
    cw._DIALOG = None
    before = live_windows()
    closed: list[cw.CalibrationWindow] = []
    try:
        for _ in range(4):
            win = cw.open_calibration(rig.window, rig.proxy, calibration_root=root)
            assert win not in closed and not win.jobs.closed
            win.sess_status_label.setText("x")
            win.close()
            assert win.jobs.closed and cw._DIALOG is None
            # Disconnected: a new calibration status does not go to the closed window.
            rig.proxy.events.calibration_status.emit(None)
            assert win.sess_status_label.text() == "x"
            closed.append(win)
        last = cw.open_calibration(rig.window, rig.proxy, calibration_root=root)
        assert cw.open_calibration(rig.window, rig.proxy, calibration_root=root) is last
        assert [w for w in live_windows() if w not in before] == [last]
        assert not any(shiboken6.isValid(w) for w in closed)
        last.close()
        assert [w for w in live_windows() if w not in before] == []
    finally:
        cw._DIALOG = old_dialog
        rig.close()


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
def test_a_window_closed_during_its_calculation_is_released_at_the_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #345: a window that is closed during its camera calculation stays until the end of
    the calculation (``open_calibration`` can show it again), then it is released."""
    import threading

    import shiboken6
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    from ui_rig import UiRig, process_events

    from flopshot.ui import calibration_window as cw

    go = threading.Event()

    def slow_solve(*_args: object, **_kwargs: object) -> object:
        go.wait(10.0)
        raise ValueError("stopped by the test")

    monkeypatch.setattr(cw, "solve_picture_folder", slow_solve)
    folder = tmp_path / "pics"
    folder.mkdir()
    rig = UiRig(tmp_path / "ui")
    old_dialog = cw._DIALOG
    cw._DIALOG = None
    try:
        win = cw.open_calibration(
            rig.window, rig.proxy, store=FakeStore({}), calibration_root=tmp_path / "store"
        )
        win.pair_dir_edit.setText(str(folder))
        win.rotation_confirm_check.setChecked(True)
        win.run_camera_calibration_from_dir()
        assert win.camera_job_running
        win.close()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        # Kept: hidden, not released, its job runner open, shown again by open_calibration.
        assert shiboken6.isValid(win) and not win.isVisible() and not win.jobs.closed
        assert cw.open_calibration(rig.window, rig.proxy) is win
        win.close()
        go.set()
        assert win.jobs.wait_idle(10.0)
        assert not win.camera_job_running
        process_events()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert not shiboken6.isValid(win)
        assert cw._DIALOG is None
    finally:
        go.set()
        cw._DIALOG = old_dialog
        rig.close()


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
def test_the_folder_field_is_read_after_the_typing_not_at_each_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #345: the keys in the folder field do not read files; the folder is read after a
    short time, when the field loses the focus, or when a value of the rotation is read. A text
    that the program sets is read at once. The store is scanned one time for each refresh."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from ui_rig import UiRig

    import flopshot.calibration.capture as capture_module
    from flopshot.ui import calibration_window as cw

    folder = _write_pictures(tmp_path / "pics", [])
    reads: list[Path] = []
    real_read = capture_module.read_capture_info

    def counted_read(path: Path) -> object:
        reads.append(Path(path))
        return real_read(path)

    monkeypatch.setattr(capture_module, "read_capture_info", counted_read)
    scans: list[object] = []
    real_scan = cw.scan_camera_calibrations

    def counted_scan(root: object = None) -> object:
        scans.append(root)
        return real_scan(root)

    monkeypatch.setattr(cw, "scan_camera_calibrations", counted_scan)
    rig = UiRig(tmp_path / "ui")
    win = cw.CalibrationWindow(
        rig.proxy, calibration_root=tmp_path / "store", store=FakeStore({"a": "0", "b": "0"})
    )
    try:
        assert len(scans) == 1  # one scan, also without active.json (two before #345)
        win.show()
        win.pair_dir_edit.setFocus()
        QTest.keyClicks(win.pair_dir_edit, str(folder))
        assert reads == []  # no file work at the keys
        assert win.rotations() == {"a": 180, "b": 180}  # the waiting folder is read now
        assert reads == [folder]
        assert not win.rotation_needs_confirmation()

        # The timer reads the folder after the last key.
        QTest.keyClick(win.pair_dir_edit, Qt.Key.Key_Backspace)
        QTest.keyClicks(win.pair_dir_edit, str(folder)[-1])
        assert len(reads) == 1
        QTest.qWait(cw.FOLDER_CHECK_DELAY_MS + 300)
        assert len(reads) == 2
        assert win.rotation_source_label.text() == "From capture.json of the folder."

        # A text that the program sets is read at once.
        win.pair_dir_edit.setText(str(tmp_path))
        assert len(reads) == 3 and win.rotation_needs_confirmation()
    finally:
        win.close()
        rig.close()


# ---------------------------------------------------------------------------- review B1 of #384


def _flush_deletes() -> None:
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    from ui_rig import process_events

    process_events()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _live_calibration_windows() -> list[Any]:
    from PySide6.QtWidgets import QApplication

    from flopshot.ui import calibration_window as cw

    _flush_deletes()
    return [w for w in QApplication.allWidgets() if isinstance(w, cw.CalibrationWindow)]


@pytest.fixture
def cal_rig(tmp_path: Path) -> Iterator[Any]:
    """The test rig with the real main window; the window references of the module are kept
    and set back after the test."""
    from ui_rig import UiRig

    from flopshot.ui import calibration_window as cw

    old_dialog, old_owner = cw._DIALOG, cw._CAMERA_JOB_OWNER
    cw._DIALOG = None
    rig = UiRig(tmp_path / "ui")
    try:
        yield rig
    finally:
        cw._DIALOG, cw._CAMERA_JOB_OWNER = old_dialog, old_owner
        rig.close()


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
def test_esc_releases_the_calibration_window_and_the_menu_opens_a_new_one(
    cal_rig: Any, tmp_path: Path
) -> None:
    """Review B1 of #384: Esc (``QDialog.reject``) releases the window as the close button does.
    The menu then opens a new window, with no exception, and only one window object stays."""
    import shiboken6
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from flopshot.ui import calibration_window as cw

    root = tmp_path / "store"
    before = _live_calibration_windows()
    win = cw.open_calibration(cal_rig.window, cal_rig.proxy, calibration_root=root)
    win.sess_status_label.setText("x")
    QTest.keyClick(win, Qt.Key.Key_Escape)
    assert win.jobs.closed and cw._DIALOG is None
    cal_rig.proxy.events.calibration_status.emit(None)  # disconnected
    assert win.sess_status_label.text() == "x"
    _flush_deletes()
    assert not shiboken6.isValid(win)
    again = cw.open_calibration(cal_rig.window, cal_rig.proxy, calibration_root=root)
    assert again is not win and again.isVisible() and not again.jobs.closed
    assert [w for w in _live_calibration_windows() if w not in before] == [again]
    again.close()
    assert [w for w in _live_calibration_windows() if w not in before] == []


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
@pytest.mark.parametrize("way", ["reject", "accept", "done"])
def test_reject_accept_and_done_release_the_calibration_window(
    cal_rig: Any, tmp_path: Path, way: str
) -> None:
    """Review B1 of #384: ``reject()``, ``accept()`` and ``done()`` use the close path."""
    import shiboken6

    from flopshot.ui import calibration_window as cw

    root = tmp_path / "store"
    win = cw.open_calibration(cal_rig.window, cal_rig.proxy, calibration_root=root)
    if way == "done":
        win.done(5)
    else:
        getattr(win, way)()
    assert win.jobs.closed and cw._DIALOG is None
    _flush_deletes()
    assert not shiboken6.isValid(win)
    again = cw.open_calibration(cal_rig.window, cal_rig.proxy, calibration_root=root)
    assert again is not win
    again.close()


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
def test_esc_during_the_calculation_hides_the_window_and_the_menu_shows_it_again(
    cal_rig: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review B1 of #384 (the rule of review I6 of #201): Esc during the camera calculation only
    hides the window. The menu shows the same window again, and the result of the calculation
    arrives in it."""
    import threading

    import shiboken6
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from ui_rig import process_events

    from flopshot.ui import calibration_window as cw

    go = threading.Event()

    def slow_solve(*_args: object, **_kwargs: object) -> object:
        go.wait(10.0)
        raise ValueError("stopped by the test")

    monkeypatch.setattr(cw, "solve_picture_folder", slow_solve)
    folder = tmp_path / "pics"
    folder.mkdir()
    root = tmp_path / "store"
    try:
        win = cw.open_calibration(
            cal_rig.window, cal_rig.proxy, store=FakeStore({}), calibration_root=root
        )
        win.pair_dir_edit.setText(str(folder))
        win.rotation_confirm_check.setChecked(True)
        win.run_camera_calibration_from_dir()
        assert win.camera_job_running
        QTest.keyClick(win, Qt.Key.Key_Escape)
        _flush_deletes()
        assert shiboken6.isValid(win) and not win.isVisible() and not win.jobs.closed
        assert cw._camera_job_owner() is win
        assert cw.open_calibration(cal_rig.window, cal_rig.proxy, calibration_root=root) is win
        assert win.isVisible()
        go.set()
        assert win.jobs.wait_idle(10.0)
        process_events()
        assert not win.camera_job_running
        assert "stopped by the test" in win.cam_result_label.text()
        _flush_deletes()
        assert shiboken6.isValid(win) and cw._DIALOG is win  # shown again: it stays
        win.close()
        _flush_deletes()
        assert not shiboken6.isValid(win) and cw._DIALOG is None
    finally:
        go.set()


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
def test_esc_in_the_calibration_window_sends_one_stop(cal_rig: Any, tmp_path: Path) -> None:
    """Review B1 of #384: with the real main window, Esc in the calibration window sends Stop
    one time (the Stop filter of the main window) and closes the window."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from ui_rig import process_events

    from flopshot.core import commands as cmd
    from flopshot.ui import calibration_window as cw

    app = cal_rig.start()
    win = cw.open_calibration(cal_rig.window, cal_rig.proxy, calibration_root=tmp_path / "store")
    process_events()
    app.commands.clear()
    QTest.keyClick(win, Qt.Key.Key_Escape)
    assert app.commands == [cmd.Stop()]
    assert cw._DIALOG is None
    _flush_deletes()


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
def test_a_calibration_window_deleted_by_qt_is_not_used_again(cal_rig: Any, tmp_path: Path) -> None:
    """Review B1 of #384: ``open_calibration`` and the calculation owner do not use a window
    that Qt already deleted (for example with its parent)."""
    import shiboken6
    from PySide6.QtWidgets import QWidget

    from flopshot.ui import calibration_window as cw

    root = tmp_path / "store"
    parent = QWidget()
    win = cw.open_calibration(parent, cal_rig.proxy, calibration_root=root)
    cw._CAMERA_JOB_OWNER = win
    shiboken6.delete(parent)
    assert not shiboken6.isValid(win)
    assert cw._camera_job_owner() is None
    again = cw.open_calibration(cal_rig.window, cal_rig.proxy, calibration_root=root)
    assert again is not win and shiboken6.isValid(again)
    again.close()
