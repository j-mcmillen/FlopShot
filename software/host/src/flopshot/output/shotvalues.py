"""The rule of the values: what the OpenGolfSim output sends for each value status of an
analysis result (shot record format, section 12.9; docs/opengolfsim-output.md, section 4).

One rule code serves the live output of the app (``OpenGolfSimBridge``, with the options of
``OpenGolfSimConfig``) and the command ``flopshot-opengolfsim-send`` (with its own options,
strict by default). ``decide_shot`` gives a ``ShotDecision``: the values to send with the notes
of what it replaced, or the reason why the shot is not sent. Each replacement gives a note that
the user sees, except one: a spin axis ``"none"`` sent as 0 gives a debug note only (the debug
log), because 0 is the rule of the spin model (step 6).

This module uses only the standard library and ``flopshot.output.opengolfsim``.

The rule (each step refuses the shot or goes to the next one):

1. The file is a ``flopshot-analysis`` result of ``format_version`` 1 with a known origin
   (the live output: ``"live"`` only).
2. ``result`` is ``"ok"``, or ``"partial"`` when estimated values are allowed. ``"failed"`` is
   never sent. A result without a camera calibration (``no_camera_calibration``) is never sent
   (owner decision of 31 December 2026, issue #627): no option changes this. Such a result with
   values comes from an analysis before 0.19.0.
3. Ball speed and VLA: ``"measured"``, or ``"estimated"`` when estimated values are allowed.
4. HLA: ``"measured"``, or ``"estimated"`` when allowed. ``"none"``: ``HLA_IF_NONE_ZERO`` sends
   0 with the note ``NOTE_HLA_ZERO``; ``HLA_IF_NONE_REFUSE`` refuses.
5. Spin rate: ``"measured"``. ``"estimated"`` when allowed; the spin of the spin model
   (method ``"model"``) is accepted in both positions of the switch: until Vision 8 it is the
   only spin there is, and the note names it "model". The spin measured from a marked ball
   (method ``"pattern"``, Vision 8) with the status ``"estimated"`` gets the same treatment
   (owner decision of 18 December 2026, issue #308): it is sent in both positions of the
   switch, with the note ``NOTE_SPIN_PATTERN``. An estimated spin rate of another method is
   sent only when estimated values are allowed. This exception trusts the ``method`` field of
   the file: the rule does not examine where the spin rate came from. ``"none"``: the spin
   policy (``SPIN_IF_NONE_REFUSE``, ``SPIN_IF_NONE_DEFAULT``, ``SPIN_IF_NONE_ZERO``).
   After a bounce on the mat (the flag ``ball_bounced``, issue #627) steps 5 and 6 do not apply:
   the spin rate and the spin axis are always sent as 0 with the note ``NOTE_SPIN_BOUNCE``, for
   each spin policy and also if the result has a spin (owner decision of 31 December 2026).
6. Spin axis: ``"measured"`` or ``"estimated"``. An ``"estimated"`` spin axis is sent in both
   positions of the ``allow_estimated`` switch (the switch does not apply to the spin axis).
   ``"none"`` is sent as 0 (pure back spin, the rule of the spin model, section 12.5). The note
   of that is a debug note only.
7. Each value with a status other than ``"none"`` is a finite number (not negative for the
   ball speed and the spin rate).
8. The values convert to the units of OpenGolfSim, and each value is in its plausible range
   (the constants below).
"""

from __future__ import annotations

import math
import numbers
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from flopshot.output.opengolfsim import OpenGolfSimShot

MPS_PER_MPH = 0.44704
FORMAT_ANALYSIS = "flopshot-analysis"
ORIGIN_LIVE = "live"

STATUS_MEASURED = "measured"
STATUS_ESTIMATED = "estimated"
STATUS_NONE = "none"
METHOD_MODEL = "model"
"""The method of the spin of the spin model (``flopshot.analysis.spinmodel``)."""
METHOD_PATTERN = "pattern"
"""The method of the spin measured from a marked ball (``flopshot.analysis.spin``, Vision 8)."""

# ---------------------------------------------------------------- plausible ranges
# A value out of its range is not sent; the reason names the value (owner decision, review of
# pull request #171).

MAX_BALL_SPEED_MPS = 100.0
"""Ball speed: more than 0 and at most 100 m/s (224 mph): more than any golf shot."""
MIN_VLA_DEG = -10.0
MAX_VLA_DEG = 60.0
"""VLA: -10 to 60 degrees. The OpenGolfSim help pages give 0 to 45 degrees (vision-frames.md,
section 10.1); a live test accepted 50 degrees. The range keeps a margin on both sides."""
MAX_ABS_HLA_DEG = 45.0
"""HLA: -45 to 45 degrees, the range of the OpenGolfSim help pages (vision-frames.md, 10.1)."""
MAX_ABS_SPIN_AXIS_DEG = 45.0
"""Spin axis: -45 to 45 degrees, the range of the OpenGolfSim help pages (vision-frames.md,
10.1)."""
MAX_SPIN_RPM = 15_000.0
"""Spin rate: 0 to 15000 rpm: more than the spin of a full swing with a wedge (about 10000 rpm).
Also the largest ``--spin-if-none`` of ``flopshot-opengolfsim-send``."""

# ---------------------------------------------------------------- policies

HLA_IF_NONE_ZERO = "zero"
"""An HLA with the status ``none`` is sent as 0, with the note ``NOTE_HLA_ZERO``."""
HLA_IF_NONE_REFUSE = "refuse"
"""An HLA with the status ``none`` refuses the shot."""
HLA_IF_NONE_POLICIES = (HLA_IF_NONE_ZERO, HLA_IF_NONE_REFUSE)

SPIN_IF_NONE_REFUSE = "refuse"
"""A spin rate with the status ``none`` refuses the shot (``REASON_NO_SPIN_LIVE``)."""
SPIN_IF_NONE_DEFAULT = "default"
"""A spin rate with the status ``none`` is sent as the given default spin rate."""
SPIN_IF_NONE_ZERO = "zero"
"""A spin rate with the status ``none`` is sent as 0."""
SPIN_IF_NONE_POLICIES = (SPIN_IF_NONE_REFUSE, SPIN_IF_NONE_DEFAULT, SPIN_IF_NONE_ZERO)

DEFAULT_SPIN_IF_NONE = SPIN_IF_NONE_REFUSE
"""The spin policy of the live output. The decision of the owner is open (review of #171):
change this one constant to change the default."""
DEFAULT_SPIN_RPM = 3000.0
"""The spin rate of ``SPIN_IF_NONE_DEFAULT`` when the configuration gives none: a guess near
the spin of a driver (about 2700 rpm). Not measured."""

NOTE_HLA_ZERO = "direction not measured: sent as 0"
NOTE_SPIN_MODEL = "spin rate from the spin model (model, estimated)"
NOTE_SPIN_PATTERN = "spin rate measured from the marked ball (pattern, estimated)"
NOTE_SPIN_ZERO = "no spin rate: sent as 0"
FLAG_BOUNCED = "ball_bounced"
NOTE_BOUNCE = "the ball bounced on the mat: the values after the bounce"
NOTE_SPIN_BOUNCE = "after a bounce the spin is always sent as 0"
FLAG_NO_CAMERA_CALIBRATION = "no_camera_calibration"
REASON_NO_CAMERA_CALIBRATION = (
    "the result has no camera calibration: calibrate the cameras for the next shots"
)
NOTE_AXIS_ZERO = "spin axis not measured: sent as 0 (pure back spin)"
REASON_NO_SPIN_LIVE = "no spin: select a club"

# ---------------------------------------------------------------- refusal kinds

REFUSE_FORMAT = "format"
REFUSE_ORIGIN = "origin"
REFUSE_FAILED = "failed"
REFUSE_RESULT = "result"
REFUSE_NO_CALIBRATION = "no camera calibration"
"""The result has no camera calibration (``no_camera_calibration``): no option sends it."""
REFUSE_NO_SHOT = "no shot data"
REFUSE_STATUS = "status"
"""A value has a status that the options do not send (``ShotDecision.key``, ``.status``)."""
REFUSE_HLA_NONE = "hla none"
REFUSE_SPIN_NONE = "spin none"
REFUSE_INVALID = "invalid"
REFUSE_PARTIAL = "partial"
REFUSE_CONVERT = "convert"
REFUSE_RANGE = "range"

#: The shot data keys that are sent: the name for the user, and if it must not be negative.
SENT_KEYS = (
    ("ball_speed_mps", "ball speed", True),
    ("vla_deg", "VLA", False),
    ("hla_deg", "HLA", False),
    ("spin_rate_rpm", "spin rate", True),
    ("spin_axis_deg", "spin axis", False),
)
_NAMES = {key: name for key, name, _ in SENT_KEYS}
#: The shot data keys that come from the ball positions (``ball_flags``).
_BALL_KEYS = ("ball_speed_mps", "vla_deg", "hla_deg")
_SPIN_KEYS = ("spin_rate_rpm", "spin_axis_deg")


def check_real(value: object, name: str, *, non_negative: bool = False) -> float:
    if not isinstance(value, numbers.Real) or isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"{name} must be finite")
    if non_negative and num < 0:
        raise ValueError(f"{name} must not be negative")
    return num


@dataclass(frozen=True, slots=True)
class ShotResult:
    """FlopShot shot metrics in SI/RPM units before simulator conversion.

    ``notes``: what the rule of the values replaced (for example ``NOTE_HLA_ZERO``); the bridge
    shows them in its status text and in its message."""

    ball_speed_mps: float
    vla_deg: float
    hla_deg: float = 0.0
    spin_rate_rpm: float = 0.0
    spin_axis_deg: float = 0.0
    club_speed_mps: float | None = None
    record_number: int | None = None
    source: str = "live"
    analysis_file: str | None = None
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        check_real(self.ball_speed_mps, "ball_speed_mps", non_negative=True)
        check_real(self.vla_deg, "vla_deg")
        check_real(self.hla_deg, "hla_deg")
        check_real(self.spin_rate_rpm, "spin_rate_rpm", non_negative=True)
        check_real(self.spin_axis_deg, "spin_axis_deg")
        if self.club_speed_mps is not None:
            check_real(self.club_speed_mps, "club_speed_mps", non_negative=True)

    def to_opengolfsim(self) -> OpenGolfSimShot:
        """Convert SI shot data to OpenGolfSim imperial payload."""
        return OpenGolfSimShot(
            ball_speed_mph=float(self.ball_speed_mps) / MPS_PER_MPH,
            vertical_launch_angle_deg=float(self.vla_deg),
            horizontal_launch_angle_deg=float(self.hla_deg),
            spin_speed_rpm=float(self.spin_rate_rpm),
            spin_axis_deg=float(self.spin_axis_deg),
        )


@dataclass(frozen=True, slots=True)
class ValueRules:
    """The options of the rule of the values (see the module text).

    ``origins``: the origins that are sent (None: each origin). ``any_estimated_spin``: an
    estimated spin rate of each method is sent also when estimated values are not allowed
    (``flopshot-opengolfsim-send``); False: only the spin of the spin model and the spin
    measured from a marked ball (methods ``"model"`` and ``"pattern"``, issue #308). No option
    applies to a result without a camera calibration or to the spin after a bounce on the mat."""

    allow_estimated: bool = True
    origins: tuple[str, ...] | None = (ORIGIN_LIVE,)
    hla_if_none: str = HLA_IF_NONE_ZERO
    spin_if_none: str = DEFAULT_SPIN_IF_NONE
    spin_default_rpm: float = DEFAULT_SPIN_RPM
    any_estimated_spin: bool = False
    check_ranges: bool = True

    def __post_init__(self) -> None:
        if self.hla_if_none not in HLA_IF_NONE_POLICIES:
            raise ValueError(f"hla_if_none must be one of {', '.join(HLA_IF_NONE_POLICIES)}")
        if self.spin_if_none not in SPIN_IF_NONE_POLICIES:
            raise ValueError(f"spin_if_none must be one of {', '.join(SPIN_IF_NONE_POLICIES)}")
        rpm = check_real(self.spin_default_rpm, "spin_default_rpm", non_negative=True)
        if rpm > MAX_SPIN_RPM:
            raise ValueError(f"spin_default_rpm must not be more than {MAX_SPIN_RPM:.0f} rpm")


@dataclass(frozen=True, slots=True)
class ShotDecision:
    """The outcome of the rule of the values for one result.

    ``result``: the values to send, or None. ``notes``: what the rule replaced (also in
    ``result.notes``). ``debug_notes``: replacements that only the debug log tells (the spin
    axis 0). When refused: ``reason`` (a text for the user), ``refusal`` (a ``REFUSE_*``
    kind), and for a value ``key`` and ``status``. ``ball_flags``: the quality flags of a
    result that is not refused (``ball_flags``). The rule of the values does not use them: they
    are for the practice swing rule of the live output (``flopshot.output.integration``)."""

    result: ShotResult | None
    notes: tuple[str, ...] = ()
    debug_notes: tuple[str, ...] = ()
    reason: str | None = None
    refusal: str | None = None
    key: str | None = None
    status: str | None = None
    ball_flags: tuple[str, ...] = ()

    @property
    def sent(self) -> bool:
        return self.result is not None


def _refused(
    refusal: str, reason: str, *, key: str | None = None, status: str | None = None
) -> ShotDecision:
    return ShotDecision(None, reason=reason, refusal=refusal, key=key, status=status)


def _entry(shot: Mapping[str, Any], key: str) -> tuple[Any, str, Any]:
    """``(value, status, method)`` of a shot data key; the status ``"missing"`` if absent."""
    entry = shot.get(key)
    if not isinstance(entry, Mapping):
        return None, "missing", None
    return entry.get("value"), str(entry.get("status")), entry.get("method")


def ball_flags(data: Mapping[str, Any]) -> tuple[str, ...]:
    """The names of the quality flags of an ``analysis.json`` object that apply to the ball
    (``quality.flags``, shot record format, section 12.6), in the order of the file.

    A flag whose ``keys`` name only other values does not count: ``one_camera`` with only
    ``club_speed_mps`` tells about the club points, not about the ball. A flag without a
    usable list ``keys`` counts. Empty without a usable ``quality`` object."""
    quality = data.get("quality")
    flags = quality.get("flags") if isinstance(quality, Mapping) else None
    names: list[str] = []
    for flag in flags if isinstance(flags, list) else ():
        name = flag.get("name") if isinstance(flag, Mapping) else None
        if not isinstance(name, str) or name in names:
            continue
        keys = flag.get("keys")
        if not isinstance(keys, list) or not keys or any(key in keys for key in _BALL_KEYS):
            names.append(name)
    return tuple(names)


def no_camera_calibration(data: Mapping[str, Any]) -> bool:
    """True if the analysis had no camera calibration: the flag ``no_camera_calibration`` with any
    keys, or ``calibration_id`` is ``null`` (shot record format, section 12.3). The second rule is
    for the files of an analysis before the flags (0.4.0)."""
    if "calibration_id" in data and data["calibration_id"] is None:
        return True
    quality = data.get("quality")
    flags = quality.get("flags") if isinstance(quality, Mapping) else None
    return any(
        isinstance(flag, Mapping) and flag.get("name") == FLAG_NO_CAMERA_CALIBRATION
        for flag in (flags if isinstance(flags, list) else ())
    )


def _good_number(raw: Any, *, non_negative: bool) -> bool:
    if not isinstance(raw, numbers.Real) or isinstance(raw, bool):
        return False
    return math.isfinite(float(raw)) and not (non_negative and raw < 0)


def range_problem(result: ShotResult) -> str | None:
    """The reason why a value of ``result`` is out of its plausible range, or None."""
    v = float(result.ball_speed_mps)
    if not 0.0 < v <= MAX_BALL_SPEED_MPS:
        return (
            f"the ball speed {v:g} m/s is out of the plausible range "
            f"(more than 0, at most {MAX_BALL_SPEED_MPS:g} m/s)"
        )
    checks = (
        ("VLA", float(result.vla_deg), MIN_VLA_DEG, MAX_VLA_DEG, "deg"),
        ("HLA", float(result.hla_deg), -MAX_ABS_HLA_DEG, MAX_ABS_HLA_DEG, "deg"),
        ("spin rate", float(result.spin_rate_rpm), 0.0, MAX_SPIN_RPM, "rpm"),
        (
            "spin axis",
            float(result.spin_axis_deg),
            -MAX_ABS_SPIN_AXIS_DEG,
            MAX_ABS_SPIN_AXIS_DEG,
            "deg",
        ),
    )
    for name, value, low, high, unit in checks:
        if not low <= value <= high:
            return (
                f"the {name} {value:g} {unit} is out of the plausible range "
                f"({low:g} to {high:g} {unit})"
            )
    return None


def decide_shot(
    data: Mapping[str, Any],
    rules: ValueRules | None = None,
    *,
    record_number: int | None = None,
    analysis_file: str | None = None,
) -> ShotDecision:
    """The rule of the values (see the module text) for an ``analysis.json`` object."""
    rules = rules or ValueRules()
    if not isinstance(data, Mapping):
        return _refused(REFUSE_FORMAT, "the result is not a JSON object")
    fmt_ver = data.get("format_version")
    if data.get("format") != FORMAT_ANALYSIS or isinstance(fmt_ver, bool) or fmt_ver != 1:
        return _refused(REFUSE_FORMAT, "the file is not a flopshot-analysis result of format 1")
    origin = data.get("origin")
    if rules.origins is not None and origin not in rules.origins:
        if rules.origins == (ORIGIN_LIVE,):
            text = f"the origin is {origin!r}, not 'live' (the live output sends live results)"
        else:
            text = f"the origin {origin!r} is not known (known: {', '.join(rules.origins)})"
        return _refused(REFUSE_ORIGIN, text)
    state = data.get("result")
    if state == "failed":
        return _refused(
            REFUSE_FAILED, f"the result is failed ({data.get('error') or 'no reason given'})"
        )
    if state not in ("ok", "partial"):
        return _refused(REFUSE_RESULT, f"the result is {state!r}, not ok or partial")
    if no_camera_calibration(data):
        return _refused(REFUSE_NO_CALIBRATION, REASON_NO_CAMERA_CALIBRATION)
    shot = data.get("shot")
    if not isinstance(shot, Mapping):
        return _refused(REFUSE_NO_SHOT, "the result has no shot data")

    image_ok = (STATUS_MEASURED, STATUS_ESTIMATED) if rules.allow_estimated else (STATUS_MEASURED,)
    notes: list[str] = []
    debug_notes: list[str] = []

    for key in ("ball_speed_mps", "vla_deg"):
        _, status, _ = _entry(shot, key)
        if status not in image_ok:
            return _refused(REFUSE_STATUS, f"the {_NAMES[key]} is {status}", key=key, status=status)

    _, hla, _ = _entry(shot, "hla_deg")
    if hla == STATUS_NONE:
        if rules.hla_if_none == HLA_IF_NONE_REFUSE:
            return _refused(REFUSE_HLA_NONE, "the HLA is none", key="hla_deg", status=hla)
        notes.append(NOTE_HLA_ZERO)
    elif hla not in image_ok:
        return _refused(REFUSE_STATUS, f"the HLA is {hla}", key="hla_deg", status=hla)

    bounced = FLAG_BOUNCED in ball_flags(data)
    _, spin, spin_method = _entry(shot, "spin_rate_rpm")
    spin_value: float | None = None
    if bounced:
        notes += [NOTE_BOUNCE, NOTE_SPIN_BOUNCE]
    elif spin == STATUS_NONE:
        if rules.spin_if_none == SPIN_IF_NONE_REFUSE:
            return _refused(
                REFUSE_SPIN_NONE, "the spin rate is none", key="spin_rate_rpm", status=spin
            )
        if rules.spin_if_none == SPIN_IF_NONE_ZERO:
            spin_value = 0.0
            notes.append(NOTE_SPIN_ZERO)
        else:
            spin_value = float(rules.spin_default_rpm)
            # A default of 0 (``--spin-if-none 0``) is the same replacement as the policy zero.
            notes.append(
                NOTE_SPIN_ZERO
                if spin_value == 0.0
                else f"no spin rate: sent the default {spin_value:.0f} rpm"
            )
    elif spin == STATUS_ESTIMATED:
        model = spin_method == METHOD_MODEL
        # Issue #308: the estimated pattern spin is sent as the model spin.
        pattern = spin_method == METHOD_PATTERN
        if not (rules.allow_estimated or rules.any_estimated_spin or model or pattern):
            return _refused(
                REFUSE_STATUS, "the spin rate is estimated", key="spin_rate_rpm", status=spin
            )
        if model:
            notes.append(NOTE_SPIN_MODEL)
        elif pattern:
            notes.append(NOTE_SPIN_PATTERN)
    elif spin != STATUS_MEASURED:
        return _refused(REFUSE_STATUS, f"the spin rate is {spin}", key="spin_rate_rpm", status=spin)

    _, axis, _ = _entry(shot, "spin_axis_deg")
    if bounced:
        pass  # sent as 0, as the spin rate (``NOTE_SPIN_BOUNCE``)
    elif axis == STATUS_NONE:
        debug_notes.append(NOTE_AXIS_ZERO)
    elif axis not in (STATUS_MEASURED, STATUS_ESTIMATED):
        return _refused(
            REFUSE_STATUS,
            f"the spin axis is {axis} (only none is sent as 0)",
            key="spin_axis_deg",
            status=axis,
        )

    values: dict[str, float] = {}
    for key, name, non_negative in SENT_KEYS:
        raw, status, _ = _entry(shot, key)
        if status == STATUS_NONE or (bounced and key in _SPIN_KEYS):
            continue
        if not _good_number(raw, non_negative=non_negative):
            return _refused(
                REFUSE_INVALID, f"the {name} has no valid value ({raw!r})", key=key, status=status
            )
        values[key] = float(raw)

    if state == "partial" and not rules.allow_estimated:
        return _refused(REFUSE_PARTIAL, "the result is partial")

    club_raw, club_status, _ = _entry(shot, "club_speed_mps")
    club_speed = (
        float(club_raw)
        if club_status in (STATUS_MEASURED, STATUS_ESTIMATED)
        and _good_number(club_raw, non_negative=True)
        else None
    )
    rec_num = record_number
    if rec_num is None:
        raw_rec = data.get("record")
        if isinstance(raw_rec, int) and not isinstance(raw_rec, bool):
            rec_num = raw_rec

    result = ShotResult(
        ball_speed_mps=values["ball_speed_mps"],
        vla_deg=values["vla_deg"],
        hla_deg=values.get("hla_deg", 0.0),
        spin_rate_rpm=values.get("spin_rate_rpm", spin_value or 0.0),
        spin_axis_deg=values.get("spin_axis_deg", 0.0),
        club_speed_mps=club_speed,
        record_number=rec_num,
        source=str(origin or ORIGIN_LIVE),
        analysis_file=analysis_file,
        notes=tuple(notes),
    )
    problem = check_result(result, check_ranges=rules.check_ranges)
    if problem is not None:
        return problem
    return ShotDecision(
        result, notes=tuple(notes), debug_notes=tuple(debug_notes), ball_flags=ball_flags(data)
    )


def check_result(result: ShotResult, *, check_ranges: bool = True) -> ShotDecision | None:
    """A refusal if ``result`` cannot be converted for OpenGolfSim or (with ``check_ranges``)
    a value is out of its plausible range; None if it can be sent."""
    try:
        result.to_opengolfsim()
    except ValueError as exc:
        return _refused(REFUSE_CONVERT, f"the values cannot be converted for OpenGolfSim ({exc})")
    if check_ranges:
        problem = range_problem(result)
        if problem is not None:
            return _refused(REFUSE_RANGE, problem)
    return None
