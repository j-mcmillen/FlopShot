"""The core with the final storage writer API (review m3-core items 7, 8, 14, 18):
RENAME_PENDING then WRITTEN, warnings, labels through submit_labels, session.json camera
settings after the first frame."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig

from flopshot.cameras.service import CameraEvent
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.storage import writer as writer_mod
from flopshot.storage.reader import read_labels, read_session_info
from flopshot.storage.writer import WriteResult, WriteState

CAM = 31e-6


def shot(rig: Rig, shot_id: int, t: float) -> None:
    rig.frame("a", t + CAM + 0.03)
    rig.frame("b", t + CAM + 0.03)
    rig.feed(rig.lines(shot_id, t), at_s=t + 0.2)


def test_rename_pending_then_written(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    shot(rig, 1, 5.0)
    partial = rig.session.records_dir / "0001_shot.partial"
    text = "the rename to 0001_shot was refused (x); the writer tries again"
    pending = WriteResult(
        "shot", 1, True, partial, None, 0.1, "pass",
        state=WriteState.RENAME_PENDING, warnings=(text,),
    )  # fmt: skip
    rig.core.handle(pending)
    assert not rig.of(out.RecordWritten)  # not yet visible to the readers
    assert rig.messages("warning").count(f"record 1: {text}") == 1
    # A label change now still waits for the writer (it writes it after the rename).
    rig.core.handle(cmd.ToggleReport("false_trigger"))
    assert rig.of(out.LabelsChanged)[-1].queued is True
    final = rig.session.records_dir / "0001_shot"
    written = WriteResult("shot", 1, True, final, None, 0.2, "pass", warnings=(text,))
    rig.core.handle(written)
    (done,) = rig.of(out.RecordWritten)
    assert done.ok and done.number == 1
    assert rig.messages("warning").count(f"record 1: {text}") == 1  # once only
    assert rig.core.labels.get(1).state == "written"


def test_a_calibration_and_a_record_with_the_same_number_give_two_warnings(
    tmp_path: Path,
) -> None:
    """The numbers of the calibration records and of the shot records are two sequences: the
    warning of record 1 comes also after the same text for calibration 1."""
    rig = Rig(tmp_path)
    rig.ready()
    shot(rig, 1, 5.0)
    text = "camera a frame 0: status ok but no image; no image file"
    calibration = rig.session.folder / "calibration" / "0001_calibration"
    record = rig.session.records_dir / "0001_shot"
    for _ in range(2):  # the second time: each one is shown once only
        rig.core.handle(
            WriteResult("calibration", 1, True, calibration, None, 0.1, warnings=(text,))
        )
        rig.core.handle(WriteResult("shot", 1, True, record, None, 0.1, "pass", warnings=(text,)))
    shown = [m for m in rig.messages("warning") if text in m]
    assert shown == [f"calibration 1: {text}", f"record 1: {text}"]


def test_rename_pending_then_failed(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    shot(rig, 1, 5.0)
    partial = rig.session.records_dir / "0001_shot.partial"
    rig.core.handle(
        WriteResult("shot", 1, True, partial, None, 0.1, state=WriteState.RENAME_PENDING)
    )
    assert any("rename waits" in m for m in rig.messages("warning"))
    rig.core.handle(WriteResult("shot", 1, False, partial, "rename: OSError", 0.2))
    (done,) = rig.of(out.RecordWritten)
    assert not done.ok and rig.core.labels.get(1).state == "failed"


def test_label_change_during_a_pending_rename_is_written_after_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The old core task (rewrite_labels of the final folder) raised FileNotFoundError while
    the rename was pending. submit_labels keeps the change until the rename completes."""
    rig = Rig(tmp_path)
    rig.ready()
    shot(rig, 1, 5.0)

    def refuse(src: Any, dst: Any, **kw: Any) -> None:
        raise PermissionError("an antivirus has a file open")

    monkeypatch.setattr(writer_mod, "rename_with_retry", refuse)
    rig.written()
    assert not rig.of(out.RecordWritten)
    rig.core.handle(cmd.ToggleReport("bad_capture"))
    rig.written()
    assert not [m for m in rig.messages("error") if "labels" in m]
    monkeypatch.undo()
    rig.writer.real._retry_renames(0.0)
    while not rig.writer.real.results.empty():
        rig.core.handle(rig.writer.real.results.get())
    (done,) = rig.of(out.RecordWritten)
    assert done.ok
    assert read_labels(rig.session.records_dir / "0001_shot").bad_capture is True


def test_writer_refuses_the_record(tmp_path: Path) -> None:
    """Reviewer tests test_submit_failure_path and
    test_writer_refuses_record_gives_storage_error_not_typeerror (item 7)."""
    rig = Rig(tmp_path)
    rig.ready()
    consumed: list[Any] = []
    rig.core._consumers.append(consumed.append)

    def refuse(item: Any) -> None:
        raise RuntimeError("the storage writer is closed")

    rig.writer.submit = refuse  # type: ignore[method-assign]
    shot(rig, 1, 5.0)
    errors = rig.messages("error")
    assert not any("TypeError" in e for e in errors), errors
    assert any("not given to the writer" in e for e in errors), errors
    assert consumed, "the other record consumers did not get the record"
    assert rig.core.labels.get(1).state == "failed"
    rig.core.handle(cmd.ToggleReport("false_trigger"))
    assert any("not written" in m for m in rig.messages("warning"))


def test_session_camera_settings_again_after_the_first_frame(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.frames.pixels["a"] = None  # the service knows the pixels after the first frame
    detail = {
        "mode": "trigger",
        "settings": {"mode": "trigger", "pixels": None, "format": None, "frame_note": None},
        "device": {"name": "cam", "path": "usb://1", "serial": "S1"},
    }
    rig.core.handle(CameraEvent("a", "connected", 0, "Camera A is connected.", detail))
    rig.at(1.1)
    rig.written()
    assert read_session_info(rig.session.folder).camera_settings["a"]["pixels"] is None
    rig.frames.pixels["a"] = "8-bit grey"  # the first frame arrived
    rig.at(1.2)
    rig.written()
    settings = read_session_info(rig.session.folder).camera_settings["a"]
    assert settings["pixels"] == "8-bit grey" and settings["format"] == "GREY"
    assert "frame_note" in settings
    names = list(rig.writer.task_names)
    rig.at(1.3)  # once only
    assert rig.writer.task_names == names


def test_shot_json_has_the_camera_pixels_format_and_note(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    shot(rig, 1, 5.0)
    rec = rig.writer.records[0]
    for c in ("a", "b"):
        assert rec.camera_settings[c]["pixels"] == "8-bit grey"
        assert rec.camera_settings[c]["format"] == "GREY"
        assert "frame_note" in rec.camera_settings[c]


def test_shot_json_records_the_rotation_of_the_cameras(tmp_path: Path) -> None:
    """The OpenCV layer gives "rotation" in its settings (shot-record-format 5.4): the
    record keeps it in shot.json settings.cameras."""
    import json

    rig = Rig(tmp_path)
    rig.frames.controls["a"] = {**rig.frames.controls["a"], "rotation": 180, "usb_id": "0C45:636D"}
    rig.frames.controls["b"] = {**rig.frames.controls["b"], "rotation": 0}
    rig.ready()
    shot(rig, 1, 5.0)
    rig.written()
    shot_json = rig.session.records_dir / "0001_shot" / "shot.json"
    cameras = json.loads(shot_json.read_text(encoding="utf-8"))["settings"]["cameras"]
    assert cameras["a"]["rotation"] == 180 and cameras["a"]["usb_id"] == "0C45:636D"
    assert cameras["b"]["rotation"] == 0


def test_session_warnings_are_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sim_setup: Any
) -> None:
    from integration_rig import start_app

    from flopshot.storage import session as session_mod

    monkeypatch.setattr(session_mod, "MAX_DATA_ROOT_CHARS", 10)
    app, events = start_app(tmp_path, sim_setup)
    try:
        texts = [m.text for m in events.of(out.Message) if m.level == "warning"]
        assert any("data root path" in t for t in texts), texts
    finally:
        app.end()
