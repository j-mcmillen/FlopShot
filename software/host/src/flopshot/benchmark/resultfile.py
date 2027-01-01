"""The JSON object of ``analysis.json`` from a result (shot record format, sections 12.3 to
12.7; vision-design.md section 8.9).

Vision 4 gives ``flopshot.analysis.result`` for this (``to_json``). Until then the benchmark
makes the object itself from the names of the result interface (``interface.py``). The file
name and the write rule are in ``flopshot.storage.results``, shared with the replay tool and
the app.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np

from flopshot.analysis.result import ball_path, club_speed_sources
from flopshot.benchmark.interface import CAMERAS, cameras_used, result_versions, value_of
from flopshot.benchmark.targets import SHOT_KEYS
from flopshot.link.clock import format_utc_us
from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.model import AppInfo, ShotRecord
from flopshot.storage.results import ANALYSIS_FORMAT_VERSION, FORMAT_ANALYSIS, ORIGINS

#: The keys of ``radar`` (shot record format, section 12.7).
RADAR_KEYS = ("club_speed_mps", "ball_speed_mps")


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _vec(v: Any) -> list[float | None] | None:
    if v is None:
        return None
    return [_num(x) for x in np.asarray(v, dtype=np.float64).reshape(-1)]


def _none_value() -> dict[str, Any]:
    return {
        "value": None,
        "uncertainty": None,
        "status": "none",
        "confidence": None,
        "method": None,
    }


def _shot(result: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in SHOT_KEYS:
        v = value_of(result, key)
        if v.status == "none":
            out[key] = _none_value()
        else:
            out[key] = {
                "value": v.value,
                "uncertainty": v.uncertainty,
                "status": v.status,
                "confidence": v.confidence,
                "method": v.method,
            }
    return out


def _radar(radar: Any) -> dict[str, Any]:
    """``radar`` from the ``RadarValues`` of the result (vision-design.md sections 8.6 and
    8.9): status ``measured`` or ``none``, confidence null."""
    out: dict[str, Any] = {}
    for key in RADAR_KEYS:
        value = _num(getattr(radar, key, None)) if radar is not None else None
        if value is None:
            out[key] = _none_value()
            continue
        sigma = _num(getattr(radar, key.replace("_mps", "_sigma_mps"), None))
        out[key] = {
            "value": value,
            "uncertainty": sigma,
            "status": "measured",
            "confidence": None,
            "method": "radar",
        }
    return out


def _cameras(result: Any) -> dict[str, Any]:
    detections = getattr(result, "detections", None) or ()
    text = getattr(result, "camera_text", None) or {}
    out: dict[str, Any] = {}
    for cam in CAMERAS:
        mine = [d for d in detections if getattr(d, "camera", None) == cam]
        out[cam] = {
            "frames": sorted({int(d.frame) for d in mine}),
            "ball_images": sum(len(getattr(d, "balls", ()) or ()) for d in mine),
            "club_images": sum(len(getattr(d, "clubs", ()) or ()) for d in mine),
            "text": str(text.get(cam, "")) if isinstance(text, Mapping) else "",
        }
    return out


def _times(result: Any, record: ShotRecord, duration_ms: int | None) -> dict[str, Any]:
    assoc = getattr(result, "association", None)
    positions = getattr(result, "positions", None)
    used = {getattr(p, FLASH_KEY, None) for p in (getattr(positions, "moving", None) or ())}
    flash_us = [
        int(f.start_us)
        for f in (getattr(assoc, "flashes", None) or ())
        if getattr(f, FLASH_KEY, None) in used
    ]
    fit = getattr(result, "fit", None)
    club = getattr(result, "club", None)
    impact_us = _num(getattr(club, "impact_us", None))
    impact_utc = None
    if impact_us is not None and record.clock is not None:
        impact_utc = format_utc_us(round(impact_us) + int(record.clock.offset_us))
    return {
        "flash_us": flash_us,
        "launch_us": _num(getattr(fit, "launch_us", None)),
        "impact_us": impact_us,
        "impact_utc": impact_utc,
        "mic_difference_us": _num(getattr(club, "mic_difference_us", None)),
        "duration_ms": duration_ms,
    }


def _ball_at_rest(result: Any) -> dict[str, Any]:
    b = getattr(result, "ball_at_rest", None)
    if b is None:
        return {
            "position_unit_m": None,
            "position_fixture_m": None,
            "uncertainty_m": None,
            "status": "none",
            "method": None,
            "cameras": {c: None for c in CAMERAS},
        }
    cov = getattr(b, "p_unit_cov", None)
    sigma = None
    if cov is not None:
        eig = np.linalg.eigvalsh(np.asarray(cov, dtype=np.float64).reshape(3, 3))
        sigma = _num(math.sqrt(max(float(eig.max()), 0.0)))
    circles = getattr(b, "circles", None) or {}
    cams: dict[str, Any] = {}
    for cam in CAMERAS:
        c = circles.get(cam)
        cams[cam] = None if c is None else {"x": _num(c.x), "y": _num(c.y), "r": _num(c.r)}
    status = str(getattr(b, "status", "none"))
    return {
        "position_unit_m": _vec(getattr(b, "p_unit_m", None)),
        "position_fixture_m": _vec(getattr(b, "p_fixture_m", None)),
        "uncertainty_m": sigma,
        "status": status,
        "method": None if status == "none" else getattr(b, "method", None),
        "cameras": cams,
    }


def _quality(result: Any) -> dict[str, Any]:
    q = getattr(result, "quality", None)
    flags = []
    for f in getattr(q, "flags", None) or ():
        value = getattr(f, "value", None)
        if isinstance(value, float):
            value = _num(value)
        flags.append(
            {
                "name": str(f.name),
                "keys": [str(k) for k in (getattr(f, "keys", None) or ())],
                "value": value,
                "text": str(getattr(f, "text", "")),
            }
        )
    return {"examined": [str(n) for n in (getattr(q, "examined", None) or ())], "flags": flags}


def _result_word(result: Any) -> str:
    """``result`` from the values (shot record format, section 12.3)."""
    if value_of(result, "ball_speed_mps").status == "measured" and (
        value_of(result, "vla_deg").status == "measured"
    ):
        return "ok"
    if any(value_of(result, k).status != "none" for k in SHOT_KEYS):
        return "partial"
    return "failed"


def analysis_object(
    result: Any,
    *,
    run: int,
    origin: str,
    record: ShotRecord,
    created_utc: str,
    app: AppInfo,
    radar: Any = None,
    duration_ms: int | None = None,
    error: str | None = None,
    versions: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The JSON object of an analysis result file.

    ``result`` None: a failed result (an exception in the analysis) with the reason in
    ``error`` and the version fields of ``versions``. A result without a value is also
    ``"failed"``; ``error`` then tells why.
    """
    if origin not in ORIGINS:
        raise ValueError(f"bad origin {origin!r}")
    if result is None:
        v = dict(versions or {})
        word = "failed"
        ids: dict[str, Any] = {
            "calibration_id": None,
            "session_calibration_id": None,
            "level_reference": None,
            "pointing_sigma_deg": None,
        }
    else:
        v = result_versions(result)
        word = _result_word(result)
        ids = {
            "calibration_id": getattr(result, "calibration_id", None),
            "session_calibration_id": getattr(result, "session_calibration_id", None),
            "level_reference": getattr(result, "level_reference", None),
            "pointing_sigma_deg": _num(getattr(result, "pointing_sigma_deg", None)),
        }
    path = ball_path(getattr(result, "fit", None))
    sources = club_speed_sources(getattr(result, "club_fusion", None))
    if word != "failed":
        error = None
    elif not error:
        error = "The analysis gave no value."
    return {
        "format": FORMAT_ANALYSIS,
        "format_version": ANALYSIS_FORMAT_VERSION,
        "record": int(record.number),
        "session_id": record.session_id,
        "run": int(run),
        "origin": origin,
        "created_utc": created_utc,
        "app": app.to_json(),
        "analysis_version": v.get("analysis_version", ""),
        "settings_version": v.get("settings_version", ""),
        "detector": v.get("detector", ""),
        "detector_version": v.get("detector_version", ""),
        **ids,
        "result": word,
        "error": error,
        "cameras_used": [] if result is None else list(cameras_used(result)),
        "cameras": _cameras(result),
        "times": _times(result, record, duration_ms),
        "ball_at_rest": _ball_at_rest(result),
        **({} if path is None else {"ball_path": path}),
        "shot": _shot(result),
        "radar": _radar(radar),
        "comparison": {
            "radar_ball_difference": _num(
                getattr(getattr(result, "club", None), "radar_ball_difference", None)
            ),
            "radar_club_difference": _num(
                getattr(getattr(result, "club", None), "radar_club_difference", None)
            ),
        },
        **({} if sources is None else {"club_speed_sources": sources}),
        "quality": _quality(result),
    }


__all__ = ["analysis_object"]
