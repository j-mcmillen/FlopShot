"""The reader: the example session of the format, .partial folders, format versions."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from conftest import EXAMPLE

from flopshot.link.linklog import read_link_log
from flopshot.storage.labels import rewrite_labels, set_field
from flopshot.storage.reader import (
    FormatError,
    compute_counts,
    load_frame_image,
    read_record,
    read_session,
    read_shot,
)
from flopshot.storage.session import Session


def test_read_the_example_session() -> None:
    data = read_session(EXAMPLE)
    info = data.info
    assert info.session_id == "05eb487d-beff-4607-a4be-a47777c7da46"
    assert info.name == "example"
    assert info.start_utc == "2026-12-20T19:30:05.123456Z"
    assert info.end_utc == "2026-12-20T19:32:05.123456Z"
    assert info.controller is not None and info.controller["fw"] == "0.4.0"
    assert info.cameras["a"] is not None and info.cameras["a"].name == "U20CAM-9281M"
    assert info.players == ["Justin"]
    assert info.notes.location == "Garage bay"
    assert info.counts.shots == 1 and info.counts.passed == 1
    assert [e["type"] for e in data.events] == [
        "session_start",
        "controller",
        "state",
        "record",
        "session_end",
    ]
    assert data.bad_event_lines == 0
    assert [(r.number, r.kind) for r in data.records] == [(1, "shot")]
    assert data.partial == [] and data.orphans == []  # .gitkeep is not an orphan


def test_read_the_example_shot() -> None:
    rec = read_record(EXAMPLE / "records" / "0001_shot")
    assert rec.kind == "shot" and rec.number == 1
    assert rec.session_id == "05eb487d-beff-4607-a4be-a47777c7da46"
    assert rec.controller.boot == 1 and rec.controller.boot_id == 3660599584
    assert rec.controller.shot_id == 1 and rec.trigger == "radar"
    assert rec.clock is not None and rec.clock.offset_us == 1797794993973456
    assert rec.controller_record is not None and rec.controller_record["t"] == "shot"
    assert rec.controller_settings is not None and rec.controller_settings["flash_count"] == 3
    assert rec.camera_settings["a"] == {
        "mode": "trigger",
        "width": 1280,
        "height": 800,
        "format": "example",
        "exposure": None,
        "gain": None,
    }
    assert rec.verdict == "pass"
    assert rec.labels.club == "7i" and rec.labels.player == "Justin"
    # radar: <i4, (n, 2), the n of shot.json
    assert rec.radar.samples is not None
    assert rec.radar.samples.dtype == np.dtype("<i4")
    assert rec.radar.samples.shape == (rec.radar.n, 2) == (7200, 2)
    assert rec.radar.det is not None and len(rec.radar.det) == 30
    # link.txt: shot, radar x16, shot_det, shot_end
    types = [json.loads(line[1:])["t"] for line in rec.link_lines]
    assert types == ["shot"] + ["radar"] * 16 + ["shot_det", "shot_end"]
    # the link.txt lines are in link.log, as received
    received = {r.line for r in read_link_log(EXAMPLE / "link.log") if r.direction == "<"}
    assert set(rec.link_lines) <= received
    # images on request
    frame_a = rec.cameras["a"].frames[0]
    assert frame_a.image is None and frame_a.file == "cam_a_0.png"
    image = load_frame_image(EXAMPLE / "records" / "0001_shot", frame_a)
    assert isinstance(image, np.ndarray)
    assert image.dtype == np.uint8 and image.shape == (800, 1280)
    full = read_shot(EXAMPLE / "records" / "0001_shot", load_images=True)
    assert full.cameras["b"].frames[0].image.shape == (800, 1280)


def test_partial_and_unknown_folders_are_ignored(tmp_path: Path) -> None:
    folder = tmp_path / "s"
    shutil.copytree(EXAMPLE, folder)
    shutil.copytree(folder / "records" / "0001_shot", folder / "records" / "0002_shot.partial")
    (folder / "records" / "0003_shot.partial").mkdir()
    (folder / "records" / "misc").mkdir()
    data = read_session(folder)
    assert [r.number for r in data.records] == [1]
    assert [r.number for r in data.partial] == [2, 3]
    with pytest.raises(FormatError):
        read_record(folder / "records" / "0002_shot.partial")
    with pytest.raises(FormatError):
        read_record(folder / "records" / "misc")


def test_later_format_version_is_refused(tmp_path: Path) -> None:
    rec = tmp_path / "0001_shot"
    shutil.copytree(EXAMPLE / "records" / "0001_shot", rec)
    data = json.loads((rec / "shot.json").read_text(encoding="utf-8"))
    data["format_version"] = 2
    (rec / "shot.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(FormatError, match="format_version"):
        read_shot(rec)
    data["format_version"] = 1
    data["format"] = "something-else"
    (rec / "shot.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(FormatError):
        read_shot(rec)


def test_wrong_kind_is_refused(tmp_path: Path) -> None:
    rec = tmp_path / "0001_missed"
    shutil.copytree(EXAMPLE / "records" / "0001_shot", rec)
    shutil.copy(rec / "shot.json", rec / "missed.json")
    with pytest.raises(FormatError, match="kind"):
        read_record(rec)


def test_compute_counts_of_the_example() -> None:
    counts = compute_counts(EXAMPLE)
    assert counts.to_json() == json.loads((EXAMPLE / "session.json").read_text("utf-8"))["counts"]


def test_open_a_copy_of_the_example_and_change_a_label(tmp_path: Path) -> None:
    """A later restart of the app opens the session and changes the labels of a record."""
    folder = tmp_path / EXAMPLE.name
    shutil.copytree(EXAMPLE, folder)
    s = Session.open(folder, now=lambda: "2026-12-21T10:00:00.000000Z")
    assert s.allocate_record("shot") == 2
    rec_dir = folder / "records" / "0001_shot"
    rec = read_shot(rec_dir)
    utc = "2026-12-21T10:00:01.000000Z"
    rewrite_labels(rec_dir, set_field(rec.labels, "club", "8i", "browser", utc))
    assert read_shot(rec_dir).labels.club == "8i"
    # the raw files do not change
    for name in ("shot.json", "radar.npy", "cam_a_0.png", "link.txt"):
        assert (rec_dir / name).read_bytes() == (EXAMPLE / "records/0001_shot" / name).read_bytes()
    s.close()
