"""``AnalysisResult`` to the JSON object of ``analysis.json`` (vision-design.md sections 8.9 and
12.1; shot record format, sections 12.3 to 12.7). Task V4-T6 (issue #88).

- ``to_json(result, run, origin, ...)``: the object of a result of ``analyse_record``.
- ``failed_json(error, run, origin, ...)``: the object of a failed result after an exception
  (shot record format, section 12.1: ``result`` ``"failed"``, the reason in ``error``).
- ``current_versions(detector)``: the version fields of this analysis, before a run.

This module makes the object only. It does not write a file: ``flopshot.storage.results``
gives the file name, the temporary file and the name operation (section 12.2), and checks the
object (``check_analysis_object``).

Rules of the encoding that this module applies:

- A number that is not finite never goes into the object. A value object with a value that
  is not finite gets the status ``"none"`` and all its fields ``null`` (section 12.3). An
  uncertainty or a confidence that is not finite is ``null``.
- ``result`` comes from the six values (section 12.3), thus it agrees with ``shot`` also after
  that normalisation. ``error`` tells why a result is ``"failed"``: the notes of the cameras.
- The parts that ``AnalysisResult`` does not have yet are ``null`` or ``"none"``: the club
  step (task V6-T1) gives ``times.impact_us``, ``times.impact_utc``,
  ``times.mic_difference_us``, ``shot.club_speed_mps`` and ``comparison``; the radar values
  (section 8.10) come from ``AnalysisResult.radar``.
- ``times.flash_us``: the ``Flash.start_us`` of the positions that the fit used (the positions
  of ``BallPositions.moving`` less the flashes of ``BallFit.removed``).
- ``times.launch_us``: ``BallFit.launch_us``, ``null`` if ``Quality.launch_status`` is
  ``"none"``.
- ``ball_path`` (issue #627): the path of the flight fit and its ball images, or why it gave no
  path. The object has the field only for a result of the flight fit (``ball_path``).
- ``cameras.<x>.frames``: the frames of camera x with an image (detection status not
  ``"no_image"``). ``ball_images`` and ``club_images``: the observations of the detector in
  these frames.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np

from flopshot.analysis.quality import FLIGHT_REASON_TEXT
from flopshot.analysis.settings import SETTINGS_VERSION
from flopshot.analysis.types import CAMERAS, SHOT_KEYS, AnalysisResult
from flopshot.link.clock import format_utc_us
from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.model import AppInfo, ClockInfo
from flopshot.storage.results import (
    ANALYSIS_FORMAT_VERSION,
    FORMAT_ANALYSIS,
    ORIGINS,
    RADAR_KEYS,
    STATUSES,
)

#: The words of ``result`` (shot record format, section 12.3).
RESULT_OK = "ok"
RESULT_PARTIAL = "partial"
RESULT_FAILED = "failed"

#: ``error`` of a failed result without an exception.
NO_VALUE_ERROR = "The analysis gave no value."

_CAMERA_NAMES = {"a": "Camera A", "b": "Camera B"}


def _num(v: Any) -> float | None:
    """A finite float, else ``None`` (a bool is not a number)."""
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _int(v: Any) -> int | None:
    f = _num(v)
    return None if f is None else round(f)


def _vec3(v: Any) -> list[float] | None:
    """Three finite numbers, else ``None`` (a position with a value that is not finite is not
    known)."""
    if v is None:
        return None
    try:
        a = np.asarray(v, dtype=np.float64).reshape(-1)
    except (TypeError, ValueError):
        return None
    if a.shape != (3,) or not np.all(np.isfinite(a)):
        return None
    return [float(x) for x in a]


def none_value() -> dict[str, Any]:
    """A value object with the status ``"none"`` (section 12.4)."""
    return {
        "value": None,
        "uncertainty": None,
        "status": "none",
        "confidence": None,
        "method": None,
    }


def value_object(v: Any) -> dict[str, Any]:
    """The value object of section 12.4 from a ``ShotValue`` (or ``None``). A bad status or a
    value that is not finite gives the status ``"none"``."""
    if v is None:
        return none_value()
    status = getattr(v, "status", "none")
    value = _num(getattr(v, "value", None))
    if status not in STATUSES or status == "none" or value is None:
        return none_value()
    method = getattr(v, "method", None)
    return {
        "value": value,
        "uncertainty": _num(getattr(v, "uncertainty", None)),
        "status": status,
        "confidence": _num(getattr(v, "confidence", None)),
        "method": None if method is None else str(method),
    }


def result_word(shot: Mapping[str, Mapping[str, Any]]) -> str:
    """``result`` from the value objects of ``shot`` (section 12.3)."""
    if shot["ball_speed_mps"]["status"] == "measured" and shot["vla_deg"]["status"] == "measured":
        return RESULT_OK
    if any(shot[k]["status"] != "none" for k in SHOT_KEYS):
        return RESULT_PARTIAL
    return RESULT_FAILED


def _shot(result: AnalysisResult) -> dict[str, Any]:
    values = getattr(result.quality, "values", None)
    values = values if isinstance(values, Mapping) else {}
    return {k: value_object(values.get(k)) for k in SHOT_KEYS}


def _radar(radar: Any) -> dict[str, Any]:
    """``radar`` from the ``RadarValues`` of the result (section 12.7, vision-design.md section
    8.9): the status ``"measured"`` or ``"none"``, the confidence ``null``."""
    out: dict[str, Any] = {}
    for key in RADAR_KEYS:
        value = _num(getattr(radar, key, None)) if radar is not None else None
        if value is None:
            out[key] = none_value()
            continue
        out[key] = {
            "value": value,
            "uncertainty": _num(getattr(radar, key.replace("_mps", "_sigma_mps"), None)),
            "status": "measured",
            "confidence": None,
            "method": "radar",
        }
    return out


def _cameras(result: AnalysisResult) -> dict[str, Any]:
    detections = result.detections or ()
    text = result.camera_text if isinstance(result.camera_text, Mapping) else {}
    out: dict[str, Any] = {}
    for cam in CAMERAS:
        mine = [
            d
            for d in detections
            if getattr(d, "camera", None) == cam and getattr(d, "status", None) != "no_image"
        ]
        out[cam] = {
            "frames": sorted({int(d.frame) for d in mine}),
            "ball_images": sum(len(getattr(d, "balls", ()) or ()) for d in mine),
            "club_images": sum(len(getattr(d, "clubs", ()) or ()) for d in mine),
            "text": str(text.get(cam, "") or ""),
        }
    return out


def _flash_us(result: AnalysisResult) -> list[int]:
    """The ``Flash.start_us`` of the positions that the fit used."""
    positions = result.positions
    assoc = result.association
    if positions is None or assoc is None:
        return []
    removed = set(getattr(result.fit, "removed", ()) or ())
    used = {
        (int(p.frame), int(getattr(p, FLASH_KEY)))
        for p in positions.moving
        if getattr(p, FLASH_KEY, None) is not None and getattr(p, FLASH_KEY) not in removed
    }
    out = [
        int(f.start_us) for f in assoc.flashes if (int(f.frame), int(getattr(f, FLASH_KEY))) in used
    ]
    return sorted(out)


def _times(
    result: AnalysisResult | None, clock: ClockInfo | None, duration_ms: int | None
) -> dict[str, Any]:
    launch_us = impact_us = mic_difference = None
    flash_us: list[int] = []
    if result is not None:
        flash_us = _flash_us(result)
        if getattr(result.quality, "launch_status", "none") != "none":
            launch_us = _num(getattr(result.fit, "launch_us", None))
        impact_us = _num(getattr(result.club, "impact_us", None))
        mic_difference = _num(getattr(result.club, "mic_difference_us", None))
    impact_utc = None
    if impact_us is not None and clock is not None:
        impact_utc = format_utc_us(round(impact_us) + int(clock.offset_us))
    return {
        "flash_us": flash_us,
        "launch_us": launch_us,
        "impact_us": impact_us,
        "impact_utc": impact_utc,
        "mic_difference_us": mic_difference,
        "duration_ms": _int(duration_ms),
    }


def _no_ball_at_rest() -> dict[str, Any]:
    return {
        "position_unit_m": None,
        "position_fixture_m": None,
        "uncertainty_m": None,
        "status": "none",
        "method": None,
        "cameras": {c: None for c in CAMERAS},
    }


def _circle(c: Any) -> dict[str, float] | None:
    if c is None:
        return None
    x, y, r = _num(getattr(c, "x", None)), _num(getattr(c, "y", None)), _num(getattr(c, "r", None))
    if x is None or y is None or r is None:
        return None
    return {"x": x, "y": y, "r": r}


def _ball_at_rest(result: AnalysisResult | None) -> dict[str, Any]:
    b = None if result is None else result.ball_at_rest
    if b is None:
        return _no_ball_at_rest()
    circles = b.circles if isinstance(b.circles, Mapping) else {}
    cams = {cam: _circle(circles.get(cam)) for cam in CAMERAS}
    position = _vec3(b.p_unit_m)
    status = b.status if b.status in STATUSES else "none"
    if position is None:
        status = "none"
    if status == "none":
        out = _no_ball_at_rest()
        out["cameras"] = cams
        return out
    return {
        "position_unit_m": position,
        "position_fixture_m": _vec3(b.p_fixture_m),
        "uncertainty_m": _num(b.uncertainty_m),
        "status": status,
        "method": None if b.method is None else str(b.method),
        "cameras": cams,
    }


def _round(v: Any, digits: int) -> float | None:
    f = _num(v)
    return None if f is None else round(f, digits)


def ball_path(fit: Any) -> dict[str, Any] | None:
    """``ball_path`` (section 12.6) from the ``BallFit`` (issue #627). ``None`` without a fit: the
    ball step did not run. The object then does not have the field.

    A ball image without a finite place is left out."""
    if fit is None:
        return None
    model = getattr(fit, "model", None)
    reason = getattr(fit, "reason", None)
    images = []
    for c in getattr(fit, "image_checks", ()):
        x, y, r = _round(c.x, 2), _round(c.y, 2), _round(c.r, 2)
        t_us = _round(c.t_us, 1)
        if x is None or y is None or r is None or t_us is None:
            continue
        images.append(
            {
                "camera": str(c.camera),
                "frame": int(c.frame),
                FLASH_KEY: _int(c.flash),
                "t_us": t_us,
                "x": x,
                "y": y,
                "r": r,
                "state": str(c.state),
                "distance_px": _round(c.distance_px, 2),
                "used": bool(c.used),
            }
        )
    return {
        "status": str(fit.status),
        "reason": None if reason is None else str(reason),
        "model": None if model is None else str(model),
        "bounce_us": _round(fit.bounce_us, 1) if model == "bounce" else None,
        "image_checks": images,
    }


def club_speed_sources(fusion: Any) -> dict[str, Any] | None:
    """``club_speed_sources`` (section 12.7) from the ``ClubFusion`` (issue #627). ``None`` without
    one: the object then does not have the field."""
    if fusion is None:
        return None

    def source(s: Any) -> dict[str, Any] | None:
        if s is None:
            return None
        return {
            "value": _num(s.speed_mps),
            "uncertainty": _num(s.sigma_mps),
            "weight": _round(s.weight, 4),
            "method": str(s.method),
        }

    return {
        "rule": str(fusion.rule),
        "images": source(fusion.images),
        "radar": source(fusion.radar),
        "difference": _round(fusion.difference, 4),
        "z": _round(fusion.z, 2),
    }


def club_delivery(delivery: Any) -> dict[str, Any] | None:
    """``club`` (section 12.7) from the ``ClubDelivery`` (issue #689). ``None`` without one: the
    object then does not have the field."""
    if delivery is None:
        return None
    height = value_object(delivery.height_at_impact)
    return {
        "attack_angle_deg": value_object(delivery.attack_angle),
        "height_at_impact_mm": height,
        "contact": None if height["status"] == "none" else delivery.contact,
        "points": int(delivery.points),
        "reason": None if delivery.reason is None else str(delivery.reason),
    }


def _flag_value(value: Any) -> Any:
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, int | np.integer):
        return int(value)
    return _num(value)


def _quality(result: AnalysisResult | None) -> dict[str, Any]:
    q = None if result is None else result.quality
    flags = [
        {
            "name": str(f.name),
            "keys": [str(k) for k in (f.keys or ())],
            "value": _flag_value(f.value),
            "text": str(f.text or ""),
        }
        for f in (getattr(q, "flags", None) or ())
    ]
    return {"examined": [str(n) for n in (getattr(q, "examined", None) or ())], "flags": flags}


def _no_value_error(cameras: Mapping[str, Mapping[str, Any]], reason: Any = None) -> str:
    """``error`` of a result without a value: the reason of the flight fit (issue #627) one time,
    then the notes of the cameras without it."""
    why = FLIGHT_REASON_TEXT.get(reason, "")
    notes = []
    for cam in CAMERAS:
        text = cameras[cam]["text"]
        if why:
            text = text.replace(why, "").strip(" ;")
        if text:
            notes.append(f"{_CAMERA_NAMES[cam]}: {text}")
    return " ".join([NO_VALUE_ERROR, *([why] if why else []), *notes])


def _head(
    *,
    run: int,
    origin: str,
    record_number: int,
    session_id: str,
    created_utc: str,
    app: AppInfo,
    versions: Mapping[str, str],
) -> dict[str, Any]:
    if origin not in ORIGINS:
        raise ValueError(f"bad origin {origin!r}: give one of {', '.join(ORIGINS)}")
    if isinstance(run, bool) or not isinstance(run, int) or run < 1:
        raise ValueError(f"bad run number {run!r}")
    return {
        "format": FORMAT_ANALYSIS,
        "format_version": ANALYSIS_FORMAT_VERSION,
        "record": int(record_number),
        "session_id": str(session_id),
        "run": run,
        "origin": origin,
        "created_utc": created_utc,
        "app": app.to_json(),
        "analysis_version": str(versions.get("analysis_version", "")),
        "settings_version": str(versions.get("settings_version", "")),
        "detector": str(versions.get("detector", "")),
        "detector_version": str(versions.get("detector_version", "")),
    }


def result_versions(result: AnalysisResult) -> dict[str, str]:
    """The four version fields of a result (section 12.3)."""
    return {
        "analysis_version": str(result.analysis_version),
        "settings_version": str(result.settings_version),
        "detector": str(result.detector),
        "detector_version": str(result.detector_version),
    }


def current_versions(detector: Any = None, settings_version: str | None = None) -> dict[str, str]:
    """The version fields that ``analyse_record`` gives with this detector (``None``: the first
    detector) and these settings (``None``: the version of the default settings). The command
    uses them for the rule of a newer analysis and for a failed result."""
    from flopshot.analysis.detect import ClassicDetector
    from flopshot.analysis.pipeline import ANALYSIS_VERSION

    detector = detector or ClassicDetector()
    return {
        "analysis_version": ANALYSIS_VERSION,
        "settings_version": settings_version or SETTINGS_VERSION,
        "detector": str(detector.name),
        "detector_version": str(detector.version),
    }


def to_json(
    result: AnalysisResult,
    run: int,
    origin: str,
    *,
    record_number: int,
    session_id: str,
    created_utc: str,
    app: AppInfo,
    clock: ClockInfo | None = None,
    duration_ms: int | None = None,
) -> dict[str, Any]:
    """The JSON object of ``analysis.json`` (or ``analysis_<run>.json``) for a result of
    ``analyse_record``.

    ``record_number``, ``session_id``: of the record (``ShotRecord.number``,
    ``ShotRecord.session_id``). ``clock``: the relation of the clocks of the record (for
    ``times.impact_utc``). ``duration_ms``: the time of the calculation.
    """
    head = _head(
        run=run,
        origin=origin,
        record_number=record_number,
        session_id=session_id,
        created_utc=created_utc,
        app=app,
        versions=result_versions(result),
    )
    shot = _shot(result)
    cameras = _cameras(result)
    word = result_word(shot)
    level = result.level_reference
    path = ball_path(result.fit)
    sources = club_speed_sources(getattr(result, "club_fusion", None))
    delivery = club_delivery(getattr(result, "club_delivery", None))
    return {
        **head,
        "calibration_id": None if result.calibration_id is None else str(result.calibration_id),
        "session_calibration_id": (
            None if result.session_calibration_id is None else str(result.session_calibration_id)
        ),
        "level_reference": None if level is None else str(level),
        "pointing_sigma_deg": _num(result.pointing_sigma_deg),
        "result": word,
        "error": (
            _no_value_error(cameras, getattr(result.fit, "reason", None))
            if word == RESULT_FAILED
            else None
        ),
        "cameras_used": [c for c in CAMERAS if c in tuple(result.cameras_used or ())],
        "cameras": cameras,
        "times": _times(result, clock, duration_ms),
        "ball_at_rest": _ball_at_rest(result),
        **({} if path is None else {"ball_path": path}),
        "shot": shot,
        "radar": _radar(getattr(result, "radar", None)),
        "comparison": {
            "radar_ball_difference": _num(getattr(result.club, "radar_ball_difference", None)),
            "radar_club_difference": _num(getattr(result.club, "radar_club_difference", None)),
        },
        **({} if sources is None else {"club_speed_sources": sources}),
        **({} if delivery is None else {"club": delivery}),
        "quality": _quality(result),
    }


def failed_json(
    error: str,
    run: int,
    origin: str,
    *,
    record_number: int,
    session_id: str,
    created_utc: str,
    app: AppInfo,
    versions: Mapping[str, str],
    duration_ms: int | None = None,
) -> dict[str, Any]:
    """The JSON object of a failed result: the analysis stopped with an exception, or the
    record could not be read (section 12.1). All values have the status ``"none"``.
    ``versions``: the version fields of the analysis that the caller ran
    (``current_versions``)."""
    head = _head(
        run=run,
        origin=origin,
        record_number=record_number,
        session_id=session_id,
        created_utc=created_utc,
        app=app,
        versions=versions,
    )
    return {
        **head,
        "calibration_id": None,
        "session_calibration_id": None,
        "level_reference": None,
        "pointing_sigma_deg": None,
        "result": RESULT_FAILED,
        "error": str(error).strip() or "The analysis stopped with an error.",
        "cameras_used": [],
        "cameras": {
            c: {"frames": [], "ball_images": 0, "club_images": 0, "text": ""} for c in CAMERAS
        },
        "times": _times(None, None, duration_ms),
        "ball_at_rest": _no_ball_at_rest(),
        "shot": {k: none_value() for k in SHOT_KEYS},
        "radar": _radar(None),
        "comparison": {"radar_ball_difference": None, "radar_club_difference": None},
        "quality": {"examined": [], "flags": []},
    }


__all__ = [
    "NO_VALUE_ERROR",
    "ball_path",
    "club_delivery",
    "club_speed_sources",
    "RESULT_FAILED",
    "RESULT_OK",
    "RESULT_PARTIAL",
    "current_versions",
    "failed_json",
    "none_value",
    "result_versions",
    "result_word",
    "to_json",
    "value_object",
]
