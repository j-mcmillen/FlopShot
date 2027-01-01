"""The frame ring of the camera service: time window queries, take, expiry, memory limit."""

from __future__ import annotations

import numpy as np
import pytest

from flopshot.cameras.interface import Frame
from flopshot.cameras.ring import (
    RING_MAX_BYTES,
    STREAM_KEEP_S,
    TRIGGER_KEEP_S,
    FrameRing,
    RingLimits,
)

MS = 1_000_000
W, H = 8, 4  # 32 bytes for each frame


def frame(sequence: int, t_ns: int, camera: str = "a") -> Frame:
    image = np.full((H, W), sequence % 256, dtype=np.uint8)
    return Frame(camera, sequence, t_ns, image, "png-gray8", W, H)  # type: ignore[arg-type]


def filled(n: int, trigger_mode: bool, limits: RingLimits | None = None) -> FrameRing:
    ring = FrameRing(limits)
    for i in range(n):
        ring.push(frame(i, 1000 * MS + i * 10 * MS), trigger_mode)
    return ring


def test_defaults() -> None:
    limits = RingLimits()
    assert (limits.trigger_keep_s, TRIGGER_KEEP_S) == (5.0, 5.0)
    assert (limits.stream_keep_s, STREAM_KEEP_S) == (4.0, 4.0)
    assert limits.max_bytes == RING_MAX_BYTES == 256 * 1024 * 1024
    with pytest.raises(ValueError):
        RingLimits(max_bytes=0)


def test_effective_stream_keep_time_of_the_memory_limit() -> None:
    # The values in the text of ring.py: 1280x800 grey frames (1,024,000 bytes).
    frame_bytes = 1280 * 800
    frames_120 = RING_MAX_BYTES // frame_bytes
    assert frames_120 == 262
    assert round(frames_120 / 120, 2) == 2.18  # less than STREAM_KEEP_S at 120 fps
    assert STREAM_KEEP_S * 10 * frame_bytes < RING_MAX_BYTES  # 10 fps: the full keep time


def test_stop_reports_files_trigger_frames_as_stream_frames() -> None:
    ring = filled(6, trigger_mode=True)
    t = 1000 * MS
    assert ring.stop_reports(t + 30 * MS) == 3  # frames 3, 4, 5
    assert ring.stop_reports(t + 30 * MS) == 0
    expired = ring.remove_all()
    assert [f.sequence for f in expired] == [0, 1, 2]
    assert (ring.expired, ring.dropped) == (3, 3)


def test_window_queries_are_inclusive_and_ordered() -> None:
    ring = filled(10, trigger_mode=True)
    t = 1000 * MS
    got = ring.between(t + 20 * MS, t + 50 * MS)
    assert [f.sequence for f in got] == [2, 3, 4, 5]
    assert ring.first_between(t + 21 * MS, t + 90 * MS).sequence == 3  # type: ignore[union-attr]
    assert ring.first_between(t + 91 * MS, t + 99 * MS) is None
    assert ring.between(t + 200 * MS, t + 300 * MS) == []
    assert ring.latest().sequence == 9  # type: ignore[union-attr]
    assert len(ring) == 10  # queries do not remove frames


def test_take_removes_the_frame_and_it_does_not_expire() -> None:
    ring = filled(5, trigger_mode=True)
    taken = ring.take(2)
    assert taken is not None and taken.sequence == 2
    assert ring.take(2) is None
    assert [f.sequence for f in ring.between(0, 2**62)] == [0, 1, 3, 4]
    assert ring.nbytes == 4 * W * H
    t = 1000 * MS
    first = ring.take_first_between(t + 5 * MS, t + 100 * MS)
    assert first is not None and first.sequence == 1
    expired = ring.expire(t + 10_000 * MS)
    assert [f.sequence for f in expired] == [0, 3, 4]  # 1 and 2 were taken
    assert len(ring) == 0 and ring.nbytes == 0


def test_trigger_frames_expire_after_the_keep_time() -> None:
    ring = filled(3, trigger_mode=True, limits=RingLimits(trigger_keep_s=1.0))
    t = 1000 * MS
    assert ring.expire(t + 1000 * MS) == []  # frame 0 is exactly 1.0 s old: it stays
    expired = ring.expire(t + 1015 * MS)
    assert [f.sequence for f in expired] == [0, 1]
    assert ring.expired == 2 and ring.dropped == 0
    assert [f.sequence for f in ring.between(0, 2**62)] == [2]


def test_stream_frames_are_dropped_without_a_report() -> None:
    ring = filled(4, trigger_mode=False, limits=RingLimits(stream_keep_s=0.5))
    assert ring.expire(1000 * MS + 10_000 * MS) == []
    assert ring.dropped == 4 and ring.expired == 0 and len(ring) == 0


def test_mixed_modes_keep_their_own_time() -> None:
    ring = FrameRing(RingLimits(trigger_keep_s=5.0, stream_keep_s=1.0))
    ring.push(frame(0, 0), trigger_mode=True)
    ring.push(frame(1, 10 * MS), trigger_mode=False)
    assert ring.expire(2000 * MS) == []  # the stream frame went, the trigger frame stays
    assert [f.sequence for f in ring.between(0, 2**62)] == [0]
    assert [f.sequence for f in ring.expire(5001 * MS)] == [0]


def test_frames_expire_at_their_own_time_after_changes_of_the_mode() -> None:
    """The end times are not in sequence after a change to the stream mode (issue #604)."""
    limits = RingLimits(trigger_keep_s=5.0, stream_keep_s=4.0)
    ring = FrameRing(limits)
    waiting: dict[int, tuple[int, bool]] = {}  # sequence number: end time, trigger mode
    dropped = 0
    for i in range(400):
        t = i * 50 * MS
        trigger = i // 70 % 2 == 0  # a change of the mode each 3.5 s
        ring.push(frame(i, t), trigger_mode=trigger)
        waiting[i] = (t + (5000 if trigger else 4000) * MS, trigger)
        if i % 9 == 5 and ring.take(i - 20) is not None:
            del waiting[i - 20]
        over = [n for n, (until, _) in waiting.items() if until < t]
        reported = [n for n in over if waiting[n][1]]
        assert [f.sequence for f in ring.expire(t)] == reported
        dropped += len(over) - len(reported)
        for n in over:
            del waiting[n]
        assert [f.sequence for f in ring.between(0, 2**62)] == list(waiting)
        assert ring.nbytes == len(waiting) * W * H and ring.dropped == dropped


def test_memory_limit_pushes_out_the_oldest_frames() -> None:
    ring = FrameRing(RingLimits(max_bytes=3 * W * H))
    out = []
    for i in range(10):
        out += ring.push(frame(i, i * MS), trigger_mode=False)
        assert ring.nbytes <= 3 * W * H
    assert out == []  # stream frames: no report
    assert [f.sequence for f in ring.between(0, 2**62)] == [7, 8, 9]
    assert ring.dropped == 7


def test_memory_limit_reports_trigger_frames() -> None:
    ring = FrameRing(RingLimits(max_bytes=2 * W * H))
    pushed_out = []
    for i in range(4):
        pushed_out += ring.push(frame(i, i * MS), trigger_mode=True)
    assert [f.sequence for f in pushed_out] == [0, 1]
    assert ring.expired == 2


def test_a_frame_larger_than_the_limit_stays_alone() -> None:
    ring = FrameRing(RingLimits(max_bytes=10))
    ring.push(frame(0, 0), trigger_mode=False)
    ring.push(frame(1, MS), trigger_mode=False)
    assert [f.sequence for f in ring.between(0, 2**62)] == [1]


def test_remove_all_gives_the_trigger_frames() -> None:
    ring = FrameRing()
    ring.push(frame(0, 0), trigger_mode=False)
    ring.push(frame(1, MS), trigger_mode=True)
    assert [f.sequence for f in ring.remove_all()] == [1]
    assert len(ring) == 0 and ring.nbytes == 0


@pytest.mark.parametrize("disorder", [0, 7])
def test_the_queries_are_those_of_a_loop_over_all_the_frames(disorder: int) -> None:
    """Also with equal times, with a frame that has an older time, and after a take."""
    rng = np.random.default_rng(675)
    ring = FrameRing(RingLimits(stream_keep_s=0.6))
    t, held = 0, []
    for i in range(600):
        t += int(rng.integers(0, 3)) * 4 * MS
        older = 90 * MS if disorder and i % 97 < disorder else 0
        made = frame(i, t - older)
        ring.push(made, trigger_mode=False)
        held = [f for f in [*held, made] if f.t_ns + 600 * MS >= t]
        ring.expire(t)
        t0 = t + int(rng.integers(-170, 10)) * 4 * MS
        t1 = t0 + int(rng.integers(-2, 60)) * 4 * MS
        inside = [f.sequence for f in held if t0 <= f.t_ns <= t1]
        assert [f.sequence for f in ring.between(t0, t1)] == inside
        first = ring.first_between(t0, t1)
        assert (None if first is None else first.sequence) == (inside[0] if inside else None)
        if i % 5 == 0:
            taken = ring.take_first_between(t0, t1)
            assert (None if taken is None else taken.sequence) == (inside[0] if inside else None)
            held = [f for f in held if f is not taken]
        assert len(ring) == len(held) and ring.nbytes == len(held) * W * H
