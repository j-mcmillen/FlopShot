"""The session writer: a synthetic session in the shot record format (task V2-T2, issue #70).

vision-plan.md section 4.8: the generator writes a session in the shot record format, and a
file ``truth.json`` in each record. The session goes through the storage code of the capture
app, so that each tool reads it as a real session:

- ``Session.create`` makes the session folder, ``session.json`` (with the synthetic mark of
  shot record format section 6.1), ``events.jsonl`` and the session lock (section 6.1). The
  lock stays held until the session ends.
- The controller lines of each shot come from the simulated controller
  (``flopshot.sim.records.shot_records`` and ``flopshot.sim.radar.SyntheticRadar``): the
  ``shot``, ``radar``, ``shot_det`` and ``shot_end`` records of controller-link.md sections 4
  and 7.7. The trigger time is set so that the flash times of the controller record are
  exactly the flash times of the ``FlashPattern`` that the renderer used.
- The record is built by the core of the app (``flopshot.core.shots.build_shot_record``): the
  frames objects, the radar array from the ``radar`` records, the detector values, the clock
  relation and the checks of capture-app-design.md section 13.
- ``Session.allocate_record`` gives the number and the ``.partial`` folder.
  ``truth.json`` goes into the ``.partial`` folder first; then ``StorageWriter.write_now``
  writes the images (8-bit grey PNG), ``radar.npy``, ``link.txt``, ``labels.json`` and
  ``shot.json`` last, and renames the folder (shot record format, section 3). Thus a record
  is complete with its truth, or it is not there.
- ``link.log`` has the ``hello`` record and the lines of each shot.
- ``Session.end`` writes ``end_utc``, the counts and the ``session_end`` event, and releases
  the lock.

No wall clock: all times come from ``SessionSpec.start_utc`` and the controller times of the
shots. All random values come from ``SessionSpec.seed``. The same inputs give the same bytes
in each file (the folder name uses the local time of the computer, as for a real session).

``write_session(..., workers=N)`` renders the records in ``N`` worker processes
(``flopshot.synth.parallel``): the same bytes, because the seed of each record comes from the
session seed and the position of the record. The main process writes the records in their order
(the controller lines and the radar noise stay in one process).

API for the later tasks (V2-T4 shot sets, V2-T5 benchmark, V2-T7 session player):
``SessionSpec`` with a list of ``RecordSpec`` (``ShotSpec``, ``FlashPattern``, scene options,
``extra`` objects, the truth of the extra objects, an optional geometry for the record: a
geometry that changes between two shots is a unit that moved), then ``write_session``.
Other items (frames of the session calibration, watch frames) are not done: ``SessionSpec``
takes a sequence of items, and a later item type joins ``_write_item``.
"""

from __future__ import annotations

import uuid
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from flopshot import __version__
from flopshot.blasthreads import one_blas_thread
from flopshot.cameras.interface import DeviceIdentity, Frame
from flopshot.core.clock import AppClock
from flopshot.core.config import MIC_DISTANCE_M
from flopshot.core.radar import DetChunk
from flopshot.core.shots import (
    CLOSED_END,
    CameraContext,
    OpenShot,
    ShotContext,
    build_shot_record,
    make_slots,
)
from flopshot.link.clock import ClockRelation
from flopshot.link.linklog import RECEIVED, LinkLog
from flopshot.link.protocol import Radar, Shot, ShotDet, ShotEnd, dumps_record, parse_line
from flopshot.sim.controller import SEND_DELAY_US, fw_version
from flopshot.sim.radar import SyntheticRadar, sample_index
from flopshot.sim.records import (
    CAMERA_DELAY_US,
    SHUTTER_CLOSE_AFTER_US,
    SHUTTER_OPEN_US,
    ShotRun,
    shot_records,
)
from flopshot.sim.settings import default_settings
from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.fileio import fsync_dir, write_bytes_durable
from flopshot.storage.labels import new_labels
from flopshot.storage.model import SYNTHETIC_FIELD, AppInfo, CameraDevice, SessionNotes
from flopshot.storage.names import PNG_GRAY8, SHOT, TRUTH_JSON, record_path
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter
from flopshot.synth.arrangement import microphone_position
from flopshot.synth.camera import CAMERAS, StereoRig
from flopshot.synth.flash import FlashPattern
from flopshot.synth.flight import ShotSpec
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.parallel import CameraTask, RenderPool, camera_tasks, check_workers, rig_key
from flopshot.synth.render import Renderer, RenderSettings
from flopshot.synth.scene import SceneObject, Strobe
from flopshot.synth.shot import ShotTruth, SynthFrames, build_scene, render_shot, shot_truth
from flopshot.synth.truth import GENERATOR, truth_json, truth_text

#: The controller protocol of a synthetic session: 3 (firmware 0.5.0). Protocol 4 (firmware
#: 0.6.0, controller link section 9) adds only the microphone blank, which the simulator does
#: not model (no strobe: ``null``, 0). Protocol 3 keeps the files of the shot sets and the hashes
#: of their manifest (``flopshot.synth.sets``) without change.
SESSION_PROTO = 3
#: The default start of a synthetic session: a fixed time, not the wall clock.
DEFAULT_START_UTC = datetime(2026, 12, 20, 19, 30, 5, tzinfo=UTC)
#: The controller time (``esp_timer``, us) at the start of the session.
DEFAULT_CONTROLLER_START_US = 10_000_000
#: The ``hello`` record arrives this time after the start of the session.
HELLO_AFTER_US = 2_000
#: The first trigger must come this time or more after the start of the session.
FIRST_SHOT_MIN_US = 1_000_000
#: The time between two lines of one shot at the computer (the lines come together).
LINE_STEP_US = 50
#: From the ``shot_end`` line to the completed record (as make_example.py).
RECORD_AFTER_END_US = 180_000
#: From the completed record to the end of the session.
END_AFTER_LAST_US = 2_000_000
#: The frame delay of each camera (``frame_delay_ms``, as in the example session).
DEFAULT_FRAME_DELAY_MS: Mapping[str, float] = {"a": 38.4, "b": 41.9}
#: The round-trip time of the clock relation (shot record format, section 5.3).
CLOCK_RTT_US = 1_400
#: The bank voltage of the controller records (the default of the simulated controller).
BANK_MV = 14_980
#: The time from the trigger to the first flash in ``camera_sync`` "strobe" mode, without
#: ``flash_delay_us`` (``flopshot.sim.records.shot_records``: the later shutter edge plus
#: 37 us).
_STROBE_LATENCY_US = CAMERA_DELAY_US + max(SHUTTER_OPEN_US) + 37

ProgressHook = Callable[["SynthRecord"], None]
#: The results of the tasks of one frame (in the order of ``CAMERAS``), and their futures.
FrameResults = tuple[tuple[np.ndarray, np.ndarray | None], ...]
_Futures = list[Future[tuple[np.ndarray, np.ndarray | None]]]


# ---------------------------------------------------------------- inputs


@dataclass(frozen=True, slots=True, eq=False)
class RecordSpec:
    """One shot record of a synthetic session.

    - ``shot``, ``pattern``: the shot and the flashes of its frame (``pattern.frame`` must be
      0: the app has one frame for each shot, shot record format section 5.4).
    - ``geometry``: the position of the unit for this shot. None: the geometry of the session.
      A different geometry from one shot to the next is a unit that moved (task V2-T4).
    - ``strobe``, ``tee``, ``mat``, ``extra``: the scene (``flopshot.synth.shot.build_scene``).
      ``extra`` takes the objects of task V2-T3.
    - ``objects_truth``: the truth of the ``extra`` objects, object name to a JSON-ready dict.
      It goes into ``objects`` of ``truth.json``.
    - ``ball_object``: the object of the ball of the shot (``build_scene(ball=...)``), for
      example a marked ball (task V2-T3). None: the plain ball.
    - ``noise``: False gives frames without noise. ``seed``: the seed of the noise. None: a
      seed from the session seed and the position of the item.
    - ``club``, ``ball``, ``player``: the labels at the start of the record. ``record_spec``
      (``flopshot.synth.objects``) gives ``ball`` ``"marked"`` for a marked ball.
    """

    shot: ShotSpec
    pattern: FlashPattern
    geometry: SessionGeometry | None = None
    strobe: Strobe | None = None
    tee: bool = True
    mat: bool = True
    extra: tuple[SceneObject, ...] = ()
    objects_truth: Mapping[str, Any] = field(default_factory=dict)
    ball_object: SceneObject | None = None
    noise: bool = True
    seed: int | None = None
    club: str | None = None
    ball: str | None = "normal"
    player: str | None = None


SessionItem = RecordSpec
"""An item of a synthetic session. Only shot records at this time. Later: frames of the
session calibration and watch frames (vision-plan.md section 4.8)."""


@dataclass(frozen=True, slots=True, eq=False)
class SessionSpec:
    """A synthetic session.

    - ``rig``: the two cameras (one rig for the session: a camera calibration).
    - ``geometry``: the position of the unit (``RecordSpec.geometry`` can change it).
    - ``items``: the records, in the order of the shots. Their ``launch_us`` must increase.
    - ``seed``: the source of all random values (session id, controller boot value, radar
      noise, the noise seed of each record without its own seed).
    - ``start_utc``: the start of the session (with a time zone). Not the wall clock.
    - ``controller_start_us``: the controller time at ``start_utc``.
    - ``session_id``: None gives a UUID from ``seed``.
    - ``controller_settings``: changes of the controller settings (sim defaults otherwise).
      The flash settings come from the pattern of each record.
    - ``mic_distance_m``: the distance from the ball to the microphone. None: calculated for
      each record from the ball at rest to the microphone on the board of the unit
      (``arrangement.microphone_position``). The check ``detection_before_impact`` then uses
      the default of the app (``MIC_DISTANCE_M``), as a session of the app without a session
      calibration; but its text does not tell that this is the default (``_Writer``). A number:
      the distance of all the records, and the setting of the check.
    - ``set_name``: the name of the shot set of the session (task V2-T4). It goes into ``set``
      of the synthetic mark (shot record format section 6.1). None: no ``set``.
    """

    rig: StereoRig
    geometry: SessionGeometry
    items: Sequence[SessionItem]
    seed: int = 0
    name: str = "synthetic"
    start_utc: datetime = DEFAULT_START_UTC
    controller_start_us: int = DEFAULT_CONTROLLER_START_US
    session_id: str | None = None
    settings: RenderSettings | None = None
    players: Sequence[str] = ()
    notes: SessionNotes | None = None
    controller_settings: Mapping[str, Any] = field(default_factory=dict)
    frame_delay_ms: Mapping[str, float] = field(
        default_factory=lambda: dict(DEFAULT_FRAME_DELAY_MS)
    )
    proto: int = SESSION_PROTO
    mic_distance_m: float | None = None
    set_name: str | None = None


# ---------------------------------------------------------------- outputs


@dataclass(frozen=True, slots=True, eq=False)
class SynthRecord:
    """One written record: its number, its folder, the truth and the flash times."""

    number: int
    path: Path
    truth: ShotTruth
    truth_json: dict[str, Any]
    flash_us: tuple[int, ...]
    verdict: str | None


@dataclass(frozen=True, slots=True, eq=False)
class SynthSession:
    folder: Path
    session_id: str
    records: tuple[SynthRecord, ...]


# ---------------------------------------------------------------- times


class _Times:
    """The clocks of the session without the wall clock.

    App time (ns) 0 is the start of the session. ``app_ns = controller_us x 1000 +
    offset_ns`` (``ClockRelation``). UTC comes from ``AppClock`` with the anchor
    (0, ``start_utc``).
    """

    def __init__(self, start_utc: datetime, controller_start_us: int) -> None:
        if start_utc.tzinfo is None:
            raise ValueError("start_utc must have a time zone")
        delta = start_utc.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)
        start_us = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
        self.start_us = start_us
        self.controller_start_us = int(controller_start_us)
        self.clock = AppClock(perf_ns=0, utc_ns=start_us * 1000)
        self.now_ns = 0

    def app_ns(self, controller_us: int) -> int:
        return (int(controller_us) - self.controller_start_us) * 1000

    def utc(self, app_ns: int | None = None) -> str:
        return self.clock.utc_text(self.now_ns if app_ns is None else app_ns)

    def text_now(self) -> str:
        """The ``now`` of the event log: the current time of the session."""
        return self.utc()

    def relation(self, boot_id: int) -> ClockRelation:
        measured = self.app_ns(self.controller_start_us + HELLO_AFTER_US + 500_000)
        return ClockRelation(
            offset_ns=-self.controller_start_us * 1000,
            rtt_ns=CLOCK_RTT_US * 1000,
            measured_ns=measured,
            tries=5,
            good=5,
            boot=boot_id,
            generation=1,
        )


# ---------------------------------------------------------------- the writer


def _rng(seed: int, *keys: int) -> np.random.Generator:
    return np.random.default_rng([int(seed) & 0xFFFFFFFF, *keys])


def item_seed(session_seed: int, position: int) -> int:
    """The noise seed of item ``position`` (from 0) without its own seed."""
    return int(_rng(session_seed, 2, position).integers(0, 2**31))


def record_seed(spec: SessionSpec, position: int, rec: RecordSpec) -> int | None:
    """The noise seed of the record at ``position``: None without noise, else its own seed or
    ``item_seed``. It depends only on the record and its position (also with workers)."""
    if not rec.noise:
        return None
    return rec.seed if rec.seed is not None else item_seed(spec.seed, position)


def _session_id(seed: int) -> str:
    rng = _rng(seed, 1)
    return str(
        uuid.UUID(int=int(rng.integers(0, 2**63)) << 64 | int(rng.integers(0, 2**63)), version=4)
    )


def _boot_id(seed: int) -> int:
    return int(_rng(seed, 3).integers(0, 2**32))


def default_notes(distance_m: float, seed: int) -> SessionNotes:
    """``notes`` of session.json for a ``SessionSpec`` without ``notes``: the distance of the
    unit, the synthetic mark with the generator and the seed, and the ball type."""
    return SessionNotes(
        setup=f"Unit {distance_m:.3f} m from the reference point",
        text=f"SYNTHETIC SESSION: {GENERATOR} {__version__}, seed {seed}",
        ball="normal",
    )


def _camera_identity(camera: str) -> DeviceIdentity:
    return DeviceIdentity(f"{GENERATOR} camera {camera.upper()}", f"synthetic:{camera}", None)


def _camera_settings(rig: StereoRig, camera: str) -> dict[str, Any]:
    m = rig.model(camera)  # type: ignore[arg-type]
    return {
        "mode": "trigger",
        "width": int(m.width_px),
        "height": int(m.height_px),
        "format": "synthetic",
        "exposure": None,
        "gain": None,
    }


def strobe_latency_us(flash_delay_us: int) -> int:
    """The time from a camera trigger to the start of its first flash in ``camera_sync``
    "strobe" mode (``flopshot.sim.records``). The watch frames use it too (V2-T3)."""
    return _STROBE_LATENCY_US + int(flash_delay_us)


def _trigger_us(pattern: FlashPattern, settings: Mapping[str, Any]) -> int:
    """The trigger time that gives the first flash at ``pattern.first_us`` (sim records)."""
    return int(pattern.first_us) - strobe_latency_us(int(settings["flash_delay_us"]))


def _apply_offsets(record: dict[str, Any], pattern: FlashPattern) -> None:
    """A pattern with ``offsets_us`` (controller-link.md section 7.7, ``flash_offsets_us``):
    the simulated controller has only equal intervals, so the flash times, the close edges
    of the shutters and the flag ``flashes_in_exposure`` are set from the pattern."""
    flash_us = pattern.flash_us()
    record["flash_us"] = flash_us
    record["frame_flash_us"] = [list(flash_us)]
    record[FLASH_KEY]["offsets_us"] = list(pattern.offsets())
    record["settings"]["flash_offsets_us"] = list(pattern.offsets())
    end = flash_us[-1] + SHUTTER_CLOSE_AFTER_US
    inside = True
    for name, delta in (("shutter_a", 0), ("shutter_b", 12)):
        sh = record[name]
        if sh["open_us"] is None:
            inside = False
            continue
        sh["close_us"] = end + delta
        sh["edge_us"] = [sh["open_us"], end + delta]
        inside = inside and all(
            sh["open_us"] <= f and f + pattern.width_us <= sh["close_us"] for f in flash_us
        )
    record["flags"]["flashes_in_exposure"] = inside


def record_mic_distance_m(spec: SessionSpec, rec: RecordSpec) -> float:
    """The distance from the ball to the microphone for a record: ``SessionSpec.mic_distance_m``,
    or (None) from the ball at rest to the microphone on the board of the unit. Thus the sound
    delay of a record is not exactly that of the distance of the session calibration (camera A to
    the reference point): it has the error of the real unit (vision-design.md section 6.4)."""
    if spec.mic_distance_m is not None:
        return spec.mic_distance_m
    ball = rec.shot.p0_unit_m(rec.geometry or spec.geometry)
    return float(np.linalg.norm(ball - microphone_position(spec.rig)))


def controller_lines(
    *,
    shot_id: int,
    shot: ShotSpec,
    pattern: FlashPattern,
    settings: Mapping[str, Any],
    radar: SyntheticRadar,
    proto: int,
    mic_distance_m: float,
) -> tuple[list[str], int, int]:
    """The controller lines of one shot, the trigger time and the send time (controller us).

    The simulated controller makes the records (controller-link.md sections 4 and 7.7). The
    radar data has the swing of the simulator with the impact at ``shot.impact_us`` (the start
    of the contact; ``launch_us`` for a shot without a contact phase). The microphone hears the
    impact after the sound delay of ``mic_distance_m``.
    """
    if pattern.frame != 0:
        raise ValueError("one frame for each shot: the pattern must have frame 0")
    s = dict(settings)
    s["flash_count"] = int(pattern.count)
    s["flash_width_us"] = int(pattern.width_us)
    if pattern.offsets_us is None:
        s["flash_period_us"] = int(pattern.period_us)
    trigger = _trigger_us(pattern, s)
    impact = round(float(shot.impact_us))
    radar.add_swing(sample_index(impact))
    mic_us = impact + round(mic_distance_m / 343.0 * 1_000_000)
    send_at = trigger + int(s["radar_post_ms"]) * 1000 + SEND_DELAY_US
    run = ShotRun(
        shot_id, "radar", trigger, trigger, mic_us, send_at, s, BANK_MV, gate=None, proto=proto
    )
    records = shot_records(
        run, radar, now_us=send_at, aborted=False, cameras=True, ignored_triggers=0
    )
    if pattern.offsets_us is not None:
        _apply_offsets(records[0], pattern)
    if records[0]["flash_us"] != pattern.flash_us():
        raise AssertionError("the controller flash times differ from the flash pattern")
    return [dumps_record(r) for r in records], trigger, send_at


def _open_shot(
    lines: Sequence[str], ctx: ShotContext, boot_id: int, first_ns: int, step_ns: int
) -> OpenShot:
    """The lines of one shot in an ``OpenShot``, as ``core.assembly.ShotAssembly.on_line``
    collects them."""
    shot_id: int | None = None
    open_shot: OpenShot | None = None
    for i, line in enumerate(lines):
        item = parse_line(line)
        t_ns = first_ns + i * step_ns
        if not isinstance(item, Shot | Radar | ShotDet | ShotEnd):
            raise ValueError(f"not a line of a shot: {line[:80]}")
        if open_shot is None:
            shot_id = item.id
            if shot_id is None:
                raise ValueError("a shot line without a shot number")
            open_shot = OpenShot((boot_id, shot_id), ctx, t_ns, t_ns)
        open_shot.lines.append(line)
        open_shot.last_ns = t_ns
        if isinstance(item, Shot):
            open_shot.shot = item
        elif isinstance(item, Radar):
            open_shot.radar[int(item.seq or 0)] = item
        elif isinstance(item, ShotDet):
            seq = int(item.seq or 0)
            open_shot.det[seq] = DetChunk(seq, item.of, item.first_us, list(item.v))
        else:
            open_shot.end = item
            open_shot.end_received_ns = t_ns
            open_shot.close_reason = CLOSED_END
            open_shot.end_ns = t_ns
    if open_shot is None or open_shot.shot is None or open_shot.end is None:
        raise ValueError("the shot lines must have the shot and shot_end records")
    return open_shot


def render_tasks(spec: SessionSpec) -> Iterator[tuple[CameraTask, ...]]:
    """The render tasks of each item for the workers (``write_session`` with workers): the
    scene and the seed of ``render_shot`` in ``_Writer._write_record``. No file is read or
    written."""
    settings = spec.settings or RenderSettings()
    key = rig_key(spec.rig, settings)
    for position, rec in enumerate(spec.items):
        if not isinstance(rec, RecordSpec):
            raise TypeError(f"cannot write a session item of type {type(rec).__name__}")
        scene = build_scene(
            rec.shot,
            rec.geometry or spec.geometry,
            strobe=rec.strobe,
            tee=rec.tee,
            mat=rec.mat,
            extra=tuple(rec.extra),
            ball=rec.ball_object,
        )
        yield camera_tasks(
            scene,
            spec.rig,
            rec.pattern.flashes(),
            seed=record_seed(spec, position, rec),
            settings=settings,
            key=key,
        )


class SessionRenders:
    """The renders of many sessions in one pool, with a look-ahead over the end of a session.

    ``RenderPool.frames`` knows only the tasks of one session: while the main process writes
    the last records of a session, the workers have no task. This class gives them the tasks of
    the next sessions (issue #380). Use it as a context manager::

        with SessionRenders(pool, [job.spec for job in jobs]) as renders:
            for _ in jobs:
                spec, frames = renders.next_session()
                write_session(spec, root, frames=frames)

    ``specs``: a function for each session that gives its ``SessionSpec``. The functions are
    called in their order, before the turn of their session: they must not use the disk.

    The memory: at most ``ahead`` frames (None: the number of workers plus 1, as
    ``RenderPool.frames``) are given to the workers before their turn. The limit counts frames,
    not sessions: sessions of one shot are not sufficient work for the workers one at a time.

    An error of a session that is made ahead (its function, its tasks, its renders) comes out at
    the turn of that session, not before: the sessions before it are complete. After an error,
    and at the end of the ``with`` block, the tasks that did not start are cancelled.
    """

    def __init__(
        self,
        pool: RenderPool,
        specs: Iterable[Callable[[], SessionSpec]],
        *,
        ahead: int | None = None,
    ) -> None:
        self._pool = pool
        self._limit = pool.workers + 1 if ahead is None else max(1, int(ahead))
        self._source = self._events(specs)
        # The sessions (a ``SessionSpec``), their frames (a list of futures) and at most one
        # error (an exception, the last entry), in their order.
        self._queue: deque[SessionSpec | _Futures | Exception] = deque()
        self._frames = 0

    def _events(
        self, specs: Iterable[Callable[[], SessionSpec]]
    ) -> Iterator[SessionSpec | tuple[CameraTask, ...]]:
        for make in specs:
            spec = make()
            yield spec
            yield from render_tasks(spec)

    def _fill(self) -> None:
        """Give tasks to the workers until ``_limit`` frames and one more are in the queue."""
        while self._frames <= self._limit:
            futures: _Futures = []
            try:
                event = next(self._source, None)
                if event is None:
                    return
                if isinstance(event, SessionSpec):
                    self._queue.append(event)
                    continue
                for task in event:
                    futures.append(self._pool.submit(task))
            except Exception as exc:  # it comes out at the turn of its session
                _cancel(futures)
                self._queue.append(exc)
                return
            except BaseException:
                _cancel(futures)
                raise
            self._queue.append(futures)
            self._frames += 1

    def _take(self) -> SessionSpec | _Futures:
        self._fill()
        if not self._queue:
            raise RuntimeError("no more sessions to render")
        entry = self._queue.popleft()
        if isinstance(entry, Exception):
            self.close()
            raise entry
        return entry

    def next_session(self) -> tuple[SessionSpec, Iterator[FrameResults]]:
        """The next session, and the results of its frames in the order of its items. Use all
        the frames of a session before the next call."""
        spec = self._take()
        if not isinstance(spec, SessionSpec):
            raise RuntimeError("the frames of the session before are not used")
        return spec, self._results(len(spec.items))

    def _results(self, count: int) -> Iterator[FrameResults]:
        for _ in range(count):
            futures = self._take()
            if isinstance(futures, SessionSpec):
                raise RuntimeError("the session has no more frames")
            self._frames -= 1
            try:
                results = tuple(f.result() for f in futures)
            except BaseException:
                _cancel(futures)
                self.close()
                raise
            yield results

    def close(self) -> None:
        """Cancel the tasks that did not start. The pool stays open."""
        self._source = iter(())
        self._frames = 0
        while self._queue:
            entry = self._queue.popleft()
            if isinstance(entry, list):
                _cancel(entry)

    def __enter__(self) -> SessionRenders:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _cancel(futures: _Futures) -> None:
    for f in futures:
        f.cancel()


class _Writer:
    def __init__(
        self,
        spec: SessionSpec,
        data_root: Path,
        on_record: ProgressHook | None,
        pool: RenderPool | None = None,
        frames: Iterator[FrameResults] | None = None,
    ):
        self.spec = spec
        self.pool = pool
        self.frames = frames
        self.data_root = Path(data_root)
        self.on_record = on_record
        self.times = _Times(spec.start_utc, spec.controller_start_us)
        self.boot_id = _boot_id(spec.seed)
        self.fw = fw_version(spec.proto)
        self.radar = SyntheticRadar(int(_rng(spec.seed, 4).integers(0, 2**31)))
        self.settings = default_settings(spec.proto)
        unknown = set(spec.controller_settings) - set(self.settings)
        if unknown:
            raise ValueError(f"unknown controller settings: {sorted(unknown)}")
        self.settings.update(spec.controller_settings)
        self.renderers: dict[int, Renderer] = {}
        self.hello = {
            "t": "hello",
            "fw": self.fw,
            "proto": spec.proto,
            "now_us": spec.controller_start_us + HELLO_AFTER_US,
            "boot": self.boot_id,
            "ring_s": 16,
            "sim": True,
        }
        self.app = AppInfo(__version__, None)
        self.last_us = spec.controller_start_us + FIRST_SHOT_MIN_US

    def mark(self) -> dict[str, Any]:
        """The synthetic mark of session.json (shot record format, section 6.1)."""
        mark: dict[str, Any] = {
            "generator": GENERATOR,
            "version": __version__,
            "seed": int(self.spec.seed),
        }
        if self.spec.set_name is not None:
            if not self.spec.set_name.strip():
                raise ValueError("the set name must not be empty")
            mark["set"] = self.spec.set_name
        return mark

    def write(self) -> SynthSession:
        spec = self.spec
        if not spec.items:
            raise ValueError("a synthetic session needs one item or more")
        players = list(dict.fromkeys([*spec.players, *(i.player for i in spec.items if i.player)]))
        notes = spec.notes or default_notes(spec.geometry.distance_m, spec.seed)
        # The ball type of the session (``notes.ball``): the ball label of the records when all
        # records have the same one (for example ``"marked"``), else the notes as they are.
        balls = {i.ball for i in spec.items}
        if len(balls) == 1 and notes.ball == "normal" and None not in balls:
            notes = replace(notes, ball=balls.pop())
        cameras = {c: CameraDevice(*_camera_identity(c).to_dict().values()) for c in CAMERAS}
        session = Session.create(
            self.data_root,
            spec.name,
            players=players,
            notes=notes,
            controller=self.hello,
            cameras=cameras,
            camera_settings={c: _camera_settings(spec.rig, c) for c in CAMERAS},
            app=self.app,
            computer=GENERATOR,
            start=spec.start_utc,
            session_id=spec.session_id or _session_id(spec.seed),
            now=self.times.text_now,
            extra={SYNTHETIC_FIELD: self.mark()},
        )
        link_log: LinkLog | None = None
        ended = False
        try:
            t_hello = self.times.app_ns(spec.controller_start_us + HELLO_AFTER_US)
            self.times.now_ns = t_hello
            session.events.controller("connect", 1, dict(self.hello))
            link_log = session.open_link_log(self.times.clock)
            link_log.write(t_hello, RECEIVED, dumps_record(self.hello))
            writer = StorageWriter(session.folder, session.events)
            records = []
            # ``own``: the frames of this session only. ``self.frames``: from the caller, who
            # also closes them.
            own = None
            if self.frames is None and self.pool is not None:
                own = self.pool.frames(render_tasks(spec))
            rendered = own if self.frames is None else self.frames
            try:
                for position, item in enumerate(spec.items):
                    frames = None
                    if rendered is not None:
                        frames = self._pool_frames(next(rendered), position, item)
                    records.append(
                        self._write_item(session, writer, link_log, position, item, frames)
                    )
            finally:
                if own is not None:
                    own.close()
            link_log.close()
            link_log = None
            end_ns = self.times.now_ns + END_AFTER_LAST_US * 1000
            self.times.now_ns = end_ns
            session.end(utc=self.times.utc(end_ns))
            ended = True
            return SynthSession(session.folder, session.session_id, tuple(records))
        finally:
            if link_log is not None:
                link_log.close()
            if not ended:
                session.close()

    def _write_item(
        self,
        session: Session,
        writer: StorageWriter,
        link_log: LinkLog,
        position: int,
        item: SessionItem,
        frames: SynthFrames | None = None,
    ) -> SynthRecord:
        if isinstance(item, RecordSpec):
            return self._write_record(session, writer, link_log, position, item, frames)
        raise TypeError(f"cannot write a session item of type {type(item).__name__}")

    def _renderer(self) -> Renderer:
        rig = self.spec.rig
        r = self.renderers.get(id(rig))
        if r is None:
            r = Renderer(rig, self.spec.settings or RenderSettings())
            self.renderers[id(rig)] = r
        return r

    def _pool_frames(
        self,
        results: FrameResults,
        position: int,
        rec: RecordSpec,
    ) -> SynthFrames:
        """The frames of a record from the results of its tasks (in the order of ``CAMERAS``).
        Only the images and the truth: the writer does not use the electrons."""
        spec = self.spec
        geometry = rec.geometry or spec.geometry
        images = {cam: image for cam, (image, _) in zip(CAMERAS, results, strict=True)}
        return SynthFrames(
            images,
            {},
            shot_truth(rec.shot, geometry, spec.rig, rec.pattern),
            rec.pattern.flashes(),
        )

    def _write_record(
        self,
        session: Session,
        writer: StorageWriter,
        link_log: LinkLog,
        position: int,
        rec: RecordSpec,
        frames: SynthFrames | None = None,
    ) -> SynthRecord:
        spec, times = self.spec, self.times
        geometry = rec.geometry or spec.geometry
        shot_id = position + 1
        lines, trigger_us, send_at = controller_lines(
            shot_id=shot_id,
            shot=rec.shot,
            pattern=rec.pattern,
            settings=self.settings,
            radar=self.radar,
            proto=spec.proto,
            mic_distance_m=record_mic_distance_m(spec, rec),
        )
        if trigger_us <= self.last_us:
            raise ValueError(
                f"item {position}: the shot (trigger at {trigger_us} us) must come after the "
                f"previous record and the lock-out (after {self.last_us} us); give a later "
                "launch_us"
            )
        # The record starts at the first line of the shot (shot record format, section 4.1).
        first_ns = times.app_ns(send_at)
        times.now_ns = first_ns
        number = session.allocate_record(SHOT)
        labels = new_labels(rec.club, rec.ball, rec.player, times.utc(first_ns))
        ctx = ShotContext(number, labels, 1, self.boot_id, self.fw, spec.proto)
        step = LINE_STEP_US * 1000
        open_shot = _open_shot(lines, ctx, self.boot_id, first_ns, step)
        for k, line in enumerate(lines):
            link_log.write(first_ns + k * step, RECEIVED, line)
        make_slots(open_shot, int(self.settings["radar_pre_ms"]))

        seed = record_seed(spec, position, rec)
        if frames is None:
            frames = render_shot(
                rec.shot,
                geometry,
                spec.rig,
                rec.pattern,
                seed=seed,
                strobe=rec.strobe,
                tee=rec.tee,
                mat=rec.mat,
                extra=tuple(rec.extra),
                ball=rec.ball_object,
                renderer=self._renderer(),
            )
        assert frames.truth is not None
        for slot in open_shot.slots:
            image = np.ascontiguousarray(frames.images[slot.camera])
            if slot.trigger_us is None:
                raise AssertionError("the shot record has no camera trigger")
            delay_us = round(float(spec.frame_delay_ms[slot.camera]) * 1000)
            slot.frame = Frame(
                slot.camera,
                number - 1,
                times.app_ns(slot.trigger_us + delay_us),
                image,
                PNG_GRAY8,  # type: ignore[arg-type]
                int(image.shape[1]),
                int(image.shape[0]),
            )
        created_ns = times.app_ns(send_at) + (len(lines) - 1) * step + RECORD_AFTER_END_US * 1000
        cams = {
            c: CameraContext(_camera_identity(c), _camera_settings(spec.rig, c), True)
            for c in CAMERAS
        }
        record, problems = build_shot_record(
            open_shot,
            session_id=session.session_id,
            app=self.app,
            clock=times.clock,
            relation=times.relation(self.boot_id),
            cameras=cams,  # type: ignore[arg-type]
            created_ns=created_ns,
            mic_distance_m=(MIC_DISTANCE_M if spec.mic_distance_m is None else spec.mic_distance_m),
            # No ``mic_distance_default``: the text of the check ``detection_before_impact`` must
            # not change, because the ``files`` hashes of ``synth/sets/manifest.json`` are of the
            # exact bytes of each ``shot.json`` (issue #498).
        )
        if problems:
            raise AssertionError(f"record {number}: problems in the synthetic data: {problems}")

        truth = truth_json(
            frames.truth,
            record=number,
            session_id=session.session_id,
            generator_version=__version__,
            seed=seed,
            strobe=rec.strobe,
            tee=rec.tee,
            mat=rec.mat,
            extra_names=[o.name for o in rec.extra],
            ball_name=None if rec.ball_object is None else rec.ball_object.name,
            settings=spec.settings,
            objects=rec.objects_truth,
        )
        partial = record_path(session.folder, number, SHOT, partial=True)
        write_bytes_durable(partial / TRUTH_JSON, truth_text(truth).encode("utf-8"))
        fsync_dir(partial)
        times.now_ns = created_ns
        result = writer.write_now(record)
        if not result.ok or result.path is None or result.warnings or result.rename_pending:
            raise RuntimeError(
                f"record {number} was not written correctly: {result.error or result.warnings}"
            )
        self.last_us = (
            send_at + (created_ns - first_ns) // 1000 + int(self.settings["lockout_ms"]) * 1000
        )
        written = SynthRecord(
            number,
            result.path,
            frames.truth,
            truth,
            tuple(rec.pattern.flash_us()),
            result.verdict,
        )
        if self.on_record is not None:
            self.on_record(written)
        return written


def write_session(
    spec: SessionSpec,
    data_root: Path,
    *,
    on_record: ProgressHook | None = None,
    workers: int = 1,
    pool: RenderPool | None = None,
    frames: Iterator[FrameResults] | None = None,
) -> SynthSession:
    """Write the synthetic session ``spec`` into ``data_root`` (a new session folder).

    ``on_record`` is called after each record (for example a progress line). The session lock
    is held from the start to the end: a second app cannot open the session while it is
    written. If an error stops the write, the session stays open (``end_utc`` null), as after
    a stop of the app, and the lock is released.

    ``workers``: the number of processes that render the records (``flopshot.synth.parallel``),
    1 to ``WORKERS_LIMIT``. 1 (the default): all in this process. More: a ``RenderPool`` for
    this session. ``pool``: a pool of the caller (for many sessions; ``workers`` is then not
    used). ``frames``: the results of the renders of this session, from
    ``SessionRenders.next_session`` (then ``pool`` and ``workers`` are not used). The records
    are written in their order, in this process. The files of a complete
    session are the same, bit for bit, for each number of workers. This process uses one BLAS
    thread while it writes the session, as the workers do (``flopshot.blasthreads``): a matrix
    product with more threads can be different in the last bits.

    After an error (an error of a render, or Ctrl+C) the files on the disk are not the same in
    the two paths. In both paths the records before the error are complete, the session stays
    open (``end_utc`` null) and the lock is released. In one process, the record of the error
    was started: its controller lines are in ``link.log`` and its ``.partial`` folder is there.
    With workers the frames of a record come before the record is started: the record of the
    error has no lines in ``link.log`` and no folder.
    """
    check_workers(workers)
    if frames is None and pool is None and workers > 1:
        with RenderPool(workers) as own:
            return write_session(spec, data_root, on_record=on_record, pool=own)
    with one_blas_thread():
        return _Writer(spec, data_root, on_record, pool, frames).write()


__all__ = [
    "DEFAULT_CONTROLLER_START_US",
    "DEFAULT_START_UTC",
    "RecordSpec",
    "SessionItem",
    "SessionRenders",
    "SessionSpec",
    "SynthRecord",
    "SynthSession",
    "controller_lines",
    "item_seed",
    "record_mic_distance_m",
    "record_seed",
    "render_tasks",
    "strobe_latency_us",
    "write_session",
]
