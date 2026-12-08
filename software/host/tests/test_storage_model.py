"""The JSON of the model objects: exactly the fields and the key order of the format."""

from __future__ import annotations

import json
import subprocess
import sys

import numpy as np
from conftest import EXAMPLE
from test_storage_factory import missed_record, shot_record

from flopshot.link.clock import AppClock, ClockRelation, ClockSample
from flopshot.storage.model import (
    ClockInfo,
    FrameRecord,
    Labels,
    OrphanFrame,
    SessionInfo,
    SessionNotes,
    ShotRecord,
)

SHOT = EXAMPLE / "records" / "0001_shot"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_example_shot_json_round_trip_is_exact() -> None:
    data = load(SHOT / "shot.json")
    out = ShotRecord.from_json(data).to_json()
    assert out == data
    assert list(out) == list(data)  # key order of the example
    assert list(out["cameras"]["a"]["frames"][0]) == list(data["cameras"]["a"]["frames"][0])
    assert list(out["radar"]) == list(data["radar"])


def test_example_labels_and_session_round_trip_is_exact() -> None:
    labels = load(SHOT / "labels.json")
    assert Labels.from_json(labels).to_json() == labels
    assert list(Labels.from_json(labels).to_json()) == list(labels)
    session = load(EXAMPLE / "session.json")
    out = SessionInfo.from_json(session).to_json()
    assert out == session
    assert list(out) == list(session)


def test_shot_json_has_the_fields_of_section_5_1_and_no_payload() -> None:
    rec = shot_record(jpeg_b=True, frames=2)
    out = rec.to_json()
    assert list(out) == [
        "format",
        "format_version",
        "kind",
        "record",
        "session_id",
        "created_utc",
        "app",
        "controller",
        "trigger",
        "clock",
        "pc_times",
        "controller_record",
        "settings",
        "cameras",
        "radar",
        "checks",
    ]
    assert out["format"] == "flopshot-record" and out["format_version"] == 1
    assert out["kind"] == "shot" and out["record"] == 1
    assert list(out["controller"]) == ["fw", "proto", "boot", "boot_id", "shot_id"]
    assert list(out["settings"]) == ["controller", "cameras"]
    assert list(out["settings"]["cameras"]) == ["a", "b"]
    frames_b = out["cameras"]["b"]["frames"]
    assert [f["file"] for f in frames_b] == ["cam_b_0.jpg", "cam_b_1.jpg"]
    assert out["cameras"]["a"]["frames"][1]["file"] == "cam_a_1.png"
    assert out["radar"]["file"] == "radar.npy"
    text = json.dumps(out)  # no numpy array or bytes in the JSON
    assert "image" not in text and "samples" not in text
    assert "labels" not in out and "link_lines" not in out


def test_missed_json_fields_of_section_8() -> None:
    out = missed_record().to_json()
    assert list(out) == [
        "format",
        "format_version",
        "kind",
        "record",
        "session_id",
        "created_utc",
        "app",
        "controller",
        "clock",
        "press_utc",
        "dump_record",
        "dump_end",
        "radar",
        "detector",
        "status",
    ]
    assert out["kind"] == "missed"
    assert "det" not in out["radar"] and "det_first_us" not in out["radar"]
    assert out["detector"] == {
        "file": "detector.npy",
        "block_us": 5000,
        "first_us": 1_000_000,
        "n": 20,
    }
    assert out["controller"]["shot_id"] is None


def test_frame_without_image_has_no_file() -> None:
    f = FrameRecord(frame=0, status="missing", error="no frame in the time limit")
    assert f.to_json("a")["file"] is None
    assert f.to_json("a")["flash_us"] == []


def test_missing_camera_object_is_written_as_missing() -> None:
    rec = shot_record()
    del rec.cameras["b"]
    cam_b = rec.to_json()["cameras"]["b"]
    assert cam_b["status"] == "missing" and cam_b["frames"] == []


def test_clock_info_from_relation_matches_link_record() -> None:
    clock = AppClock(perf_ns=0, utc_ns=1_797_795_005_123_456_000)
    rel = ClockRelation.from_samples(
        [ClockSample(t1_ns=10_000_000, t2_ns=10_400_000, now_us=9_150)], 1, 7, 0
    )
    info = ClockInfo.from_relation(rel, clock)
    assert info.to_json() == rel.to_record(clock)


def test_unknown_fields_are_kept() -> None:
    data = load(SHOT / "shot.json")
    rec = ShotRecord.from_json(data)
    assert rec.extra == {"_example": "SYNTHETIC DATA. Not from a camera or a radar."}
    labels = Labels.from_json({**load(SHOT / "labels.json"), "later_field": 5})
    assert labels.to_json()["later_field"] == 5


def test_session_notes_ball_and_camera_settings_are_optional_fields() -> None:
    data = load(EXAMPLE / "session.json")
    info = SessionInfo.from_json(data)
    assert info.notes.ball is None and "ball" not in info.to_json()["notes"]
    info.notes = SessionNotes("bay", "LED", "0.6 m", "", ball="radar")
    info.camera_settings = {"a": {"exposure": -8, "gain": 4}}
    out = info.to_json()
    assert out["notes"]["ball"] == "radar"
    assert out["cameras"]["a"]["settings"] == {"exposure": -8, "gain": 4}
    assert "settings" not in out["cameras"]["b"]
    again = SessionInfo.from_json(out)
    assert again.camera_settings["a"] == {"exposure": -8, "gain": 4}
    assert again.notes.ball == "radar"
    assert again.controller is not None and again.controller["fw"] == "0.4.0"


def test_orphan_file_name() -> None:
    o = OrphanFrame("b", "2026-12-20T19:30:05.123456Z", "png-gray8", np.zeros((2, 2), np.uint8))
    assert o.file_name() == "2026-12-20T19-30-05-123456Z_b.png"


def test_storage_does_not_import_qt() -> None:
    code = (
        "import sys, flopshot.storage, flopshot.storage.writer, flopshot.storage.reader; "
        "qt = ('PySide6', 'pyqtgraph', 'shiboken6'); "
        "bad = [m for m in sys.modules if m.split('.')[0] in qt]; "
        "sys.exit(1 if bad else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_rewrites_keep_unknown_nested_fields(tmp_path) -> None:  # noqa: ANN001
    """F2 / probe p2: fields of a later version, one level down, survive the rewrites."""
    import shutil

    from flopshot.storage import labels as lb
    from flopshot.storage.reader import read_labels
    from flopshot.storage.session import Session

    session = tmp_path / EXAMPLE.name
    shutil.copytree(EXAMPLE, session)
    record = session / "records" / "0001_shot"
    labels = load(record / "labels.json")
    labels["reports"]["club_wrong"] = True
    labels["history"][0]["by"] = "operator-2"
    (record / "labels.json").write_text(json.dumps(labels), encoding="utf-8")
    changed = lb.set_field(read_labels(record), "club", "8i", "key", "2026-12-20T19:31:00.000000Z")
    undone = lb.undo(changed, "2026-12-20T19:31:01.000000Z")
    lb.rewrite_labels(record, undone)
    after = load(record / "labels.json")
    assert after["reports"] == {"false_trigger": False, "bad_capture": False, "club_wrong": True}
    assert after["history"][0]["by"] == "operator-2"

    data = load(session / "session.json")
    data["app"]["build"] = "nightly"
    data["notes"]["temperature"] = "5 C"
    data["cameras"]["a"]["fw"] = "1.2"
    data["counts"]["orphans"] = 3
    (session / "session.json").write_text(json.dumps(data), encoding="utf-8")
    Session.open(session).end()
    after = load(session / "session.json")
    assert after["app"]["build"] == "nightly"
    assert after["notes"]["temperature"] == "5 C"
    assert after["cameras"]["a"]["fw"] == "1.2"
    assert list(after["cameras"]["a"])[:3] == ["name", "path", "serial"]
    assert after["counts"]["orphans"] == 3
