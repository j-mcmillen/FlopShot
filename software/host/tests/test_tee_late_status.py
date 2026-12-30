"""Issue #567: the tee status while the ball gate is open. ``ball present`` ended the watch
frames, and the last ones come to the detector after its reset. The rig of
tests/test_tee_core.py, with the fake or the real detector."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from core_rig import S, tee_problems
from test_tee_core import DELAY_S, PERIOD_US, TeeRig, _armed_and_watching
from test_tee_review_fixes import _frames, _open_gate_at_frame, _shot_lines
from test_tee_review_fixes2 import _stream_open, _tick_record
from test_tee_stream_flashes import StreamRig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.teewatch import TeeWatcher
from flopshot.teewatch.types import TeeState, TeeStatus

P = PERIOD_US / 1e6
#: After this time without a ``shot`` record, the frames at the end of a run are watch frames.
HOLD_S = 4.0


def _shown(t: TeeRig) -> TeeStatus:
    status = t.tee_events()[-1].status
    assert status is not None
    return status


def _open(tmp_path: Path, real: bool = False) -> tuple[TeeRig, TeeStatus]:
    """The gate opened (the ok ack). The status of the opening."""
    t = _armed_and_watching(tmp_path)
    if real:
        t.w = t.core.tee.watcher = TeeWatcher()  # type: ignore[assignment]
        t.w.configure(t.core.tee.config)
    _open_gate_at_frame(t)
    t.watch_stop()
    t.state(gate="open", watch=False)
    status = _shown(t)
    assert status.state == "placed"
    return t, status


def _late_frame(t: TeeRig, lit: bool) -> None:
    """The last watch frame comes after the ack, and no shot follows: the detector gets it when
    the time of the ``shot`` record is over."""
    if (t.frame_i % 2 == 0) is not lit:
        t.frame_i += 1
    trigger_s = (t.start_us + t.frame_i * PERIOD_US) / 1e6
    t.core.tee.runs[-1].stop_ns = round(trigger_s * S) + 1_000_000  # the stop after this frame
    image, *_ = t.scene.image_for(t.frame_i, 0, "lit" if lit else "unlit")
    feeds: list[bool | None] = []
    feed = t.w.feed

    def spy(camera: str, at: float, img: np.ndarray, is_lit: bool | None):  # type: ignore[no-untyped-def]
        feeds.append(is_lit)
        return feed(camera, at, img, is_lit)  # type: ignore[arg-type]

    t.w.feed = spy  # type: ignore[method-assign]
    for camera in ("a", "b"):
        t.rig.frame(camera, trigger_s + DELAY_S, image=np.array(image))  # type: ignore[arg-type]
    t.tick(trigger_s + DELAY_S + 0.01)
    assert not feeds  # it waits for the shot record
    t.tick(trigger_s + HOLD_S)
    t.tick(trigger_s + HOLD_S + 0.2)
    assert feeds == [lit, lit]  # the detector got it
    t.w.feed = feed  # type: ignore[method-assign]


@pytest.mark.parametrize("real", [False, True])
@pytest.mark.parametrize("lit", [False, True])
def test_a_late_watch_frame_does_not_change_the_status(
    tmp_path: Path, lit: bool, real: bool
) -> None:
    t, opened = _open(tmp_path, real)
    _late_frame(t, lit)
    t.tick(30.0)  # no more frames for a long time: this is not "stale"
    assert _shown(t) == opened and t.tee_events()[-1].gate == "open"
    assert "ball absent" not in t.sent() and not tee_problems(t.rig)


@pytest.mark.parametrize("real", [False, True])
def test_a_late_window_in_stream_mode(tmp_path: Path, real: bool) -> None:
    """Stream mode: the last window is complete only after the opening."""
    t = StreamRig(tmp_path, real)
    t.watch_on()
    while t.core.tee.gate != "open":
        t.run(0.02)
        assert t.now_us < 6_000_000
    run = t.core.tee.runs[-1]
    opened = _shown(t)
    assert opened.state == "placed"
    # The controller ended the watch frames one window after the last window of the detector.
    run.stop_ns = t.start_us * 1000 + (run.window + 1) * 2 * run.period_ns + 1
    windows = run.window
    t.watch_off()
    t.state(gate="open", watch=False)
    t.run(3.0)
    assert run.window == windows + 1  # the detector got it
    assert _shown(t) == opened and "ball absent" not in t.sent()


def test_a_shot_after_the_late_frame(tmp_path: Path) -> None:
    """The record has the status of the opening, and the check ``gone`` operates."""
    t, opened = _open(tmp_path)
    _late_frame(t, lit=False)
    trigger_s = t.rig.clock.now_ns() / S + 0.5
    t.rig.feed(_shot_lines(t, trigger_s), at_s=trigger_s + 0.2)
    t.tick(trigger_s + 3.0)
    t.state(gate="closed", watch=True)
    t.watch_start(trigger_s + 3.1)
    t.scene.remove()
    t.watch_frames(0.7)
    t.rig.written()
    record = t.rig.writer.records[-1]
    assert record.tee is not None and record.tee.still_s == round(opened.still_for_s, 2)
    labels = t.core.labels.get(record.number).labels
    assert labels.tee is not None and labels.tee.gone == "gone"
    assert _shown(t).state == "no_ball"


def _gate_closed(tmp_path: Path) -> TeeRig:
    """The hold time ended: the gate closed and a new watch run started."""
    t, _ = _open(tmp_path)
    _late_frame(t, lit=False)
    t.tick(120.0)
    t.state(gate="closed", watch=True)
    t.watch_start(120.1)
    return t


@pytest.mark.parametrize("ball", [True, False])
def test_the_status_operates_again_when_the_gate_closed(tmp_path: Path, ball: bool) -> None:
    t = _gate_closed(tmp_path)
    assert t.core.tee.gate == "closed" and t.core.tee_may_open()
    t.tick(120.12)
    assert _shown(t).state == "stale"  # frames are due, and the status is old
    n = t.sent().count("ball present")
    if not ball:
        t.scene.remove()
    t.watch_frames(0.6)
    want: TeeState = "moving" if ball else "no_ball"
    assert _shown(t).state == want and t.sent().count("ball present") == n
    t.watch_frames(1.0)
    assert t.sent().count("ball present") == n + ball
    assert t.core.tee.gate == ("open" if ball else "closed")


def test_missing_watch_frames_are_stale_and_stop_the_strobe(tmp_path: Path) -> None:
    """The controller makes watch frames, and none comes: "stale", then the health check."""
    t = _gate_closed(tmp_path)
    t.scene.remove()
    t.watch_frames(2.2)
    assert _shown(t).state == "no_ball"
    t.tick(122.9)
    assert _shown(t).state == "stale" and not tee_problems(t.rig)
    n = t.sent().count("stop")
    t.frame_i = 80
    t.rig.at(123.6)
    _tick_record(t)
    t.rig.run_jobs()
    assert [p.kind for p in tee_problems(t.rig)] == ["no_frames"]
    assert t.sent().count("stop") == n + 1


def test_no_light_after_the_opening_stops_the_strobe(tmp_path: Path) -> None:
    t = _gate_closed(tmp_path)
    t.scene.remove()
    n = t.sent().count("stop")
    _frames(t, list(range(round(4.5 / P))), lit_ok=False)
    assert [p.kind for p in tee_problems(t.rig)] == ["flash_not_seen"]
    assert t.sent().count("stop") == n + 1


def test_a_raw_stream_still_closes_the_gate(tmp_path: Path) -> None:
    """No watch flashes: the frames go on while the gate is open. The status changes, and
    ``ball absent`` goes when the ball left."""
    t, at = _stream_open(tmp_path)
    t.scene.remove()
    n = t.sent().count("ball absent")
    image, *_ = t.scene.image_for(0, 0, None)
    for k in range(20):
        for camera in ("a", "b"):
            t.rig.frame(camera, at + k * 0.05, image=np.array(image))  # type: ignore[arg-type]
        t.tick(at + k * 0.05)
    assert _shown(t).state == "no_ball" and t.sent().count("ball absent") == n + 1


def test_the_end_of_the_arm_clears_the_status(tmp_path: Path) -> None:
    t, _ = _open(tmp_path)
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.rig.feed(['@{"t":"state","state":"idle"}'])
    t.rig.run_jobs()
    event = t.rig.of(out.TeeEvent)[-1]
    assert event.status is None and event.gate is None
