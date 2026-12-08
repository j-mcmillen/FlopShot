"""The storage writer: round trip writer -> reader, .partial behaviour, orphans, errors."""

from __future__ import annotations

import json
import queue
import shutil
import threading
from pathlib import Path

import numpy as np
import pytest
from test_storage_factory import gray_image, jpeg_bytes, missed_record, shot_record

from flopshot.storage import writer as writer_mod
from flopshot.storage.model import OrphanFrame, ShotRecord
from flopshot.storage.reader import (
    list_records,
    read_events,
    read_missed,
    read_session,
    read_shot,
)
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter, WriteResult, WriteState

FIXED = "2026-12-20T19:30:40.000000Z"


@pytest.fixture
def session(tmp_path: Path):
    s = Session.create(tmp_path, "writer tests", computer="PC", now=lambda: FIXED)
    yield s
    s.close()


def write_all(session: Session, *items) -> list[WriteResult]:
    w = StorageWriter(session.folder, session.events).start()
    for it in items:
        w.submit(it)
    assert w.close(timeout=10)
    out = []
    while True:
        try:
            out.append(w.results.get_nowait())
        except queue.Empty:
            return out


def test_shot_round_trip(session: Session) -> None:
    number = session.allocate_record("shot")
    rec = shot_record(number, jpeg_b=True, frames=2)
    rec.session_id = session.session_id
    (res,) = write_all(session, rec)
    assert res.ok, res.error
    assert res.kind == "shot" and res.number == number and res.verdict == "pass"
    folder = res.path
    assert folder == session.records_dir / "0001_shot"
    assert not (session.records_dir / "0001_shot.partial").exists()
    assert sorted(p.name for p in folder.iterdir()) == [
        "cam_a_0.png",
        "cam_a_1.png",
        "cam_b_0.jpg",
        "cam_b_1.jpg",
        "labels.json",
        "link.txt",
        "radar.npy",
        "shot.json",
    ]

    back = read_shot(folder)
    assert back.to_json() == rec.to_json()
    assert back.labels == rec.labels
    assert back.link_lines == rec.link_lines
    assert (folder / "link.txt").read_bytes() == b'@{"t":"shot","id":7}\n@{"t":"shot_end","id":7}\n'
    # radar: exact dtype and values
    raw = np.load(folder / "radar.npy")
    assert raw.dtype == np.dtype("<i4") and raw.shape == (450, 2)
    np.testing.assert_array_equal(raw, rec.radar.samples)
    # images are loaded only on request
    assert back.cameras["a"].frames[0].image is None
    full = read_shot(folder, load_images=True)
    for cam in ("a", "b"):
        for f_in, f_out in zip(rec.cameras[cam].frames, full.cameras[cam].frames, strict=True):
            if f_in.encoding == "png-gray8":
                np.testing.assert_array_equal(f_out.image, f_in.image)  # lossless
                assert f_out.image.dtype == np.uint8 and f_out.image.ndim == 2
            else:
                assert f_out.image == f_in.image  # JPEG bytes unchanged
    # record event
    events, _ = read_events(session.events_path)
    assert events[-1] == {
        "utc": FIXED,
        "type": "record",
        "record": 1,
        "kind": "shot",
        "verdict": "pass",
    }


def test_missed_round_trip(session: Session) -> None:
    session.allocate_record("shot")
    number = session.allocate_record("missed")
    rec = missed_record(number)
    (res,) = write_all(session, rec)
    assert res.ok, res.error
    assert res.path == session.records_dir / "0002_missed"
    assert sorted(p.name for p in res.path.iterdir()) == [
        "detector.npy",
        "labels.json",
        "link.txt",
        "missed.json",
        "radar.npy",
    ]
    det = np.load(res.path / "detector.npy")
    assert det.dtype == np.dtype("<f4") and det.ndim == 1
    back = read_missed(res.path)
    assert back.to_json() == rec.to_json()
    np.testing.assert_array_equal(back.radar.samples, rec.radar.samples)
    np.testing.assert_array_equal(back.detector.values, rec.detector.values)
    assert back.labels == rec.labels
    events, _ = read_events(session.events_path)
    assert events[-1]["type"] == "record" and events[-1]["verdict"] is None


def test_missed_record_without_data(session: Session) -> None:
    rec = missed_record(session.allocate_record("missed"))
    rec.radar.samples = None
    rec.radar.status = "none"
    rec.detector.values = None
    rec.status = "failed"
    (res,) = write_all(session, rec)
    assert res.ok
    out = json.loads((res.path / "missed.json").read_text(encoding="utf-8"))
    assert out["radar"]["file"] is None and out["detector"]["file"] is None
    assert not (res.path / "radar.npy").exists()


def test_failure_in_the_middle_leaves_partial_and_the_number_is_not_reused(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []
    real = writer_mod._write_file

    def failing(path: Path, data: bytes) -> None:
        calls.append(path.name)
        if path.name == "radar.npy":
            raise OSError(28, "No space left on device")
        real(path, data)

    monkeypatch.setattr(writer_mod, "_write_file", failing)
    number = session.allocate_record("shot")
    rec = shot_record(number)
    w = StorageWriter(session.folder, session.events).start()
    w.submit(rec)
    assert w.wait_idle(10)
    res = w.results.get_nowait()
    assert not res.ok and "No space left" in res.error
    partial = session.records_dir / "0001_shot.partial"
    assert res.path == partial and partial.is_dir()
    assert not (partial / "shot.json").exists()  # the main JSON is written last
    assert (partial / "cam_a_0.png").exists()
    assert list_records(session.folder) == []
    events, _ = read_events(session.events_path)
    assert events[-1]["type"] == "error" and events[-1]["source"] == "storage"

    # The thread continues; the next record gets a new number.
    monkeypatch.setattr(writer_mod, "_write_file", real)
    assert session.allocate_record("shot") == 2
    w.submit(shot_record(2))
    assert w.close(10)
    assert w.results.get_nowait().ok
    data = read_session(session.folder)
    assert [r.number for r in data.records] == [2]
    assert [r.path.name for r in data.partial] == ["0001_shot.partial"]
    # A reopened session also does not use number 1 again
    session.close()
    again = Session.open(session.folder, now=lambda: FIXED)
    assert again.allocate_record("missed") == 3
    again.close()


def test_a_finished_record_is_not_overwritten(session: Session) -> None:
    rec = shot_record(session.allocate_record("shot"))
    first, second = write_all(session, rec, rec)
    assert first.ok and not second.ok
    assert "exists" in second.error


def allocated_shot(session: Session, **kw) -> ShotRecord:
    return shot_record(session.allocate_record("shot"), **kw)


def test_bad_payloads_do_not_lose_the_record(session: Session) -> None:
    """Each payload problem gives a finished record with warnings, never a lost shot (F1)."""
    bad_image = allocated_shot(session)
    bad_image.cameras["a"].frames[0].image = np.zeros((40, 64), np.uint16)
    bad_size = allocated_shot(session)
    bad_size.cameras["a"].frames[0].width = 99
    bad_radar = allocated_shot(session)
    bad_radar.radar.samples = np.full((450, 2), 9_000_000, np.int64)
    bad_n = allocated_shot(session)
    bad_n.radar.n = 10
    bad_jpeg = allocated_shot(session, jpeg_b=True)
    bad_jpeg.cameras["b"].frames[0].image = b"not a jpeg"
    no_image = allocated_shot(session)
    no_image.cameras["a"].frames[0].image = None
    bad_line = allocated_shot(session)
    bad_line.link_lines = ["a\nb"]
    good = allocated_shot(session)
    items = [bad_image, bad_size, bad_radar, bad_n, bad_jpeg, no_image, bad_line, good]
    results = write_all(session, *items)
    assert [r.ok for r in results] == [True] * 8
    assert all(r.warnings for r in results[:7]) and results[7].warnings == ()
    assert [r.number for r in list_records(session.folder)] == list(range(1, 9))
    for res in results:
        read_shot(res.path, load_images=True)  # each record can be read
    # The JSON tells the truth about the files.
    a0 = read_shot(results[0].path).cameras["a"]
    assert a0.status == "error" and a0.frames[0].status == "error"
    assert a0.frames[0].file is None and "uint8" in a0.frames[0].error
    assert not (results[0].path / "cam_a_0.png").exists()
    assert (results[0].path / "cam_b_0.png").exists()  # the other camera is kept
    assert read_shot(results[1].path).cameras["a"].frames[0].width == 64
    assert np.load(results[2].path / "radar.npy").max() == 9_000_000  # written as it is
    assert read_shot(results[3].path).radar.n == 450
    assert (results[4].path / "cam_b_0.jpg").read_bytes() == b"not a jpeg"
    assert read_shot(results[5].path).cameras["a"].frames[0].status == "error"
    assert (results[6].path / "link.txt").read_text(encoding="utf-8") == "a\nb\n"
    events, _ = read_events(session.events_path)
    errors = [e for e in events if e["type"] == "error"]
    assert len(errors) == 7 and all(e["source"] == "storage" for e in errors)
    assert len([e for e in events if e["type"] == "record"]) == 8


def test_radar_of_another_integer_type_is_written_as_i4(session: Session) -> None:
    rec = allocated_shot(session)
    rec.radar.samples = rec.radar.samples.astype(np.int64)
    (res,) = write_all(session, rec)
    assert res.ok
    assert np.load(res.path / "radar.npy").dtype == np.dtype("<i4")


def test_missing_frame_record(session: Session) -> None:
    rec = allocated_shot(session)
    f = rec.cameras["b"].frames[0]
    f.status, f.image, f.error = "missing", None, "no frame in the time limit"
    rec.cameras["b"].status = "missing"
    rec.cameras["b"].error = "no frame"
    (res,) = write_all(session, rec)
    assert res.ok
    assert not (res.path / "cam_b_0.png").exists()
    back = read_shot(res.path, load_images=True)
    assert back.cameras["b"].frames[0].file is None and back.cameras["b"].frames[0].image is None


def test_orphan_frames(session: Session) -> None:
    png = OrphanFrame("a", "2026-12-20T19:31:00.000001Z", "png-gray8", gray_image())
    jpg = OrphanFrame("b", "2026-12-20T19:31:00.000001Z", "jpeg", jpeg_bytes())
    same = OrphanFrame("a", "2026-12-20T19:31:00.000001Z", "png-gray8", gray_image(seed=9))
    results = write_all(session, png, jpg, same)
    assert all(r.ok and r.kind == "orphan" and r.number is None for r in results)
    names_ = sorted(p.name for p in session.orphans_dir.iterdir())
    assert names_ == [
        "2026-12-20T19-31-00-000001Z_a.png",
        "2026-12-20T19-31-00-000001Z_a_2.png",
        "2026-12-20T19-31-00-000001Z_b.jpg",
    ]
    assert (session.orphans_dir / names_[2]).read_bytes() == jpeg_bytes()
    events, _ = read_events(session.events_path)
    orphan_events = [e for e in events if e["type"] == "orphan_frame"]
    assert orphan_events[0] == {
        "utc": FIXED,
        "type": "orphan_frame",
        "camera": "a",
        "file": "2026-12-20T19-31-00-000001Z_a.png",
    }
    assert len(orphan_events) == 3
    assert len(read_session(session.folder).orphans) == 3


def test_callback_receives_results_in_the_writer_thread(session: Session) -> None:
    got: list[tuple[WriteResult, str]] = []
    done = threading.Event()

    def on_result(r: WriteResult) -> None:
        got.append((r, threading.current_thread().name))
        if len(got) == 2:
            done.set()
        raise RuntimeError("a bad callback must not stop the writer")

    with StorageWriter(session.folder, None, on_result=on_result) as w:
        w.submit(allocated_shot(session))
        w.submit(allocated_shot(session))
        assert done.wait(10)
    assert [r.number for r, _ in got] == [1, 2]
    assert {name for _, name in got} == {"storage-writer"}
    assert w.results.empty()
    assert (session.records_dir / "0002_shot" / "shot.json").exists()


def test_submit_after_close_and_bad_items(tmp_path: Path) -> None:
    w = StorageWriter(tmp_path).start()
    with pytest.raises(TypeError):
        w.submit("not a record")  # type: ignore[arg-type]
    assert w.close(5)
    with pytest.raises(RuntimeError):
        w.submit(shot_record(1))


def test_writer_without_reserved_partial_folder(session: Session) -> None:
    """The writer refuses a record whose .partial folder the session did not allocate (D7)."""
    (res,) = write_all(session, shot_record(12345))
    assert not res.ok and res.state is WriteState.FAILED and res.path is None
    assert "not allocated" in res.error
    assert list(session.records_dir.iterdir()) == []
    events, _ = read_events(session.events_path)
    assert events[-1]["type"] == "error" and "12345_shot.partial" in events[-1]["text"]


def test_writer_refuses_another_kind_than_allocated(session: Session) -> None:
    """A shot number given to a missed record: refused, no second folder (proof P4b)."""
    number = session.allocate_record("shot")
    (res,) = write_all(session, missed_record(number))
    assert not res.ok and "0001_missed.partial" in res.error
    assert [p.name for p in session.records_dir.iterdir()] == ["0001_shot.partial"]


def test_writer_does_not_make_a_removed_session_tree(session: Session) -> None:
    """parents=False: a removed records/ folder is not made again (proof P5)."""
    number = session.allocate_record("shot")
    shutil.rmtree(session.records_dir)
    (res,) = write_all(session, shot_record(number))
    assert not res.ok
    assert not session.records_dir.exists()


def test_png_of_full_size_is_lossless(session: Session) -> None:
    rec = allocated_shot(session)
    img = gray_image(1280, 800, seed=4)
    for f in rec.cameras["a"].frames:
        f.image, f.width, f.height = img, 1280, 800
    (res,) = write_all(session, rec)
    assert res.ok, res.error
    back = read_shot(res.path, load_images=True)
    np.testing.assert_array_equal(back.cameras["a"].frames[0].image, img)
