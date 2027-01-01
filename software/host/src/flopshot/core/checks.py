"""The automatic checks of each shot (first check set).

Specification: capture-app-design.md section 13 (the checks) and shot-record-format.md
section 5.6 (the ``checks`` object of ``shot.json``). The field names of the controller
record are from controller-link.md sections 4.3 and 7.7.

``run_checks`` is a pure function: no I/O, no threads, no clock. It never raises for missing
or damaged input data: a check without its data fails with a text that says why. A controller
record that is not a mapping is treated as lost.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypedDict, TypeGuard

import numpy as np

from flopshot.acoustics import SPEED_OF_SOUND_M_S
from flopshot.core.ballfind import BALL_MAX_POSITIONS, decode_image, distinct_positions, find_balls
from flopshot.storage.fields import FLASH_KEY

CHECKS_VERSION = 1
#: The version of the check set for a shot with a stream window (issue #512): ``frame_a`` and
#: ``frame_b`` examine the frames with a flash. The other shots keep version 1: no change.
CHECKS_VERSION_STREAM = 2

FrameStatus = Literal["ok", "missing", "error"]
RadarStatus = Literal["ok", "incomplete", "none"]
Camera = Literal["a", "b"]

# Name and "required for pass", in the sequence of the table in section 13.
CHECKS: tuple[tuple[str, bool], ...] = (
    ("frame_a", True),
    ("frame_b", True),
    ("flash_count", True),
    ("flashes_in_exposure", True),
    ("radar_data", True),
    ("trigger_source", False),
    ("ball_seen_a", False),
    ("ball_seen_b", False),
    ("impact_time", False),
    ("detection_before_impact", False),
)
REQUIRED: dict[str, bool] = dict(CHECKS)

# The checks that make a "real shot" for the automatic arm extension (design section 9).
REAL_SHOT_CHECKS = ("frame_a", "frame_b", "ball_seen_a", "ball_seen_b")

RECORD_LOST = "The controller record is lost."

CheckResult = TypedDict(
    "CheckResult",
    {"name": str, "pass": bool, "required": bool, "value": int | float | str | None, "text": str},
)


class Checks(TypedDict):
    """The ``checks`` object of ``shot.json``."""

    version: int
    verdict: Literal["pass", "fail"]
    results: list[CheckResult]


@dataclass(frozen=True, slots=True)
class FrameInput:
    """One frame of one camera, for one camera trigger.

    ``image``: a 2-D uint8 array (grey), or the encoded bytes as the camera sent them (JPEG).
    The bytes are decoded for the ball check only.
    """

    status: FrameStatus
    image: np.ndarray | bytes | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class ChecksInput:
    """All data that the checks use, for one shot record.

    controller_record: the ``shot`` record of the controller as parsed JSON, or ``None`` if the
        ``shot`` line was lost (design section 7.2).
    frames_a, frames_b: one entry for each camera trigger, in the sequence of the triggers
        (stream mode: see ``stream_a``).
    radar_status: ``radar.status`` of ``shot.json``.
    radar_missing: ``radar.missing`` (samples). ``None``: taken from the controller record.
    mic_distance_m: distance from the ball to the microphone, for the sound delay (speed of sound
        SPEED_OF_SOUND_M_S).
    mic_distance_default: the distance is the default of the app, not that of a session
        calibration. The text of ``detection_before_impact`` then tells it.
    radar_chunks_expected, radar_chunks_received: ``radar.chunks_expected`` and
        ``radar.chunks_received``, for the value and text of ``radar_data``. Optional.
    stream_a, stream_b: ``None``: one frame for each camera trigger. A text: the camera was in
        stream mode; the text is the problem of its frames, or "" if there is none. ``frames_a``
        and ``frames_b`` then have only the frames that can show the ball.
    """

    controller_record: Mapping[str, Any] | None
    frames_a: Sequence[FrameInput]
    frames_b: Sequence[FrameInput]
    radar_status: RadarStatus | str
    radar_missing: int | None
    mic_distance_m: float
    radar_chunks_expected: int | None = None
    radar_chunks_received: int | None = None
    stream_a: str | None = None
    stream_b: str | None = None
    mic_distance_default: bool = False

    def __post_init__(self) -> None:
        d = self.mic_distance_m
        if isinstance(d, bool) or not isinstance(d, (int, float)) or not math.isfinite(d) or d < 0:
            raise ValueError("mic_distance_m must be a finite number of metres, 0 or more")


# --- helpers -----------------------------------------------------------------------------------


def _result(name: str, ok: bool, value: int | float | str | None, text: str) -> CheckResult:
    return {"name": name, "pass": ok, "required": REQUIRED[name], "value": value, "text": text}


def _is_int(v: object) -> TypeGuard[int]:
    return isinstance(v, int) and not isinstance(v, bool)


def _int_or_none(v: object) -> int | None:
    return v if _is_int(v) else None


def _mapping(v: object) -> Mapping[str, Any]:
    return v if isinstance(v, Mapping) else {}


def _record(inp: ChecksInput) -> Mapping[str, Any] | None:
    """The controller record, or ``None`` if it is lost or is not a mapping (damaged)."""
    record = inp.controller_record
    return record if isinstance(record, Mapping) else None


def _camera_triggers(record: Mapping[str, Any] | None) -> int | None:
    """Number of camera triggers of the shot, from the controller record. ``None`` if unknown."""
    if record is None:
        return None
    triggers = record.get("camera_trigger_us")
    if isinstance(triggers, list) and triggers:
        return len(triggers)
    if _is_int(record.get("camera_us")):
        return 1  # protocol version 1: one camera trigger
    return None


# --- checks ------------------------------------------------------------------------------------


def check_frame(
    camera: Camera,
    frames: Sequence[FrameInput],
    triggers: int | None,
    stream: str | None = None,
) -> CheckResult:
    """``stream``: the problem of a stream window ("": none), see ``ChecksInput``."""
    name, cam = f"frame_{camera}", camera.upper()
    if stream is not None:
        if stream:
            return _result(name, False, None, f"Camera {cam}: {stream}.")
        return _result(name, True, None, f"Camera {cam} gave the frames of the shot.")
    if not frames:
        return _result(name, False, None, f"No frame from camera {cam}.")
    problems: list[str] = []
    for k, f in enumerate(frames):
        if f.status == "missing":
            problems.append(f"frame {k} missing (no frame in the time limit)")
        elif f.status == "error":
            problems.append(f"frame {k} error: {f.error or 'no reason given'}")
        elif f.status != "ok":
            problems.append(f"frame {k} has the unknown status {f.status!r}")
    if triggers is not None and len(frames) != triggers:
        problems.append(f"{len(frames)} frame entries for {triggers} camera triggers")
    if problems:
        return _result(name, False, None, f"Camera {cam}: " + "; ".join(problems) + ".")
    if len(frames) == 1:
        return _result(name, True, None, f"Camera {cam} gave a frame.")
    return _result(name, True, None, f"Camera {cam} gave {len(frames)} frames.")


def check_flash_count(record: Mapping[str, Any] | None) -> CheckResult:
    name = "flash_count"
    if record is None:
        return _result(name, False, None, RECORD_LOST)
    count = _mapping(record.get(FLASH_KEY)).get("count")
    flash_us = record.get("flash_us")
    if not _is_int(count) or not isinstance(flash_us, list):
        return _result(name, False, None, "The controller record has no flash data.")
    # Each camera trigger gets flash.count flashes (controller-link.md section 7.7).
    expected = count * (_camera_triggers(record) or 1)
    n = len(flash_us)
    error = record.get("flash_error")
    text = f"{n} {'flash' if n == 1 else 'flashes'} of {expected}."
    if error is not None:
        return _result(name, False, n, f"{text} Firmware: {error}")
    return _result(name, n == expected, n, text)


def exposure_not_examined(record: Mapping[str, Any] | None) -> bool:
    """Protocol 8 (controller link 13.3): the flag ``flashes_in_exposure`` is null with
    ``camera_sync`` ``delay``: the cameras in the stream mode expose without the controller, so it
    has no answer. The check then passes, but nothing examined the exposure."""
    flags = (record or {}).get("flags")
    return (
        isinstance(flags, Mapping)
        and flags.get("flashes_in_exposure", False) is None
        and (record or {}).get("camera_sync") == "delay"
    )


def check_flashes_in_exposure(record: Mapping[str, Any] | None) -> CheckResult:
    name = "flashes_in_exposure"
    if record is None:
        return _result(name, False, None, RECORD_LOST)
    flags = _mapping(record.get("flags"))
    flag = flags.get("flashes_in_exposure")
    if flag is True:
        return _result(name, True, None, "All flashes were in the exposure of the two cameras.")
    if exposure_not_examined(record):  # the images show if the flashes are there
        text = "Not examined: with camera_sync delay the controller does not know the exposures."
        return _result(name, True, None, text)
    if flag is not False:
        return _result(name, False, None, "The controller record has no flashes_in_exposure flag.")
    reasons: list[str] = []
    if isinstance(record.get("flash_us"), list) and not record["flash_us"]:
        reasons.append("the firmware gave no flash")
    if flags.get("shutter_timeout") is True:
        reasons.append("the shutters did not open in time")
    for cam in ("a", "b"):
        if flags.get(f"shutter_{cam}_seen") is False:
            reasons.append(f"the shutter of camera {cam.upper()} was not seen")
    text = "Not all flashes were in the exposure of the two cameras."
    if reasons:
        text += " Reason: " + "; ".join(reasons) + "."
    return _result(name, False, None, text)


def check_radar_data(inp: ChecksInput) -> CheckResult:
    name = "radar_data"
    expected, received = inp.radar_chunks_expected, inp.radar_chunks_received
    value = received
    counts = None
    if expected is not None and received is not None:
        counts = f"{received} of {expected} radar records."
    missing = inp.radar_missing
    record = _record(inp)
    if missing is None and record is not None:
        missing = _int_or_none(_mapping(record.get("radar")).get("missing"))
    status = inp.radar_status
    if status == "none":
        return _result(name, False, value, "The controller sent no radar data.")
    if status == "incomplete":
        text = counts or "Some radar records are lost."
        if counts and received == expected:
            text = f"{counts} Some radar data is lost."
        return _result(name, False, value, text)
    if status != "ok":
        return _result(name, False, value, f"Unknown radar status {status!r}.")
    if counts and received != expected:
        return _result(name, False, value, counts)
    if missing is None:
        return _result(name, False, value, "The number of missing radar samples is not known.")
    if missing != 0:
        return _result(name, False, value, f"The controller lost {missing} radar samples.")
    return _result(name, True, value, counts or "All radar records arrived.")


TRIGGER_TEXT = {
    "radar": "The radar started the shot.",
    "mic": "The microphone started the shot.",
    "manual": "A manual trigger started the shot.",
}


def check_trigger_source(record: Mapping[str, Any] | None) -> CheckResult:
    """Gives the source. It does not fail (design section 13)."""
    name = "trigger_source"
    trigger = None if record is None else record.get("trigger")
    if not isinstance(trigger, str):
        return _result(name, True, None, "The trigger source is not known.")
    return _result(name, True, trigger, TRIGGER_TEXT.get(trigger, f"Trigger source: {trigger}."))


def check_ball_seen(
    camera: Camera, frames: Sequence[FrameInput], stream: bool = False
) -> CheckResult:
    """Pass if one frame of the camera shows at least 2 bright round objects at different
    positions (and not more than BALL_MAX_POSITIONS). ``stream``: the frames of a stream
    window have one or two flashes each, so the positions of all of them count together."""
    name, cam = f"ball_seen_{camera}", camera.upper()
    with_image = [(k, f.image) for k, f in enumerate(frames) if f.status == "ok"]
    if not with_image and stream:
        return _result(name, False, None, f"No frame with a ball flash from camera {cam}.")
    if not with_image:
        return _result(name, False, None, f"No frame from camera {cam}.")
    with_image = [(k, img) for k, img in with_image if img is not None]
    if not with_image:
        return _result(name, False, None, f"No image data from camera {cam}.")
    counts: list[tuple[int, int]] = []  # (frame, positions)
    places: list[tuple[float, float]] = []  # the positions in all the frames
    reasons: list[str] = []  # why a frame could not be decoded, if known
    for k, raw in with_image:
        if isinstance(raw, np.ndarray) and raw.dtype != np.uint8:
            reasons.append(f"unsupported image format ({raw.dtype})")
            continue
        try:
            img = decode_image(raw)
            if img is None or img.size == 0:
                continue
            found = find_balls(img)
            counts.append((k, found.count))
            places += found.positions
        except Exception:  # damaged image data must not stop the checks
            continue
    if not counts:
        text = f"The image of camera {cam} could not be decoded"
        if reasons:
            text += f": {reasons[0]}"
        return _result(name, False, None, text + ".")

    def where(k: int) -> str:
        return f" (frame {k})" if len(frames) > 1 else ""

    good = [(k, n) for k, n in counts if 2 <= n <= BALL_MAX_POSITIONS]
    if good:
        k, n = max(good, key=lambda kn: kn[1])
        return _result(name, True, n, f"{n} bright objects in camera {cam}{where(k)}.")
    if stream and all(n <= BALL_MAX_POSITIONS for _, n in counts):
        n = len(distinct_positions(places))
        if 2 <= n <= BALL_MAX_POSITIONS:
            text = f"{n} bright objects in the {len(counts)} frames of camera {cam}."
            return _result(name, True, n, text)
    k, n = max(counts, key=lambda kn: kn[1])
    if n > BALL_MAX_POSITIONS:
        # The search stops after BALL_MAX_POSITIONS + 1: the true number is not known.
        text = (
            f"More than {BALL_MAX_POSITIONS} bright round objects in camera {cam}{where(k)}: "
            "this is not the ball."
        )
        return _result(name, False, None, text)
    if n == 1:
        text = f"1 bright object in camera {cam}{where(k)}: one position only (no moving ball)."
    else:
        text = f"No bright round object in camera {cam}."
    return _result(name, False, n, text)


def check_impact_time(record: Mapping[str, Any] | None) -> CheckResult:
    name = "impact_time"
    if record is None:
        return _result(name, False, None, f"{RECORD_LOST} The impact time is not known.")
    seen = _mapping(record.get("flags")).get("mic_seen")
    # Controller link 9 (protocol 4): a flash blanked a microphone edge before the time.
    blanked = ""
    if _is_int(record.get("mic_blank_us")):
        n = _int_or_none(record.get("mic_blanked"))
        count = f" ({n} edges)" if n is not None else ""
        blanked = f" The flash blanking ignored an earlier edge{count}: the time is possibly late."
    if seen is True:
        return _result(
            name,
            True,
            _int_or_none(record.get("mic_us")),
            "The microphone heard the impact." + blanked,
        )
    if seen is False:
        if blanked:
            blanked = " The flash blanking ignored the edges of the microphone: the impact sound "
            blanked += "possibly came during a flash."
        return _result(name, False, None, "No microphone time." + blanked)
    return _result(name, False, None, "The controller record has no mic_seen flag.")


def check_detection_before_impact(
    record: Mapping[str, Any] | None, mic_distance_m: float, *, default: bool = False
) -> CheckResult:
    """Value: the time from the radar detection to the impact, in microseconds (positive: the
    detection is before the impact). The impact is ``mic_us`` minus the sound delay.
    ``default``: the distance is not a measured one; the text tells it."""
    name = "detection_before_impact"
    if record is None:
        return _result(name, False, None, f"{RECORD_LOST} The times are not known.")
    trigger = record.get("trigger")
    if trigger != "radar":
        return _result(name, False, None, f"The radar did not start the shot (trigger: {trigger}).")
    radar_us, mic_us = record.get("radar_us"), record.get("mic_us")
    if not _is_int(radar_us):
        return _result(name, False, None, "The controller record has no radar time.")
    if not _is_int(mic_us):
        return _result(name, False, None, "No microphone time: the impact time is not known.")
    delay_us = mic_distance_m / SPEED_OF_SOUND_M_S * 1_000_000
    lead_us = round(mic_us - delay_us - radar_us)
    note = (
        f" The distance to the microphone is the default ({mic_distance_m:g} m), not measured."
        if default
        else ""
    )
    if lead_us > 0:
        text = f"The radar detected the shot {lead_us / 1000:.1f} ms before the impact.{note}"
        return _result(name, True, lead_us, text)
    if lead_us == 0:
        return _result(name, False, 0, f"The radar detected the shot at the impact time.{note}")
    text = f"The radar detected the shot {-lead_us / 1000:.1f} ms after the impact.{note}"
    return _result(name, False, lead_us, text)


# --- the check set -----------------------------------------------------------------------------


def run_checks(inp: ChecksInput) -> Checks:
    """All checks of section 13, in the sequence of the table, and the verdict.

    Never raises: a check that raises an unexpected exception fails with a text that names it.
    """
    record = _record(inp)
    triggers = _camera_triggers(record)
    makers: tuple[Callable[[], CheckResult], ...] = (
        lambda: check_frame("a", inp.frames_a, triggers, inp.stream_a),
        lambda: check_frame("b", inp.frames_b, triggers, inp.stream_b),
        lambda: check_flash_count(record),
        lambda: check_flashes_in_exposure(record),
        lambda: check_radar_data(inp),
        lambda: check_trigger_source(record),
        lambda: check_ball_seen("a", inp.frames_a, inp.stream_a is not None),
        lambda: check_ball_seen("b", inp.frames_b, inp.stream_b is not None),
        lambda: check_impact_time(record),
        lambda: check_detection_before_impact(
            record, inp.mic_distance_m, default=inp.mic_distance_default
        ),
    )
    results = [_safe(name, make) for (name, _), make in zip(CHECKS, makers, strict=True)]
    stream = inp.stream_a is not None or inp.stream_b is not None
    version = CHECKS_VERSION_STREAM if stream else CHECKS_VERSION
    return {"version": version, "verdict": verdict(results), "results": results}


def _safe(name: str, make: Callable[[], CheckResult]) -> CheckResult:
    """Run one check. An unexpected exception is a fail of that check, not of run_checks."""
    try:
        result = make()
    except Exception as e:  # the checks must never stop the record
        return _result(name, False, None, f"The check could not be done ({type(e).__name__}).")
    if result["name"] != name:  # a programming error: the table and the makers disagree
        return _result(name, False, None, "The check could not be done (wrong check name).")
    return result


def verdict(results: Sequence[Mapping[str, Any]]) -> Literal["pass", "fail"]:
    """``"pass"`` if all required checks pass (shot-record-format.md section 5.6).

    A required check of CHECKS that is not in ``results`` is a fail.
    """
    required = {n for n, req in CHECKS if req}
    rows = [r for r in results if isinstance(r, Mapping)]
    names = [r.get("name") if isinstance(r.get("name"), str) else None for r in rows]
    must_pass = [
        r for r, n in zip(rows, names, strict=True) if r.get("required") is True or n in required
    ]
    ok = all(r.get("pass") is True for r in must_pass)
    return "pass" if ok and required <= set(names) else "fail"


def is_real_shot(checks: Mapping[str, Any]) -> bool:
    """True if frame_a, frame_b, ball_seen_a and ball_seen_b all pass (design section 9).

    The app sends the automatic arm extension only for a real shot. A missing check is a fail.
    """
    results = checks.get("results")
    if not isinstance(results, list):
        return False
    passed = {r.get("name"): r.get("pass") is True for r in results if isinstance(r, Mapping)}
    return all(passed.get(n, False) for n in REAL_SHOT_CHECKS)
