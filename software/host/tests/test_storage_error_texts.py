"""The error events of the storage have no full path (issue #483): a path can show a user folder,
and a user can share a session folder."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig
from test_storage_factory import gray_image, shot_record

import flopshot.storage.writer as writer_mod
from flopshot.storage import fileio
from flopshot.storage.fileio import error_cause
from flopshot.storage.model import OrphanFrame
from flopshot.storage.reader import read_events
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter, WriteState

FIXED = "2026-12-20T19:30:00.000000Z"


@pytest.fixture
def session(tmp_path: Path) -> Iterator[Session]:
    s = Session.create(tmp_path / "the-user-folder", "s", computer="PC", now=lambda: FIXED)
    yield s
    s.close()


def _errors(session: Session) -> list[str]:
    """The texts of the error events. No text has a part of the path of the session."""
    lines = session.events_path.read_text(encoding="utf-8")
    assert "the-user-folder" not in lines
    events, _ = read_events(session.events_path)
    return [str(e["text"]) for e in events if e["type"] == "error"]


def _disk_full(match: str) -> Callable[[Path, bytes], None]:
    real = writer_mod._write_file

    def write(path: Path, data: bytes) -> None:
        if match in path.name:
            raise OSError(28, "No space left on device", str(path))
        real(path, data)

    return write


def test_a_payload_file_that_cannot_be_written(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(writer_mod, "_write_file", _disk_full("radar.npy"))
    w = StorageWriter(session.folder, session.events)
    result = w.write_now(shot_record(session.allocate_record("shot")))
    text = "record 1 (shot): OSError: [Errno 28] No space left on device: radar.npy"
    assert result.state is WriteState.FAILED and result.error == text
    assert _errors(session) == [text]


def test_an_orphan_frame_that_cannot_be_written(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(writer_mod, "_write_file", _disk_full("_a.png"))
    frame = OrphanFrame("a", "2026-12-20T19:31:00.000001Z", "png-gray8", gray_image())
    assert not StorageWriter(session.folder, session.events).write_now(frame).ok
    (text,) = _errors(session)
    assert text.startswith("orphan frame a 2026-12-20T19:31:00.000001Z: OSError: [Errno 28] No ")
    assert text.endswith(": 2026-12-20T19-31-00-000001Z_a.png.tmp")


def test_a_refused_rename_at_the_open_of_the_session(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``Session.complete_partial_records``. The error of the system has the two full paths."""
    real = os.rename

    def rename(src: Any, dst: Any) -> None:
        if str(src).endswith(".partial"):
            raise OSError(5, "Input/output error", str(src), None, str(dst))
        real(src, dst)

    monkeypatch.setattr(fileio.os, "rename", rename)
    w = StorageWriter(session.folder, session.events)
    w.write_now(shot_record(session.allocate_record("shot")))
    assert session.complete_partial_records() == []
    assert _errors(session) == [
        "record 1 (shot): rename: OSError: [Errno 5] Input/output error",
        "record 1 (shot) stays .partial: OSError: [Errno 5] Input/output error",
    ]


def test_the_labels_that_cannot_be_written_after_a_late_rename(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The labels wait for the rename of the record; then their file cannot be written."""
    real = os.rename
    locked = True

    def rename(src: Any, dst: Any) -> None:
        if locked and str(src).endswith(".partial"):
            raise PermissionError(13, "Access is denied", str(src), None, str(dst))
        real(src, dst)

    def no_labels(record_dir: Path, _labels: Any) -> None:
        raise PermissionError(13, "Access is denied", str(record_dir / "labels.json"))

    monkeypatch.setattr(fileio.os, "rename", rename)
    monkeypatch.setattr(writer_mod, "rewrite_labels", no_labels)
    w = StorageWriter(session.folder, session.events).start()
    record = shot_record(session.allocate_record("shot"))
    w.submit(record)
    w.submit_labels(1, "shot", record.labels)
    assert w.wait_idle(10)
    locked = False
    assert w.close(30)
    assert _errors(session)[-1] == (
        "task labels.json of record 1: PermissionError: [Errno 13] Access is denied: labels.json"
    )


def test_the_labels_that_cannot_be_written_at_the_close(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def rename(src: Any, dst: Any) -> None:
        raise PermissionError(13, "Access is denied", str(src), None, str(dst))

    def no_json(path: Path, _obj: object) -> None:
        raise PermissionError(13, "Access is denied", str(path))

    monkeypatch.setattr(fileio.os, "rename", rename)
    monkeypatch.setattr(fileio, "RENAME_BUDGET_S", 0.0)
    w = StorageWriter(session.folder, session.events).start()
    record = shot_record(session.allocate_record("shot"))
    w.submit(record)
    w.submit_labels(1, "shot", record.labels)
    assert w.wait_idle(10)
    monkeypatch.setattr(writer_mod, "write_json_atomic", no_json)
    assert w.close(30)
    assert (
        "record 1 (shot): labels.json not written: PermissionError: [Errno 13] Access is denied"
        in _errors(session)
    )


def test_error_cause(tmp_path: Path) -> None:
    missing = tmp_path / "no-file.json"
    with pytest.raises(FileNotFoundError) as caught:
        missing.read_bytes()
    plain, named = error_cause(caught.value), error_cause(caught.value, with_name=True)
    assert plain.startswith("FileNotFoundError: [Errno 2] ") and "no-file" not in plain
    assert named == f"{plain}: no-file.json"
    assert error_cause(ValueError("bad"), with_name=True) == "ValueError: bad"
    assert error_cause(OSError("no code")) == "OSError: no code"


@pytest.mark.parametrize("kind", ["record", "calibration"])
def test_a_record_folder_that_cannot_be_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """The errors of the core (``Core.new_context``, ``CalibrationManager._allocate``)."""
    rig = Rig(tmp_path / "the-user-folder")
    rig.ready()
    real = Path.mkdir

    def mkdir(self: Path, *args: Any, **kwargs: Any) -> None:
        if self.name.endswith(".partial"):
            raise OSError(28, "No space left on device", str(self))
        real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", mkdir)
    cause = "OSError: [Errno 28] No space left on device"
    if kind == "record":
        rig.feed(rig.lines(1, 5.0, mic_s=0.01), at_s=10.0)
        rig.at(20.0)
        expected = f"no record number for a new shot record: {cause}"
    else:
        assert rig.core.calibration._allocate() is None
        expected = (
            "Session calibration not started: the calibration record cannot be made in the "
            f"session folder ({cause}). Look at the disk and the session folder."
        )
    rig.writer.flush()
    assert expected in _errors(rig.core.session)
