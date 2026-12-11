"""The session player of the simulated controller (task V2-T7, issue #131). NOT THE FIRMWARE.

The player gives the shots of a synthetic session to the app as live shots
(vision-plan.md section 4.8). It works only in the simulator (``--sim``): it is a part of
``SimController`` and of the test cameras. The app gets the shots through the link and the
cameras, as live shots, and it records a new session.

Each shot of the source session:

- The simulated controller starts a shot only by its rules: armed, in READY, and with the
  ball gate open when the gate applies (rule R12). The player only tells when the next shot
  is due. The shots come only while the simulated controller is armed.
- The controller lines of the source record (``link.txt``: the ``shot``, ``radar``,
  ``shot_det`` and ``shot_end`` records, controller-link.md sections 4 and 7.7) go to the app
  again, with each controller time moved into the clock of the running simulated controller.
  Rule: ``new time = source time + offset_us`` for each time of the record (the keys of
  ``SHOT_TIME_KEYS`` and the lists of ``SHOT_TIME_LISTS``). ``offset_us`` is one value for
  each record and a multiple of 5000 us (one detector block of 240 radar samples at 48 kHz):
  thus the radar samples stay on the sample grid of the controller (``flopshot.sim.radar``).
  The new trigger is 0 to 5 ms after the time when the shot starts. Thus the times relative
  to the trigger (``flash_us`` minus ``trigger_us``, and all others) are equal to the source.
- Live values of the running controller replace the values of the source: ``id`` (the shot
  number of the controller), ``gate`` (protocol 3: "open" if the ball gate opened for this
  shot) and ``ignored_triggers``. All other values (flash count and width, settings, flags,
  radar data, detector values) are those of the source record.
- The lines come at the same time after the trigger as in a live shot: ``radar_post_ms`` of
  the record plus ``SEND_DELAY_US``.
- The camera trigger of the shot goes to the test cameras at ``camera_us`` of the moved
  record. The cameras then give the stored image of the record (``PlayedImages``): the same
  pixels.

The watch frames and the frames of the session calibration are not in a session (shot record
format section 13.1). The player makes them again from ``truth.json`` of each record
(``flopshot.synth.replay``):

- Before each shot, the watch frames show the ball of the next record on the tee. After a
  shot they show no ball until ``ABSENT_AFTER_LOCKOUT_US`` after the end of the lock-out (the
  tee watcher checks that the ball has gone in the first 0.5 s of watch frames after the
  lock-out, capture-app-design.md section 7.3). Then the ball of the next record is on the
  tee. After the last record there is no ball.
- Calibration frames (option ``calibration_frames``): the test cameras give frame ``k`` for a
  camera trigger with the tag ``CalibrationTag(k)`` (``SimSetup.trigger_calibration``). The
  app has no session calibration yet (Vision 3).

Spacing: the time between two triggers is that of the source session divided by ``speed``,
or ``every_s`` if it is given. The first shot is due ``first_s`` after the first moment when
the controller can start a shot. A shot that is due waits until the controller can start it
(armed, READY, gate open). After the last record the player stops: ``finished`` is True, and
``trig`` is refused. The player does not start again at the first record.

A ``trig`` command or ``inject_shot`` also plays the next record (the lines of the record keep
the trigger source of the source record).

A ``stop`` or a ``disarm`` during a played shot (issue #167) acts as in the firmware
(``flopshot.sim.records``, module text): the controller gives the halt to the player
(``SessionPlayer.halt``), and ``halt_played_records`` changes the lines of the record:

- Before the first flash: no flash fires. ``flash_us`` is empty, ``flash_error`` is that of
  the firmware, and the test cameras give a dark frame (zero values, the size of the stored
  image): the stored image has the ball images of all flashes, and a synthetic scene has no
  light without the strobe. The record gets no ``truth.json`` (shot record format section
  13.5).
- After the start of the first flash: all flashes fire (the firmware cannot cut the
  sequence). The frame is the stored image. ``truth.json`` has the object ``halt`` in
  ``played``.
- A ``stop``: the record ends at the stop (``aborted`` true): the shutter edges, the
  microphone edge and the radar blocks after it are not in the record, and the radar samples
  that did not arrive are ``missing`` (zero values).

The player then continues with the next record at the next shot (after a new arm): the ball
of a stopped shot was hit, so a real session does not hit it again.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import math
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.link.protocol import decode_s24le_b64, encode_s24le_b64
from flopshot.sim.radar import BLOCK, sample_index
from flopshot.sim.records import (
    DET_CHUNK,
    Halt,
    available_index,
    cut_shutter,
    det_record,
    flash_fate,
    in_exposure,
)

#: The record types of the lines of one shot (controller-link.md sections 4 and 7.7).
SHOT_LINE_TYPES = ("shot", "radar", "shot_det", "shot_end")
#: Times (controller us) of the ``shot`` record. ``camera_delay_us`` and ``trigger_high_us``
#: are durations: they do not move.
SHOT_TIME_KEYS = ("trigger_us", "radar_us", "mic_us", "camera_us", "bank_t_us", "mic_blank_us")
#: Lists of times of the ``shot`` record.
SHOT_TIME_LISTS = ("flash_us", "camera_trigger_us")
#: All keys of a ``shot`` record that the player knows (``flopshot.sim.records``,
#: controller-link.md 4.3). A record with another key is refused: the player does not know if
#: it is a time.
SHOT_KEYS = frozenset(
    {
        "t",
        "id",
        "trigger",
        *SHOT_TIME_KEYS,
        *SHOT_TIME_LISTS,
        "shutter_a",
        "shutter_b",
        "flash_error",
        "flash",
        "camera_sync",
        "camera_delay_us",
        "trigger_high_us",
        "shutter_open_level",
        "bank_mv",
        "flags",
        "ignored_triggers",
        "radar",
        "settings",
        "frame_flash_us",
        "gate",
        "mic_blanked",
    }
)
SHUTTER_KEYS = frozenset({"open_us", "close_us", "edges", "edge_us", "edge_level"})
#: The offset of the times is a multiple of this (one detector block, 240 samples at 48 kHz).
OFFSET_STEP_US = 5000
#: Times in ``truth.json`` (shot record format sections 13.2 and 13.4) that move with the
#: offset, at any depth. ``width_us``, ``period_us`` and ``contact_time_us`` are durations.
TRUTH_TIME_KEYS = frozenset(
    {"flash_us", "launch_us", "impact_us", "start_us", "t_us", "contact_us", "separation_us"}
)
#: The first shot is due this time after the first moment that the controller can start it.
FIRST_SHOT_S = 2.0
#: After the end of the lock-out of a shot, the watch frames show no ball for this time.
ABSENT_AFTER_LOCKOUT_US = 1_500_000
#: The refusal of ``--play`` without ``--sim`` (``flopshot-record`` and ``flopshot``).
PLAY_SIM_ONLY = (
    "--play works only with --sim (the simulated controller and the test cameras). "
    "The app never plays a session to a real controller."
)
#: The name of the player in the mark of the new session (shot record format section 6.1).
PLAYER_NAME = "flopshot-sim"

Progress = Callable[[str], None]


class PlayError(ValueError):
    """The session cannot be played. The text tells why."""


@dataclass(frozen=True, slots=True)
class CalibrationTag:
    """The tag of a camera trigger for calibration frame ``index`` (task V2-T7)."""

    index: int


# ---------------------------------------------------------------- moved times


def _shift(value: Any, offset_us: int) -> Any:
    return None if value is None else int(value) + offset_us


def shift_shot_record(raw: Mapping[str, Any], offset_us: int) -> dict[str, Any]:
    """A copy of one record of a shot (``shot``, ``radar``, ``shot_det``, ``shot_end``) with
    each controller time moved by ``offset_us``."""
    r = copy.deepcopy(dict(raw))
    t = r.get("t")
    if t == "shot":
        unknown = set(r) - SHOT_KEYS
        if unknown:
            raise PlayError(
                f"the shot record has keys that the player does not know: {sorted(unknown)}"
            )
        for key in SHOT_TIME_KEYS:
            if key in r:
                r[key] = _shift(r[key], offset_us)
        for key in SHOT_TIME_LISTS:
            if r.get(key) is not None:
                r[key] = [_shift(v, offset_us) for v in r[key]]
        if r.get("frame_flash_us") is not None:
            r["frame_flash_us"] = [[_shift(v, offset_us) for v in f] for f in r["frame_flash_us"]]
        for name in ("shutter_a", "shutter_b"):
            sh = r.get(name)
            if not isinstance(sh, dict):
                continue
            unknown = set(sh) - SHUTTER_KEYS
            if unknown:
                raise PlayError(f"{name} has keys that the player does not know: {sorted(unknown)}")
            for key in ("open_us", "close_us"):
                if key in sh:
                    sh[key] = _shift(sh[key], offset_us)
            if sh.get("edge_us") is not None:
                sh["edge_us"] = [_shift(v, offset_us) for v in sh["edge_us"]]
        radar = r.get("radar")
        if isinstance(radar, dict) and radar.get("first_us") is not None:
            radar["first_us"] = _shift(radar["first_us"], offset_us)
    elif t in ("radar", "shot_det"):
        if r.get("first_us") is not None:
            r["first_us"] = _shift(r["first_us"], offset_us)
    elif t != "shot_end":
        raise PlayError(f"not a record of a shot: {t!r}")
    return r


def shift_truth(value: Any, offset_us: int) -> Any:
    """A copy of a ``truth.json`` object with each time of ``TRUTH_TIME_KEYS`` moved by
    ``offset_us`` (at any depth; a value null stays null)."""

    def walk(v: Any, key: str | None) -> Any:
        if isinstance(v, dict):
            return {k: walk(x, k) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x, key) for x in v]
        if key in TRUTH_TIME_KEYS and isinstance(v, int | float) and not isinstance(v, bool):
            return int(v) + offset_us if isinstance(v, int) else float(v) + offset_us
        return v

    return walk(value, None)


def offset_for(source_trigger_us: int, now_us: int) -> int:
    """The offset of a played record: a multiple of ``OFFSET_STEP_US``; the new trigger is
    ``now_us`` or 0 to 5 ms later."""
    return math.ceil((int(now_us) - int(source_trigger_us)) / OFFSET_STEP_US) * OFFSET_STEP_US


def _head_fate(head: Mapping[str, Any], halt: Halt) -> Any:
    width = int((head.get("flash") or {}).get("width_us") or 0)
    return flash_fate([int(v) for v in head.get("flash_us") or ()], width, halt)


def halt_played_records(
    records: Sequence[Mapping[str, Any]], halt: Halt, *, aborted: bool
) -> tuple[dict[str, Any], ...]:
    """The lines of a played shot after ``halt`` (a ``stop`` or ``disarm`` during the shot),
    as the firmware sends them (``flopshot.sim.records``, module text). ``aborted``: the flag
    of the record (true after a ``stop``)."""
    out = [copy.deepcopy(dict(r)) for r in records]
    head = out[0]
    fate = _head_fate(head, halt)
    width = int(head["flash"]["width_us"])
    if not fate.fired:
        head["flash_us"] = []
        if head.get("frame_flash_us") is not None:
            head["frame_flash_us"] = [[] for _ in head["frame_flash_us"]]
        head["flash_error"] = fate.error
    flags = head.setdefault("flags", {})
    cut = fate.cut_us
    if cut is not None:
        for name, seen in (("shutter_a", "shutter_a_seen"), ("shutter_b", "shutter_b_seen")):
            if isinstance(head.get(name), dict):
                head[name] = cut_shutter(head[name], cut)
                flags[seen] = head[name]["open_us"] is not None
        mic = head.get("mic_us")
        if head.get("trigger") == "radar" and mic is not None and mic > cut:
            head["mic_us"] = None
            flags["mic_seen"] = False
        blank = head.get("mic_blank_us")
        if blank is not None and blank > cut:
            head["mic_blank_us"] = None
            head["mic_blanked"] = 0
        _cut_radar(out, available_index(cut))
    shutters = [head[n] for n in ("shutter_a", "shutter_b") if isinstance(head.get(n), dict)]
    flags["flashes_in_exposure"] = in_exposure(head["flash_us"], width, shutters)
    flags["aborted"] = bool(aborted)
    return tuple(out)


def _cut_radar(out: list[dict[str, Any]], avail: int) -> None:
    """Radar samples from index ``avail`` did not arrive: 0 and ``missing``. The detector
    values of the blocks that did not arrive are not in the record (radar_ring.c)."""
    head = out[0]
    missing = 0
    det_first: int | None = None
    det_values: list[float] = []
    keep: list[dict[str, Any]] = [head]
    end: dict[str, Any] | None = None
    for r in out[1:]:
        t = r.get("t")
        if t == "radar":
            first = sample_index(int(r["first_us"]))
            got = max(0, min(int(r["n"]), avail - first))
            if got < int(r["n"]):
                q, i = decode_s24le_b64(r["q"]), decode_s24le_b64(r["i"])
                q[got:] = 0
                i[got:] = 0
                r["q"], r["i"] = encode_s24le_b64(q), encode_s24le_b64(i)
                missing += int(r["n"]) - got
            keep.append(r)
        elif t == "shot_det":
            block = sample_index(int(r["first_us"])) // BLOCK
            if det_first is None:
                det_first = block
            n = max(0, avail // BLOCK - block)
            det_values.extend(list(r["v"])[:n])
        elif t == "shot_end":
            end = r
    dets: list[dict[str, Any]] = []
    if det_first is not None and det_values:
        of = math.ceil(len(det_values) / DET_CHUNK)
        for k in range(of):
            a = k * DET_CHUNK
            dets.append(
                det_record(
                    "shot_det",
                    "id",
                    int(head["id"]),
                    k,
                    of,
                    det_first + a,
                    det_values[a : a + DET_CHUNK],
                )
            )
    radar = head.get("radar")
    if isinstance(radar, dict):
        radar["missing"] = int(radar.get("missing") or 0) + missing
        radar["det_chunks"] = len(dets)
    if end is not None:
        end["det_chunks"] = len(dets)
    out[:] = keep + dets + ([end] if end is not None else [])


# ---------------------------------------------------------------- the source session


@dataclass(frozen=True, slots=True, eq=False)
class SourceRecord:
    """One shot record of the source session."""

    number: int
    path: Path
    #: The records of the shot lines (JSON objects), in the order of ``link.txt``.
    records: tuple[dict[str, Any], ...]
    trigger_us: int
    camera_us: int
    send_after_us: int  # from the trigger to the lines
    flash_us: tuple[int, ...]
    #: Camera to (payload, encoding, width, height) of the stored frame 0.
    images: Mapping[str, tuple[Any, str, int, int]]
    truth: dict[str, Any] | None
    verdict: str | None


@dataclass(frozen=True, slots=True, eq=False)
class SourceSession:
    folder: Path
    session_id: str
    name: str
    mark: dict[str, Any]
    records: tuple[SourceRecord, ...]
    #: Records that are not played (missed records), with the reason.
    skipped: tuple[str, ...] = ()


def _shot_records(lines: Sequence[str], where: str) -> tuple[dict[str, Any], ...]:
    out: list[dict[str, Any]] = []
    for line in lines:
        if not line.startswith("@"):
            continue
        try:
            raw = json.loads(line[1:])
        except ValueError as exc:
            raise PlayError(f"{where}: a line of link.txt is not correct JSON: {exc}") from exc
        if isinstance(raw, dict) and raw.get("t") in SHOT_LINE_TYPES:
            out.append(raw)
    kinds = [r["t"] for r in out]
    if kinds.count("shot") != 1 or kinds.count("shot_end") != 1:
        raise PlayError(f"{where}: link.txt must have one shot record and one shot_end record")
    if kinds[0] != "shot" or kinds[-1] != "shot_end":
        raise PlayError(f"{where}: link.txt must start with the shot record and end with shot_end")
    for r in out:
        shift_shot_record(r, 0)  # refuses a record with keys that the player does not know
    return tuple(out)


def load_source(folder: Path) -> SourceSession:
    """Read a synthetic session for the player. ``PlayError`` if it cannot be played.

    Only a synthetic session (the synthetic mark of shot record format section 6.1) is
    played: the player makes the watch frames from ``truth.json``, and the new session must
    not mix with real sessions."""
    from flopshot.sim.controller import SEND_DELAY_US
    from flopshot.storage.reader import (
        FormatError,
        load_frame_image,
        read_link_lines,
        read_session,
        read_shot,
    )
    from flopshot.synth.truth import read_truth

    folder = Path(folder)
    try:
        data = read_session(folder)
    except (OSError, FormatError) as exc:
        raise PlayError(f"{folder}: not a session folder that the app can read: {exc}") from exc
    mark = data.info.synthetic
    if mark is None:
        raise PlayError(
            f"{folder.name} is not a synthetic session. The player plays only synthetic "
            "sessions (they have the synthetic mark of session.json)."
        )
    records: list[SourceRecord] = []
    skipped: list[str] = []
    for ref in data.records:
        where = f"record {ref.number}"
        if ref.kind != "shot":
            skipped.append(f"{where}: a {ref.kind} record has no shot")
            continue
        try:
            shot = read_shot(ref.path)
        except (OSError, FormatError) as exc:
            raise PlayError(f"{where}: cannot read shot.json: {exc}") from exc
        lines = _shot_records(read_link_lines(ref.path), where)
        head = lines[0]
        if not isinstance(head.get("trigger_us"), int) or not isinstance(
            head.get("camera_us"), int
        ):
            raise PlayError(f"{where}: the shot record has no trigger_us or camera_us")
        settings = head.get("settings") or {}
        post_ms = settings.get("radar_post_ms")
        if not isinstance(post_ms, int):
            raise PlayError(f"{where}: the shot record has no radar_post_ms")
        images: dict[str, tuple[Any, str, int, int]] = {}
        for cam in ("a", "b"):
            frames = shot.cameras[cam].frames if cam in shot.cameras else []
            if len(frames) != 1:
                raise PlayError(
                    f"{where}: camera {cam.upper()} has {len(frames)} frames. The simulated "
                    "controller gives one camera trigger for each shot."
                )
            frame = frames[0]
            try:
                payload = load_frame_image(ref.path, frame)
            except (OSError, FormatError) as exc:
                raise PlayError(f"{where}: cannot read the image of camera {cam}: {exc}") from exc
            if payload is None or frame.width is None or frame.height is None:
                raise PlayError(f"{where}: camera {cam.upper()} has no image")
            images[cam] = (payload, frame.encoding or "png-gray8", frame.width, frame.height)
        try:
            truth: dict[str, Any] | None = read_truth(ref.path)
        except FileNotFoundError:
            raise PlayError(f"{where}: the record has no truth.json") from None
        except (OSError, ValueError) as exc:
            raise PlayError(f"{where}: cannot read truth.json: {exc}") from exc
        records.append(
            SourceRecord(
                ref.number,
                ref.path,
                lines,
                int(head["trigger_us"]),
                int(head["camera_us"]),
                post_ms * 1000 + SEND_DELAY_US,
                tuple(int(v) for v in head.get("flash_us") or ()),
                images,
                truth,
                shot.verdict,
            )
        )
    if not records:
        raise PlayError(f"{folder.name} has no shot record to play")
    for a, b in zip(records, records[1:], strict=False):
        if b.trigger_us <= a.trigger_us:
            raise PlayError(f"record {b.number}: its trigger is not after the trigger of the last")
    return SourceSession(
        folder, data.info.session_id, data.info.name, dict(mark), tuple(records), tuple(skipped)
    )


# ---------------------------------------------------------------- one played shot


@dataclass(frozen=True, slots=True, eq=False)
class PlayedShot:
    """One record of the source, played as shot ``shot_id`` of the simulated controller."""

    shot_id: int
    source: SourceRecord
    offset_us: int
    records: tuple[dict[str, Any], ...]
    #: A ``stop`` or ``disarm`` during the shot (issue #167), else None.
    halt: Halt | None = None

    @property
    def flashes_fired(self) -> bool:
        """False if a halt came before the first flash: no flash fired."""
        return self.halt is None or _head_fate(self.records[0], self.halt).fired

    @property
    def trigger_us(self) -> int:
        return self.source.trigger_us + self.offset_us

    @property
    def camera_us(self) -> int:
        return self.source.camera_us + self.offset_us

    @property
    def send_at_us(self) -> int:
        return self.trigger_us + self.source.send_after_us

    @property
    def mic_us(self) -> int | None:
        return self.records[0].get("mic_us")

    def truth_for(
        self, record: int, session_id: str, source_session_id: str
    ) -> dict[str, Any] | None:
        """``truth.json`` of the new record: the source truth with the times moved by the
        offset, the new record number and session id, and ``played`` (shot record format
        section 13.5). None if a halt came before the first flash: the frame has no ball
        images, so the record has no truth."""
        if self.source.truth is None:
            raise ValueError("the source record has no truth")
        if not self.flashes_fired:
            return None
        truth = shift_truth(self.source.truth, self.offset_us)
        truth["record"] = int(record)
        truth["session_id"] = session_id
        truth["played"] = {
            "session_id": source_session_id,
            "record": self.source.number,
            "offset_us": self.offset_us,
        }
        if self.halt is not None:
            truth["played"]["halt"] = {
                "disarm_us": self.halt.disarm_us,
                "stop_us": self.halt.stop_us,
            }
        return truth


# ---------------------------------------------------------------- the player


@dataclass(slots=True)
class _Watch:
    on_tee: list[dict[bool, dict[str, np.ndarray]]] = field(default_factory=list)
    absent: list[dict[bool, dict[str, np.ndarray]]] = field(default_factory=list)


class SessionPlayer:
    """Plays a ``SourceSession`` through a ``SimController``. See the module text.

    The controller calls ``can_start``, ``due`` and ``begin`` under its lock. The test cameras
    read the images from their threads (``PlayedImages``)."""

    def __init__(
        self,
        source: SourceSession,
        *,
        every_s: float | None = None,
        speed: float = 1.0,
        first_s: float | None = None,
        watch: bool = True,
        calibration_frames: int = 0,
        progress: Progress | None = None,
    ) -> None:
        if every_s is not None and every_s <= 0:
            raise ValueError("every_s must be more than 0")
        if speed <= 0:
            raise ValueError("speed must be more than 0")
        if calibration_frames < 0:
            raise ValueError("calibration_frames must be 0 or more")
        self.source = source
        self.every_s = every_s
        self.speed = float(speed)
        self.first_s = (
            (every_s if every_s is not None else FIRST_SHOT_S) if first_s is None else first_s
        )
        self._lock = threading.Lock()
        self._next = 0
        self._start_us: int | None = None
        self._last_trigger_us: int | None = None
        self._current: PlayedShot | None = None
        self._absent_until_us: int | None = None
        self._played: dict[int, PlayedShot] = {}
        self.history: list[PlayedShot] = []
        self.sent = 0  # played shots whose lines were sent
        self.done = threading.Event()  # the lines of the last record were sent
        self._clock: Any = None
        self._watch = _Watch()
        self.calibration: tuple[dict[str, np.ndarray], ...] = ()
        say = progress or (lambda text: None)
        if watch or calibration_frames:
            self._render(watch, calibration_frames, say)

    # --- frames that the session does not keep ----------------------------------------------

    def _render(self, watch: bool, calibration_frames: int, say: Progress) -> None:
        from flopshot.synth.replay import (
            Renderers,
            replay_scene,
            watch_images,
        )
        from flopshot.synth.replay import (
            calibration_frames as make_calibration,
        )

        renderers = Renderers()
        n = len(self.source.records)
        for k, rec in enumerate(self.source.records):
            assert rec.truth is not None
            try:
                scene = replay_scene(rec.truth)
            except ValueError as exc:
                raise PlayError(f"record {rec.number}: {exc}") from exc
            if watch:
                say(f"Watch frames of record {rec.number} ({k + 1} of {n}).")
                self._watch.on_tee.append(watch_images(scene, "on_tee", renderers=renderers))
                self._watch.absent.append(watch_images(scene, "absent", renderers=renderers))
            if k == 0 and calibration_frames:
                say(f"Calibration frames: {calibration_frames}.")
                frames = make_calibration(scene, frames=calibration_frames, renderers=renderers)
                self.calibration = tuple(dict(f.images) for f in frames)

    @property
    def has_watch_frames(self) -> bool:
        return bool(self._watch.on_tee)

    # --- the controller side (under the lock of the controller) -----------------------------

    def attach(self, clock: Any) -> None:
        """The clock of the controller (``SimClock``): the cameras change frame times."""
        self._clock = clock

    @property
    def finished(self) -> bool:
        """All records were started."""
        with self._lock:
            return self._next >= len(self.source.records)

    @property
    def count(self) -> int:
        return len(self.source.records)

    @property
    def started(self) -> int:
        with self._lock:
            return self._next

    def due(self, now_us: int) -> bool:
        """True if the next record is due. The controller asks only when it can start a shot
        (armed, READY, gate open if it applies): the time to the first shot starts then."""
        with self._lock:
            if self._next >= len(self.source.records):
                return False
            if self._last_trigger_us is None:
                if self._start_us is None:
                    self._start_us = now_us
                return now_us >= self._start_us + round(self.first_s * 1e6)
            return now_us >= self._last_trigger_us + self._gap_us(self._next)

    def _gap_us(self, index: int) -> int:
        if self.every_s is not None:
            return round(self.every_s * 1e6)
        recs = self.source.records
        return round((recs[index].trigger_us - recs[index - 1].trigger_us) / self.speed)

    def begin(
        self,
        shot_id: int,
        now_us: int,
        *,
        gate: str | None,
        proto: int,
        ignored_triggers: int,
        lockout_ms: int,
    ) -> PlayedShot | None:
        """The next record starts as shot ``shot_id`` now. None after the last record."""
        with self._lock:
            if self._next >= len(self.source.records):
                return None
            src = self.source.records[self._next]
            offset = offset_for(src.trigger_us, now_us)
            records = []
            for raw in src.records:
                r = shift_shot_record(raw, offset)
                r["id"] = shot_id
                if r["t"] == "shot":
                    r["ignored_triggers"] = ignored_triggers
                    if proto >= 3:
                        r["gate"] = gate
                    else:
                        r.pop("gate", None)
                    # Protocol 4 (controller link 9): the fields of the source, or none blanked.
                    if proto >= 4:
                        r.setdefault("mic_blank_us", None)
                        r.setdefault("mic_blanked", 0)
                    else:
                        r.pop("mic_blank_us", None)
                        r.pop("mic_blanked", None)
                records.append(r)
            shot = PlayedShot(shot_id, src, offset, tuple(records))
            self._next += 1
            self._last_trigger_us = shot.trigger_us
            self._current = shot
            self._absent_until_us = (
                shot.send_at_us + int(lockout_ms) * 1000 + ABSENT_AFTER_LOCKOUT_US
            )
            self._played[shot_id] = shot
            self.history.append(shot)
            return shot

    def halt(self, shot_id: int, halt: Halt) -> PlayedShot | None:
        """A ``stop`` or ``disarm`` during played shot ``shot_id`` (the controller calls it
        under its lock, before the lines of the shot). Returns the played shot with the
        halt, or None if the shot is not known."""
        with self._lock:
            old = self._played.get(shot_id)
            if old is None:
                return None
            new = dataclasses.replace(old, halt=halt)
            self._played[shot_id] = new
            self.history = [new if p is old else p for p in self.history]
            if self._current is old:
                self._current = new
            return new

    def lines_sent(self, shot: PlayedShot) -> None:
        with self._lock:
            self.sent += 1
            last = (
                self._next >= len(self.source.records) and shot.shot_id == self.history[-1].shot_id
            )
        if last:
            self.done.set()

    def played_shot(self, shot_id: int) -> PlayedShot | None:
        """The record that shot ``shot_id`` played (the newest with that number)."""
        with self._lock:
            return self._played.get(shot_id)

    # --- the camera side ------------------------------------------------------------------------

    def shot_image(self, camera: str) -> tuple[Any, str, int, int] | None:
        """The frame of the shot that plays: the stored image, or a dark frame of the same
        size if a halt came before the first flash (no flash fired)."""
        with self._lock:
            shot = self._current
        if shot is None:
            return None
        payload, encoding, width, height = shot.source.images[camera]
        if not shot.flashes_fired:
            dark = np.zeros((int(height), int(width)), dtype=np.uint8)
            return dark, "png-gray8", int(width), int(height)
        return payload, encoding, width, height

    def watch_image(self, camera: str, t_ns: int, lit: bool) -> np.ndarray | None:
        """The watch frame at app time ``t_ns`` (``time.perf_counter_ns``)."""
        if not self._watch.on_tee:
            return None
        with self._lock:
            nxt, until = self._next, self._absent_until_us
        clock = self._clock
        now_us = None if clock is None else clock.from_perf_ns(t_ns)
        absent = nxt >= len(self.source.records) or (
            until is not None and now_us is not None and now_us < until
        )
        if absent:
            k = min(max(nxt - 1, 0), len(self._watch.absent) - 1)
            return self._watch.absent[k][lit][camera]
        return self._watch.on_tee[nxt][lit][camera]

    def calibration_image(self, camera: str, index: int) -> np.ndarray | None:
        if not 0 <= index < len(self.calibration):
            return None
        return self.calibration[index][camera]

    # --- the new session ------------------------------------------------------------------------

    def session_mark(self, version: str) -> dict[str, Any]:
        """The synthetic mark of the new session: the mark of the source and ``played``
        (shot record format section 6.1)."""
        mark = dict(self.source.mark)
        mark["played"] = {
            "player": PLAYER_NAME,
            "version": version,
            "session_id": self.source.session_id,
            "name": self.source.name,
        }
        return mark


class PlayedImages:
    """The image source of one test camera for a played session (``ImageSource``).

    Tag "shot": the stored image of the record that plays. Tags "lit" and "unlit": the watch
    frames. ``CalibrationTag``: a calibration frame. Other tags (stream mode), and a frame that
    the player does not have (no watch frames made): a dark image of the size of the camera."""

    def __init__(self, player: SessionPlayer, camera: str) -> None:
        self.player = player
        self.camera = camera
        first = player.source.records[0].images[camera]
        self.width, self.height = int(first[2]), int(first[3])
        self.tags: dict[str, int] = {}

    @property
    def description(self) -> str:
        return "played-session"

    def image(self, index: int, t_ns: int = 0) -> tuple[Any, str, int, int]:
        return self.image_for(index, t_ns, None)

    def image_for(self, index: int, t_ns: int, tag: object) -> tuple[Any, str, int, int]:
        key = "calibration" if isinstance(tag, CalibrationTag) else str(tag)
        self.tags[key] = self.tags.get(key, 0) + 1
        p = self.player
        if tag == "shot":
            got = p.shot_image(self.camera)
            if got is not None:
                return got
        elif isinstance(tag, CalibrationTag):
            img = p.calibration_image(self.camera, tag.index)
            if img is not None:
                return self._grey(img)
        elif tag in ("lit", "unlit"):
            img = p.watch_image(self.camera, t_ns, tag == "lit")
            if img is not None:
                return self._grey(img)
        return self._grey(np.zeros((self.height, self.width), dtype=np.uint8))

    def _grey(self, img: np.ndarray) -> tuple[Any, str, int, int]:
        return img, "png-gray8", int(img.shape[1]), int(img.shape[0])


__all__ = [
    "ABSENT_AFTER_LOCKOUT_US",
    "PLAY_SIM_ONLY",
    "OFFSET_STEP_US",
    "CalibrationTag",
    "PlayError",
    "PlayedImages",
    "PlayedShot",
    "SessionPlayer",
    "SourceRecord",
    "SourceSession",
    "halt_played_records",
    "load_source",
    "offset_for",
    "shift_shot_record",
    "shift_truth",
]
