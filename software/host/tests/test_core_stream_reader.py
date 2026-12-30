"""A shot with the frames of the camera reader (issue #603): JPEG data with a turn, the times of the
frame clock, and no shutter edges (``camera_sync`` ``strobe``)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import Rig, shot_head
from test_core_stream import CLUB, STREAM, club_lines, play, records, true_flashes

from flopshot.analysis import frames as fr
from flopshot.analysis.streamflash import with_flash_times
from flopshot.cameras.jpeg import JpegImage
from flopshot.core import shots
from flopshot.core.frame_pictures import grey_picture
from flopshot.core.stream import CameraMemory
from flopshot.link.clock import parse_utc
from flopshot.link.protocol import dumps_record
from flopshot.sim.stream import StreamShutters
from flopshot.storage.model import ShotRecord
from flopshot.storage.reader import read_shot

#: The setting -6 of the bench: the shutter is always open. A frame arrives 16 ms after its end.
OPEN = StreamShutters(exposure_us=8290, delay_us=24_000)


def rig_of(tmp_path: Path, exposure: float = -6.0) -> Rig:
    rig = Rig(tmp_path, modes=dict(STREAM))  # type: ignore[arg-type]
    rig.ready()
    for c in ("a", "b"):
        rig.frames.controls[c]["exposure"] = exposure  # type: ignore[index]
    return rig


def without_edges(lines: list[str]) -> list[str]:
    head = shot_head(lines)
    for c in ("a", "b"):
        head[f"shutter_{c}"].update(edges=0, edge_us=[], edge_level=[], open_us=None)
    return [dumps_record(head), *lines[1:]]


def shot(tmp_path: Path, **args: Any) -> tuple[Rig, ShotRecord, dict[str, Any]]:
    rig = rig_of(tmp_path)
    lines = without_edges(club_lines(rig, OPEN))
    r, _ = play(rig, lines, OPEN, start_s=3.5, **{"reader": "jpeg", **args})
    return rig, r, shot_head(lines)


def frame_lists(r: ShotRecord, camera: str, name: str) -> list[list[int]]:
    return [[b.flash for b in getattr(f, name)] for f in r.cameras[camera].frames]


@pytest.mark.parametrize("rotation", [0, 180])
def test_the_lists_the_times_and_the_files(tmp_path: Path, rotation: int) -> None:
    rig, r, head = shot(tmp_path, rotation=rotation)
    assert r.format_version == (3 if rotation else 2) and r.checks["verdict"] == "pass"
    for c in ("a", "b"):
        cam, info = r.cameras[c], r.cameras[c].stream
        assert (info.shutter_source, info.delay_source) == ("frame_clock", "light")
        assert info.light_disagrees == 0 and info.frames_missing == 0
        assert info.missing_period_source == "frame_clock"
        assert info.period_us == pytest.approx(8290, abs=0.5)
        for key, name in (("flash_us", "ball_flashes"), ("club_flash_us", "club_flashes")):
            truth = true_flashes(head, key, c, OPEN)
            want = [n for _, n in sorted(truth.items(), key=lambda i: i[1])]
            assert [n for n in frame_lists(r, c, name) if n] == want
        for f in cam.frames:
            assert f.frame_time_source == "frame_clock"
            # The exposure ends 0.2 ms before the frame time; the app got the frame later.
            line_us = parse_utc(f.frame_time_utc or "") - r.clock.offset_us
            assert abs(line_us - 200 - f.close_us) < 1500
            assert parse_utc(f.frame_utc or "") - parse_utc(f.frame_time_utc or "") == 15_510
            assert isinstance(f.image, JpegImage) and f.file_rotation == rotation
        assert fr.image_flashes(r, c) is not None and fr.lit_frames(r, c)
    rig.written()
    folder = rig.session.records_dir / "0001_shot"
    stored = read_shot(folder, load_images=True)
    for c in ("a", "b"):
        for f, g in zip(r.cameras[c].frames, stored.cameras[c].frames, strict=True):
            assert (folder / g.file).read_bytes() == bytes(f.image)
            np.testing.assert_array_equal(grey_picture(g.image), grey_picture(f.image))
        assert stored.cameras[c].to_json(c) == r.cameras[c].to_json(c)


@pytest.mark.parametrize("rotation", [0, 180])
def test_the_grey_twin_gives_the_same_record(tmp_path: Path, rotation: int) -> None:
    results = []
    for kind in ("jpeg", "grey"):
        _, r, _ = shot(tmp_path / kind, reader=kind, rotation=rotation)
        out = {c: r.cameras[c].to_json(c) for c in ("a", "b")}
        for c in ("a", "b"):
            for f in out[c]["frames"]:
                for key in ("file", "encoding", "file_rotation"):
                    f.pop(key, None)
                f.pop("level")  # another measure: 1/8 decode, each 8th pixel
        results.append((out, r.checks))
    assert results[0] == results[1]


def test_the_analysis_of_a_stored_record_finds_the_same(tmp_path: Path) -> None:
    _, r, _ = shot(tmp_path)
    old = copy.deepcopy(r)
    for cam in old.cameras.values():
        cam.stream.shutter_source = "none"
        cam.stream.ball_outside, cam.stream.club_outside = [], []
        for f in cam.frames:
            f.open_us = f.close_us = None
            f.flash_us, f.ball_flashes, f.club_flashes = [], [], []
    again = with_flash_times(old)
    for c in ("a", "b"):
        assert again.cameras[c].to_json(c) == r.cameras[c].to_json(c)


def test_a_lost_frame_and_a_frame_without_a_time(tmp_path: Path) -> None:
    rig = rig_of(tmp_path)
    head = shot_head(without_edges(club_lines(rig, OPEN)))
    k = OPEN.exposure_at("a", head["flash_us"][2] + 6)
    n = OPEN.exposure_at("b", head["flash_us"][2] + 6)
    _, r, head = shot(tmp_path / "x", lost={("a", k)}, no_clock={("b", n)})
    a, b = r.cameras["a"], r.cameras["b"]
    gone = true_flashes(head, "flash_us", "a", OPEN)[k]
    assert a.stream.shutter_source == "frame_clock" and a.stream.frames_missing == 1
    assert [o.flash for o in a.stream.ball_outside if o.reason == "no_frame"] == gone
    seen = [x for lists in frame_lists(r, "a", "ball_flashes") for x in lists]
    assert sorted([*seen, *gone]) == list(range(8))
    # Only one place is free for the frame without a time of the frame clock.
    assert b.stream.shutter_source == "frame_clock" and b.stream.delay_source == "light"
    (f,) = [f for f in b.frames if f.frame_time_source is None]
    assert f.frame_time_utc is None and f.ball_flashes


def test_a_shot_without_club_flashes_has_its_lists(tmp_path: Path) -> None:
    """Before, 2 or 3 frames with flashes were not sufficient (``few_frames``)."""
    rig = rig_of(tmp_path)
    settings = {**CLUB, "club_flash_count": 0, "flash_count": 3, "flash_period_us": 6000}
    lines = without_edges(rig.lines(1, 5.0, settings=settings, stream=OPEN, mic_s=0.034))
    r, _ = play(rig, lines, OPEN, start_s=3.5, reader="jpeg", rotation=180)
    head = shot_head(lines)
    assert len(head["flash_us"]) == 3
    for c in ("a", "b"):
        info = r.cameras[c].stream
        assert (info.shutter_source, info.delay_source) == ("frame_clock", "light")
        want = [n for _, n in sorted(true_flashes(head, "flash_us", c, OPEN).items())]
        assert [n for n in frame_lists(r, c, "ball_flashes") if n] == want


def test_the_shutter_edges_and_the_frame_clock_agree(tmp_path: Path) -> None:
    shutters = StreamShutters(delay_us=24_000)
    rig = rig_of(tmp_path, -7.0)
    lines = club_lines(rig, shutters)
    for light, source in ((True, "light"), (False, "frame_clock")):
        rig = rig_of(tmp_path / source, -7.0)
        r, _ = play(rig, lines, shutters, reader="jpeg", light=light)
        info = r.cameras["a"].stream
        assert (info.shutter_source, info.delay_source) == ("edges", source)
        assert abs(info.frame_delay_us - 8031) < 100


def test_the_core_decodes_the_levels_a_few_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    real = shots.mean_level
    monkeypatch.setattr(shots, "mean_level", lambda p: calls.append(1) or real(p))
    rig = rig_of(tmp_path)
    lines = without_edges(club_lines(rig, OPEN))
    rig.stream_frames(OPEN, lines, 3.5, 5.4, reader="jpeg")
    rig.feed(lines, at_s=5.27)
    for k in range(12):
        before = len(calls)
        rig.at(5.28 + k * 0.01)
        assert len(calls) - before <= 2 * shots.LEVELS_EACH_CALL
    assert records(rig) and len(calls) >= 48


def test_the_memory_of_a_camera_is_for_one_source() -> None:
    memory = CameraMemory()
    memory.use_source(False)
    memory.delay_us, memory.shortest_us = 14_000.0, 8000.0
    memory.use_source(False)
    assert memory.delay_us == 14_000.0
    memory.use_source(True)
    assert memory.delay_us is None and memory.shortest_us is None


def test_the_state_of_the_reader_is_no_change_of_the_settings() -> None:
    """The reader renews its measured rate and its lost frames each second."""
    memory = CameraMemory()
    memory.use_settings({"exposure": -6.0, "fps": None, "frames_lost": 0}, 1)
    memory.edges_us = 8290.0
    memory.use_settings({"exposure": -6.0, "fps": 120.6, "frames_lost": 3}, 2)
    assert memory.edges_us == 8290.0 and memory.since_ns == 0
    memory.use_settings({"exposure": -7.0, "fps": 120.6, "frames_lost": 3}, 3)
    assert memory.edges_us is None and memory.since_ns == 3


def test_the_delay_to_the_frame_clock_is_not_kept(tmp_path: Path) -> None:
    rig, r, _ = shot(tmp_path)
    assert r.cameras["a"].stream.delay_source == "light"
    memory = rig.core.assembly._memory["a"]
    assert memory.delay_us is None and memory.reader is True
    assert memory.shortest_us == pytest.approx(8290, abs=1)
