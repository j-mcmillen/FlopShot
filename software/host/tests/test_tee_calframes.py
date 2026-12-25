"""The tee watcher and the calibration frames (issue #79, protocol 6): it never takes a
calibration frame as a watch frame, and the time without watch frames gives no fault. The images
come 30 ms after their trigger. ``GAPS``: the times between the last watch trigger and frame 0,
and between the last calibration frame and the next watch run: from a short time (the images of
the two cross in time with a trigger) to more than one watch period. The limits do not depend on
it."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from core_rig import S
from test_calibration_calframes import ALL, CAL_PERIOD_S, CalRig, cal_image
from test_tee_core import DELAY_S

from flopshot.core import outputs as out

GAPS = (0.009, 0.02, 1 / 19, 0.12)
DARK = np.zeros((100, 160), dtype=np.uint8)


@pytest.fixture
def t(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> CalRig:
    rig = CalRig(tmp_path, monkeypatch)
    rig.gap_s = getattr(request, "param", rig.gap_s)
    return rig


each_gap = pytest.mark.parametrize("t", GAPS, indirect=True, ids=lambda g: f"{g * 1000:.0f}ms")


def fed(t: CalRig) -> int:
    t.rig.run_jobs()
    return t.w.count("feed")


@each_gap
def test_the_last_watch_frame_is_not_frame_0(t: CalRig) -> None:
    """The images of the last watch frame come after the start record (with a short time also
    after the trigger of frame 0): they go to the tee watcher, and those of frame 0 do not."""
    before = fed(t)
    t.run()
    t.frame_i += 1  # one more watch trigger; its images come after the start record
    first = t.start()
    late = t.last_watch_s() + DELAY_S
    assert late < first + DELAY_S
    assert t.gap_s > DELAY_S or first < late
    for camera in "ab":
        t.push(camera, late, DARK)
    assert fed(t) == before + 2
    t.frames(first)
    t.end()
    assert t.solves == [ALL] and fed(t) == before + 2


@each_gap
def test_an_image_before_the_start_record_is_not_a_watch_frame(t: CalRig) -> None:
    """The images of frame 0 and the ``watch`` stop record are in the core before the ``cal``
    start record (a slow link)."""
    before = fed(t)
    t.run()
    first = t.last_watch_s() + t.gap_s
    t.rig.clock.set_ns(round((first - 0.005) * S))
    t.watch_stop("calibration")
    t.state(gate="closed", watch=False)
    for camera in "ab":
        t.push(camera, first + DELAY_S, cal_image(camera, 0))
    t.core.tick()
    assert fed(t) == before
    t.record("cal", ev="start", cal=1, frames=8, start_us=round(first * 1e6), period_us=255_000)
    t.frame(0, first, cameras="")
    for k in range(1, 8):
        t.frame(k, first + k * CAL_PERIOD_S)
    t.end()
    assert t.solves == [ALL] and fed(t) == before


@each_gap
def test_the_next_watch_run_does_not_take_the_last_frame(t: CalRig) -> None:
    """The images of frame 7 come after the start of the next watch run; each goes to its
    place, and no frame is an orphan frame."""
    before = fed(t)
    t.run()
    first = t.start()
    t.frames(first, 7)
    last = first + 7 * CAL_PERIOD_S
    t.frame(7, last, cameras="")
    t.end()
    t.state(gate="closed", watch=True)
    t.watch_start(last + max(t.gap_s, 0.018))
    assert t.solves == []
    for camera in "ab":
        t.push(camera, last + DELAY_S, cal_image(camera, 7))
    assert t.solves == [ALL] and fed(t) == before
    t.watch_frames(0.5)
    assert fed(t) == before + 2 * t.frame_i
    t.tick(t.rig.clock.now_ns() / S + 6.0)
    assert t.rig.writer.orphans == []
    lit = [im.shape for c in ("a", "b") for _, im in t.cal._lit_watch[c]]
    assert lit and set(lit) == {(100, 160)}


@each_gap
def test_a_missing_last_frame_is_not_a_watch_frame(t: CalRig) -> None:
    t.run()
    first = t.start()
    t.frames(first, 7)
    last = first + 7 * CAL_PERIOD_S
    t.frame(7, last, cameras="")
    t.end()
    t.state(gate="closed", watch=True)
    t.watch_start(last + max(t.gap_s, 0.018))
    before = fed(t)
    t.watch_frames(0.3)
    assert fed(t) == before + 2 * t.frame_i  # the tee watcher has each watch frame
    assert t.solves == [(1, list(range(7)), list(range(7)))]


def test_the_health_check_gives_no_fault(t: CalRig) -> None:
    """After 2.5 s of watch frames (the health check judges), 2 s without watch frames, and
    again 2.5 s of watch frames."""
    t.watch_frames(2.0)
    t.now = t.rig.clock.now_ns() / S
    t.run()
    first = t.start()
    for k in range(8):
        t.frame(k, first + k * CAL_PERIOD_S)
        t.core.tick()
    t.end()
    t.state(gate="closed", watch=True)
    t.watch_start(first + 7 * CAL_PERIOD_S + 0.025)
    t.watch_frames(2.5)
    assert t.rig.of(out.FaultRaised) == [] and "stop" not in t.sent()[2:]
    assert t.core.arm.state == "armed" and t.core.tee.flash_ok is not False


def test_the_images_that_nobody_takes_are_orphan_frames(t: CalRig) -> None:
    before = fed(t)
    first = t.start()  # frames that no session calibration asked for
    t.frames(first, 2)
    assert fed(t) == before
    t.tick(t.now + 6.0)
    assert len(t.rig.writer.orphans) == 4


def test_an_end_without_frames_gives_the_watch_frames_back(t: CalRig) -> None:
    before = fed(t)
    t.run()
    t.frame_i += 1
    t.rig.clock.set_ns(round((t.last_watch_s() + 0.004) * S))
    t.watch_stop("calibration")
    for camera in "ab":
        t.push(camera, t.last_watch_s() + DELAY_S, DARK)
    t.end(0, "The sequencer was not in READY with the closed ball gate.")
    assert fed(t) == before + 2
