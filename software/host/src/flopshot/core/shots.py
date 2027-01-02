"""One shot from its first line to the shot record (design section 7, format section 5).

``OpenShot`` collects the lines of one shot (``shot``, ``radar``, ``shot_det``, ``shot_end``).
At its first line the shot gets its frame slots (``make_slots``); the core then takes the
frames from the camera rings with ``fill_slots`` (at each line, frame and timer tick). When
the shot closes (``shot_end``, or a time limit of design section 7.2) and each slot has a
frame or is closed, the core makes the record with ``build_shot_record``. Pure code: the core
gives the clock values and the frames.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

from flopshot.analysis.clockflash import SOURCE as FRAME_CLOCK
from flopshot.analysis.clockflash import clock_tolerance_us
from flopshot.analysis.streamflash import exposure_setting_us
from flopshot.cameras.frame_times import arrival_ns
from flopshot.cameras.frame_times import clocked as is_clocked
from flopshot.cameras.interface import CAMERA_IDS, CameraId, CameraMode, DeviceIdentity, Frame
from flopshot.core.checks import ChecksInput, FrameInput, run_checks
from flopshot.core.clock import AppClock, delay_ms, format_utc_us
from flopshot.core.config import CoreConfig
from flopshot.core.frame_pictures import mean_level
from flopshot.core.frames import FrameSource
from flopshot.core.radar import DetChunk, join_radar, shot_det_values
from flopshot.core.stream import (
    NO_REFERENCE,
    CameraMemory,
    ShotTimes,
    StreamResult,
    shutter_of,
    stream_frames,
)
from flopshot.link.clock import ClockRelation
from flopshot.link.protocol import Radar, Shot, ShotEnd
from flopshot.storage.model import (
    AppInfo,
    CameraDevice,
    CameraRecord,
    ClockInfo,
    ControllerInfo,
    FrameRecord,
    Labels,
    PcTimes,
    RadarInfo,
    ShotRecord,
    StreamInfo,
)

ShotKey = tuple[int | None, int]  # (boot value of the controller, shot id)

# Why a shot closed.
CLOSED_END = "shot_end"
CLOSED_TIMEOUT = "timeout"  # no shot_end in time (design 7.2, row 1)
CLOSED_LOST_SHOT = "lost_shot"  # no shot record (design 7.2, row 2)
CLOSED_RESTART = "restart"  # the controller restarted (design 7.2, step 2)
CLOSED_SESSION_END = "session_end"

#: The period of a camera comes from the frames of this time before now (ns). The ring keeps the
#: frames of approximately 2.1 s if they are 1 MB each.
PERIOD_SEARCH_NS = 2_000_000_000

#: The number of frames of each camera that one call of ``fill_stream`` decodes for their level.
LEVELS_EACH_CALL = 8
#: The time limit for the frames of a stream window counts also while all the threads stop. If the
#: core runs first after that, the frames still wait in the queue of the camera reader. Thus a late
#: camera thread gets this time more, from the first look after the limit (issue #688).
LATE_GRACE_NS = 100_000_000
NO_RELATION = "no clock relation for this controller start-up"


@dataclass(slots=True)
class ShotContext:
    """What the record needs from the core at the first line of the shot."""

    number: int
    labels: Labels
    boot: int  # start-up number of the controller in the session, from 1
    boot_id: int | None  # the boot value of the hello record
    fw: str | None
    proto: int | None


@dataclass(slots=True)
class Slot:
    """One frame of one camera for one camera trigger."""

    camera: CameraId
    index: int
    trigger_us: int | None  # None: the time is an estimate (lost shot record)
    window_us: int | None  # the controller time that the window uses
    flash_us: list[int] = field(default_factory=list)
    frame: Frame | None = None
    closed: bool = False
    error: str | None = None


@dataclass(slots=True)
class StreamTake:
    """The stream window of one camera: the frames so far, and the result when it is complete."""

    frames: dict[int, Frame] = field(default_factory=dict)  # by sequence number
    measured: set[int] = field(default_factory=set)  # the frames with a level (``mean_level``)
    #: A frame of the window left the ring before a look could keep it.
    left: bool = False
    #: The camera gave a frame after the window: all the frames of the window are in the ring.
    passed: bool = False
    #: The first look at or after the time limit (app clock).
    limit_ns: int | None = None
    result: StreamResult | None = None


@dataclass(slots=True)
class OpenShot:
    key: ShotKey
    ctx: ShotContext
    first_ns: int
    last_ns: int
    shot: Shot | None = None
    radar: dict[int, Radar] = field(default_factory=dict)
    det: dict[int, DetChunk] = field(default_factory=dict)
    end: ShotEnd | None = None
    lines: list[str] = field(default_factory=list)
    end_ns: int | None = None  # shot_end arrived, or the shot closed without it
    end_received_ns: int | None = None  # shot_end arrived
    close_reason: str | None = None
    deadline_ns: int | None = None
    slots: list[Slot] = field(default_factory=list)
    #: The cameras in stream mode. Their slots only keep the trigger time of the shot.
    stream: dict[CameraId, StreamTake] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    trigger_estimated: bool = False
    #: The session ends: the record does not wait for frames (also if ``shot_end`` closed the shot).
    session_ended: bool = False

    @property
    def closed(self) -> bool:
        return self.close_reason is not None

    @property
    def shot_id(self) -> int:
        return self.key[1]

    def first_trigger_us(self) -> int | None:
        times = [s.window_us for s in self.slots if s.window_us is not None]
        return min(times) if times else None


def link_lines(lines: list[str]) -> list[str]:
    """The lines for link.txt: without the line end and without empty lines (format 3)."""
    return [ln.rstrip("\r\n") for ln in lines if ln.strip()]


# --------------------------------------------------------------------------- triggers


def camera_triggers(shot: Shot) -> tuple[list[int], list[list[int]]]:
    """The camera trigger times and the flashes of each trigger (controller link 4.3, 7.7)."""
    triggers = list(shot.camera_trigger_us)
    if not triggers and shot.camera_us is not None:
        triggers = [shot.camera_us]  # protocol version 1: one camera trigger
    flashes: list[list[int]] = []
    for k in range(len(triggers)):
        if k < len(shot.frame_flash_us):
            flashes.append(list(shot.frame_flash_us[k]))
        elif len(triggers) == 1:
            flashes.append(list(shot.flash_us))
        else:
            flashes.append([])
    return triggers, flashes


def estimate_trigger_us(open_shot: OpenShot, radar_pre_ms: int) -> int | None:
    """The trigger time of a shot whose ``shot`` record is lost, from its radar window.

    The radar window starts ``radar_pre_ms`` before the trigger (controller link 4.4), and the
    camera trigger follows the trigger at once. An estimate: the window of design 7 is wide.
    """
    starts: list[int] = []
    for seq, chunk in open_shot.radar.items():
        if chunk.first_us is not None:
            fs = chunk.fs or 48_000
            starts.append(chunk.first_us - round(seq * 450 * 1_000_000 / fs))
    if not starts:
        for c in open_shot.det.values():
            if c.first_us is not None:
                starts.append(c.first_us - c.seq * 200 * 5000)
    if not starts:
        return None
    return min(starts) + radar_pre_ms * 1000


def make_slots(open_shot: OpenShot, radar_pre_ms: int) -> None:
    """The frame slots of a shot: one for each camera trigger and camera.

    The core makes them at the first line of the shot, so that it can take the frames at
    once (a stream-mode frame stays in the ring of the camera service for a short time
    only). The ``shot`` record is the first record of a shot (controller link section 4):
    if the first line is of another type, the ``shot`` record is lost, and the slots use the
    trigger time that the radar records give (an estimate). A later line can give the
    estimate if the first line could not.
    """
    if open_shot.slots:
        if open_shot.trigger_estimated and any(s.window_us is None for s in open_shot.slots):
            estimate = estimate_trigger_us(open_shot, radar_pre_ms)
            for slot in open_shot.slots:
                if slot.window_us is None and slot.frame is None and not slot.closed:
                    slot.window_us = estimate
        return
    if open_shot.shot is not None:
        triggers, flashes = camera_triggers(open_shot.shot)
        for camera in CAMERA_IDS:
            for k, t in enumerate(triggers):
                open_shot.slots.append(Slot(camera, k, t, t, flashes[k]))
        return
    estimate = estimate_trigger_us(open_shot, radar_pre_ms)
    open_shot.trigger_estimated = True
    for camera in CAMERA_IDS:
        open_shot.slots.append(Slot(camera, 0, None, estimate))


def _int_value(settings: Mapping[str, Any] | None, name: str) -> int | None:
    value = None if settings is None else settings.get(name)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def window_cap_us(open_shot: OpenShot, known_settings: Mapping[str, Any] | None) -> int | None:
    """The earliest controller time of the next shot: no frame window of this shot goes past it.

    The controller sends the records ``radar_post_ms`` after the trigger and then stays in
    lockout for ``lockout_ms``: it cannot trigger again before the trigger plus both times.
    The settings come from ``shot.settings`` (protocol version 2), else ``known_settings``
    (the settings that the core read with ``get``). None if a value is not known.
    """
    shot = open_shot.shot
    base: int | None = None
    settings: Mapping[str, Any] | None = known_settings
    if shot is not None:
        if isinstance(shot.trigger_us, int) and not isinstance(shot.trigger_us, bool):
            base = shot.trigger_us
        else:
            triggers, _ = camera_triggers(shot)
            base = min(triggers) if triggers else None
        if isinstance(shot.settings, Mapping) and shot.settings:
            settings = shot.settings
    else:
        base = open_shot.first_trigger_us()
    post, lockout = _int_value(settings, "radar_post_ms"), _int_value(settings, "lockout_ms")
    if base is None or post is None or lockout is None:
        return None
    return base + (post + lockout) * 1000


# --------------------------------------------------------------------------- matching

ModeOf = Callable[[CameraId], CameraMode]

NO_TRIGGER_TIME = "the camera trigger time is not known (the shot record is lost)"
NO_FRAME = "no frame in the time limit"


def fill_slots(
    open_shot: OpenShot,
    frames: FrameSource,
    relation: ClockRelation | None,
    now_ns: int,
    mode_of: ModeOf,
    config: CoreConfig,
    limits_ns: list[int],
    margin_ns: int,
    memory: Mapping[CameraId, CameraMemory],
) -> bool:
    """Take frames for the open slots from the camera rings (design 7, step 4).

    True when the shot is closed and complete. The mode of a camera is the mode of its service
    now.

    Trigger mode: for each camera trigger, the first frame of the window. The window ends early
    at the next camera trigger of this shot and at each time in ``limits_ns`` (the first camera
    trigger of a later shot, the earliest time of the next shot). A frame is taken from the
    ring, so it is used once. A slot closes without a frame when its window has passed, or at
    the deadline (2 s after ``shot_end``).

    Stream mode: all the frames of the stream window (``fill_stream``). ``memory`` keeps the
    frame delay of each camera (from the shots whose light tells it) and its frame period.
    """
    deadline = open_shot.deadline_ns
    at_deadline = deadline is not None and now_ns >= deadline
    if relation is None:
        if not at_deadline:
            return False
        for slot in open_shot.slots:
            if slot.frame is None and not slot.closed:
                slot.closed, slot.error = True, NO_RELATION
        return True
    by_camera: dict[CameraId, list[Slot]] = {"a": [], "b": []}
    for slot in open_shot.slots:
        by_camera[slot.camera].append(slot)
    for camera, slots in by_camera.items():
        taken = any(s.frame is not None for s in slots)  # the mode changed during the shot
        if slots and not taken and (camera in open_shot.stream or mode_of(camera) == "stream"):
            fill_stream(open_shot, camera, frames, relation, now_ns, config, margin_ns, memory)
            for slot in slots:
                slot.closed = open_shot.stream[camera].result is not None
            continue
        slots.sort(key=lambda s: s.index)
        times = [None if s.window_us is None else relation.to_app_ns(s.window_us) for s in slots]
        for i, slot in enumerate(slots):
            if slot.frame is not None or slot.closed:
                continue
            t = times[i]
            if t is None:
                if open_shot.closed:  # a later line can still give the estimate
                    slot.closed, slot.error = True, NO_TRIGGER_TIME
                continue
            w0, w1 = config.trigger_window_ms
            start = t + round(w0 * 1e6)
            end = t + round(w1 * 1e6)
            later = [x for x in times[i + 1 :] if x is not None and x > t]
            later += [x for x in limits_ns if x > t]
            if later:
                end = min(end, min(later))
            frame = None
            if end > start:
                frame = frames.take_first_between(camera, start, end - 1)  # [start, end)
            if frame is not None:
                slot.frame = frame
            elif now_ns >= end + margin_ns or at_deadline:
                slot.closed, slot.error = True, NO_FRAME
    if not open_shot.closed:
        return False
    return all(s.frame is not None or s.closed for s in open_shot.slots)


def stream_info(open_shot: OpenShot, config: CoreConfig) -> StreamInfo:
    """The window of the shot (decisions of the owner, #512, #625): from ``stream_before_ms``
    before the radar detection to ``stream_after_ms`` after it. A shot that the radar did not
    start: from its trigger. A lost ``shot`` record: from the estimated trigger. ``from_us`` is
    None if no time is known."""
    shot = open_shot.shot
    found: tuple[str, object] = ("estimate", open_shot.first_trigger_us())
    if shot is not None:
        for name, value in (("radar_us", shot.radar_us), ("trigger_us", shot.trigger_us)):
            if isinstance(value, int) and not isinstance(value, bool):
                found = (name, value)
                break
    name, t = found
    if not isinstance(t, int):
        return StreamInfo()
    return StreamInfo(
        from_us=t - round(config.stream_before_ms * 1000),
        to_us=t + round(config.stream_after_ms * 1000),
        reference=name,
        reference_us=t,
    )


def observe_period(
    memory: CameraMemory, camera: CameraId, frames: FrameSource, now_ns: int
) -> None:
    """Measure the period of a camera in stream mode from the frames that are in its ring."""
    memory.use_settings(frames.settings(camera), now_ns)
    recent = frames.between(camera, max(memory.since_ns, now_ns - PERIOD_SEARCH_NS), now_ns)
    if recent:
        reader = recent[-1].arrival_ns is not None
        memory.use_source(reader)
        # The reader gives also frames with only an estimate of the time: they are no period.
        recent = [f for f in recent if is_clocked(f) or not reader]
    memory.observe([f.t_ns / 1000 for f in recent])


def fill_stream(
    open_shot: OpenShot,
    camera: CameraId,
    frames: FrameSource,
    relation: ClockRelation,
    now_ns: int,
    config: CoreConfig,
    margin_ns: int,
    memory: Mapping[CameraId, CameraMemory],
) -> None:
    """Keep the frames of the stream window of a camera; make the result when all of them are
    there, or at the deadline (2 s after ``shot_end``, plus ``LATE_GRACE_NS``).

    The ring drops its oldest frames first. Thus the frames are kept from the first call on.

    The time alone does not tell that the frames are there: the thread of the camera can be late
    (issue #688). But it gives the frames in their sequence. Thus a frame from after the window
    shows that no frame of the window can still come. A camera that is not connected, or that is
    not in stream mode now, gives no such frame: the result does not wait for it.
    """
    take = open_shot.stream.setdefault(camera, StreamTake())
    if take.result is not None:
        return
    at_deadline = open_shot.deadline_ns is not None and now_ns >= open_shot.deadline_ns
    info = stream_info(open_shot, config)
    if info.from_us is None or info.to_us is None:
        if open_shot.closed:  # a later line can still give the time
            take.result = StreamResult(info, [], NO_REFERENCE)
        return
    delay_max_us = config.stream_delay_max_ms * 1000
    end_ns = relation.to_app_ns(info.to_us + round(delay_max_us))
    start_ns = relation.to_app_ns(info.from_us)
    if not take.passed:  # before ``between``: the camera thread can add frames between the two
        latest = frames.latest(camera)
        take.passed = latest is not None and latest.t_ns > end_ns
    for frame in frames.between(camera, start_ns, end_ns):
        take.frames[frame.sequence] = frame
    left_ns = frames.left_ns(camera)
    if left_ns is not None and start_ns <= left_ns <= end_ns:
        take.left = take.left or all(f.t_ns != left_ns for f in take.frames.values())
    # The result needs the level of each frame. A JPEG frame needs a decode (about 1 ms): some at
    # each call, so that the core thread does not do all of them at the end of the window.
    waiting = [f for f in take.frames.values() if isinstance(f.payload, bytes)]
    for frame in [f for f in waiting if f.sequence not in take.measured][:LEVELS_EACH_CALL]:
        mean_level(frame.payload)
        take.measured.add(frame.sequence)
    early = now_ns < end_ns + margin_ns
    gone = None
    if not frames.connected(camera):
        gone = "disconnected"
    elif frames.mode(camera) != "stream":
        gone = "mode_changed"
    if not open_shot.session_ended:
        if at_deadline:
            take.limit_ns = now_ns if take.limit_ns is None else take.limit_ns
            at_deadline = now_ns >= take.limit_ns + LATE_GRACE_NS
        if not at_deadline and (early or not (take.passed or gone)):
            return
    # By number: a frame with only its time of arrival has a time after that of the next frames.
    kept = sorted(take.frames.values(), key=lambda f: f.sequence)
    record = None if open_shot.shot is None else open_shot.shot.raw
    shutter = None
    exposure_us = exposure_setting_us(frames.settings(camera))
    if record is not None:
        shutter = shutter_of(
            record.get(f"shutter_{camera}"),
            record.get("shutter_open_level"),
            exposure_us,
        )
    learned = memory[camera]
    observe_period(learned, camera, frames, now_ns)
    result = stream_frames(
        kept,
        [(f.t_ns - relation.offset_ns) / 1000 for f in kept],
        info,
        shutter,
        ShotTimes.of(record),
        known_delay_us=learned.delay_us,
        known_period=learned.period(),
        exposure_us=exposure_us,
        first_delay_us=config.stream_delay_first_ms * 1000,
        delay_max_us=delay_max_us,
        tolerance_us=clock_tolerance_us(relation.rtt_ns / 1000, relation.age_s(now_ns)),
    )
    unfinished = None
    if not take.passed:
        unfinished = gone or ("session_end" if open_shot.session_ended else None)
        if unfinished is None and not early:  # early: the relation of the clocks is wrong
            unfinished = "reader_late"
    loss = None
    # The service numbers its frames without a gap: a gap is a frame that left between two looks.
    if take.left or any(b.sequence - a.sequence > 1 for a, b in pairwise(kept)):
        loss = "ring"
    elif any(f.lost_before for f in kept):
        loss = "reader_lost"
    result.tell_missing(take.passed, unfinished or loss)
    by_clock = result.info.shutter_source == FRAME_CLOCK or all(is_clocked(f) for f in kept)
    if (
        result.info.delay_source == "light"
        and result.info.frame_delay_us is not None
        and not by_clock  # that delay is not to the arrival
    ):
        learned.delay_us = float(result.info.frame_delay_us)
    if shutter is not None:
        learned.edges_us = shutter.period_us
    take.result = result
    take.frames = {}


# --------------------------------------------------------------------------- the record


def _stream_camera(
    result: StreamResult, cam: CameraContext, camera: CameraId, clock: AppClock
) -> tuple[CameraRecord, list[FrameInput], str]:
    """The camera record of a stream window, the images for the checks, and the text for the
    check of the frames ("": no problem)."""
    records = []
    for k, item in enumerate(result.frames):
        f = item.frame
        clocked = is_clocked(f)
        records.append(
            FrameRecord(
                frame=k,
                status="ok",
                encoding=f.encoding,
                width=f.width,
                height=f.height,
                flash_us=[b.start_us for b in item.ball],
                frame_utc=format_utc_us(clock.utc_us(arrival_ns(f))),
                frame_time_utc=format_utc_us(clock.utc_us(f.t_ns)) if clocked else None,
                frame_time_source=FRAME_CLOCK if clocked else None,
                image=f.payload,
                open_us=item.open_us,
                close_us=item.close_us,
                ball_flashes=list(item.ball),
                club_flashes=list(item.club),
                level=None if item.level is None else round(item.level, 2),
                light=item.light,
            )
        )
    error = result.problem
    if error is not None and not cam.connected:
        error = f"camera {camera.upper()} is not connected; {error}"
    status = "ok" if error is None else ("partial" if records else "missing")
    bad = ""
    if not records:
        bad = error or NO_FRAME
    elif result.flash_frame_lost:
        bad = "a frame with a flash is missing"
    elif result.light_problem is not None:
        bad = result.light_problem
    images = [FrameInput("ok", i.frame.payload) for i in result.frames_to_check()]
    record = CameraRecord(status, _device(cam.identity), records, error, result.info)
    return record, images, bad


@dataclass(slots=True)
class CameraContext:
    identity: DeviceIdentity | None
    settings: dict[str, Any] | None
    connected: bool


def _device(identity: DeviceIdentity | None) -> CameraDevice | None:
    return None if identity is None else CameraDevice(identity.name, identity.path, identity.serial)


@dataclass(slots=True)
class RadarOutcome:
    info: RadarInfo
    problems: list[str]


def radar_of(open_shot: OpenShot) -> RadarOutcome:
    """``radar`` of shot.json with the array, and the problems for the error event."""
    shot, end = open_shot.shot, open_shot.end
    problems: list[str] = []
    head = shot.radar if shot is not None else {}
    fs = head.get("fs") if isinstance(head.get("fs"), int) else None
    first_us = head.get("first_us") if isinstance(head.get("first_us"), int) else None
    n = head.get("n") if isinstance(head.get("n"), int) else None
    missing = head.get("missing") if isinstance(head.get("missing"), int) else None
    expected: int | None = None
    if end is not None and end.chunks is not None:
        expected = end.chunks
    elif shot is not None and shot.radar_chunks is not None:
        expected = shot.radar_chunks
    elif open_shot.radar:
        ofs = {c.of for c in open_shot.radar.values() if c.of is not None}
        expected = max(ofs) if ofs else None
    joined = join_radar(open_shot.radar, fs, first_us, n)
    problems.extend(joined.errors)
    received = joined.received
    det_expected = None
    if end is not None and end.det_chunks is not None:
        det_expected = end.det_chunks
    elif shot is not None:
        det_expected = shot.det_chunks
    det_first_us, det = shot_det_values(open_shot.det, det_expected)
    if shot is not None and (n == 0 or (expected == 0 and not open_shot.radar)):
        status = "none"
        samples = None
    else:
        complete = (
            shot is not None
            and end is not None
            and expected is not None
            and received == expected
            and not joined.errors
        )
        status = "ok" if complete else "incomplete"
        samples = joined.samples
        if shot is None:
            problems.append("the shot record is lost")
        if end is None:
            problems.append("the shot_end record is lost")
        if expected is not None and received < expected:
            problems.append(f"{received} of {expected} radar records arrived; the lost rows are 0")
    if det_expected and det is None:
        problems.append(f"{len(open_shot.det)} of {det_expected} shot_det records arrived")
    info = RadarInfo(
        status=status,
        fs=joined.fs if samples is not None else fs,
        first_us=joined.first_us if samples is not None else first_us,
        n=joined.n if samples is not None else n,
        missing=missing,
        chunks_expected=expected,
        chunks_received=received,
        det_first_us=det_first_us,
        det=det,
        samples=samples,
    )
    return RadarOutcome(info, problems)


def build_shot_record(
    open_shot: OpenShot,
    *,
    session_id: str,
    app: AppInfo,
    clock: AppClock,
    relation: ClockRelation | None,
    cameras: dict[CameraId, CameraContext],
    created_ns: int,
    mic_distance_m: float,
    mic_distance_default: bool = False,
) -> tuple[ShotRecord, list[str]]:
    """The shot record of a complete ``OpenShot``, with its checks, and the radar problems.
    ``mic_distance_m``, ``mic_distance_default``: as in ``ChecksInput``."""
    shot = open_shot.shot
    radar = radar_of(open_shot)

    def utc_of_trigger(trigger_us: int | None) -> int | None:
        if trigger_us is None or relation is None:
            return None
        return clock.utc_us(relation.to_app_ns(trigger_us))

    camera_records: dict[str, CameraRecord] = {}
    frame_inputs: dict[str, list[FrameInput]] = {}
    stream_problems: dict[str, str] = {}
    for camera in CAMERA_IDS:
        cam = cameras.get(camera) or CameraContext(None, None, False)
        take = open_shot.stream.get(camera)
        if take is not None:
            result = take.result or StreamResult(StreamInfo(), [], NO_RELATION)
            camera_records[camera], frame_inputs[camera], stream_problems[camera] = _stream_camera(
                result, cam, camera, clock
            )
            continue
        frames: list[FrameRecord] = []
        inputs: list[FrameInput] = []
        for slot in sorted(
            (s for s in open_shot.slots if s.camera == camera), key=lambda s: s.index
        ):
            trig_utc_us = utc_of_trigger(slot.trigger_us)
            trig_utc = None if trig_utc_us is None else format_utc_us(trig_utc_us)
            f = slot.frame
            if f is not None:
                frame_utc_us = clock.utc_us(arrival_ns(f))
                frames.append(
                    FrameRecord(
                        frame=slot.index,
                        status="ok",
                        encoding=f.encoding,
                        width=f.width,
                        height=f.height,
                        trigger_us=slot.trigger_us,
                        trigger_utc=trig_utc,
                        flash_us=list(slot.flash_us),
                        frame_utc=format_utc_us(frame_utc_us),
                        frame_delay_ms=(
                            None if trig_utc_us is None else delay_ms(frame_utc_us, trig_utc_us)
                        ),
                        image=f.payload,
                    )
                )
                inputs.append(FrameInput("ok", f.payload))
            else:
                error = slot.error or NO_FRAME
                if not cam.connected:
                    error = f"camera {camera.upper()} is not connected; {error}"
                frames.append(
                    FrameRecord(
                        frame=slot.index,
                        status="missing",
                        trigger_us=slot.trigger_us,
                        trigger_utc=trig_utc,
                        flash_us=list(slot.flash_us),
                        error=error,
                    )
                )
                inputs.append(FrameInput("missing", None, error))
        ok = sum(1 for fr in frames if fr.status == "ok")
        if frames and ok == len(frames):
            status, error_text = "ok", None
        elif ok:
            status, error_text = "partial", f"{len(frames) - ok} of {len(frames)} frames missing"
        else:
            status = "missing"
            error_text = (
                frames[0].error if frames else "no camera trigger time: the shot record is lost"
            )
        camera_records[camera] = CameraRecord(status, _device(cam.identity), frames, error_text)
        frame_inputs[camera] = inputs

    controller_record = None if shot is None else dict(shot.raw)
    checks = run_checks(
        ChecksInput(
            controller_record=controller_record,
            frames_a=frame_inputs["a"],
            frames_b=frame_inputs["b"],
            stream_a=stream_problems.get("a"),
            stream_b=stream_problems.get("b"),
            radar_status=radar.info.status,
            radar_missing=radar.info.missing,
            mic_distance_m=mic_distance_m,
            mic_distance_default=mic_distance_default,
            radar_chunks_expected=radar.info.chunks_expected,
            radar_chunks_received=radar.info.chunks_received,
        )
    )
    first_trigger = None
    if shot is not None:
        triggers, _ = camera_triggers(shot)
        first_trigger = triggers[0] if triggers else None
    first_trigger_utc = utc_of_trigger(first_trigger)
    ctx = open_shot.ctx
    record = ShotRecord(
        number=ctx.number,
        session_id=session_id,
        created_utc=clock.utc_text(created_ns),
        app=app,
        controller=ControllerInfo(ctx.fw, ctx.proto, ctx.boot, ctx.boot_id, open_shot.shot_id),
        trigger=None if shot is None else shot.trigger,
        clock=None if relation is None else ClockInfo.from_relation(relation, clock),
        pc_times=PcTimes(
            record_received_utc=(
                None
                if open_shot.end_received_ns is None
                else clock.utc_text(open_shot.end_received_ns)
            ),
            camera_trigger_utc=(
                None if first_trigger_utc is None else format_utc_us(first_trigger_utc)
            ),
        ),
        controller_record=controller_record,
        controller_settings=None if shot is None or shot.settings is None else dict(shot.settings),
        camera_settings={c: (cameras[c].settings if c in cameras else None) for c in CAMERA_IDS},
        cameras=camera_records,
        radar=radar.info,
        checks=dict(checks),
        link_lines=link_lines(open_shot.lines),
        labels=ctx.labels,
    )
    return record, radar.problems
