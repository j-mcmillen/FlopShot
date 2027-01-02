"""The records of the shot record format as plain dataclasses (no Qt, no threads).

The core fills these objects and gives them to the storage writer. The reader gives them back.
Each ``to_json`` gives exactly the JSON object of the format (software/docs/shot-record-format.md)
with the keys in the order of the example session. The payloads (images, radar samples,
detector values, link lines, labels) are fields of the objects but never part of that JSON.

``extra`` keeps the JSON fields that this version does not know (format section 3: "ignore
unknown fields"). ``to_json`` writes them back after the known fields. The app rewrites only
labels.json and session.json; their objects keep unknown fields at each level (``Labels``,
``reports`` as ``Labels.reports_extra``, each ``LabelChange`` of ``history``; ``SessionInfo``,
``app``, ``cameras.<x>``, ``notes``, ``counts``). ``controller`` of session.json is kept as a
whole. Thus a rewrite by this version does not remove the data of a later version.
shot.json and missed.json are never rewritten: their nested objects keep only the top level.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar

import numpy as np

from flopshot.buildinfo import git_commit
from flopshot.cameras.jpeg import rotation_of
from flopshot.link.clock import AppClock, ClockRelation, parse_utc
from flopshot.storage import names
from flopshot.storage.fields import FLASH_KEY

FORMAT_RECORD = "flopshot-record"
FORMAT_CALIBRATION = "flopshot-calibration"
FORMAT_LABELS = "flopshot-labels"
FORMAT_SESSION = "flopshot-session"
FORMAT_VERSION = 1
"""``format_version`` of session.json, labels.json, missed.json, the calibration records and of
a shot.json with one frame for each camera trigger."""
STREAM_FORMAT_VERSION = 2
"""``format_version`` of a shot.json with the frames of a stream window (format section 5.7)."""
RECORD_FORMAT_VERSION = 3
"""The newest ``format_version`` of shot.json: a record with a ``file_rotation`` that is not 0
(format section 5.4). A program that does not know the field must not read it: it would show the
picture upside down. A reader reads versions 1 to 3."""
CALIBRATION_FORMAT_VERSION = 2
"""The newest ``format_version`` of calibration.json: the same for a calibration record."""


def newest_version(expected: str) -> int:
    """The newest ``format_version`` that this app reads of a file of the format ``expected``
    (``FORMAT_RECORD``, ``FORMAT_LABELS``, ``FORMAT_SESSION``, ``FORMAT_CALIBRATION``)."""
    newest = {
        FORMAT_RECORD: RECORD_FORMAT_VERSION,
        FORMAT_CALIBRATION: CALIBRATION_FORMAT_VERSION,
    }
    return newest.get(expected, FORMAT_VERSION)


def _file_rotation(d: Mapping[str, Any]) -> int:
    value = d.get("file_rotation", 0)
    if isinstance(value, bool) or value not in (0, 180):
        raise ValueError(f"file_rotation must be 0 or 180, not {value!r}")
    return int(value)


def _turned(cameras: Mapping[str, CameraRecord | None]) -> bool:
    """True if a frame file needs a turn after the decode."""
    return any(f.turn for c in cameras.values() if c is not None for f in c.frames)


SYNTHETIC_FIELD = "synthetic"
"""The optional object of session.json that marks a synthetic session (format section 6.1)."""

ImagePayload = np.ndarray | bytes
"""A uint8 2-D array for "png-gray8", or the JPEG bytes as the camera sent them for "jpeg"
(a ``JpegImage`` if a turn of the picture is not done yet)."""

Json = dict[str, Any]


def _with_extra(known: Json, extra: Mapping[str, Any]) -> Json:
    out = dict(known)
    for k, v in extra.items():
        out.setdefault(k, v)
    return out


def _unknown(d: Mapping[str, Any], known: tuple[str, ...]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if k not in known}


def _keys(text: str) -> tuple[str, ...]:
    return tuple(text.split())


def _opt_dict(v: Any) -> dict[str, Any] | None:
    return dict(v) if isinstance(v, Mapping) else None


def synthetic_mark(session_json: Mapping[str, Any]) -> dict[str, Any] | None:
    """The object ``synthetic`` of a session.json object, or None for a real session.

    Format section 6.1: a session is synthetic when ``synthetic`` is a JSON object. A session
    without the field (an older session), or with another value, is a real session.
    """
    return _opt_dict(session_json.get(SYNTHETIC_FIELD))


# ---------------------------------------------------------------- small parts


@dataclass(slots=True)
class AppInfo:
    """``app``: the version of the app and the git commit (or None)."""

    version: str
    commit: str | None = None
    extra: dict[str, Any] = field(default_factory=dict, compare=False)

    @classmethod
    def current(cls, commit: str | None = None) -> AppInfo:
        """This app. Without ``commit``: the commit of the code that runs (``buildinfo``)."""
        from flopshot import __version__

        return cls(__version__, commit if commit is not None else git_commit())

    def to_json(self) -> Json:
        return _with_extra({"version": self.version, "commit": self.commit}, self.extra)

    @classmethod
    def from_json(cls, d: Mapping[str, Any] | None) -> AppInfo:
        d = d or {}
        return cls(str(d.get("version", "")), d.get("commit"), _unknown(d, ("version", "commit")))


@dataclass(slots=True)
class ControllerInfo:
    """``controller`` of shot.json and missed.json (section 5.1).

    ``boot``: restart count of the session, from 1 (None stays None when read). ``boot_id``:
    the ``boot`` value of the ``hello`` record. ``shot_id``: the shot number of the firmware
    (None for a missed record).
    """

    fw: str | None
    proto: int | None
    boot: int | None
    boot_id: int | None
    shot_id: int | None = None

    def to_json(self) -> Json:
        return {
            "fw": self.fw,
            "proto": self.proto,
            "boot": self.boot,
            "boot_id": self.boot_id,
            "shot_id": self.shot_id,
        }

    @classmethod
    def from_json(cls, d: Mapping[str, Any] | None) -> ControllerInfo:
        d = d or {}
        boot = d.get("boot")
        return cls(
            d.get("fw"),
            d.get("proto"),
            None if boot is None else int(boot),
            d.get("boot_id"),
            d.get("shot_id"),
        )


@dataclass(slots=True)
class ClockInfo:
    """``clock`` (section 5.3): computer UTC us = controller us + ``offset_us``."""

    offset_us: int
    rtt_us: int
    measured_utc: str

    @classmethod
    def from_relation(cls, relation: ClockRelation, clock: AppClock) -> ClockInfo:
        r = relation.to_record(clock)
        return cls(int(r["offset_us"]), int(r["rtt_us"]), str(r["measured_utc"]))

    def to_json(self) -> Json:
        return {
            "offset_us": self.offset_us,
            "rtt_us": self.rtt_us,
            "measured_utc": self.measured_utc,
        }

    @classmethod
    def from_json(cls, d: Mapping[str, Any] | None) -> ClockInfo | None:
        if not isinstance(d, Mapping):
            return None
        return cls(int(d["offset_us"]), int(d["rtt_us"]), str(d["measured_utc"]))


@dataclass(slots=True)
class PcTimes:
    """``pc_times`` of shot.json."""

    record_received_utc: str | None = None
    camera_trigger_utc: str | None = None

    def to_json(self) -> Json:
        return {
            "record_received_utc": self.record_received_utc,
            "camera_trigger_utc": self.camera_trigger_utc,
        }

    @classmethod
    def from_json(cls, d: Mapping[str, Any] | None) -> PcTimes:
        d = d or {}
        return cls(d.get("record_received_utc"), d.get("camera_trigger_utc"))


@dataclass(slots=True)
class CameraDevice:
    """The identification of a camera: ``name``, ``path`` (USB path), ``serial``."""

    name: str | None
    path: str | None
    serial: str | None = None
    extra: dict[str, Any] = field(default_factory=dict, compare=False)

    _KNOWN: ClassVar[tuple[str, ...]] = ("name", "path", "serial")

    def to_json(self) -> Json:
        return _with_extra(
            {"name": self.name, "path": self.path, "serial": self.serial}, self.extra
        )

    @classmethod
    def from_json(
        cls, d: Mapping[str, Any] | None, also_known: tuple[str, ...] = ()
    ) -> CameraDevice | None:
        """``also_known``: more keys that are not kept in ``extra`` (``settings``)."""
        if not isinstance(d, Mapping):
            return None
        return cls(
            d.get("name"),
            d.get("path"),
            d.get("serial"),
            _unknown(d, cls._KNOWN + also_known),
        )


# ---------------------------------------------------------------- cameras


#: ``reason`` of a flash that is in no saved frame of a camera (``OutsideFlash``).
BETWEEN_EXPOSURES = "between_exposures"  # the shutter was closed at the flash
NO_SAVED_FRAME = "no_frame"  # the flash is in an exposure, but no frame of it was saved


@dataclass(frozen=True, slots=True)
class FrameFlash:
    """One flash in the exposure of a frame (format section 5.7).

    ``flash``: the number of the flash in its list of the controller record, from 0:
    ``flash_us`` for a ball flash, ``club_flash_us`` for a club flash. ``start_us``: the time
    in that list (controller us, the start of the flash).
    """

    flash: int
    start_us: int

    def to_json(self) -> Json:
        return {FLASH_KEY: self.flash, "start_us": self.start_us}

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> FrameFlash:
        return cls(int(d[FLASH_KEY]), int(d["start_us"]))


@dataclass(frozen=True, slots=True)
class OutsideFlash:
    """One flash that is in no saved frame of a camera, with the reason (section 5.7)."""

    flash: int
    start_us: int
    reason: str  # BETWEEN_EXPOSURES or NO_SAVED_FRAME

    def to_json(self) -> Json:
        return {FLASH_KEY: self.flash, "start_us": self.start_us, "reason": self.reason}

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> OutsideFlash:
        return cls(int(d[FLASH_KEY]), int(d["start_us"]), str(d.get("reason")))


def _times(v: Any) -> dict[str, Any]:
    if v is None:
        return {}
    if not isinstance(v, Mapping):
        raise ValueError(f"an object is necessary, not {type(v).__name__}")
    return dict(v)


@dataclass(slots=True)
class StreamInfo:
    """``cameras.<x>.stream`` (section 5.7): the window of a camera in stream mode.

    A camera with this object has the frames of a time window, lit or dark. A camera without
    it has one frame for each camera trigger. All the times are controller us.
    """

    from_us: int | None = None
    to_us: int | None = None
    reference: str | None = None  # "radar_us", "trigger_us" or "estimate"
    reference_us: int | None = None
    #: ``"edges"``: the shutter times come from the edges of the controller record.
    #: ``"flashes"``: from the flash times and the levels of the frames
    #: (``flopshot.analysis.streamflash``, issue #533). ``"frame_clock"``: from the frame times of
    #: the camera reader (``flopshot.analysis.clockflash``, issue #603). ``"none"``: they are not
    #: known; no frame has a flash list then.
    shutter_source: str = "none"
    first_open_us: int | None = None  # one opening of the shutter
    period_us: float | None = None
    exposure_us: float | None = None
    open_rule: str | None = None  # "exposure_setting", "levels" or "longer_interval"
    #: With ``"flashes"`` and ``"frame_clock"``: the width of the range in which each opening
    #: can be.
    phase_window_us: int | None = None
    #: With ``"none"``: why the flash times do not give the exposures.
    shutter_reason: str | None = None
    frame_delay_us: int | None = None  # opening of the shutter to the frame on the computer
    delay_source: str | None = None  # "light", "frame_clock", "session" or "assumed"
    #: The exposures of the window without a saved frame. An estimate if ``shutter_source`` is
    #: ``"none"``. None: not known.
    frames_missing: int | None = None
    #: The period of the camera for ``frames_missing``, and its source: ``"edges"`` (this shot),
    #: ``"earlier_edges"`` (an earlier shot), ``"session"`` (the arrival times) or
    #: ``"frame_clock"``.
    missing_period_us: float | None = None
    missing_period_source: str | None = None
    #: Why frames of the window are missing (issue #688): a key of ``MISSING_TEXT`` of
    #: ``flopshot.core.stream``. None: no frame is missing, or the reason is not known.
    missing_reason: str | None = None
    ball_outside: list[OutsideFlash] = field(default_factory=list)
    club_outside: list[OutsideFlash] = field(default_factory=list)
    #: The frames that are brighter than the slow baseline of the window (``FrameRecord.light``).
    #: None: no level is known.
    frames_lit: int | None = None
    #: The frames whose light does not agree with their flash lists. None: not compared (no lit
    #: frame, no flash in an exposure, or the shutter times are not known).
    lit_without_flash: int | None = None
    flash_without_light: int | None = None

    @property
    def light_disagrees(self) -> int | None:
        """The number of frames whose light does not agree with their flash lists."""
        if self.lit_without_flash is None or self.flash_without_light is None:
            return None
        return self.lit_without_flash + self.flash_without_light

    def to_json(self) -> Json:
        return {
            "window": {
                "reference": self.reference,
                "reference_us": self.reference_us,
                "from_us": self.from_us,
                "to_us": self.to_us,
            },
            "shutter": {
                "source": self.shutter_source,
                "first_open_us": self.first_open_us,
                "period_us": self.period_us,
                "exposure_us": self.exposure_us,
                "open_rule": self.open_rule,
                "phase_window_us": self.phase_window_us,
                "reason": self.shutter_reason,
            },
            "frame_delay_us": self.frame_delay_us,
            "frame_delay_source": self.delay_source,
            "frames_missing": self.frames_missing,
            "frames_missing_period_us": self.missing_period_us,
            "frames_missing_period_source": self.missing_period_source,
            "frames_missing_reason": self.missing_reason,
            "flashes_outside": {
                "ball": [f.to_json() for f in self.ball_outside],
                "club": [f.to_json() for f in self.club_outside],
            },
            "light": {
                "frames_lit": self.frames_lit,
                "lit_without_flash": self.lit_without_flash,
                "flash_without_light": self.flash_without_light,
            },
        }

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> StreamInfo:
        d = _times(d)
        window, shutter = _times(d.get("window")), _times(d.get("shutter"))
        outside, light = _times(d.get("flashes_outside")), _times(d.get("light"))
        return cls(
            from_us=window.get("from_us"),
            to_us=window.get("to_us"),
            reference=window.get("reference"),
            reference_us=window.get("reference_us"),
            shutter_source=str(shutter.get("source") or "none"),
            first_open_us=shutter.get("first_open_us"),
            period_us=shutter.get("period_us"),
            exposure_us=shutter.get("exposure_us"),
            open_rule=shutter.get("open_rule"),
            phase_window_us=shutter.get("phase_window_us"),
            shutter_reason=shutter.get("reason"),
            frame_delay_us=d.get("frame_delay_us"),
            delay_source=d.get("frame_delay_source"),
            frames_missing=d.get("frames_missing"),
            missing_period_us=d.get("frames_missing_period_us"),
            missing_period_source=d.get("frames_missing_period_source"),
            missing_reason=d.get("frames_missing_reason"),
            ball_outside=[OutsideFlash.from_json(f) for f in outside.get("ball") or []],
            club_outside=[OutsideFlash.from_json(f) for f in outside.get("club") or []],
            frames_lit=light.get("frames_lit"),
            lit_without_flash=light.get("lit_without_flash"),
            flash_without_light=light.get("flash_without_light"),
        )


@dataclass(slots=True)
class FrameRecord:
    """One object of ``cameras.<x>.frames`` (section 5.4), with its image.

    ``file`` is set by the reader. For a new record leave it None: the file name comes from
    the camera, the frame number and the encoding when ``image`` is given.

    A frame of a stream window (section 5.7) has no camera trigger: ``trigger_us``,
    ``trigger_utc`` and ``frame_delay_ms`` are None, and it has the last six fields. A frame
    of a calibration record has ``level`` too.
    ``flash_us`` has the times of ``ball_flashes``.
    """

    frame: int
    status: str  # "ok", "missing", "error"
    encoding: str | None = None  # "png-gray8" or "jpeg"
    width: int | None = None
    height: int | None = None
    trigger_us: int | None = None
    trigger_utc: str | None = None
    flash_us: list[int] = field(default_factory=list)
    frame_utc: str | None = None
    frame_delay_ms: float | None = None
    error: str | None = None
    image: ImagePayload | None = field(default=None, repr=False, compare=False)
    file: str | None = None
    open_us: int | None = None  # the shutter opened (controller us)
    close_us: int | None = None  # the shutter closed
    ball_flashes: list[FrameFlash] = field(default_factory=list)
    club_flashes: list[FrameFlash] = field(default_factory=list)
    level: float | None = None  # the mean grey level of the image
    #: The image is brighter than the slow baseline of the window. None: not known, or no frame
    #: of the window is brighter.
    light: bool | None = None
    #: The turn (0 or 180 degrees) that a reader does after the decode of the file. With an
    #: ``image``: always the turn of that image.
    file_rotation: int = 0
    frame_time_utc: str | None = None  # the time that the camera clock gives the frame
    frame_time_source: str | None = None  # "frame_clock"; None: no such time

    def __post_init__(self) -> None:
        if self.image is not None:
            self.file_rotation = rotation_of(self.image)

    @property
    def turn(self) -> int:
        """The ``file_rotation`` for the file, also if ``image`` was set after the start."""
        return rotation_of(self.image) or self.file_rotation

    @property
    def lit(self) -> bool:
        """True if a flash of the shot is in the exposure of this frame."""
        return bool(self.ball_flashes or self.club_flashes or self.flash_us)

    def file_name(self, camera: str) -> str | None:
        if self.file is not None:
            return self.file
        if self.image is not None and self.encoding is not None:
            return names.frame_file_name(camera, self.frame, self.encoding)
        return None

    def to_json(self, camera: str, stream: bool = False) -> Json:
        out: Json = {
            "frame": self.frame,
            "status": self.status,
            "file": self.file_name(camera),
            "width": self.width,
            "height": self.height,
            "encoding": self.encoding,
            "trigger_us": self.trigger_us,
            "trigger_utc": self.trigger_utc,
            "flash_us": list(self.flash_us),
            "frame_utc": self.frame_utc,
            "frame_delay_ms": self.frame_delay_ms,
            "error": self.error,
        }
        if self.turn:
            out["file_rotation"] = self.turn
        if self.frame_time_utc is not None:
            out["frame_time_utc"] = self.frame_time_utc
            out["frame_time_source"] = self.frame_time_source
        if stream:
            out["open_us"] = self.open_us
            out["close_us"] = self.close_us
            out["ball_flashes"] = [f.to_json() for f in self.ball_flashes]
            out["club_flashes"] = [f.to_json() for f in self.club_flashes]
            out["level"] = self.level
            out["light"] = self.light
        elif self.level is not None:  # a calibration frame (section 6.5)
            out["level"] = self.level
        return out

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> FrameRecord:
        return cls(
            frame=int(d["frame"]),
            status=str(d["status"]),
            encoding=d.get("encoding"),
            width=d.get("width"),
            height=d.get("height"),
            trigger_us=d.get("trigger_us"),
            trigger_utc=d.get("trigger_utc"),
            flash_us=list(d.get("flash_us") or []),
            frame_utc=d.get("frame_utc"),
            frame_delay_ms=d.get("frame_delay_ms"),
            error=d.get("error"),
            file=d.get("file"),
            open_us=d.get("open_us"),
            close_us=d.get("close_us"),
            ball_flashes=[FrameFlash.from_json(f) for f in d.get("ball_flashes") or []],
            club_flashes=[FrameFlash.from_json(f) for f in d.get("club_flashes") or []],
            level=d.get("level"),
            light=d.get("light"),
            file_rotation=_file_rotation(d),
            frame_time_utc=d.get("frame_time_utc"),
            frame_time_source=d.get("frame_time_source"),
        )


@dataclass(slots=True)
class CameraRecord:
    """``cameras.a`` or ``cameras.b`` of shot.json (section 5.4).

    ``stream``: the camera was in stream mode and ``frames`` has the frames of a window
    (section 5.7). None: one frame for each camera trigger."""

    status: str  # "ok", "partial", "missing", "error"
    device: CameraDevice | None = None
    frames: list[FrameRecord] = field(default_factory=list)
    error: str | None = None
    stream: StreamInfo | None = None

    def frames_to_examine(self) -> list[FrameRecord]:
        """The frames that a person or a program looks at to see the shot: the frames with a
        flash. All the frames for a camera without a stream window, and for a stream window
        whose shutter times are not known."""
        if self.stream is None or self.stream.shutter_source == "none":
            return list(self.frames)
        return [f for f in self.frames if f.lit]

    def main_frame(self) -> FrameRecord | None:
        """The one frame that shows the shot best: the frame with the most ball flashes, else
        with the most club flashes. If no frame has a flash (for example because the shutter
        times are not known): the brightest frame. A camera without a stream window: the first
        frame. None without a frame."""
        if self.stream is None or not self.frames:
            return self.frames[0] if self.frames else None
        if not any(f.lit for f in self.frames):
            return max(self.frames, key=lambda f: -1.0 if f.level is None else f.level)
        return max(self.frames, key=lambda f: (len(f.ball_flashes), len(f.club_flashes)))

    def to_json(self, camera: str) -> Json:
        out: Json = {
            "status": self.status,
            "device": self.device.to_json() if self.device else None,
            "frames": [f.to_json(camera, self.stream is not None) for f in self.frames],
            "error": self.error,
        }
        if self.stream is not None:
            out["stream"] = self.stream.to_json()
        return out

    @classmethod
    def from_json(cls, d: Mapping[str, Any] | None) -> CameraRecord:
        if not isinstance(d, Mapping):
            return cls("missing", None, [], "no camera object in the record")
        return cls(
            status=str(d.get("status")),
            device=CameraDevice.from_json(d.get("device")),
            frames=[FrameRecord.from_json(f) for f in d.get("frames") or []],
            error=d.get("error"),
            stream=None if d.get("stream") is None else StreamInfo.from_json(d["stream"]),
        )


# ---------------------------------------------------------------- radar


@dataclass(slots=True)
class RadarInfo:
    """``radar`` of shot.json (section 5.5) and of missed.json (without ``det``), with the data.

    ``samples``: the radar array, shape (n, 2), column 0 = Q, column 1 = I, written as ``<i4``.
    """

    status: str  # "ok", "incomplete", "none"
    fs: int | None = None
    first_us: int | None = None
    n: int | None = None
    missing: int | None = None
    chunks_expected: int | None = None
    chunks_received: int | None = None
    det_first_us: int | None = None
    det: list[float] | None = None
    samples: np.ndarray | None = field(default=None, repr=False, compare=False)
    file: str | None = None

    def file_name(self) -> str | None:
        if self.file is not None:
            return self.file
        return names.RADAR_NPY if self.samples is not None else None

    def to_json(self, with_det: bool = True) -> Json:
        out: Json = {
            "status": self.status,
            "file": self.file_name(),
            "fs": self.fs,
            "first_us": self.first_us,
            "n": self.n,
            "missing": self.missing,
            "chunks_expected": self.chunks_expected,
            "chunks_received": self.chunks_received,
        }
        if with_det:
            out["det_first_us"] = self.det_first_us
            out["det"] = None if self.det is None else list(self.det)
        return out

    @classmethod
    def from_json(cls, d: Mapping[str, Any] | None) -> RadarInfo:
        if not isinstance(d, Mapping):
            return cls("none")
        det = d.get("det")
        return cls(
            status=str(d.get("status")),
            fs=d.get("fs"),
            first_us=d.get("first_us"),
            n=d.get("n"),
            missing=d.get("missing"),
            chunks_expected=d.get("chunks_expected"),
            chunks_received=d.get("chunks_received"),
            det_first_us=d.get("det_first_us"),
            det=None if det is None else list(det),
            file=d.get("file"),
        )


@dataclass(slots=True)
class DetectorInfo:
    """``detector`` of missed.json (section 8), with the values (written as ``<f4``)."""

    block_us: int | None = None
    first_us: int | None = None
    n: int | None = None
    values: np.ndarray | None = field(default=None, repr=False, compare=False)
    file: str | None = None

    def file_name(self) -> str | None:
        if self.file is not None:
            return self.file
        return names.DETECTOR_NPY if self.values is not None else None

    def to_json(self) -> Json:
        return {
            "file": self.file_name(),
            "block_us": self.block_us,
            "first_us": self.first_us,
            "n": self.n,
        }

    @classmethod
    def from_json(cls, d: Mapping[str, Any] | None) -> DetectorInfo:
        d = d or {}
        return cls(d.get("block_us"), d.get("first_us"), d.get("n"), file=d.get("file"))


# ---------------------------------------------------------------- labels

LABEL_FIELDS = ("club", "ball", "player", "note", "reports.false_trigger", "reports.bad_capture")
REPORT_FIELDS = ("reports.false_trigger", "reports.bad_capture")
#: The ball types of ``ball`` in labels.json (section 5.2), in this order. "radar": a ball with a
#: metal dot for the radar. "marked": a ball with dark marks (for the measured spin).
#: "radar-marked": a ball with a metal dot for the radar and with dark marks. A reader keeps a
#: value that it does not know (a value of a later app).
BALL_TYPES = ("normal", "radar", "marked", "radar-marked")
#: The ball types with the marking pattern: the analysis measures their spin
#: (``flopshot.analysis.spin``), and the live analysis makes the data of that step before the
#: first shot (``flopshot.core.analysis``).
MARKED_BALL_TYPES = ("marked", "radar-marked")
SOURCES = ("capture", "key", "browser", "auto")


@dataclass(frozen=True, slots=True)
class LabelChange:
    """One entry of ``history`` in labels.json (section 5.2)."""

    utc: str
    field: str
    old: Any
    new: Any
    source: str  # "capture", "key", "browser", "auto"
    extra: Mapping[str, Any] = field(default_factory=dict, compare=False)

    _KNOWN: ClassVar[tuple[str, ...]] = ("utc", "field", "old", "new", "source")

    def to_json(self) -> Json:
        return _with_extra(
            {
                "utc": self.utc,
                "field": self.field,
                "old": self.old,
                "new": self.new,
                "source": self.source,
            },
            self.extra,
        )

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> LabelChange:
        return cls(
            str(d["utc"]),
            str(d["field"]),
            d.get("old"),
            d.get("new"),
            str(d["source"]),
            _unknown(d, cls._KNOWN),
        )


@dataclass(frozen=True, slots=True)
class TeeInfo:
    """The object ``tee`` of a shot record (issues #53 and #54): the tee watcher for this
    shot. Only for a shot record of a protocol 3 session with the tee watcher on, when the
    ball gate opened for the shot.

    shot.json has it as the app knew it when it wrote the record (``gone`` is null: the check
    after the shot comes later). When the check is done, the app writes the complete object
    into labels.json (``tee``, through the label update of the storage writer; shot.json is
    never written again). The newest is correct: labels.json, else shot.json (``tee_of``).

    ``gate``: "open" (the ball gate opened for this shot). ``lit``: the watch frames had watch
    flashes. ``ready_dx_mm``, ``ready_dy_mm``: the offset of the ball from the zone centre
    when the gate opened (None if not known). ``still_s``: the time that the ball was still.
    ``gone``: the result of the check after the shot ("gone", "still_there", "unknown"), or
    None when the check did not run (yet). ``gone_reason``, ``gone_frames``: its reason and
    the frames that it used.
    """

    gate: str | None = "open"
    lit: bool | None = None
    ready_dx_mm: float | None = None
    ready_dy_mm: float | None = None
    still_s: float | None = None
    gone: str | None = None
    gone_reason: str | None = None
    gone_frames: int | None = None
    extra: Mapping[str, Any] = field(default_factory=dict, compare=False)

    _KNOWN: ClassVar[tuple[str, ...]] = _keys(
        "gate lit ready_dx_mm ready_dy_mm still_s gone gone_reason gone_frames"
    )

    def to_json(self) -> Json:
        return _with_extra(
            {
                "gate": self.gate,
                "lit": self.lit,
                "ready_dx_mm": self.ready_dx_mm,
                "ready_dy_mm": self.ready_dy_mm,
                "still_s": self.still_s,
                "gone": self.gone,
                "gone_reason": self.gone_reason,
                "gone_frames": self.gone_frames,
            },
            self.extra,
        )

    @classmethod
    def from_json(cls, d: Any) -> TeeInfo | None:
        """None if ``d`` is not an object (an old record has no ``tee``)."""
        if not isinstance(d, Mapping):
            return None

        def num(key: str) -> float | None:
            v = d.get(key)
            return float(v) if isinstance(v, int | float) and not isinstance(v, bool) else None

        def text(key: str) -> str | None:
            v = d.get(key)
            return v if isinstance(v, str) else None

        lit = d.get("lit")
        frames = d.get("gone_frames")
        return cls(
            gate=text("gate"),
            lit=lit if isinstance(lit, bool) else None,
            ready_dx_mm=num("ready_dx_mm"),
            ready_dy_mm=num("ready_dy_mm"),
            still_s=num("still_s"),
            gone=text("gone"),
            gone_reason=text("gone_reason"),
            gone_frames=frames
            if isinstance(frames, int) and not isinstance(frames, bool)
            else None,
            extra=_unknown(d, cls._KNOWN),
        )


@dataclass(frozen=True, slots=True)
class Labels:
    """labels.json (section 5.2). Immutable: the functions of ``labels.py`` give new objects.

    The optional object ``tee`` (the result of the tee watcher after the shot) is in
    ``extra["tee"]`` as JSON: the app writes it, not the user (``TeeInfo``, ``tee_of``).
    """

    club: str | None = None
    ball: str | None = None
    player: str | None = None
    false_trigger: bool = False
    bad_capture: bool = False
    note: str = ""
    history: tuple[LabelChange, ...] = ()
    extra: Mapping[str, Any] = field(default_factory=dict, compare=False)
    reports_extra: Mapping[str, Any] = field(default_factory=dict, compare=False)

    def get(self, name: str) -> Any:
        """The value of a field by its history name, e.g. ``reports.false_trigger``."""
        if name not in LABEL_FIELDS:
            raise ValueError(f"bad label field {name!r}")
        return getattr(self, name.removeprefix("reports."))

    def to_json(self) -> Json:
        known: Json = {
            "format": FORMAT_LABELS,
            "format_version": FORMAT_VERSION,
            "club": self.club,
            "ball": self.ball,
            "player": self.player,
            "reports": _with_extra(
                {"false_trigger": self.false_trigger, "bad_capture": self.bad_capture},
                self.reports_extra,
            ),
            "note": self.note,
            "history": [h.to_json() for h in self.history],
        }
        return _with_extra(known, self.extra)

    _KNOWN: ClassVar[tuple[str, ...]] = _keys(
        "format format_version club ball player reports note history"
    )

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> Labels:
        reports = d.get("reports") or {}
        return cls(
            club=d.get("club"),
            ball=d.get("ball"),
            player=d.get("player"),
            false_trigger=bool(reports.get("false_trigger", False)),
            bad_capture=bool(reports.get("bad_capture", False)),
            note=str(d.get("note") or ""),
            history=tuple(LabelChange.from_json(h) for h in d.get("history") or []),
            extra=_unknown(d, cls._KNOWN),
            reports_extra=_unknown(reports, ("false_trigger", "bad_capture")),
        )

    @property
    def tee(self) -> TeeInfo | None:
        """The object ``tee`` of labels.json (the result after the shot), or None."""
        return TeeInfo.from_json(self.extra.get("tee"))

    def with_tee(self, tee: TeeInfo | None) -> Labels:
        """A copy with the object ``tee`` (None: without it)."""
        extra = {k: v for k, v in self.extra.items() if k != "tee"}
        if tee is not None:
            extra["tee"] = tee.to_json()
        return dataclasses.replace(self, extra=extra)


# ---------------------------------------------------------------- records


@dataclass(kw_only=True, slots=True)
class ShotRecord:
    """A shot record: shot.json, the images, radar.npy, link.txt and labels.json (section 5).

    ``cameras``: ``{"a": CameraRecord, "b": CameraRecord}``.
    ``camera_settings``: ``settings.cameras`` (``{"a": {...}, "b": {...}}``).
    ``link_lines``: the controller lines of the shot, without the line end (section 3).
    """

    KIND: ClassVar[str] = names.SHOT

    number: int
    session_id: str
    created_utc: str
    app: AppInfo
    controller: ControllerInfo
    trigger: str | None
    clock: ClockInfo | None
    pc_times: PcTimes = field(default_factory=PcTimes)
    controller_record: dict[str, Any] | None = None
    controller_settings: dict[str, Any] | None = None
    camera_settings: dict[str, dict[str, Any] | None] = field(default_factory=dict)
    cameras: dict[str, CameraRecord] = field(default_factory=dict)
    radar: RadarInfo = field(default_factory=lambda: RadarInfo("none"))
    checks: dict[str, Any] | None = None
    link_lines: list[str] = field(default_factory=list, repr=False)
    labels: Labels = field(default_factory=Labels)
    extra: dict[str, Any] = field(default_factory=dict)
    #: The tee watcher, as known when the app wrote the record (optional; issues #53, #54).
    tee: TeeInfo | None = None
    #: Set by the reader, not written: (camera, frame) -> the problem of a frame file name
    #: that the reader ignored (not a plain file name in the record folder, section 5.4).
    frame_problems: dict[tuple[str, int], str] = field(
        default_factory=dict, repr=False, compare=False
    )

    @property
    def kind(self) -> str:
        return self.KIND

    @property
    def verdict(self) -> str | None:
        return None if self.checks is None else self.checks.get("verdict")

    @property
    def format_version(self) -> int:
        """3 if a frame has a ``file_rotation`` that is not 0 (section 5.4), else 2 if a camera
        has the frames of a stream window (section 5.7), else 1."""
        if _turned(self.cameras):
            return RECORD_FORMAT_VERSION
        stream = any(c is not None and c.stream is not None for c in self.cameras.values())
        return STREAM_FORMAT_VERSION if stream else FORMAT_VERSION

    def to_json(self) -> Json:
        """The shot.json object."""
        cams = {c: self.cameras.get(c) for c in names.CAMERAS}
        known: Json = {
            "format": FORMAT_RECORD,
            "format_version": self.format_version,
            "kind": self.KIND,
            "record": self.number,
            "session_id": self.session_id,
            "created_utc": self.created_utc,
            "app": self.app.to_json(),
            "controller": self.controller.to_json(),
            "trigger": self.trigger,
            "clock": self.clock.to_json() if self.clock else None,
            "pc_times": self.pc_times.to_json(),
            "controller_record": self.controller_record,
            "settings": {
                "controller": self.controller_settings,
                "cameras": {c: self.camera_settings.get(c) for c in names.CAMERAS},
            },
            "cameras": {
                c: (r.to_json(c) if r is not None else CameraRecord.from_json(None).to_json(c))
                for c, r in cams.items()
            },
            "radar": self.radar.to_json(with_det=True),
            "checks": self.checks,
        }
        if self.tee is not None:  # optional: a record without the tee watcher has none
            known["tee"] = self.tee.to_json()
        return _with_extra(known, self.extra)

    _KNOWN: ClassVar[tuple[str, ...]] = _keys(
        "format format_version kind record session_id created_utc app controller "
        "trigger clock pc_times controller_record settings cameras radar checks tee"
    )

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> ShotRecord:
        settings = d.get("settings") or {}
        cam_settings = settings.get("cameras") or {}
        cams = d.get("cameras") or {}
        return cls(
            number=int(d["record"]),
            session_id=str(d.get("session_id")),
            created_utc=str(d.get("created_utc")),
            app=AppInfo.from_json(d.get("app")),
            controller=ControllerInfo.from_json(d.get("controller")),
            trigger=d.get("trigger"),
            clock=ClockInfo.from_json(d.get("clock")),
            pc_times=PcTimes.from_json(d.get("pc_times")),
            controller_record=_opt_dict(d.get("controller_record")),
            controller_settings=_opt_dict(settings.get("controller")),
            camera_settings={c: _opt_dict(cam_settings.get(c)) for c in names.CAMERAS},
            cameras={c: CameraRecord.from_json(cams.get(c)) for c in names.CAMERAS},
            radar=RadarInfo.from_json(d.get("radar")),
            checks=_opt_dict(d.get("checks")),
            extra=_unknown(d, cls._KNOWN) | _bad_tee(d),
            tee=TeeInfo.from_json(d.get("tee")),
        )


def _bad_tee(d: Mapping[str, Any]) -> dict[str, Any]:
    """A ``tee`` value that is not an object stays as it is (an unknown field)."""
    value = d.get("tee")
    return {"tee": value} if value is not None and not isinstance(value, Mapping) else {}


def tee_of(record: ShotRecord) -> TeeInfo | None:
    """The tee watcher result of a record: labels.json (newest) if it has one, else
    shot.json."""
    return record.labels.tee or record.tee


@dataclass(kw_only=True, slots=True)
class MissedRecord:
    """A missed-shot record: missed.json, radar.npy, detector.npy, link.txt, labels.json."""

    KIND: ClassVar[str] = names.MISSED

    number: int
    session_id: str
    created_utc: str
    app: AppInfo
    controller: ControllerInfo
    clock: ClockInfo | None
    press_utc: str
    dump_record: dict[str, Any] | None = None
    dump_end: dict[str, Any] | None = None
    radar: RadarInfo = field(default_factory=lambda: RadarInfo("none"))
    detector: DetectorInfo = field(default_factory=DetectorInfo)
    status: str = "failed"  # "ok", "incomplete", "failed"
    link_lines: list[str] = field(default_factory=list, repr=False)
    labels: Labels = field(default_factory=Labels)
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def kind(self) -> str:
        return self.KIND

    @property
    def verdict(self) -> str | None:
        return None

    def to_json(self) -> Json:
        """The missed.json object."""
        return _with_extra(
            {
                "format": FORMAT_RECORD,
                "format_version": FORMAT_VERSION,
                "kind": self.KIND,
                "record": self.number,
                "session_id": self.session_id,
                "created_utc": self.created_utc,
                "app": self.app.to_json(),
                "controller": self.controller.to_json(),
                "clock": self.clock.to_json() if self.clock else None,
                "press_utc": self.press_utc,
                "dump_record": self.dump_record,
                "dump_end": self.dump_end,
                "radar": self.radar.to_json(with_det=False),
                "detector": self.detector.to_json(),
                "status": self.status,
            },
            self.extra,
        )

    _KNOWN: ClassVar[tuple[str, ...]] = _keys(
        "format format_version kind record session_id created_utc app controller clock "
        "press_utc dump_record dump_end radar detector status"
    )

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> MissedRecord:
        return cls(
            number=int(d["record"]),
            session_id=str(d.get("session_id")),
            created_utc=str(d.get("created_utc")),
            app=AppInfo.from_json(d.get("app")),
            controller=ControllerInfo.from_json(d.get("controller")),
            clock=ClockInfo.from_json(d.get("clock")),
            press_utc=str(d.get("press_utc")),
            dump_record=_opt_dict(d.get("dump_record")),
            dump_end=_opt_dict(d.get("dump_end")),
            radar=RadarInfo.from_json(d.get("radar")),
            detector=DetectorInfo.from_json(d.get("detector")),
            status=str(d.get("status")),
            extra=_unknown(d, cls._KNOWN),
        )


Record = ShotRecord | MissedRecord


@dataclass(kw_only=True, slots=True)
class CalibrationRecord:
    """A session calibration record under ``calibrations/<nnnn>_calibration/`` (section 6.5)."""

    KIND: ClassVar[str] = names.CALIBRATION_KIND

    number: int
    session_calibration_id: str
    session_id: str
    start_utc: str
    created_utc: str
    app: AppInfo = field(default_factory=AppInfo.current)
    controller: dict[str, Any] | None = None
    clock: ClockInfo | None = None
    calibration_id: str | None = None
    fixture_id: str = ""
    level_reference: str | None = None
    cameras: dict[str, CameraRecord] = field(default_factory=dict)
    controller_settings: dict[str, Any] | None = None
    camera_settings: dict[str, dict[str, Any] | None] = field(default_factory=dict)
    status: str = "ok"
    error: str | None = None
    fixture_data: Mapping[str, Any] = field(default_factory=dict, repr=False)
    link_lines: list[str] = field(default_factory=list, repr=False)
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def kind(self) -> str:
        return self.KIND

    @property
    def verdict(self) -> str | None:
        return None

    @property
    def format_version(self) -> int:
        """2 if a frame has a ``file_rotation`` that is not 0, else 1."""
        return CALIBRATION_FORMAT_VERSION if _turned(self.cameras) else FORMAT_VERSION

    def to_json(self) -> Json:
        return _with_extra(
            {
                "format": FORMAT_CALIBRATION,
                "format_version": self.format_version,
                "calibration_number": self.number,
                "session_calibration_id": self.session_calibration_id,
                "session_id": self.session_id,
                "start_utc": self.start_utc,
                "created_utc": self.created_utc,
                "app": self.app.to_json(),
                "controller": self.controller,
                "clock": self.clock.to_json() if self.clock else None,
                "calibration_id": self.calibration_id,
                "fixture_id": self.fixture_id,
                "level_reference": self.level_reference,
                "cameras": {
                    c: self.cameras[c].to_json(c) for c in names.CAMERAS if c in self.cameras
                },
                "settings": {
                    "controller": self.controller_settings,
                    "cameras": {
                        c: self.camera_settings.get(c)
                        for c in names.CAMERAS
                        if c in self.camera_settings
                    },
                },
                "status": self.status,
                "error": self.error,
            },
            self.extra,
        )

    _KNOWN: ClassVar[tuple[str, ...]] = _keys(
        "format format_version calibration_number session_calibration_id session_id "
        "start_utc created_utc app controller clock calibration_id fixture_id "
        "level_reference cameras settings status error"
    )

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> CalibrationRecord:
        settings = d.get("settings") or {}
        cam_settings = settings.get("cameras") or {}
        cams = d.get("cameras") or {}
        return cls(
            number=int(d["calibration_number"]),
            session_calibration_id=str(d["session_calibration_id"]),
            session_id=str(d["session_id"]),
            start_utc=str(d["start_utc"]),
            created_utc=str(d["created_utc"]),
            app=AppInfo.from_json(d.get("app")),
            controller=_opt_dict(d.get("controller")),
            clock=ClockInfo.from_json(d.get("clock")),
            calibration_id=d.get("calibration_id"),
            fixture_id=str(d.get("fixture_id") or ""),
            level_reference=d.get("level_reference"),
            cameras={c: CameraRecord.from_json(cams.get(c)) for c in names.CAMERAS if c in cams},
            controller_settings=_opt_dict(settings.get("controller")),
            camera_settings={
                c: _opt_dict(cam_settings.get(c)) for c in names.CAMERAS if c in cam_settings
            },
            status=str(d.get("status") or "ok"),
            error=d.get("error"),
            extra=_unknown(d, cls._KNOWN),
        )


@dataclass(slots=True)
class OrphanFrame:
    """A camera frame with no shot (section 6.4). ``frame_utc``: when the app received it."""

    camera: str
    frame_utc: str
    encoding: str
    image: ImagePayload = field(repr=False, compare=False)

    def file_name(self) -> str:
        return names.orphan_file_name(parse_utc(self.frame_utc), self.camera, self.encoding)


# ---------------------------------------------------------------- session


@dataclass(slots=True)
class SessionNotes:
    """``notes`` of session.json: text from the user.

    ``ball``: the ball type at the start of the session (one of ``BALL_TYPES``). The format has no
    session field for it, so it is an additional field of ``notes``, written only when set.
    """

    location: str = ""
    light: str = ""
    setup: str = ""
    text: str = ""
    ball: str | None = None
    extra: dict[str, Any] = field(default_factory=dict, compare=False)

    _KNOWN: ClassVar[tuple[str, ...]] = ("location", "light", "setup", "text", "ball")

    def to_json(self) -> Json:
        out: Json = {
            "location": self.location,
            "light": self.light,
            "setup": self.setup,
            "text": self.text,
        }
        if self.ball is not None:
            out["ball"] = self.ball
        return _with_extra(out, self.extra)

    @classmethod
    def from_json(cls, d: Mapping[str, Any] | None) -> SessionNotes:
        d = d or {}
        return cls(
            str(d.get("location") or ""),
            str(d.get("light") or ""),
            str(d.get("setup") or ""),
            str(d.get("text") or ""),
            d.get("ball"),
            _unknown(d, cls._KNOWN),
        )


@dataclass(slots=True)
class SessionCounts:
    """``counts`` of session.json: a copy for a quick view. The records are the correct data."""

    shots: int = 0
    missed: int = 0
    passed: int = 0  # "pass" in the JSON
    failed: int = 0  # "fail" in the JSON
    false_trigger: int = 0
    bad_capture: int = 0
    restarts: int = 0
    extra: dict[str, Any] = field(default_factory=dict, compare=False)

    _KNOWN: ClassVar[tuple[str, ...]] = _keys(
        "shots missed pass fail false_trigger bad_capture restarts"
    )

    def to_json(self) -> Json:
        return _with_extra(
            {
                "shots": self.shots,
                "missed": self.missed,
                "pass": self.passed,
                "fail": self.failed,
                "false_trigger": self.false_trigger,
                "bad_capture": self.bad_capture,
                "restarts": self.restarts,
            },
            self.extra,
        )

    @classmethod
    def from_json(cls, d: Mapping[str, Any] | None) -> SessionCounts:
        d = d or {}
        return cls(*(int(d.get(k) or 0) for k in cls._KNOWN), extra=_unknown(d, cls._KNOWN))


@dataclass(kw_only=True, slots=True)
class SessionInfo:
    """session.json (section 6.1).

    ``controller``: the first ``hello`` record of the session, without change (its ``fw`` field
    is the firmware version). ``cameras``: the identification of camera A and B.
    ``camera_settings``: the camera settings at the session start; written as an additional
    field ``settings`` in ``cameras.a`` and ``cameras.b`` only when set. The settings of each
    shot are in shot.json (``settings.cameras``); changes are ``settings`` events.
    """

    session_id: str
    name: str
    start_utc: str
    end_utc: str | None = None
    computer: str = ""
    app: AppInfo = field(default_factory=AppInfo.current)
    controller: dict[str, Any] | None = None
    cameras: dict[str, CameraDevice | None] = field(default_factory=dict)
    camera_settings: dict[str, dict[str, Any] | None] = field(default_factory=dict)
    players: list[str] = field(default_factory=list)
    notes: SessionNotes = field(default_factory=SessionNotes)
    counts: SessionCounts = field(default_factory=SessionCounts)
    extra: dict[str, Any] = field(default_factory=dict)

    def _camera_json(self, c: str) -> Json | None:
        dev = self.cameras.get(c)
        settings = self.camera_settings.get(c)
        if dev is None and settings is None:
            return None
        dev = dev or CameraDevice(None, None, None)
        out: Json = {"name": dev.name, "path": dev.path, "serial": dev.serial}
        if settings is not None:
            out["settings"] = settings
        return _with_extra(out, dev.extra)

    def to_json(self) -> Json:
        return _with_extra(
            {
                "format": FORMAT_SESSION,
                "format_version": FORMAT_VERSION,
                "session_id": self.session_id,
                "name": self.name,
                "start_utc": self.start_utc,
                "end_utc": self.end_utc,
                "computer": self.computer,
                "app": self.app.to_json(),
                "controller": self.controller,
                "cameras": {c: self._camera_json(c) for c in names.CAMERAS},
                "players": list(self.players),
                "notes": self.notes.to_json(),
                "counts": self.counts.to_json(),
            },
            self.extra,
        )

    _KNOWN: ClassVar[tuple[str, ...]] = _keys(
        "format format_version session_id name start_utc end_utc computer app "
        "controller cameras players notes counts"
    )

    @property
    def synthetic(self) -> dict[str, Any] | None:
        """The synthetic mark (format section 6.1), or None for a real session. The field is
        kept in ``extra``, so a rewrite of session.json keeps it."""
        return synthetic_mark(self.extra)

    @classmethod
    def from_json(cls, d: Mapping[str, Any]) -> SessionInfo:
        cams = d.get("cameras") or {}
        return cls(
            session_id=str(d["session_id"]),
            name=str(d.get("name") or ""),
            start_utc=str(d.get("start_utc")),
            end_utc=d.get("end_utc"),
            computer=str(d.get("computer") or ""),
            app=AppInfo.from_json(d.get("app")),
            controller=_opt_dict(d.get("controller")),
            cameras={
                c: CameraDevice.from_json(cams.get(c), also_known=("settings",))
                for c in names.CAMERAS
            },
            camera_settings={
                c: _opt_dict((cams.get(c) or {}).get("settings")) for c in names.CAMERAS
            },
            players=[str(p) for p in d.get("players") or []],
            notes=SessionNotes.from_json(d.get("notes")),
            counts=SessionCounts.from_json(d.get("counts")),
            extra=_unknown(d, cls._KNOWN),
        )
