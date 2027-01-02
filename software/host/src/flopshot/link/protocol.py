"""Records of the controller link, protocol versions 1 to 11.

The specification is software/docs/controller-link.md (version 1: sections 2 to 6,
version 2: section 7, version 3: section 8, the tee watcher of issues #53 and #54, version 4:
section 9, the microphone blank of issue #162, version 5: section 10, no new record, version 6:
section 11, the calibration frames of issue #132: the records ``cal`` and ``calframe``,
version 7: section 12, the health of the controller in ``hello``, issue #429, version 8:
section 13, the club flashes of a shot, issue #504, version 9: section 14, the club speed and
the predicted time of the impact, issue #286, version 10: section 15, the radar curve, issue #546,
version 11: section 16, no new record, issue #625).
This module only converts text: it does no I/O.

Rules that this module follows:

- A line that starts with ``@`` is a machine record: one JSON object after the ``@``.
- Any other line is console text for persons.
- A ``@`` line that is not a correct JSON object gives a ``ParseError`` item. It never
  raises, so the reader continues.
- Unknown record types give an ``UnknownRecord``. Unknown fields stay in ``raw``.
  Each record keeps the complete JSON object in ``raw``, without change.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

#: The protocol versions that this module knows.
KNOWN_PROTOCOLS = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11)

#: Version 7: the names in ``failed`` of ``hello``, in the sequence of the firmware.
CONTROLLER_PARTS = ("adc", "strobe", "link", "camera", "mic", "radar", "sequencer", "dump")
#: Version 7: the words of ``reset`` of ``hello``.
RESET_REASONS = (
    "power_on", "external", "software", "panic", "int_wdt", "task_wdt", "wdt", "deep_sleep",
    "brownout", "sdio", "usb", "jtag", "unknown",
)  # fmt: skip

#: Request numbers are 1 to 999999 (section 7.1).
REQUEST_MIN = 1
REQUEST_MAX = 999_999

#: Maximum length of a request line, without the line end (section 7.1).
MAX_REQUEST_LINE = 127

#: Full scale of the 24-bit converter (section 4.4).
S24_MIN = -8_388_608
S24_MAX = 8_388_607

JsonDict = dict[str, Any]


# ---------------------------------------------------------------------------
# Small helpers that read a field and accept a wrong type without an exception.
# The firmware is the source of truth: a reader must not stop because one field is odd.


def _int(raw: JsonDict, key: str) -> int | None:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _num(raw: JsonDict, key: str) -> float | None:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return value


def _str(raw: JsonDict, key: str) -> str | None:
    value = raw.get(key)
    return value if isinstance(value, str) else None


def _bool(raw: JsonDict, key: str) -> bool | None:
    value = raw.get(key)
    return value if isinstance(value, bool) else None


def _dict(raw: JsonDict, key: str) -> JsonDict | None:
    value = raw.get(key)
    return value if isinstance(value, dict) else None


def _names(raw: JsonDict, key: str) -> tuple[str, ...] | None:
    """A list of texts. None: no list, or a list with items and no text (not known)."""
    value = raw.get(key)
    if not isinstance(value, list):
        return None
    names = tuple(v for v in value if isinstance(v, str))
    return names if names or not value else None


def _int_list(raw: JsonDict, key: str) -> list[int]:
    value = raw.get(key)
    if not isinstance(value, list):
        return []
    return [v for v in value if isinstance(v, int) and not isinstance(v, bool)]


def _num_list(raw: JsonDict, key: str) -> list[float]:
    value = raw.get(key)
    if not isinstance(value, list):
        return []
    return [float(v) for v in value if isinstance(v, int | float) and not isinstance(v, bool)]


# ---------------------------------------------------------------------------
# Items that the parser gives


@dataclass(frozen=True, slots=True)
class ConsoleText:
    """A line without ``@``: console text for persons."""

    text: str


@dataclass(frozen=True, slots=True)
class ParseError:
    """A ``@`` line that is not a correct record. The link can lose characters."""

    line: str
    error: str


@dataclass(frozen=True, slots=True)
class Record:
    """Base of all machine records. ``raw`` is the complete JSON object."""

    raw: JsonDict = field(repr=False)

    @property
    def t(self) -> str:
        value = self.raw.get("t")
        return value if isinstance(value, str) else ""


@dataclass(frozen=True, slots=True)
class UnknownRecord(Record):
    """A record type that this version does not know. Keep it; do not stop."""


@dataclass(frozen=True, slots=True)
class Hello(Record):
    fw: str | None = None
    proto: int | None = None
    now_us: int | None = None  # version 2
    boot: int | None = None  # version 2
    ring_s: int | None = None  # version 2
    #: Version 7, the health: the reason of the last reset (``RESET_REASONS``) and the parts
    #: that did not start (``CONTROLLER_PARTS``; empty: all started). None: not known, the field
    #: is not in the record (version 6 or less) or has a wrong type.
    reset: str | None = None
    failed: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class State(Record):
    state: str | None = None
    mode: str | None = None
    seconds: int | None = None
    reason: str | None = None
    fault: bool | None = None  # version 2, idle only
    #: Version 3, ``state`` "ready" only: the ball gate (None: no gate, or not in the record)
    #: and the watch frames. ``has_gate`` tells if the record has the fields at all.
    gate: str | None = None
    watch: bool | None = None
    has_gate: bool = False


@dataclass(frozen=True, slots=True)
class Shot(Record):
    id: int | None = None
    trigger: str | None = None
    trigger_us: int | None = None
    radar_us: int | None = None
    mic_us: int | None = None
    camera_us: int | None = None
    flash_us: list[int] = field(default_factory=list)
    flash_error: str | None = None
    flags: JsonDict = field(default_factory=dict)
    radar: JsonDict = field(default_factory=dict)
    settings: JsonDict | None = None  # version 2
    camera_trigger_us: list[int] = field(default_factory=list)  # version 2
    frame_flash_us: list[list[int]] = field(default_factory=list)  # version 2
    gate: str | None = None  # version 3: "open" if the ball gate opened this shot, else None
    #: Version 4: the first blanked microphone edge of the shot (None: none, or an older
    #: protocol) and the number of blanked edges (None: an older protocol).
    mic_blank_us: int | None = None
    mic_blanked: int | None = None
    #: Version 8: the club flashes before the impact (``flash_us`` has the ball flashes only), and
    #: the reason why the strobe module refused a club flash. An older protocol: empty and None.
    club_flash_us: list[int] = field(default_factory=list)
    club_flash_error: str | None = None
    #: Version 8: what started the ball flashes of a shot with club flashes: "mic" or "predicted"
    #: (no microphone edge until ``ball_predict_us``). None: no ball flash, no club flashes, or an
    #: older protocol.
    ball_start: str | None = None
    #: Version 9, setting ``club_auto`` 1: the club speed that the radar measured (m/s), and the
    #: predicted time of the impact (controller us, without ``impact_margin_us``). It is a number
    #: only if the speed gave the times of the flashes: ``flash`` then has the count and the period
    #: that the table selected, not the settings. None: no value, ``club_auto`` 0, or an older
    #: protocol.
    club_speed_mps: float | None = None
    impact_pred_us: int | None = None
    #: Version 10, setting ``club_auto`` 2 (radar-impact-prediction.md section 4): the time
    #: when the club passed the radar (controller us), and the number of microphone edges that came
    #: too early and did not start the ball flashes (``mic_early_us``). ``club_pass_us``,
    #: ``club_speed_mps`` and ``impact_pred_us`` are of one estimate: the one that the ball flashes
    #: used, or the last one if the shot had no ball flashes. None: no value (the field is not in
    #: the record), or an older protocol.
    club_pass_us: int | None = None
    mic_early_ignored: int | None = None
    #: Firmware 0.16.0 (issue #690, an optional field of protocol 11): True if the speed of the
    #: estimate is at the end of the table of the controller. The swing was possibly faster, and the
    #: pass time possibly earlier. False: not in the record.
    club_fast: bool = False

    @property
    def radar_chunks(self) -> int | None:
        return _int(self.radar, "chunks")

    @property
    def det_chunks(self) -> int | None:
        return _int(self.radar, "det_chunks")


@dataclass(frozen=True, slots=True)
class RadarChunk(Record):
    """Common fields of ``radar`` and ``dump_radar``."""

    seq: int | None = None
    of: int | None = None
    fs: int | None = None
    first_us: int | None = None
    n: int | None = None
    fmt: str | None = None
    q: str = field(default="", repr=False)
    i: str = field(default="", repr=False)

    def samples(self) -> np.ndarray:
        """The samples as an (n, 2) int32 array: column 0 is Q, column 1 is I.

        Raises ValueError if the format is unknown or the data does not agree with ``n``.
        """
        if self.fmt != "s24le_b64":
            raise ValueError(f"unknown radar format {self.fmt!r}")
        q = decode_s24le_b64(self.q)
        i = decode_s24le_b64(self.i)
        if len(q) != len(i) or (self.n is not None and len(q) != self.n):
            raise ValueError(f"radar chunk: q {len(q)}, i {len(i)}, n {self.n}")
        return np.stack([q, i], axis=1)


@dataclass(frozen=True, slots=True)
class Radar(RadarChunk):
    id: int | None = None


@dataclass(frozen=True, slots=True)
class ShotDet(Record):
    id: int | None = None
    seq: int | None = None
    of: int | None = None
    first_us: int | None = None
    v: list[float] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ShotEnd(Record):
    id: int | None = None
    chunks: int | None = None
    det_chunks: int | None = None  # version 2


@dataclass(frozen=True, slots=True)
class Fault(Record):
    text: str = ""


@dataclass(frozen=True, slots=True)
class Ack(Record):
    req: int = 0
    cmd: str | None = None
    ok: bool = False
    text: str = ""
    now_us: int | None = None  # clock
    settings: JsonDict | None = None  # get
    ranges: JsonDict | None = None  # get


@dataclass(frozen=True, slots=True)
class Dump(Record):
    dump: int | None = None
    req: int | None = None
    cmd_us: int | None = None
    from_us: int | None = None
    to_us: int | None = None
    state: str | None = None
    radar: JsonDict = field(default_factory=dict)
    det: JsonDict = field(default_factory=dict)
    mic_us: list[int] = field(default_factory=list)
    mic_blank_us: list[int] = field(default_factory=list)  # version 4: the blanked marks
    ignored: list[JsonDict] = field(default_factory=list)
    shots: list[int] = field(default_factory=list)
    settings: JsonDict | None = None


@dataclass(frozen=True, slots=True)
class DumpRadar(RadarChunk):
    dump: int | None = None


@dataclass(frozen=True, slots=True)
class DumpDet(Record):
    dump: int | None = None
    seq: int | None = None
    of: int | None = None
    first_us: int | None = None
    v: list[float] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class DumpGated(Record):
    """Version 3: the triggers that the ball gate blocked in the dump window (at most 64,
    oldest first), as ``(time_us, source)``. After the dump data, before ``dump_end``."""

    gated: list[tuple[int, str]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class DumpEnd(Record):
    dump: int | None = None
    complete: bool | None = None
    reason: str | None = None
    radar_chunks: int | None = None
    det_chunks: int | None = None
    send_ms: int | None = None


@dataclass(frozen=True, slots=True)
class Watch(Record):
    """Version 3: the watch frames (``ev`` "start", "tick" or "stop")."""

    ev: str | None = None
    start_us: int | None = None  # start: the trigger time of frame 0
    period_us: int | None = None
    flash_div: int | None = None
    width_us: int | None = None
    frames: int | None = None  # tick, stop: counts from the start
    flashes: int | None = None
    no_shutter: int | None = None
    late: int | None = None  # flashes not given: more than 200 us late (contract 7)
    gated: int | None = None
    why: str | None = None  # stop: "ball present", "disarm", "stop", "fault", "calibration"


@dataclass(frozen=True, slots=True)
class Cal(Record):
    """Version 6: the calibration frames of one command (``ev`` "start" or "end")."""

    ev: str | None = None
    cal: int | None = None  # the number of the command
    frames: int | None = None  # start: asked for; end: triggered
    start_us: int | None = None  # start: the planned camera trigger of frame 0
    period_us: int | None = None  # start
    flash: JsonDict | None = None  # start: count, width_us, period_us
    used: int | None = None  # start: calibration sequences in the last ``window_s`` seconds
    max: int | None = None  # start: the most of them (firmware rule R14)
    window_s: int | None = None  # start
    flashes: int | None = None  # end
    complete: bool | None = None  # end
    reason: str | None = None  # end: why the frames stopped (None: they did not)


@dataclass(frozen=True, slots=True)
class CalFrame(Record):
    """Version 6: one calibration frame. ``camera_us`` is the time of its camera trigger; the
    planned time of the ``cal`` start record can be earlier."""

    cal: int | None = None
    frame: int | None = None
    of: int | None = None
    camera_us: int | None = None
    shutter_a: JsonDict | None = None
    shutter_b: JsonDict | None = None
    flash_us: list[int] = field(default_factory=list)  # empty: no flash
    flash_error: str | None = None
    flash: JsonDict | None = None
    camera_sync: str | None = None
    flags: JsonDict = field(default_factory=dict)
    bank_mv: int | None = None
    bank_t_us: int | None = None


LineItem = Record | ConsoleText | ParseError


# ---------------------------------------------------------------------------
# Construction of the typed records


def _radar_fields(raw: JsonDict) -> dict[str, Any]:
    return {
        "seq": _int(raw, "seq"),
        "of": _int(raw, "of"),
        "fs": _int(raw, "fs"),
        "first_us": _int(raw, "first_us"),
        "n": _int(raw, "n"),
        "fmt": _str(raw, "fmt"),
        "q": _str(raw, "q") or "",
        "i": _str(raw, "i") or "",
    }


def _make_hello(raw: JsonDict) -> Record:
    return Hello(
        raw,
        fw=_str(raw, "fw"),
        proto=_int(raw, "proto"),
        now_us=_int(raw, "now_us"),
        boot=_int(raw, "boot"),
        ring_s=_int(raw, "ring_s"),
        reset=_str(raw, "reset"),
        failed=_names(raw, "failed"),
    )


def _make_state(raw: JsonDict) -> Record:
    gate = _str(raw, "gate")
    return State(
        raw,
        state=_str(raw, "state"),
        mode=_str(raw, "mode"),
        seconds=_int(raw, "seconds"),
        reason=_str(raw, "reason"),
        fault=_bool(raw, "fault"),
        gate=gate if gate in ("open", "closed") else None,
        watch=_bool(raw, "watch"),
        has_gate="gate" in raw,
    )


def _make_watch(raw: JsonDict) -> Record:
    return Watch(
        raw,
        ev=_str(raw, "ev"),
        start_us=_int(raw, "start_us"),
        period_us=_int(raw, "period_us"),
        flash_div=_int(raw, "flash_div"),
        width_us=_int(raw, "width_us"),
        frames=_int(raw, "frames"),
        flashes=_int(raw, "flashes"),
        no_shutter=_int(raw, "no_shutter"),
        late=_int(raw, "late"),
        gated=_int(raw, "gated"),
        why=_str(raw, "why"),
    )


def _flash_key() -> str:
    """The data key of the flash settings in the ``cal`` and ``calframe`` records. The text is
    only in ``flopshot.storage.fields`` (the source scan of the safety tests). The import is
    here, not at the top: the storage package loads OpenCV, and the import of the link must
    not load it (the runner sets the OpenCV environment first)."""
    from flopshot.storage.fields import FLASH_KEY

    return FLASH_KEY


def _make_cal(raw: JsonDict) -> Record:
    return Cal(
        raw,
        ev=_str(raw, "ev"),
        cal=_int(raw, "cal"),
        frames=_int(raw, "frames"),
        start_us=_int(raw, "start_us"),
        period_us=_int(raw, "period_us"),
        flash=_dict(raw, _flash_key()),
        used=_int(raw, "used"),
        max=_int(raw, "max"),
        window_s=_int(raw, "window_s"),
        flashes=_int(raw, "flashes"),
        complete=_bool(raw, "complete"),
        reason=_str(raw, "reason"),
    )


def _make_calframe(raw: JsonDict) -> Record:
    return CalFrame(
        raw,
        cal=_int(raw, "cal"),
        frame=_int(raw, "frame"),
        of=_int(raw, "of"),
        camera_us=_int(raw, "camera_us"),
        shutter_a=_dict(raw, "shutter_a"),
        shutter_b=_dict(raw, "shutter_b"),
        flash_us=_int_list(raw, "flash_us"),
        flash_error=_str(raw, "flash_error"),
        flash=_dict(raw, _flash_key()),
        camera_sync=_str(raw, "camera_sync"),
        flags=_dict(raw, "flags") or {},
        bank_mv=_int(raw, "bank_mv"),
        bank_t_us=_int(raw, "bank_t_us"),
    )


def _make_shot(raw: JsonDict) -> Record:
    ffu = raw.get("frame_flash_us")
    frame_flash: list[list[int]] = []
    if isinstance(ffu, list):
        frame_flash = [
            [v for v in item if isinstance(v, int) and not isinstance(v, bool)]
            for item in ffu
            if isinstance(item, list)
        ]
    return Shot(
        raw,
        id=_int(raw, "id"),
        trigger=_str(raw, "trigger"),
        trigger_us=_int(raw, "trigger_us"),
        radar_us=_int(raw, "radar_us"),
        mic_us=_int(raw, "mic_us"),
        camera_us=_int(raw, "camera_us"),
        flash_us=_int_list(raw, "flash_us"),
        flash_error=_str(raw, "flash_error"),
        flags=_dict(raw, "flags") or {},
        radar=_dict(raw, "radar") or {},
        settings=_dict(raw, "settings"),
        camera_trigger_us=_int_list(raw, "camera_trigger_us"),
        frame_flash_us=frame_flash,
        gate="open" if _str(raw, "gate") == "open" else None,
        mic_blank_us=_int(raw, "mic_blank_us"),
        mic_blanked=_int(raw, "mic_blanked"),
        club_flash_us=_int_list(raw, "club_flash_us"),
        club_flash_error=_str(raw, "club_flash_error"),
        ball_start=_str(raw, "ball_start"),
        club_speed_mps=_num(raw, "club_speed_mps"),
        impact_pred_us=_int(raw, "impact_pred_us"),
        club_pass_us=_int(raw, "club_pass_us"),
        mic_early_ignored=_int(raw, "mic_early_ignored"),
        club_fast=raw.get("club_fast") is True,
    )


def _make_radar(raw: JsonDict) -> Record:
    return Radar(raw, id=_int(raw, "id"), **_radar_fields(raw))


def _make_dump_radar(raw: JsonDict) -> Record:
    return DumpRadar(raw, dump=_int(raw, "dump"), **_radar_fields(raw))


def _make_shot_det(raw: JsonDict) -> Record:
    return ShotDet(
        raw,
        id=_int(raw, "id"),
        seq=_int(raw, "seq"),
        of=_int(raw, "of"),
        first_us=_int(raw, "first_us"),
        v=_num_list(raw, "v"),
    )


def _make_shot_end(raw: JsonDict) -> Record:
    return ShotEnd(
        raw, id=_int(raw, "id"), chunks=_int(raw, "chunks"), det_chunks=_int(raw, "det_chunks")
    )


def _make_fault(raw: JsonDict) -> Record:
    return Fault(raw, text=_str(raw, "text") or "")


def _make_ack(raw: JsonDict) -> Record:
    req = _int(raw, "req")
    if req is None:
        # An ack without a request number cannot be matched. Keep it as an unknown record.
        return UnknownRecord(raw)
    return Ack(
        raw,
        req=req,
        cmd=_str(raw, "cmd"),
        ok=_bool(raw, "ok") is True,
        text=_str(raw, "text") or "",
        now_us=_int(raw, "now_us"),
        settings=_dict(raw, "settings"),
        ranges=_dict(raw, "ranges"),
    )


def _make_dump(raw: JsonDict) -> Record:
    ignored = raw.get("ignored")
    return Dump(
        raw,
        dump=_int(raw, "dump"),
        req=_int(raw, "req"),
        cmd_us=_int(raw, "cmd_us"),
        from_us=_int(raw, "from_us"),
        to_us=_int(raw, "to_us"),
        state=_str(raw, "state"),
        radar=_dict(raw, "radar") or {},
        det=_dict(raw, "det") or {},
        mic_us=_int_list(raw, "mic_us"),
        mic_blank_us=_int_list(raw, "mic_blank_us"),
        ignored=[x for x in ignored if isinstance(x, dict)] if isinstance(ignored, list) else [],
        shots=_int_list(raw, "shots"),
        settings=_dict(raw, "settings"),
    )


def _make_dump_gated(raw: JsonDict) -> Record:
    return DumpGated(raw, gated=_gated(raw.get("gated")))


def _gated(value: Any) -> list[tuple[int, str]]:
    """The ``gated`` list of a version 3 ``dump_gated``: ``[time_us, source]`` pairs."""
    if not isinstance(value, list):
        return []
    out: list[tuple[int, str]] = []
    for item in value:
        if (
            isinstance(item, list)
            and len(item) == 2
            and isinstance(item[0], int)
            and not isinstance(item[0], bool)
            and isinstance(item[1], str)
        ):
            out.append((item[0], item[1]))
    return out


def _make_dump_det(raw: JsonDict) -> Record:
    return DumpDet(
        raw,
        dump=_int(raw, "dump"),
        seq=_int(raw, "seq"),
        of=_int(raw, "of"),
        first_us=_int(raw, "first_us"),
        v=_num_list(raw, "v"),
    )


def _make_dump_end(raw: JsonDict) -> Record:
    return DumpEnd(
        raw,
        dump=_int(raw, "dump"),
        complete=_bool(raw, "complete"),
        reason=_str(raw, "reason"),
        radar_chunks=_int(raw, "radar_chunks"),
        det_chunks=_int(raw, "det_chunks"),
        send_ms=_int(raw, "send_ms"),
    )


_MAKERS = {
    "hello": _make_hello,
    "state": _make_state,
    "shot": _make_shot,
    "radar": _make_radar,
    "shot_det": _make_shot_det,
    "shot_end": _make_shot_end,
    "fault": _make_fault,
    "ack": _make_ack,
    "dump": _make_dump,
    "dump_radar": _make_dump_radar,
    "dump_det": _make_dump_det,
    "dump_end": _make_dump_end,
    "watch": _make_watch,
    "cal": _make_cal,
    "calframe": _make_calframe,
    "dump_gated": _make_dump_gated,
}


def record_from_dict(raw: JsonDict) -> Record:
    """Make the typed record for a JSON object. Unknown types give ``UnknownRecord``."""
    maker = _MAKERS.get(raw.get("t")) if isinstance(raw.get("t"), str) else None
    if maker is None:
        return UnknownRecord(raw)
    return maker(raw)


def parse_line(line: str) -> LineItem:
    """Parse one line (without the line end). Never raises."""
    if not line.startswith("@"):
        return ConsoleText(line)
    try:
        raw = json.loads(line[1:])
    except (ValueError, RecursionError) as exc:
        return ParseError(line, f"not correct JSON: {exc}")
    if not isinstance(raw, dict):
        return ParseError(line, "the JSON value is not an object")
    try:
        return record_from_dict(raw)
    except Exception as exc:  # noqa: BLE001 - a reader must never stop on one bad line
        return ParseError(line, f"record error: {exc}")


# ---------------------------------------------------------------------------
# Radar data


def decode_s24le_b64(text: str) -> np.ndarray:
    """Decode ``s24le_b64`` (base64 of signed 24-bit little-endian numbers) to int32."""
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"bad base64: {exc}") from exc
    if len(data) % 3:
        raise ValueError(f"{len(data)} bytes is not a multiple of 3")
    raw = np.frombuffer(data, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
    value = raw[:, 0] | (raw[:, 1] << 8) | (raw[:, 2] << 16)
    return np.where(value >= 1 << 23, value - (1 << 24), value).astype(np.int32)


def encode_s24le_b64(values: np.ndarray) -> str:
    """Encode int values (-8388608 to 8388607) as ``s24le_b64``. The simulator uses it."""
    v = np.asarray(values)
    if v.size and (v.min() < S24_MIN or v.max() > S24_MAX):
        raise ValueError("value out of the 24-bit range")
    b = v.astype("<i4").view(np.uint8).reshape(-1, 4)[:, :3]
    return base64.b64encode(b.tobytes()).decode("ascii")


# ---------------------------------------------------------------------------
# Requests (section 7.1)

_REQUEST_RE = re.compile(r"^@(\d{1,6}) (\S.*)$")


def format_request(number: int, command: str) -> str:
    """The request line ``@<number> <command>``, without the line end."""
    if not REQUEST_MIN <= number <= REQUEST_MAX:
        raise ValueError(f"request number {number} is not 1 to {REQUEST_MAX}")
    command = command.strip()
    if not command:
        raise ValueError("empty command")
    if any(c in command for c in "\r\n"):
        raise ValueError("a command must be one line")
    line = f"@{number} {command}"
    if len(line) > MAX_REQUEST_LINE:
        raise ValueError(f"the request line has {len(line)} characters, max {MAX_REQUEST_LINE}")
    return line


def parse_request(line: str) -> tuple[int, str] | None:
    """The number and the command of a request line, or None. The simulator uses it."""
    m = _REQUEST_RE.match(line)
    if not m:
        return None
    number = int(m.group(1))
    if not REQUEST_MIN <= number <= REQUEST_MAX:
        return None
    return number, m.group(2).strip()


def dumps_record(raw: JsonDict) -> str:
    """A record line as the firmware writes it: ``@`` and compact JSON."""
    return "@" + json.dumps(raw, separators=(",", ":"))
