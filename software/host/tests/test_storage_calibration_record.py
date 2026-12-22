"""The calibration record in the storage writer (issue #342): the same write path as a shot
record (warnings, refused rename, completion when a session opens; shot record format, sections
3 and 6.5)."""

from __future__ import annotations

import json
import os
import queue
import time
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig
from test_storage_factory import frame, missed_record, shot_record

from flopshot.storage import fileio, names
from flopshot.storage import writer as writer_mod
from flopshot.storage.model import CalibrationRecord, CameraDevice, CameraRecord
from flopshot.storage.reader import read_events
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter, WriteResult, WriteState

FIXED = "2026-12-20T19:30:40.000000Z"
T1 = "2026-12-20T19:31:00.000000Z"


def calibration_record(number: int = 1, **fields: Any) -> CalibrationRecord:
    fields.setdefault("link_lines", ["watch start flash_div=8", "state armed"])
    return CalibrationRecord(
        number=number,
        session_calibration_id=f"sc-2026-12-20-{number}",
        session_id="s",
        start_utc=FIXED,
        created_utc=FIXED,
        fixture_id="fixture-01",
        cameras={
            c: CameraRecord("ok", CameraDevice(c, None, None), [frame(c)]) for c in names.CAMERAS
        },
        fixture_data={"fixture_id": "fixture-01"},
        **fields,
    )


@pytest.fixture
def session(tmp_path: Path):
    s = Session.create(tmp_path, "cal", computer="PC", now=lambda: FIXED)
    yield s
    s.close()


@pytest.fixture
def locked(monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    """``os.rename`` of a ``.partial`` folder gives PermissionError while ``locked["on"]``, and
    ``time.sleep`` does not wait."""
    state = {"on": True}
    real = os.rename

    def rename(src, dst):  # noqa: ANN001
        if state["on"] and Path(src).name.endswith(".partial"):
            raise PermissionError(13, "Access is denied (simulated WinError 5)")
        real(src, dst)

    monkeypatch.setattr(fileio.os, "rename", rename)
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    return state


def drain(w: StorageWriter) -> list[WriteResult]:
    out = []
    while True:
        try:
            out.append(w.results.get_nowait())
        except queue.Empty:
            return out


def calibration_events(session: Session) -> list[dict[str, Any]]:
    events, bad = read_events(session.events_path)
    assert bad == 0
    return [e for e in events if e["type"] == "calibration"]


def test_a_refused_rename_goes_pending_and_completes_before_the_next_item(
    session: Session, locked: dict[str, bool]
) -> None:
    """Shot record 1 and calibration record 1 wait at the same time: two different entries."""
    w = StorageWriter(session.folder, session.events).start()
    w.submit(calibration_record(session.allocate_calibration()))
    w.submit(shot_record(session.allocate_record("shot")))
    assert w.wait_idle(10)
    cal, shot = drain(w)
    folder = session.folder / names.CALIBRATIONS_DIR
    assert cal.ok and cal.state is WriteState.RENAME_PENDING and cal.error is None
    assert (cal.kind, cal.number) == ("calibration", 1)
    assert cal.path == folder / "0001_calibration.partial"
    assert (cal.path / names.CALIBRATION_JSON).is_file()
    assert len(cal.warnings) == 1 and "0001_calibration was refused" in cal.warnings[0]
    assert shot.state is WriteState.RENAME_PENDING
    assert w.pending_renames == [cal.path, shot.path]
    assert calibration_events(session) == []

    locked["on"] = False
    w.submit(calibration_record(session.allocate_calibration()))
    assert w.close(10)
    assert [(r.kind, r.number, r.state) for r in drain(w)] == [
        ("calibration", 1, WriteState.WRITTEN),
        ("shot", 1, WriteState.WRITTEN),
        ("calibration", 2, WriteState.WRITTEN),
    ]
    assert sorted(p.name for p in folder.iterdir()) == ["0001_calibration", "0002_calibration"]
    assert calibration_events(session) == [
        {"utc": FIXED, "type": "calibration", "calibration_number": n, "status": "ok"}
        for n in (1, 2)
    ]
    events, _ = read_events(session.events_path)
    errors = [e["text"] for e in events if e["type"] == "error"]
    assert any(t.startswith("calibration 1: the rename to 0001_calibration") for t in errors)


def test_a_rename_that_is_refused_at_close_is_completed_by_open(
    tmp_path: Path, locked: dict[str, bool]
) -> None:
    s = Session.create(tmp_path, "cal", computer="PC", now=lambda: FIXED)
    w = StorageWriter(s.folder, s.events).start()
    w.submit(calibration_record(s.allocate_calibration(), status="partial", error="one frame"))
    assert w.close(10)
    results = drain(w)
    assert [r.state for r in results] == [WriteState.RENAME_PENDING] * 2
    assert "calibration 1: the folder stays 0001_calibration.partial" in results[-1].warnings[-1]
    s.close()
    # The rename is refused also when the session opens: an error event, the folder stays.
    Session.open(s.folder, now=lambda: T1).close()
    events, _ = read_events(s.events_path)
    assert events[-1]["type"] == "error"
    assert events[-1]["text"].startswith("calibration 1 stays .partial: ")
    locked["on"] = False
    again = Session.open(s.folder, now=lambda: T1)
    again.close()
    assert (s.folder / names.CALIBRATIONS_DIR / "0001_calibration").is_dir()
    assert calibration_events(again) == [
        {
            "utc": T1,
            "type": "calibration",
            "calibration_number": 1,
            "status": "partial",
            "recovered": True,
        }
    ]


def test_open_completes_records_and_calibrations_and_returns_the_record_numbers(
    session: Session, locked: dict[str, bool]
) -> None:
    w = StorageWriter(session.folder, session.events)
    w.write_now(shot_record(session.allocate_record("shot")))
    w.write_now(missed_record(session.allocate_record("missed")))
    w.write_now(calibration_record(session.allocate_calibration()))
    not_complete = session.allocate_calibration()  # no calibration.json
    locked["on"] = False
    assert session.complete_partial_records() == [1, 2]
    folder = session.folder / names.CALIBRATIONS_DIR
    assert sorted(p.name for p in folder.iterdir()) == [
        "0001_calibration",
        f"{not_complete:04d}_calibration.partial",
    ]


@pytest.mark.parametrize(
    ("lines", "text", "content"),
    [
        (["bad \udcff"], "the bad characters are written as escapes", b"bad \\udcff"),
        (["one\ntwo"], "a link line contains a line end", b"one\ntwo"),
    ],
)
def test_a_shot_record_and_a_calibration_record_give_the_same_link_warnings(
    session: Session, lines: list[str], text: str, content: bytes
) -> None:
    w = StorageWriter(session.folder, session.events)
    shot = shot_record(session.allocate_record("shot"))
    shot.link_lines = list(lines)
    shot_result = w.write_now(shot)
    cal_result = w.write_now(calibration_record(session.allocate_calibration(), link_lines=lines))
    assert shot_result.ok and cal_result.ok
    assert len(cal_result.warnings) == 1 and text in cal_result.warnings[0]
    assert cal_result.warnings == shot_result.warnings
    assert shot_result.path is not None and cal_result.path is not None
    data = (cal_result.path / names.LINK_TXT).read_bytes()
    assert data == (shot_result.path / names.LINK_TXT).read_bytes()
    assert data.replace(b"\r\n", b"\n").startswith(content)


def test_the_files_of_each_kind_and_the_main_json_last(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    written: list[str] = []
    real = writer_mod._write_file

    def write(path: Path, data: bytes) -> None:
        written.append(path.name)
        real(path, data)

    monkeypatch.setattr(writer_mod, "_write_file", write)
    w = StorageWriter(session.folder, session.events)
    expected = {
        "shot": ["cam_a_0.png", "cam_b_0.png", "radar.npy", "link.txt", "labels.json", "shot.json"],
        "missed": ["radar.npy", "detector.npy", "link.txt", "labels.json", "missed.json"],
        "calibration": [
            "cam_a_0.png",
            "cam_b_0.png",
            "fixture.json",
            "link.txt",
            "calibration.json",
        ],
    }
    for record in (
        shot_record(session.allocate_record("shot")),
        missed_record(session.allocate_record("missed")),
        calibration_record(session.allocate_calibration()),
    ):
        written.clear()
        result = w.write_now(record)
        assert result.ok and result.path is not None
        assert written == expected[record.kind]
        assert sorted(p.name for p in result.path.iterdir()) == sorted(written)


def test_a_disk_error_and_an_existing_folder_give_a_failed_result(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = StorageWriter(session.folder, session.events)
    missing = w.write_now(calibration_record(7))
    assert missing.state is WriteState.FAILED and missing.path is None
    assert "was not allocated (Session.allocate_calibration)" in (missing.error or "")
    number = session.allocate_calibration()
    assert w.write_now(calibration_record(number)).ok
    twice = w.write_now(calibration_record(number))
    assert not twice.ok and "0001_calibration exists; it is not overwritten" in (twice.error or "")

    def full(path: Path, data: bytes) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(writer_mod, "_write_file", full)
    failed = w.write_now(calibration_record(session.allocate_calibration()))
    assert failed.state is WriteState.FAILED and "No space left" in (failed.error or "")
    assert failed.path is not None and failed.path.name == "0002_calibration.partial"
    main = json.loads(
        (session.folder / "calibrations" / "0001_calibration" / "calibration.json").read_text()
    )
    assert main["calibration_number"] == number


def test_the_core_shows_a_calibration_that_waits_for_its_rename_as_a_warning(
    tmp_path: Path,
) -> None:
    """The core gives one warning with the name of the calibration, no "NOT written" error."""
    rig = Rig(tmp_path)
    folder = rig.session.folder / names.CALIBRATIONS_DIR
    text = "the rename to 0001_calibration was refused (x); the writer tries again"
    partial, final = folder / "0001_calibration.partial", folder / "0001_calibration"
    pending = WriteState.RENAME_PENDING
    rig.core.handle(
        WriteResult("calibration", 1, True, partial, None, 0.1, state=pending, warnings=(text,))
    )
    rig.core.handle(WriteResult("calibration", 1, True, final, None, 0.2, warnings=(text,)))
    assert [m for m in rig.messages("warning") if text in m] == [f"calibration 1: {text}"]
    assert not any("NOT written" in m for m in rig.messages("error"))
