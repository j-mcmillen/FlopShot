"""A camera thread that is late when the record of a shot is completed (issue #688): the record
waits for the frames of its window, and it tells why frames are missing."""

from __future__ import annotations

import random
from collections import deque
from dataclasses import replace
from itertools import takewhile
from pathlib import Path
from typing import Any

import pytest
from core_rig import BOOT, Rig, S, relation, shot_head
from test_core_stream import CLUB, SHUTTERS, club_lines, records, stream_rig, true_flashes
from test_core_stream_reader import OPEN, rig_of, without_edges

from flopshot.cameras.interface import Frame
from flopshot.cameras.ring import RingLimits
from flopshot.core.clock import best_relation
from flopshot.core.stream import MISSING_TEXT
from flopshot.link.client import ClockMeasured
from flopshot.storage.model import ShotRecord, StreamInfo


class LateCameras:
    """The queue of the camera reader and the camera thread of each camera, with the clock of the
    test. A frame comes into the ring when its thread runs, with its own time."""

    def __init__(self, rig: Rig, queue_frames: int = 256) -> None:
        self.rig, self.queue_frames = rig, queue_frames
        self.queues: dict[str, deque[Frame]] = {"a": deque(), "b": deque()}
        self.lost_before = {"a": 0, "b": 0}
        self.paused_until = {"a": 0.0, "b": 0.0}
        self.lost: list[Frame] = []
        self._push = rig.frames.push

    def make(self, *args: Any, **kwargs: Any) -> dict[str, dict[int, Frame]]:
        """As ``Rig.stream_frames``, but the frames wait for their time."""
        self.rig.frames.push = lambda f: self.queues[f.camera].append(f) or []  # type: ignore
        try:
            return self.rig.stream_frames(*args, **kwargs)
        finally:
            self.rig.frames.push = self._push  # type: ignore[method-assign]

    def run(self, now_s: float) -> None:
        """The reader takes the frames up to ``now_s``; a thread without a pause gives them on."""
        for c, queue in self.queues.items():
            came = list(takewhile(lambda f: (f.arrival_ns or f.t_ns) <= now_s * 1e9, queue))
            for frame in came[: max(0, len(came) - self.queue_frames)]:  # the queue is full
                queue.popleft()
                self.lost.append(frame)
                self.lost_before[c] += 1
            if now_s < self.paused_until[c]:
                continue
            for frame in came[-self.queue_frames :]:
                queue.popleft()
                n, self.lost_before[c] = self.lost_before[c], 0
                self._push(replace(frame, lost_before=frame.lost_before + n) if n else frame)


def run_to(rig: Rig, cameras: LateCameras, start_s: float, stop_s: float) -> None:
    for k in range(round((stop_s - start_s) / 0.05) + 1):
        cameras.run(start_s + 0.05 * k)
        rig.at(start_s + 0.05 * k)


def seen_flashes(r: ShotRecord, camera: str) -> tuple[list[int], list[int]]:
    frames = r.cameras[camera].frames
    return (
        sorted(b.flash for f in frames for b in f.ball_flashes),
        sorted(b.flash for f in frames for b in f.club_flashes),
    )


@pytest.mark.parametrize("pause_s", [0.45, 0.6, 1.8])
@pytest.mark.parametrize("reader", [None, "jpeg"])
def test_the_record_waits_for_a_late_camera_thread(
    tmp_path: Path, pause_s: float, reader: str | None
) -> None:
    shutters = SHUTTERS if reader is None else OPEN
    rig = stream_rig(tmp_path) if reader is None else rig_of(tmp_path)
    lines = club_lines(rig, shutters)
    lines = lines if reader is None else without_edges(lines)
    cameras = LateCameras(rig)
    cameras.make(shutters, lines, 3.5, 8.0, reader=reader)
    cameras.run(5.03)
    cameras.paused_until["a"] = 5.03 + pause_s  # the ball flashes are in the queue only
    rig.feed(lines, at_s=5.27)
    run_to(rig, cameras, 5.3, 7.2)
    (r,) = records(rig)
    for c in ("a", "b"):
        cam = r.cameras[c]
        assert (cam.status, cam.error, cam.stream.frames_missing) == ("ok", None, 0)
        assert cam.stream.missing_reason is None
        assert cam.frames[-1].close_us >= cam.stream.to_us - shutters.period_us
    assert r.checks["verdict"] == "pass"


def test_a_camera_in_time_gets_no_longer_wait(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    cameras = LateCameras(rig)
    cameras.make(SHUTTERS, lines, 4.5, 6.0)
    cameras.run(5.27)
    rig.feed(lines, at_s=5.27)
    radar_s = shot_head(lines)["radar_us"] / 1e6
    for after in (0.36, 0.371):
        cameras.run(radar_s + after)
        rig.at(radar_s + after)
        assert len(records(rig)) == (after > 0.37)


def test_a_bad_clock_measurement_does_not_replace_a_good_one() -> None:
    """Issue #561: one measurement with a round trip of 46.6 ms moved the frame times by 16 ms."""
    good = relation(offset_ns=0, measured_ns=0)
    bad = replace(good, offset_ns=16_000_000, rtt_ns=46_638_000, measured_ns=10 * S)
    usual = replace(good, rtt_ns=2_000_000, measured_ns=40 * S)
    assert best_relation(None, bad, 10 * S) is bad
    assert best_relation(good, bad, 10 * S) is good
    assert best_relation(good, usual, 40 * S) is usual  # the clocks can drift 2 ms in 40 s
    late = replace(bad, measured_ns=600 * S)
    assert best_relation(good, late, 600 * S) is late  # an old one is not good any more
    # The app clock stopped for 60 s (a sleep of the computer): the old relation only looks good.
    step = replace(good, offset_ns=60 * S, rtt_ns=3_000_000, measured_ns=S)
    assert best_relation(good, step, S) is step
    other = replace(bad, generation=good.generation + 1)  # the controller started again
    assert best_relation(good, other, 10 * S) is other


def test_a_shot_after_a_bad_clock_measurement_has_its_times(tmp_path: Path) -> None:
    rig = rig_of(tmp_path)
    lines = without_edges(club_lines(rig, OPEN))
    bad = replace(relation(measured_ns=3 * S), offset_ns=16_000_000, rtt_ns=46_638_000)
    rig.clock.set_ns(3 * S)
    rig.core.handle(ClockMeasured(3 * S, bad))
    rig.stream_frames(OPEN, lines, 3.5, 5.6, reader="jpeg")
    rig.feed(lines, at_s=5.6)
    (r,) = records(rig)
    assert r.clock.rtt_us == 200
    for c in ("a", "b"):
        assert r.cameras[c].stream.shutter_source == "frame_clock"
        assert seen_flashes(r, c) == (list(range(8)), list(range(5)))


def late_shot(rig: Rig, pause_s: float, late: str = "a") -> tuple[LateCameras, list[str]]:
    lines = club_lines(rig)
    cameras = LateCameras(rig)
    cameras.make(SHUTTERS, lines, 4.5, 8.0)
    cameras.run(5.05)
    for c in late:
        cameras.paused_until[c] = 5.05 + pause_s
    rig.feed(lines, at_s=5.27)
    return cameras, lines


def test_a_silent_camera_does_not_block_the_record(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path)
    cameras, _ = late_shot(rig, 60.0)
    run_to(rig, cameras, 5.3, 7.2)
    assert not records(rig)  # 2 s after ``shot_end``, and 0.1 s
    run_to(rig, cameras, 7.25, 7.45)
    (r,) = records(rig)
    a, b = r.cameras["a"], r.cameras["b"]
    assert a.status == "partial" and a.stream.missing_reason == "reader_late"
    assert a.stream.frames_missing > 10
    assert "frames of the window are missing: the camera thread was late" in a.error
    assert (b.status, b.stream.missing_reason) == ("ok", None)
    # The record has the new field also on the disk.
    assert StreamInfo.from_json(a.stream.to_json()) == a.stream
    assert a.stream.to_json()["frames_missing_reason"] == "reader_late"


def test_all_threads_stop_and_the_core_runs_first(tmp_path: Path) -> None:
    """After a stop of 2.1 s (the queue has 2.12 s), the limit is over at the first tick of the
    core. The camera threads give the frames of their queues directly after it."""
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    cameras = LateCameras(rig)
    cameras.make(SHUTTERS, lines, 4.5, 8.0)
    cameras.run(5.18)
    rig.feed(lines, at_s=5.27)
    rig.at(7.28)
    assert not records(rig)
    cameras.run(7.28)
    rig.at(7.33)
    (r,) = records(rig)
    for c in ("a", "b"):
        assert (r.cameras[c].status, r.cameras[c].stream.frames_missing) == ("ok", 0)


def test_a_camera_that_is_gone_is_not_waited_for(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path)
    cameras, _ = late_shot(rig, 60.0)
    rig.frames.is_connected["a"] = False
    run_to(rig, cameras, 5.3, 5.45)
    (r,) = records(rig)
    a = r.cameras["a"]
    assert a.stream.missing_reason == "disconnected" and a.status == "partial"
    assert a.error.startswith("camera A is not connected; ")
    assert a.error.endswith(MISSING_TEXT["disconnected"])


@pytest.mark.parametrize("reason", ["disconnected", "mode_changed"])
def test_the_error_has_the_reason_when_the_camera_is_back(tmp_path: Path, reason: str) -> None:
    """Camera A is away from 5.3 s to 5.9 s while the record waits for camera B."""
    rig = stream_rig(tmp_path)
    cameras, _ = late_shot(rig, 60.0, "ab")
    cameras.paused_until["b"] = 6.2
    if reason == "disconnected":
        rig.frames.is_connected["a"] = False
    else:
        rig.frames.modes["a"] = "trigger"
    run_to(rig, cameras, 5.3, 5.85)
    rig.frames.is_connected["a"], rig.frames.modes["a"] = True, "stream"
    run_to(rig, cameras, 5.9, 6.3)
    (r,) = records(rig)
    a, b = r.cameras["a"], r.cameras["b"]
    assert a.stream.missing_reason == reason and a.status == "partial"
    assert a.error.endswith(f"frames of the window are missing: {MISSING_TEXT[reason]}")
    assert (b.status, b.stream.missing_reason) == ("ok", None)


def test_the_record_names_the_loss_of_the_reader(tmp_path: Path) -> None:
    rig = rig_of(tmp_path)
    lines = without_edges(club_lines(rig, OPEN))
    k = OPEN.exposure_at("a", shot_head(lines)["flash_us"][2] + 6)
    rig.stream_frames(OPEN, lines, 3.5, 5.6, reader="jpeg", lost={("a", k)})
    rig.feed(lines, at_s=5.6)
    (r,) = records(rig)
    a = r.cameras["a"].stream
    assert (a.frames_missing, a.missing_reason) == (1, "reader_lost")
    assert r.cameras["b"].stream.missing_reason is None


def test_the_record_names_the_frames_that_left_the_ring(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path, ring=RingLimits(stream_keep_s=0.3))
    lines = club_lines(rig)
    rig.stream_frames(SHUTTERS, lines, 4.0, 5.4)
    rig.at(5.4)  # the frames before 5.1 s leave the ring
    rig.feed(lines)
    (r,) = records(rig)
    assert r.cameras["a"].stream.missing_reason == "ring"


def test_a_first_frame_inside_the_window_is_no_loss_of_the_ring(tmp_path: Path) -> None:
    """The camera connected again during the window, and its frames go on with the number 500. No
    frame of the window left the ring: the reason is not known."""
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    rig._seq.update(a=500, b=500)
    rig.stream_frames(SHUTTERS, lines, 5.05, 5.6)
    rig.feed(lines, at_s=5.6)
    (r,) = records(rig)
    for c in ("a", "b"):
        cam = r.cameras[c]
        assert cam.status == "partial" and cam.stream.missing_reason is None
        assert cam.error.endswith("frames of the window are missing")


def test_the_record_names_the_frames_that_left_between_two_looks(tmp_path: Path) -> None:
    """The core stops in the window for longer than the time of the ring."""
    rig = stream_rig(tmp_path, ring=RingLimits(stream_keep_s=0.1))
    lines = club_lines(rig)
    rig.stream_frames(SHUTTERS, lines, 4.9, 5.05)
    rig.feed(lines, at_s=5.05)
    rig.stream_frames(SHUTTERS, lines, 5.05, 5.25)
    rig.at(5.25)  # the frames before 5.15 s left
    rig.stream_frames(SHUTTERS, lines, 5.25, 5.45)
    rig.at(5.3)
    rig.at(5.46)
    (r,) = records(rig)
    assert r.cameras["a"].stream.missing_reason == "ring"


@pytest.mark.parametrize("end_s", [5.28, 5.68])
def test_the_end_of_the_session_does_not_wait(tmp_path: Path, end_s: float) -> None:
    """Also after the end of the window, when the record waits for a late camera thread."""
    rig = stream_rig(tmp_path)
    cameras, _ = late_shot(rig, 60.0)
    run_to(rig, cameras, 5.28, end_s)
    rig.core.assembly.close_all("session_end", force=True)
    (r,) = records(rig)
    a, b = r.cameras["a"], r.cameras["b"]
    assert a.stream.missing_reason == "session_end" and a.status == "partial"
    assert (b.status, b.stream.missing_reason) == ("ok", None)  # its window is complete


def test_a_window_that_is_not_over_is_no_end_of_the_session(tmp_path: Path) -> None:
    """A wrong relation of the clocks puts the window 60 s later: the reason is not known."""
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    rig.core._relations[BOOT] = relation(offset_ns=60 * S)
    rig.feed(lines, at_s=5.27)
    for t in (7.3, 7.45):
        rig.at(t)
    (r,) = records(rig)
    for c in ("a", "b"):
        assert (r.cameras[c].status, r.cameras[c].stream.missing_reason) == ("missing", None)


def test_50_shots_with_random_pauses_lose_no_lit_frame(tmp_path: Path) -> None:
    """Full swings in sequence: a shot each 3 s, the frames of the camera reader without shutter
    edges. The threads of the two cameras and the thread of the core stop at random times for up to
    1.2 s. Some pauses are longer than the limit: the record then names the loss."""
    shots, every_s = 50, 3.0
    rng = random.Random(688)
    rig = rig_of(tmp_path)
    cameras = LateCameras(rig)
    settings = {**CLUB, "club_flash_count": 4, "club_flash_period_us": 1750}
    settings.update(flash_count=8, flash_period_us=3500)
    heads: list[dict[str, Any]] = []
    feeds: list[tuple[float, list[str]]] = []
    for n in range(shots):
        at = 5.0 + every_s * n
        lines = without_edges(rig.lines(n + 1, at, settings=settings, stream=OPEN, mic_s=0.034))
        heads.append(shot_head(lines))
        feeds.append((at + 0.27, lines))
    feeds_all = [lines for _, lines in feeds]
    long = {7, 23, 41}  # the camera thread of A stops for longer than the record waits
    pauses = []
    for n in range(shots):
        at = 5.0 + every_s * n
        for c in ("a", "b"):
            pauses.append((at + rng.uniform(-0.3, 0.5), c, rng.uniform(0.05, 1.2)))
        if n in long:
            pauses.append((at + 0.05, "a", 2.6))
    pauses.sort()
    core_until, made = 0.0, 0
    now, end = 3.5, 5.0 + every_s * shots
    while now < end:
        now += 0.01
        if made < shots and now >= 3.5 + every_s * made:  # the frames of the next 3 s
            at = 5.0 + every_s * made
            cameras.make(OPEN, feeds_all[made], at - 1.5 + 1e-6, at + 1.5, reader="jpeg")
            made += 1
        while pauses and pauses[0][0] <= now:
            _, c, length = pauses.pop(0)
            cameras.paused_until[c] = max(cameras.paused_until[c], now + length)
        cameras.run(now)
        if now < core_until:
            continue
        if rng.random() < 0.01:
            core_until = now + rng.uniform(0.05, 0.8)
            continue
        if feeds and feeds[0][0] <= now:
            rig.feed(feeds.pop(0)[1], at_s=now)
        rig.at(now)
    found = records(rig)
    assert [r.controller.shot_id for r in found] == list(range(1, shots + 1))
    named = 0
    for n, (r, head) in enumerate(zip(found, heads, strict=True)):
        for c in ("a", "b"):
            cam = r.cameras[c]
            if cam.stream.missing_reason is not None:
                named += 1
                assert n in long and c == "a"
                assert cam.status != "ok" and cam.stream.missing_reason == "reader_late"
                continue
            assert (cam.status, cam.stream.frames_missing) == ("ok", 0), (n, c, cam.error)
            # Each flash of the shot is in a saved frame (the shutter is always open).
            lit = {
                k for key in ("flash_us", "club_flash_us") for k in true_flashes(head, key, c, OPEN)
            }
            assert sum(1 for f in cam.frames if f.level > 2.5) == len(lit)
            if cam.stream.shutter_source == "frame_clock":
                assert seen_flashes(r, c) == (list(range(8)), list(range(4)))
    assert named == len(long)
