"""The parts that show or examine the frames of a record, with a stream window (issue #512):
the triage report, the image labels, the data set export and the last shot of the main window."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig, shot_head
from test_core_stream import club_lines, play, stream_rig

from flopshot.dataset import index as ix
from flopshot.dataset.export import export_manifest
from flopshot.labelling import review, vlm_batch
from flopshot.storage.reader import read_shot
from flopshot.triage.records import triage_session
from flopshot.triage.thumbs import record_thumbs


@pytest.fixture
def stored(tmp_path: Path) -> tuple[Rig, Any, dict[str, Any], Path]:
    """One shot on the disk: (rig, record, the ``shot`` record, the record folder)."""
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    record, _ = play(rig, lines)
    rig.written()
    (folder,) = list((rig.session.folder / "records").iterdir())
    return rig, record, shot_head(lines), folder


def lit(record: Any, camera: str) -> list[int]:
    return [f.frame for f in record.cameras[camera].frames if f.ball_flashes or f.club_flashes]


def test_the_triage_report_shows_the_frames_with_a_flash(stored: Any) -> None:
    rig, record, head, _ = stored
    (triaged,) = triage_session(rig.session.folder).records
    for c in ("a", "b"):
        facts = triaged.cameras[c]
        total = len(record.cameras[c].frames)
        assert facts.frames_ok == facts.frames_expected == total
        assert facts.frame_files == tuple(f"cam_{c}_{k}.png" for k in lit(record, c))
        outside = len(record.cameras[c].stream.ball_outside)
        assert len(facts.flash_us) == len(head["flash_us"]) - outside
    thumbs = record_thumbs(rig.session.folder, triaged)
    assert [(t.camera, t.frame) for t in thumbs] == [
        (c, k) for c in ("a", "b") for k in lit(record, c)
    ]
    assert not [c.code for c in triaged.causes if c.code.startswith("frame_file")]


def test_the_label_tools_get_the_frames_with_a_flash(stored: Any) -> None:
    _, record, _, folder = stored
    want = [(c, k) for c in ("a", "b") for k in lit(record, c)]
    assert review.record_frames(folder) == want
    again = read_shot(folder)
    assert [t.key for t in vlm_batch.record_frames(folder, again)] == want
    # A frame that the user names is given, also a dark one.
    assert [t.key for t in vlm_batch.record_frames(folder, again, [("a", 0)])] == [("a", 0)]


def test_the_export_has_the_flashes_of_each_frame(stored: Any, tmp_path: Path) -> None:
    rig, record, _, _ = stored
    found = ix.DataIndex(rig.session.folder.parent).records([rig.session.folder])
    result = export_manifest(found, tmp_path / "out", copy_files=False)
    assert result.count == 1 and not result.skipped
    text = (tmp_path / "out" / "manifest.jsonl").read_text("utf-8")
    frames = [f for f in json.loads(text)["capture"]["frames"] if f["camera"] == "a"]
    assert len(frames) == len(record.cameras["a"].frames)
    for entry, f in zip(frames, record.cameras["a"].frames, strict=True):
        assert (entry["open_us"], entry["close_us"]) == (f.open_us, f.close_us)
        assert [x["flash"] for x in entry["ball_flashes"]] == [x.flash for x in f.ball_flashes]
        assert entry["trigger_us"] is None


def test_the_export_tells_how_far_the_flash_lists_can_be_trusted(
    stored: Any, tmp_path: Path
) -> None:
    rig, record, _, _ = stored
    found = ix.DataIndex(rig.session.folder.parent).records([rig.session.folder])
    export_manifest(found, tmp_path / "out", copy_files=False)
    capture = json.loads((tmp_path / "out" / "manifest.jsonl").read_text("utf-8"))["capture"]
    for c in ("a", "b"):
        info = record.cameras[c].stream.to_json()
        assert capture["stream"][c] == {
            "shutter_source": "edges",
            "open_rule": "exposure_setting",
            "frame_delay_source": "light",
            "light": info["light"],
            "frames_missing": 0,
            "flashes_outside": info["flashes_outside"],
        }
        assert info["light"]["lit_without_flash"] == info["light"]["flash_without_light"] == 0
        frames = [f for f in capture["frames"] if f["camera"] == c]
        want = [(f.level, f.light) for f in record.cameras[c].frames]
        assert [(f["level"], f["light"]) for f in frames] == want


def test_the_main_frame_has_the_most_ball_flashes(stored: Any) -> None:
    _, record, _, _ = stored
    for c in ("a", "b"):
        main = record.cameras[c].main_frame()
        assert len(main.ball_flashes) == max(len(f.ball_flashes) for f in record.cameras[c].frames)
