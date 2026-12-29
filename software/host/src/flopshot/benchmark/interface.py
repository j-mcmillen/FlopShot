"""The analysis as the benchmark sees it: the input, the result interface, the empty analysis
and the search for ``flopshot.analysis.analyse_record`` (vision-design.md sections 4.2, 6.4,
8.3, 8.8, 12.2 and 12.5).

The benchmark calls one function with the signature of vision-design.md section 12.2::

    analyse_record(inp, detector=None) -> result

Until Vision 4 gives ``flopshot.analysis.analyse_record``, the default is the EMPTY analysis:
it gives no values (each value has the status ``none``). ``resolve_analysis("auto")`` imports
``flopshot.analysis`` at run time and uses ``analyse_record`` when it exists. The report then
tells which analysis it used.

The benchmark reads the result only through the names of the design (duck typing). The real
``AnalysisResult`` of section 12.2 has these names, so it fits without a change here:

- ``analysis_version``, ``settings_version``, ``detector``, ``detector_version`` (text);
  optional ``calibration_id``, ``session_calibration_id``, ``level_reference``,
  ``pointing_sigma_deg``.
- ``quality.values``: a mapping of the shot data key to a value with ``value``,
  ``uncertainty``, ``status``, ``confidence``, ``method`` (``ShotValue``, section 8.8; the
  key names of ``analysis.json``, shot record format section 12.4). ``quality.result``,
  ``quality.flags`` (``name``, ``keys``, ``value``, ``text``), ``quality.examined``.
- ``positions``: ``method`` (``"stereo"``, ``"radius"``, ``"none"``) and ``radius_camera``
  give ``cameras_used`` (vision-design.md section 8.9). A result can also give
  ``cameras_used`` directly.
- ``association``: ``at_rest`` (camera to ``BallImage`` or None) and ``moving`` (camera to
  ``BallImage`` items). A ``BallImage`` has ``obs`` (``camera``, ``frame``, ``x``, ``y``,
  ``r``, ``centre_sigma_px``, ``r_sigma_px``), ``at_rest`` and ``flash``. These give the ball
  centres with their reported uncertainty (section 7.3).
- Optional, for ``analysis.json``: ``ball_at_rest``, ``detections``, ``fit``, ``club``,
  ``camera_text`` (camera to a note).

The input has no truth: the analysis does not read ``truth.json`` (section 4.3).
"""

from __future__ import annotations

import importlib
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from flopshot.benchmark.targets import CENTRE_SIGMA_FLOOR_PX, SHOT_KEYS
from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.model import Labels, ShotRecord
from flopshot.storage.reader import SessionData
from flopshot.storage.tee_zones import zones_for_record

CAMERAS = ("a", "b")
STATUSES = ("measured", "estimated", "none")


# ---------------------------------------------------------------- the result interface


class ShotValueLike(Protocol):
    """One value of the shot data (vision-design.md section 8.8, ``ShotValue``)."""

    value: float | None
    uncertainty: float | None
    status: str
    confidence: float | None
    method: str | None


class QualityLike(Protocol):
    """vision-design.md section 8.8, ``Quality``."""

    flags: Sequence[Any]
    examined: Sequence[str]
    values: Mapping[str, ShotValueLike]
    result: str


class AnalysisResultLike(Protocol):
    """The part of ``AnalysisResult`` (vision-design.md section 12.2) that the benchmark
    must have. Other fields are read with a default (refer to the module text)."""

    analysis_version: str
    settings_version: str
    detector: str
    detector_version: str
    quality: QualityLike


# The smallest forms of the design types. The empty analysis and the tests use them. The real
# types of Vision 4 have the same field names.


@dataclass(frozen=True, slots=True)
class ShotValue:
    key: str
    value: float | None = None
    uncertainty: float | None = None
    status: str = "none"
    confidence: float | None = None
    method: str | None = None


@dataclass(frozen=True, slots=True)
class QualityFlag:
    name: str
    keys: tuple[str, ...] = ()
    value: Any = None
    text: str = ""


@dataclass(frozen=True, slots=True)
class Quality:
    values: Mapping[str, ShotValue]
    result: str = "failed"
    flags: tuple[QualityFlag, ...] = ()
    examined: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class BallObservation:
    camera: str
    frame: int
    x: float
    y: float
    r: float
    centre_sigma_px: float
    r_sigma_px: float
    confidence: float = 1.0


@dataclass(frozen=True, slots=True)
class BallImage:
    obs: BallObservation
    at_rest: bool = False
    flash: int | None = None
    t_us: float | None = None


@dataclass(frozen=True, slots=True)
class Association:
    at_rest: Mapping[str, BallImage | None] = field(default_factory=dict)
    moving: Mapping[str, tuple[BallImage, ...]] = field(default_factory=dict)
    flashes: tuple[Any, ...] = ()


@dataclass(frozen=True, slots=True)
class BallPositions:
    method: str = "none"
    radius_camera: str | None = None
    moving: tuple[Any, ...] = ()


@dataclass(frozen=True, slots=True)
class Result:
    """A result in the smallest form of ``AnalysisResult``."""

    quality: Quality
    analysis_version: str
    settings_version: str
    detector: str
    detector_version: str
    calibration_id: str | None = None
    session_calibration_id: str | None = None
    level_reference: str | None = None
    pointing_sigma_deg: float | None = None
    ball_at_rest: Any = None
    detections: tuple[Any, ...] = ()
    association: Association | None = None
    positions: BallPositions | None = None
    fit: Any = None
    club: Any = None
    camera_text: Mapping[str, str] = field(default_factory=dict)
    #: ``AnalysisResult.ambiguous_reasons``: the reasons of the associate step, then the reason
    #: ``spacing`` of the fit if its flash spacing is ambiguous (issue #415).
    ambiguous_reasons: tuple[str, ...] = ()


# ---------------------------------------------------------------- the input


@dataclass(frozen=True, slots=True)
class RecordInput:
    """The analysis input (vision-design.md section 6.4) as far as its types exist.

    Vision 4 gives ``AnalysisInput`` and the function that makes it for a recorded record
    (the same function as the command ``flopshot-analyse``). Until then, the benchmark gives
    this object with the same field names. The calibrations and the movement status do not
    exist yet: None.
    """

    record: ShotRecord
    record_dir: Path | None
    labels: Labels
    camera_calibration: Any = None
    session_calibration: Any = None
    movement: Any = None
    radar: Any = None
    sound_delay_us: float | None = None
    tee_zones: Mapping[str, Any] = field(default_factory=dict)
    settings: Any = None


def record_input(session: SessionData, record_dir: Path, record: ShotRecord) -> RecordInput:
    """The input of one record, without the types of Vision 4."""
    zones: dict[str, Any] = {}
    tee = (session.info.extra.get("settings") or {}).get("tee_watch")
    if isinstance(tee, Mapping):
        zones = zones_for_record(tee, record.camera_settings)
    return RecordInput(
        record=record,
        record_dir=Path(record_dir),
        labels=record.labels or Labels(),
        tee_zones=zones,
    )


# ---------------------------------------------------------------- the analysis

AnalyseFn = Callable[..., Any]
InputFn = Callable[[SessionData, Path, ShotRecord], Any]

EMPTY_NAME = "empty"
EMPTY_VERSION = "0.0.0"
EMPTY_ERROR = "The empty analysis of the benchmark gives no values."


def empty_values() -> dict[str, ShotValue]:
    return {k: ShotValue(k) for k in SHOT_KEYS}


def empty_analysis(inp: Any, detector: Any = None) -> Result:
    """The empty analysis: no values, each value has the status ``none``."""
    return Result(
        quality=Quality(values=empty_values(), result="failed"),
        analysis_version=EMPTY_VERSION,
        settings_version=EMPTY_VERSION,
        detector="none",
        detector_version=EMPTY_VERSION,
        camera_text={c: "No analysis: the benchmark used the empty analysis." for c in CAMERAS},
    )


@dataclass(frozen=True, slots=True)
class Analysis:
    """The analysis that the benchmark runs.

    - ``analyse``: ``analyse(inp, detector=None) -> result`` (vision-design.md section 12.2).
    - ``make_input``: makes the input of one record from the session, the record folder and
      the record (with the images when ``needs_images``).
    - ``note``: a line for the report (for example why the empty analysis is used).
    - ``versions``: the version fields for a failed result (``analysis_version``,
      ``settings_version``, ``detector``, ``detector_version``).
    """

    name: str
    analyse: AnalyseFn
    make_input: InputFn = record_input
    empty: bool = False
    needs_images: bool = True
    note: str = ""
    versions: Mapping[str, str] = field(
        default_factory=lambda: {
            "analysis_version": "",
            "settings_version": "",
            "detector": "",
            "detector_version": "",
        }
    )


def _empty(note: str) -> Analysis:
    return Analysis(
        name=EMPTY_NAME,
        analyse=empty_analysis,
        empty=True,
        needs_images=False,
        note=note,
        versions={
            "analysis_version": EMPTY_VERSION,
            "settings_version": EMPTY_VERSION,
            "detector": "none",
            "detector_version": EMPTY_VERSION,
        },
    )


def _versions_of(module: Any) -> dict[str, str]:
    return {
        "analysis_version": str(getattr(module, "ANALYSIS_VERSION", "")),
        "settings_version": str(getattr(module, "SETTINGS_VERSION", "")),
        "detector": "",
        "detector_version": "",
    }


def _with_synthetic_calibration(make: Callable[..., Any]) -> InputFn:
    """``flopshot.analysis.record_input`` with the calibration provider of the synthetic
    sessions (task V4-T4). The benchmark uses only synthetic sessions, or copies of sessions
    with ``truth.json``: the provider reads only the rig and the geometry of ``truth.json``
    (the values of a perfect calibration), never the shot data."""
    from flopshot.synth.calibration import SyntheticCalibrationProvider

    provider = SyntheticCalibrationProvider()

    def make_input(session: SessionData, record_dir: Path, record: ShotRecord) -> Any:
        return make(session, record_dir, record, provider)

    return make_input


def resolve_analysis(name: str = "auto") -> Analysis:
    """The analysis of the name.

    - ``"auto"``: ``flopshot.analysis.analyse_record`` if it exists, else the empty analysis
      (the note tells it). The input comes from ``flopshot.analysis.record_input`` with the
      calibration provider of the synthetic sessions if it exists, else from ``record_input``
      of this module (the note tells it).
    - ``"empty"``: the empty analysis.
    - ``"<module>:<function>"``: a function with the signature of ``analyse_record``.

    ``ValueError`` for a name that cannot be used.
    """
    if name == EMPTY_NAME:
        return _empty("The empty analysis was selected. It gives no values.")
    if name == "auto":
        try:
            module = importlib.import_module("flopshot.analysis")
        except ImportError as exc:
            return _empty(
                f"The package flopshot.analysis cannot be imported ({exc}). The benchmark used "
                "the empty analysis. It gives no values."
            )
        fn = getattr(module, "analyse_record", None)
        if not callable(fn):
            return _empty(
                "flopshot.analysis.analyse_record does not exist (Vision 4). The benchmark "
                "used the empty analysis. It gives no values."
            )
        make = getattr(module, "record_input", None)
        note = "The benchmark used flopshot.analysis.analyse_record."
        if not callable(make):
            make = record_input
            note += (
                " flopshot.analysis.record_input does not exist: the benchmark made the "
                "input itself, without calibrations."
            )
        else:
            make = _with_synthetic_calibration(make)
            note += (
                " The input came from flopshot.analysis.record_input with the calibration of "
                "the synthetic session (flopshot.synth.calibration.SyntheticCalibrationProvider)."
            )
        return Analysis(
            name="flopshot.analysis.analyse_record",
            analyse=fn,
            make_input=make,
            note=note,
            versions=_versions_of(module),
        )
    if ":" not in name:
        raise ValueError(f"unknown analysis {name!r}: give auto, empty or <module>:<function>")
    mod_name, _, fn_name = name.partition(":")
    try:
        module = importlib.import_module(mod_name)
    except ImportError as exc:
        raise ValueError(f"cannot import {mod_name}: {exc}") from exc
    fn = getattr(module, fn_name, None)
    if not callable(fn):
        raise ValueError(f"{name}: no such function")
    return Analysis(
        name=name, analyse=fn, note=f"The benchmark used {name}.", versions=_versions_of(module)
    )


# ---------------------------------------------------------------- reading a result


def _finite(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def value_of(result: Any, key: str) -> ShotValue:
    """The value of ``key`` in the result, normalised: a value that is not finite or a bad
    status gives the status ``none`` (shot record format, sections 12.3 and 12.4)."""
    values = getattr(getattr(result, "quality", None), "values", None) or {}
    v = values.get(key) if isinstance(values, Mapping) else None
    if v is None:
        return ShotValue(key)
    status = getattr(v, "status", "none")
    value = _finite(getattr(v, "value", None))
    if status not in STATUSES or status == "none" or value is None:
        return ShotValue(key)
    return ShotValue(
        key,
        value,
        _finite(getattr(v, "uncertainty", None)),
        status,
        _finite(getattr(v, "confidence", None)),
        getattr(v, "method", None),
    )


def flag_names(result: Any) -> tuple[str, ...]:
    flags = getattr(getattr(result, "quality", None), "flags", None) or ()
    return tuple(str(getattr(f, "name", "")) for f in flags)


def ambiguous_reasons(result: Any) -> tuple[str, ...]:
    """Why the flash numbers or the flash spacing of the result can be wrong
    (``AnalysisResult.ambiguous_reasons``): the reasons of the associate step (vision-design.md
    section 8.2 step 5: ``rival``, ``unused-on-path``, ``launch-at-flash`` and others), then
    ``spacing`` of the fit (section 8.8, issue #415). Empty if they are certain, or if the
    result does not give the reasons.

    The value must be a tuple, a list, a set or a frozenset of texts (the names of a set are
    sorted). Each other value (for example one text, a number, bytes, a dictionary, or a
    sequence with an item that is not a text) gives ``()``: the function does not raise and
    does not invent names. The names go into one CSV field with a space between them, thus a
    name has no white space: white space in a name is replaced by ``_``, and an empty name is
    dropped."""
    reasons = getattr(result, "ambiguous_reasons", None)
    if not isinstance(reasons, tuple | list | set | frozenset):
        return ()
    if not all(isinstance(r, str) for r in reasons):
        return ()
    names = ("_".join(r.split()) for r in reasons)
    kept = [n for n in names if n]
    return tuple(sorted(kept) if isinstance(reasons, set | frozenset) else kept)


def cameras_used(result: Any) -> tuple[str, ...]:
    """The cameras that gave the ball positions (vision-design.md section 8.9)."""
    direct = getattr(result, "cameras_used", None)
    if direct is not None and not callable(direct):
        return tuple(c for c in CAMERAS if c in tuple(direct))
    positions = getattr(result, "positions", None)
    method = getattr(positions, "method", "none")
    if method == "stereo":
        return CAMERAS
    if method == "radius":
        cam = getattr(positions, "radius_camera", None)
        return (cam,) if cam in CAMERAS else ()
    return ()


def two_cameras(result: Any) -> bool:
    """True if the result comes from the two cameras. A result from one camera only does not
    count for the targets (shot record format, section 12.8): ``cameras_used`` has one
    camera, or the flag ``one_camera`` is set."""
    return cameras_used(result) == CAMERAS and "one_camera" not in flag_names(result)


def result_versions(result: Any) -> dict[str, str]:
    return {
        k: str(getattr(result, k, "") or "")
        for k in ("analysis_version", "settings_version", "detector", "detector_version")
    }


@dataclass(frozen=True, slots=True)
class CentreReport:
    """One ball centre of the analysis, with the uncertainty that it reports (vision-design.md
    section 8.3: ``max(centre_sigma_px, centre_sigma_floor_px)``, and the same for ``r``)."""

    camera: str
    frame: int
    flash: int | None
    at_rest: bool
    x: float
    y: float
    r: float
    sigma_xy: float
    sigma_r: float


def centre_reports(result: Any, floor_px: float = CENTRE_SIGMA_FLOOR_PX) -> list[CentreReport]:
    """The ball centres of the association of the result (empty if it has none)."""
    assoc = getattr(result, "association", None)
    if assoc is None:
        return []
    images: list[Any] = []
    at_rest = getattr(assoc, "at_rest", None) or {}
    moving = getattr(assoc, "moving", None) or {}
    for cam in CAMERAS:
        if at_rest.get(cam) is not None:
            images.append(at_rest[cam])
        images.extend(moving.get(cam, ()) or ())
    out: list[CentreReport] = []
    for img in images:
        obs = getattr(img, "obs", None)
        if obs is None:
            continue
        x, y, r = _finite(obs.x), _finite(obs.y), _finite(obs.r)
        if x is None or y is None or r is None:
            continue
        s_c = _finite(getattr(obs, "centre_sigma_px", None)) or 0.0
        s_r = _finite(getattr(obs, "r_sigma_px", None)) or 0.0
        rest = bool(getattr(img, "at_rest", False))
        flash = getattr(img, FLASH_KEY, None)
        out.append(
            CentreReport(
                camera=str(obs.camera),
                frame=int(getattr(obs, "frame", 0)),
                flash=None if rest or flash is None else int(flash),
                at_rest=rest,
                x=x,
                y=y,
                r=r,
                sigma_xy=max(s_c, floor_px),
                sigma_r=max(s_r, floor_px),
            )
        )
    return out


def centre_floor(inp: Any) -> float:
    """``centre_sigma_floor_px`` of the analysis settings of the input, else the first value
    of vision-design.md section 8.3."""
    value = _finite(getattr(getattr(inp, "settings", None), "centre_sigma_floor_px", None))
    return CENTRE_SIGMA_FLOOR_PX if value is None else value


__all__ = [
    "CAMERAS",
    "EMPTY_ERROR",
    "EMPTY_NAME",
    "STATUSES",
    "Analysis",
    "AnalysisResultLike",
    "Association",
    "BallImage",
    "BallObservation",
    "BallPositions",
    "CentreReport",
    "Quality",
    "QualityFlag",
    "QualityLike",
    "RecordInput",
    "Result",
    "ShotValue",
    "ShotValueLike",
    "cameras_used",
    "centre_floor",
    "centre_reports",
    "empty_analysis",
    "empty_values",
    "ambiguous_reasons",
    "flag_names",
    "record_input",
    "resolve_analysis",
    "result_versions",
    "two_cameras",
    "value_of",
]
