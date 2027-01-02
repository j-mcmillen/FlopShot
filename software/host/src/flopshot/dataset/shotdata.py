"""Shot data for the screens: the text of each value of an analysis result (issues #91, #92).

The main window, the shot browser, the statistics and the data set export show the ``shot``
object of an analysis result (shot record format, sections 12.4 and 12.5). This module makes
the texts, so that each screen uses the same words and the same marks. It does not import Qt
and it does not import the analysis package.

Rules (owner decisions of 13 December 2026):

- A speed shows in miles per hour first, then in m/s. The files keep m/s.
- A value with the status ``"none"`` shows ``-``.
- A value that is not ``"none"`` and has a confidence below ``LOW_CONFIDENCE_BELOW`` (0.8, the
  "good confidence" of the vision design, ``quality.GOOD_CONFIDENCE``) has the mark
  "low confidence". A value without a confidence has no mark.
- The horizontal launch angle and the spin axis show their side with a letter: ``R`` (to the
  right of the target line) or ``L``; for the spin axis ``L`` is a curve to the left (the sign
  of the file is positive to the left, section 12.5).

Issue #627 adds the remarks (``ShotData.remarks``): short words for a golfer that tell that the
values are those after a bounce on the mat, that some ball images do not agree with the ball path,
or why the result has no ball values.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

MPS_PER_MPH = 0.44704
"""One mile per hour in m/s (vision frames, section 10.1)."""

LOW_CONFIDENCE_BELOW = 0.8
"""A confidence below this value is "low" in the screens. It is ``quality.GOOD_CONFIDENCE``
(a test compares the two numbers)."""

MEASURED = "measured"
ESTIMATED = "estimated"
NONE = "none"
STATUSES = (MEASURED, ESTIMATED, NONE)

NO_VALUE_TEXT = "-"
LOW_CONFIDENCE_TEXT = "low confidence"

BALL_BOUNCED = "ball_bounced"
IMAGES_DISAGREE = "ball_images_disagree"
"""The two quality flags of the flight fit that the screens tell in words (a test compares them
with ``flopshot.analysis.quality``)."""
BOUNCE_REMARK = "after a bounce on the mat"
DISAGREE_REMARK = "some ball pictures do not fit the path"
BOUNCED_REASON = "the ball bounced on the mat"
"""Why a result after a bounce has no spin and no smash factor."""

NO_PATH_TEXTS: Mapping[str, str] = {
    "speed": "the ball speed was not possible",
    "direction": "the ball direction was not possible",
    "no_calibration": "the cameras are not calibrated",
    "no_path": "no ball path fits the pictures",
    "few_images": "too few clear ball pictures",
    "left_view": "the ball left the pictures too early",
    "image_mismatch": "the ball pictures do not fit the path",
}
"""``ball_path.reason`` of a result file (shot record format, section 12.6) in short words."""


@dataclass(frozen=True, slots=True)
class KeyInfo:
    """How the screens show one shot data key."""

    key: str
    label: str  # long name, for a table row
    short: str  # short name, for the large row of the main window
    unit: str  # the unit of ``ShotValue.text``
    digits: int


SHOT_KEYS: tuple[KeyInfo, ...] = (
    KeyInfo("ball_speed_mps", "Ball speed", "BALL", "mph", 1),
    KeyInfo("vla_deg", "Vertical launch angle", "VLA", "°", 1),
    KeyInfo("hla_deg", "Horizontal launch angle", "HLA", "°", 1),
    KeyInfo("club_speed_mps", "Club speed", "CLUB", "mph", 1),
    KeyInfo("spin_rate_rpm", "Spin rate", "SPIN", "rpm", 0),
    KeyInfo("spin_axis_deg", "Spin axis", "AXIS", "°", 1),
)
"""All shot data keys, in the sequence of the shot record format (section 12.5)."""

KEY_NAMES: tuple[str, ...] = tuple(k.key for k in SHOT_KEYS)

MAIN_WINDOW_KEYS: tuple[str, ...] = (
    "ball_speed_mps",
    "vla_deg",
    "hla_deg",
    "club_speed_mps",
    "spin_rate_rpm",
)
"""The keys of the large row of the main window (issue #91)."""

_INFO = {k.key: k for k in SHOT_KEYS}
_SPEED_KEYS = ("ball_speed_mps", "club_speed_mps")
_SIDE_KEYS = {"hla_deg": ("R", "L"), "spin_axis_deg": ("L", "R")}  # (positive, negative)


def _number(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        f = float(v)
    except OverflowError:  # an integer that is too large for a float
        return None
    return f if f == f and abs(f) != float("inf") else None


def _fixed(v: float, digits: int) -> str:
    """``v`` with ``digits`` decimals. A number that rounds to zero has no sign: ``0.0``."""
    text = f"{v:.{digits}f}"
    return text[1:] if text.startswith("-") and float(text) == 0.0 else text


@dataclass(frozen=True, slots=True)
class ShotValue:
    """One shot data key of one result, ready for a screen.

    ``value`` is in the unit of the file (m/s, degrees, RPM), or None. ``status`` is always one
    of ``STATUSES``: a value object that cannot be read gives ``"none"``.
    """

    info: KeyInfo
    value: float | None
    status: str
    confidence: float | None
    uncertainty: float | None
    method: str | None

    @property
    def key(self) -> str:
        return self.info.key

    @property
    def has_value(self) -> bool:
        return self.status != NONE and self.value is not None

    @property
    def low_confidence(self) -> bool:
        return (
            self.has_value
            and self.confidence is not None
            and self.confidence < LOW_CONFIDENCE_BELOW
        )

    @property
    def text(self) -> str:
        """The number for the screen, without the unit: ``125.3``, ``2.1 R``, ``2900``, ``-``."""
        if not self.has_value:
            return NO_VALUE_TEXT
        assert self.value is not None
        v = self.value / MPS_PER_MPH if self.key in _SPEED_KEYS else self.value
        d = self.info.digits
        sides = _SIDE_KEYS.get(self.key)
        if sides is None:
            return _fixed(v, d)
        shown = f"{abs(v):.{d}f}"
        if float(shown) == 0.0:
            return shown
        return f"{shown} {sides[0] if v > 0 else sides[1]}"

    @property
    def unit(self) -> str:
        """The unit of ``text``. Empty without a value."""
        return self.info.unit if self.has_value else ""

    @property
    def second_text(self) -> str:
        """A speed in the unit of the file, for example ``56.0 m/s``. Empty for the other keys
        and without a value."""
        if not self.has_value or self.key not in _SPEED_KEYS:
            return ""
        return f"{_fixed(self.value, 1)} m/s"

    @property
    def status_text(self) -> str:
        """``measured`` or ``estimated``. Empty without a value."""
        return self.status if self.has_value else ""

    @property
    def marks(self) -> tuple[str, ...]:
        """The marks below the number: the status, then "low confidence" if it applies."""
        if not self.has_value:
            return ()
        return (self.status, LOW_CONFIDENCE_TEXT) if self.low_confidence else (self.status,)

    @property
    def line(self) -> str:
        """All in one line, for a table cell or a tooltip:
        ``125.3 mph (56.0 m/s), estimated, low confidence``."""
        if not self.has_value:
            return NO_VALUE_TEXT
        if self.unit == "°":  # the side letter comes after the degree sign: ``2.1° R``
            digits, _, side = self.text.partition(" ")
            number = f"{digits}°" + (f" {side}" if side else "")
        else:
            number = f"{self.text} {self.unit}"
        if self.second_text:
            number += f" ({self.second_text})"
        return ", ".join((number, *self.marks))


def shot_value(key: str, obj: Any) -> ShotValue:
    """The ``ShotValue`` of the value object ``obj`` of ``key`` (section 12.4). An object that
    is not a mapping, an unknown status or a value that is not a finite number gives the status
    ``"none"``."""
    return value_of(_INFO[key], obj)


def value_of(info: KeyInfo, obj: Any) -> ShotValue:
    """``shot_value`` for a value object that is not one of the shot data keys (``club``, section
    12.7)."""
    if not isinstance(obj, Mapping):
        return ShotValue(info, None, NONE, None, None, None)
    status = obj.get("status")
    value = _number(obj.get("value"))
    if status not in (MEASURED, ESTIMATED) or value is None:
        return ShotValue(info, None, NONE, None, None, None)
    method = obj.get("method")
    return ShotValue(
        info,
        value,
        str(status),
        _number(obj.get("confidence")),
        _number(obj.get("uncertainty")),
        method if isinstance(method, str) else None,
    )


@dataclass(frozen=True, slots=True)
class ShotData:
    """The shot data of one analysis result, ready for a screen.

    ``result``: ``"ok"``, ``"partial"``, ``"failed"``, or None when the record has no result
    that can be read. ``values``: one ``ShotValue`` for each key of ``SHOT_KEYS``, always.
    ``cameras_used``: None when the source does not give it. ``flags``: the names of the quality
    flags that apply. ``file``: the name of the result file, or None. ``error``: the reason of
    a failed result, or why there is no result. ``path_reason``: ``ball_path.reason`` of the
    file, why the flight fit gave no ball values (a key of ``NO_PATH_TEXTS``), or None.
    """

    result: str | None
    values: tuple[ShotValue, ...]
    cameras_used: tuple[str, ...] | None = None
    flags: tuple[str, ...] = ()
    file: str | None = None
    run: int | None = None
    origin: str | None = None
    analysis_version: str | None = None
    error: str | None = None
    path_reason: str | None = None

    def value(self, key: str) -> ShotValue:
        for v in self.values:
            if v.key == key:
                return v
        raise KeyError(key)

    @property
    def has_result(self) -> bool:
        return self.result is not None

    @property
    def one_camera(self) -> bool:
        """True for a result from one camera only (section 12.8)."""
        if self.cameras_used is not None:
            return len(self.cameras_used) == 1
        return "one_camera" in self.flags and any(
            v.method == "radius" for v in self.values if v.has_value
        )

    @property
    def bounced(self) -> bool:
        """The ball values are those of the flight after a bounce on the mat (issue #627)."""
        return BALL_BOUNCED in self.flags

    @property
    def no_path_text(self) -> str:
        """Why there are no ball values, in short words, or ``""``: not known, or there are."""
        if self.path_reason is None or self.value("ball_speed_mps").has_value:
            return ""
        return NO_PATH_TEXTS.get(self.path_reason, "")

    @property
    def remarks(self) -> tuple[str, ...]:
        """What the user must know about the ball values, in short words. A failed result gives
        its reason in ``error``."""
        out = []
        if self.bounced:
            out.append(BOUNCE_REMARK)
        if IMAGES_DISAGREE in self.flags:
            out.append(DISAGREE_REMARK)
        if self.no_path_text and not self.error:
            out.append(f"no ball speed: {self.no_path_text}")
        return tuple(out)

    @property
    def headline(self) -> str:
        """One short line about the result, for the screen: ``Shot data: partial, one camera
        (b)``, ``Shot data: failed: <reason>``, ``No shot data``."""
        if self.result is None:
            return "No shot data" + (f": {self.error}" if self.error else "")
        text = f"Shot data: {self.result}"
        if self.result == "failed":
            return text + (f": {self.error}" if self.error else "")
        if self.one_camera:
            cams = f" ({', '.join(self.cameras_used)})" if self.cameras_used else ""
            text += f", one camera{cams}"
        return ", ".join((text, *self.remarks))


def no_shot_data(error: str | None = None) -> ShotData:
    """The ``ShotData`` of a record without a result: each value is ``-``."""
    return ShotData(None, tuple(shot_value(k, None) for k in KEY_NAMES), error=error)


def shot_data_from_shot(
    shot: Any,
    result: str | None,
    *,
    cameras_used: Any = None,
    flags: Any = (),
    file: str | None = None,
    run: int | None = None,
    origin: str | None = None,
    analysis_version: str | None = None,
    error: str | None = None,
    path_reason: Any = None,
) -> ShotData:
    """The ``ShotData`` of a ``shot`` object (for example of the event ``AnalysisWritten``)."""
    shot = shot if isinstance(shot, Mapping) else {}
    cams = tuple(str(c) for c in cameras_used) if isinstance(cameras_used, (list, tuple)) else None
    names = tuple(str(f) for f in flags) if isinstance(flags, (list, tuple)) else ()
    return ShotData(
        result if result in ("ok", "partial", "failed") else None,
        tuple(shot_value(k, shot.get(k)) for k in KEY_NAMES),
        cams,
        names,
        file,
        run,
        origin,
        analysis_version,
        error,
        path_reason if isinstance(path_reason, str) else None,
    )


def shot_data_from_result(data: Any, file: str | None = None) -> ShotData:
    """The ``ShotData`` of an analysis result object (the content of ``analysis.json``,
    section 12.3). An object that is not a mapping gives ``no_shot_data``."""
    if not isinstance(data, Mapping):
        return no_shot_data("the analysis result cannot be read")
    quality = data.get("quality")
    flag_list = quality.get("flags") if isinstance(quality, Mapping) else None
    flags = tuple(
        str(f["name"])
        for f in (flag_list if isinstance(flag_list, list) else [])
        if isinstance(f, Mapping) and isinstance(f.get("name"), str)
    )
    run = data.get("run")
    error = data.get("error")
    version = data.get("analysis_version")
    origin = data.get("origin")
    path = data.get("ball_path")  # a file of an analysis before issue #627 does not have it
    return shot_data_from_shot(
        data.get("shot"),
        data.get("result") if isinstance(data.get("result"), str) else None,
        cameras_used=data.get("cameras_used"),
        flags=flags,
        file=file,
        run=run if isinstance(run, int) and not isinstance(run, bool) else None,
        origin=origin if isinstance(origin, str) else None,
        analysis_version=version if isinstance(version, str) else None,
        error=error if isinstance(error, str) else None,
        path_reason=path.get("reason") if isinstance(path, Mapping) else None,
    )
