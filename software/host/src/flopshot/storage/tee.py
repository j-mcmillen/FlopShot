"""The session settings of the tee watcher: session.json ``settings.tee_watch`` (shot record
format section 6.1; issues #53 and #54). Pure conversion, and one writer function.

    "tee_watch": {"enabled": true,
                  "zones": {"a": {"cx": 640.0, "cy": 520.0, "r": 60.0}},
                  "ball_r_min_px": 6.0, "ball_r_max_px": 60.0, "still_s": 1.0,
                  "still_px": 2.0, "stale_s": 0.5, "lit": true, "flash_min_delta": 8.0,
                  "ball_r_ref_px": {"a": 21.5}, "image_sizes": {"a": [1280, 720]}}

A value that is not there or not correct gets the default of ``TeeWatchConfig`` (the reader
gives a text for each one). Without ``tee_watch`` the tee watcher is off. Files of the first
tee watcher build have no ``ball_r_ref_px`` and no ``image_sizes``: empty.

The camera delay of the watch frames (frame time minus camera trigger, measured with the shot
records) is a separate key, ``settings.tee_watch_camera_delay_ms`` (``{"a": 30.2}``), so that
a change of the tee watcher settings does not remove it. The core uses it in the next session
too (``latest_camera_delays``).
"""

from __future__ import annotations

import dataclasses
import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from flopshot.storage import names
from flopshot.storage.model import SessionInfo
from flopshot.teewatch.types import CameraId, TeeWatchConfig, TeeZone

#: The key in session.json ``settings``.
TEE_SETTINGS_KEY = "tee_watch"
#: The number fields of ``TeeWatchConfig`` in session.json (all more than 0).
NUMBER_FIELDS = (
    "ball_r_min_px",
    "ball_r_max_px",
    "still_s",
    "still_px",
    "stale_s",
    "flash_min_delta",
)
CAMERAS: tuple[CameraId, ...] = ("a", "b")
#: The key of the camera delays in session.json ``settings`` (milliseconds, per camera).
CAMERA_DELAY_KEY = "tee_watch_camera_delay_ms"
#: A camera delay outside this range (ms) is not used.
CAMERA_DELAY_MAX_MS = 1000.0
#: ``latest_camera_delays`` reads at most this many earlier sessions.
DELAY_SEARCH_SESSIONS = 20
#: The largest image side (pixels) that ``image_sizes`` accepts.
IMAGE_SIDE_MAX = 20000


def tee_settings_to_json(enabled: bool, config: TeeWatchConfig) -> dict[str, Any]:
    zones = {
        camera: {"cx": float(z.cx), "cy": float(z.cy), "r": float(z.r)}
        for camera, z in sorted(config.zones.items())
    }
    out: dict[str, Any] = {"enabled": bool(enabled), "zones": zones}
    for name in NUMBER_FIELDS:
        out[name] = float(getattr(config, name))
    out["lit"] = bool(config.lit)
    out["ball_r_ref_px"] = {camera: float(r) for camera, r in sorted(config.ball_r_ref_px.items())}
    out["image_sizes"] = {
        camera: [int(w), int(h)] for camera, (w, h) in sorted(config.image_sizes.items())
    }
    return out


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _zone(value: Any) -> TeeZone | None:
    if not isinstance(value, Mapping):
        return None
    cx, cy, r = (_number(value.get(k)) for k in ("cx", "cy", "r"))
    if cx is None or cy is None or r is None or r <= 0:
        return None
    return TeeZone(cx, cy, r)


def tee_settings_from_json(d: Any) -> tuple[bool, TeeWatchConfig, list[str]]:
    """``enabled``, the config and the problems in words (bad values use the default)."""
    default = TeeWatchConfig()
    if d is None:
        return False, default, []
    if not isinstance(d, Mapping):
        return False, default, [f"{TEE_SETTINGS_KEY} is not an object: the tee watcher is off"]
    problems: list[str] = []
    enabled = d.get("enabled")
    if not isinstance(enabled, bool):
        problems.append(f"{TEE_SETTINGS_KEY}.enabled is not true or false: off")
        enabled = False
    zones: dict[CameraId, TeeZone] = {}
    raw_zones = d.get("zones")
    if raw_zones is not None and not isinstance(raw_zones, Mapping):
        problems.append(f"{TEE_SETTINGS_KEY}.zones is not an object")
        raw_zones = None
    for camera, value in (raw_zones or {}).items():
        zone = _zone(value)
        if camera not in CAMERAS or zone is None:
            problems.append(f"{TEE_SETTINGS_KEY}.zones.{camera} is not a correct zone")
            continue
        zones["a" if camera == "a" else "b"] = zone
    changes: dict[str, Any] = {"zones": zones}
    for name in NUMBER_FIELDS:
        if name not in d:
            continue
        value = _number(d.get(name))
        if value is None or value <= 0:
            problems.append(f"{TEE_SETTINGS_KEY}.{name} is not a number above 0")
            continue
        changes[name] = value
    if "lit" in d:
        if isinstance(d.get("lit"), bool):
            changes["lit"] = d["lit"]
        else:
            problems.append(f"{TEE_SETTINGS_KEY}.lit is not true or false")
    changes["ball_r_ref_px"] = _radii(d.get("ball_r_ref_px"), problems)
    changes["image_sizes"] = _sizes(d.get("image_sizes"), problems)
    config = dataclasses.replace(default, **changes)
    if config.ball_r_min_px >= config.ball_r_max_px:
        problems.append(f"{TEE_SETTINGS_KEY}: ball_r_min_px is not less than ball_r_max_px")
        config = dataclasses.replace(
            config, ball_r_min_px=default.ball_r_min_px, ball_r_max_px=default.ball_r_max_px
        )
    return enabled, config, problems


def _camera_map(value: Any, name: str, problems: list[str]) -> Mapping[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        problems.append(f"{TEE_SETTINGS_KEY}.{name} is not an object")
        return {}
    return value


def _radii(value: Any, problems: list[str]) -> dict[CameraId, float]:
    out: dict[CameraId, float] = {}
    for camera, r in _camera_map(value, "ball_r_ref_px", problems).items():
        number = _number(r)
        if camera not in CAMERAS or number is None or number <= 0:
            problems.append(f"{TEE_SETTINGS_KEY}.ball_r_ref_px.{camera} is not correct")
            continue
        out["a" if camera == "a" else "b"] = number
    return out


def _sizes(value: Any, problems: list[str]) -> dict[CameraId, tuple[int, int]]:
    out: dict[CameraId, tuple[int, int]] = {}
    for camera, size in _camera_map(value, "image_sizes", problems).items():
        ok = (
            camera in CAMERAS
            and isinstance(size, list | tuple)
            and len(size) == 2
            and all(
                isinstance(v, int) and not isinstance(v, bool) and 0 < v <= IMAGE_SIDE_MAX
                for v in size
            )
        )
        if not ok:
            problems.append(f"{TEE_SETTINGS_KEY}.image_sizes.{camera} is not [width, height]")
            continue
        out["a" if camera == "a" else "b"] = (int(size[0]), int(size[1]))
    return out


def read_tee_settings(info: SessionInfo) -> tuple[bool, TeeWatchConfig, list[str]] | None:
    """The tee watcher settings of a session, or None if session.json has none."""
    settings = info.extra.get("settings")
    if not isinstance(settings, Mapping) or TEE_SETTINGS_KEY not in settings:
        return None
    return tee_settings_from_json(settings.get(TEE_SETTINGS_KEY))


def with_tee_settings(
    extra: Mapping[str, Any], enabled: bool, config: TeeWatchConfig
) -> dict[str, Any]:
    """A copy of ``SessionInfo.extra`` with ``settings.tee_watch``; the other settings stay."""
    new = dict(extra)
    settings = dict(new.get("settings") or {})
    settings[TEE_SETTINGS_KEY] = tee_settings_to_json(enabled, config)
    new["settings"] = settings
    return new


# --------------------------------------------------------------------------- camera delays


def camera_delays_from_json(d: Any) -> dict[CameraId, float]:
    """The camera delays (ms) of ``settings.tee_watch_camera_delay_ms``; bad values are left
    out (a delay is only a help: the core finds the phase of the watch frames also without)."""
    out: dict[CameraId, float] = {}
    if not isinstance(d, Mapping):
        return out
    for camera, value in d.items():
        number = _number(value)
        if camera in CAMERAS and number is not None and 0 <= number < CAMERA_DELAY_MAX_MS:
            out["a" if camera == "a" else "b"] = number
    return out


def read_camera_delays(info: SessionInfo) -> dict[CameraId, float]:
    settings = info.extra.get("settings")
    if not isinstance(settings, Mapping):
        return {}
    return camera_delays_from_json(settings.get(CAMERA_DELAY_KEY))


def with_camera_delays(extra: Mapping[str, Any], delays: Mapping[str, float]) -> dict[str, Any]:
    """A copy of ``SessionInfo.extra`` with ``settings.tee_watch_camera_delay_ms``."""
    new = dict(extra)
    settings = dict(new.get("settings") or {})
    settings[CAMERA_DELAY_KEY] = {c: round(float(v), 3) for c, v in sorted(delays.items())}
    new["settings"] = settings
    return new


def latest_camera_delays(data_root: Path, exclude: Path | None = None) -> dict[CameraId, float]:
    """The camera delays of the newest earlier session in ``data_root`` that has them (the
    session folder names start with the date and time). Reads at most
    ``DELAY_SEARCH_SESSIONS`` session.json files. Empty if none; never raises."""
    try:
        folders = sorted(
            (p for p in Path(data_root).iterdir() if p.is_dir() and p != exclude),
            key=lambda p: p.name,
            reverse=True,
        )
    except OSError:
        return {}
    for folder in folders[:DELAY_SEARCH_SESSIONS]:
        try:
            data = json.loads((folder / names.SESSION_JSON).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        settings = data.get("settings") if isinstance(data, dict) else None
        if isinstance(settings, Mapping):
            delays = camera_delays_from_json(settings.get(CAMERA_DELAY_KEY))
            if delays:
                return delays
    return {}
