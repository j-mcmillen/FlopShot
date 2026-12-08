"""Stream mode: the core takes its frames from the camera rings when the records arrive
(review m3-core: N1, items 1, 2, 11; reviewer tests test_stream_mode_*)."""

from __future__ import annotations

from typing import Any

from core_rig import Rig

from flopshot.cameras.interface import Frame
from flopshot.cameras.ring import RingLimits
from flopshot.cameras.service import CameraEvent
from flopshot.core.clock import format_utc_us
from flopshot.core.shots import NOT_COVERED
from flopshot.storage.model import ShotRecord

STREAM = {"a": "stream", "b": "stream"}


def records(rig: Rig) -> list[ShotRecord]:
    return [r for r in rig.writer.records if isinstance(r, ShotRecord)]


def stream(rig: Rig, start: float, stop: float, fps: float = 60.0) -> list[Frame]:
    """Both cameras stream; the core ticks as in its thread. No frame reaches the core
    queue (stream_frames_to_sink False): only the rings have them. Returns the frames."""
    frames: list[Frame] = []
    t = start
    while t < stop:
        frames.append(rig.frame("a", t))
        frames.append(rig.frame("b", t + 0.001))
        t += 1 / fps
        rig.at(t)
    return frames


def test_stream_frames_do_not_reach_the_core_queue(tmp_path: Any) -> None:
    rig = Rig(tmp_path, modes=STREAM)  # type: ignore[arg-type]
    rig.ready()
    stream(rig, 4.0, 5.2)
    assert rig.core.inbox.empty() and len(rig.frames.rings["a"]) > 60
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    (r,) = records(rig)
    for c in ("a", "b"):
        assert r.cameras[c].status == "ok"
        assert 0 <= r.cameras[c].frames[0].frame_delay_ms < 17.5


def test_stream_frames_are_taken_at_the_shot_line(tmp_path: Any) -> None:
    rig = Rig(tmp_path, modes=STREAM)  # type: ignore[arg-type]
    rig.ready()
    stream(rig, 4.0, 5.2)
    lines = rig.lines(1, 5.0)
    rig.feed(lines[:1], at_s=5.2)  # the shot line only
    taken = {c for c, _ in rig.frames.taken}
    assert taken == {"a", "b"}  # taken at once, before shot_end
    assert not records(rig)


def test_stream_mode_no_shot_end_keeps_the_trigger_frame(tmp_path: Any) -> None:
    """Review core-logic 1: with a lost shot_end, the old core matched 3 s later and
    recorded a frame 0.68 s after the trigger as "ok"."""
    rig = Rig(tmp_path, modes=STREAM)  # type: ignore[arg-type]
    rig.ready()
    stream(rig, 4.0, 5.2)
    rig.feed(rig.lines(1, 5.0)[:-1], at_s=5.2)  # shot_end lost
    stream(rig, 5.2, 8.4)
    (r,) = records(rig)
    assert r.radar.status == "incomplete"
    for c in ("a", "b"):
        assert r.cameras[c].status == "ok"
        assert 0 <= r.cameras[c].frames[0].frame_delay_ms < 17.5


def test_stream_mode_no_shot_record_takes_frames_at_the_first_line(tmp_path: Any) -> None:
    """Review core-logic 1: the shot record is the first record of a shot (controller link
    section 4). A first line of another type: the shot record is lost; the core estimates
    the trigger and takes the frames at once, not 3 s later."""
    rig = Rig(tmp_path, modes=STREAM)  # type: ignore[arg-type]
    rig.ready()
    sent = stream(rig, 4.0, 5.2)
    lines = rig.lines(1, 5.0)
    rig.feed(lines[1:2], at_s=5.2)  # radar seq 0; the shot line is lost
    assert {c for c, _ in rig.frames.taken} == {"a", "b"}
    rig.feed(lines[2:], at_s=5.2)
    stream(rig, 5.2, 8.4)
    (r,) = records(rig)
    assert r.controller_record is None
    for c in ("a", "b"):
        frame = r.cameras[c].frames[0]
        assert r.cameras[c].status == "ok" and frame.trigger_us is None
        # The estimated trigger (radar first_us + radar_pre_ms) is 5.0 s: the first frame
        # at or after it, not a frame 0.68 s later.
        first = next(f for f in sent if f.camera == c and f.t_ns >= 5_000_000_000)
        assert frame.frame_utc == format_utc_us(rig.clock.utc_us(first.t_ns))


def test_stream_mode_coverage_guard_gives_missing(tmp_path: Any) -> None:
    """The ring dropped the frames of the window start: the first frame in the ring is not
    the frame of the shot. The slot is "missing", never a later frame as "ok"."""
    rig = Rig(tmp_path, modes=STREAM, ring=RingLimits(stream_keep_s=0.5))  # type: ignore[arg-type]
    rig.ready()
    stream(rig, 4.0, 5.9)
    rig.feed(rig.lines(1, 5.0), at_s=5.9)  # the records arrive 0.9 s after the trigger
    (r,) = records(rig)
    for c in ("a", "b"):
        cam = r.cameras[c]
        assert cam.status == "missing" and cam.frames[0].error == NOT_COVERED
    assert not rig.frames.taken


def test_stream_mode_from_the_service_at_match_time(tmp_path: Any) -> None:
    """Review item 11: the window of the mode that the service has now, not of an event."""
    rig = Rig(tmp_path)  # the core starts with trigger mode for both cameras
    rig.frames.modes.update(STREAM)  # the services stream
    rig.ready()
    stream(rig, 4.0, 5.2)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    (r,) = records(rig)
    # Trigger window: from 20 ms before; stream window: from the trigger.
    assert all(0 <= r.cameras[c].frames[0].frame_delay_ms < 17.5 for c in ("a", "b"))
    assert rig.core.camera_modes == {"a": "stream", "b": "stream"}


def test_failed_mode_change_keeps_the_mode_of_the_service(tmp_path: Any) -> None:
    rig = Rig(tmp_path, modes=STREAM)  # type: ignore[arg-type]
    # The service did not change to trigger mode: its event has the requested mode.
    event = CameraEvent(
        "a", "error", 0, "Camera A: mode trigger not set.", {"mode": "trigger", "error": "x"}
    )
    rig.core.handle(event)
    assert rig.core.camera_modes["a"] == "stream"
    rig.frames.modes["a"] = None  # type: ignore[assignment]  # no service: use the event
    rig.core.handle(
        CameraEvent("a", "mode", 0, "Camera A: mode trigger set.", {"service_mode": "trigger"})
    )
    assert rig.core.camera_modes["a"] == "trigger"


def test_trigger_frames_are_taken_from_the_ring(tmp_path: Any) -> None:
    """Trigger mode: the frame in the core queue is a wake-up; the core takes the frame
    from the ring (it never becomes an orphan)."""
    rig = Rig(tmp_path)
    rig.ready()
    fa = rig.frame("a", 5.03)
    fb = rig.frame("b", 5.03)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    (r,) = records(rig)
    assert r.cameras["a"].frames[0].image is fa.payload
    assert r.cameras["b"].frames[0].image is fb.payload
    assert len(rig.frames.rings["a"]) == 0
