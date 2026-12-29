"""The session settings of the tee watcher: session.json ``settings.tee_watch`` (shot record
format section 6.1; issues #53 and #54). Pure conversion, and one writer function.

    "tee_watch": {"enabled": true,
                  "zones": {"a": {"cx": 640.0, "cy": 520.0, "r": 60.0}},
                  "ball_r_min_px": 6.0, "ball_r_max_px": 60.0, "still_s": 1.0,
                  "still_px": 2.0, "stale_s": 0.5, "lit": true, "flash_min_delta": 8.0,
                  "ball_r_ref_px": {"a": 21.5}, "image_sizes": {"a": [1280, 720]},
                  "rotations": {"a": 180}}

A value that is not there or not correct gets the default of ``TeeWatchConfig`` (the reader
gives a text for each one). Without ``tee_watch`` the tee watcher is off. Files of the first
tee watcher build have no ``ball_r_ref_px`` and no ``image_sizes``: empty. Files from before
the camera rotation have no ``rotations`` (the rotation of each camera when its zone was
saved): empty, and the core does not compare the rotation of these zones.

The camera delay of the watch frames (frame time minus camera trigger, measured with the shot
records) is a separate key, ``settings.tee_watch_camera_delay_ms`` (``{"a": 30.2}``), so that
a change of the tee watcher settings does not remove it. Its source is in
``settings.tee_watch_camera_delay_source`` (``{"a": {"mode": "trigger", "camera": "..."}}``:
the camera mode and the camera identity, serial, USB path or name). The core uses a delay in
the next session too (``latest_camera_delays``), but only for the same camera mode and the
same camera (review N7). A delay without a source is not used in another session.

The still time is clamped to the range of the detector (``teewatch.limits``, review N17).
"""

from __future__ import annotations

import dataclasses
import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flopshot.storage import names
from flopshot.storage.model import SessionInfo, synthetic_mark
from flopshot.teewatch.limits import STILL_S_MAX, STILL_S_MIN, checked_rotation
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
#: The key of their sources (camera mode and camera identity, per camera).
CAMERA_DELAY_SOURCE_KEY = "tee_watch_camera_delay_source"
#: A camera delay outside this range (ms) is not used.
CAMERA_DELAY_MAX_MS = 1000.0
#: ``latest_camera_delays`` reads at most this many earlier sessions.
DELAY_SEARCH_SESSIONS = 20
#: The largest image side (pixels) that ``image_sizes`` accepts.
IMAGE_SIDE_MAX = 20000


def zones_for_record(
    tee: Mapping[str, Any], camera_settings: Mapping[str, Mapping[str, Any] | None]
) -> dict[str, Any]:
    """The zones (as in the file) of ``settings.tee_watch`` that fit the images of one record.

    session.json has one zone for each camera, but the rotation of a camera can change in the
    session (issue #556). ``camera_settings``: ``ShotRecord.camera_settings``. A zone that was
    saved with another rotation than that of the record is at the wrong place: it is left out. If
    one of the two rotations is not known, the zone stays."""
    zones, rotations = tee.get("zones"), tee.get("rotations")
    if not isinstance(zones, Mapping):
        return {}
    out: dict[str, Any] = {}
    for camera in CAMERAS:
        if camera not in zones:
            continue
        saved = checked_rotation(rotations.get(camera)) if isinstance(rotations, Mapping) else None
        settings = camera_settings.get(camera)
        of_record = (
            checked_rotation(settings.get("rotation")) if isinstance(settings, Mapping) else None
        )
        if saved is None or of_record is None or saved == of_record:
            out[camera] = zones[camera]
    return out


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
    out["rotations"] = {camera: int(r) for camera, r in sorted(config.rotations.items())}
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
        if name == "still_s" and not STILL_S_MIN <= value <= STILL_S_MAX:
            # As the detector (review N17): the shown value is the value that it uses.
            clamped = min(max(value, STILL_S_MIN), STILL_S_MAX)
            problems.append(f"{TEE_SETTINGS_KEY}.still_s {value} is out of range: {clamped}")
            value = clamped
        changes[name] = value
    if "lit" in d:
        if isinstance(d.get("lit"), bool):
            changes["lit"] = d["lit"]
        else:
            problems.append(f"{TEE_SETTINGS_KEY}.lit is not true or false")
    changes["ball_r_ref_px"] = _radii(d.get("ball_r_ref_px"), problems)
    changes["image_sizes"] = _sizes(d.get("image_sizes"), problems)
    changes["rotations"] = _rotations(d.get("rotations"), problems)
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


def _rotations(value: Any, problems: list[str]) -> dict[CameraId, int]:
    out: dict[CameraId, int] = {}
    for camera, rotation in _camera_map(value, "rotations", problems).items():
        good = checked_rotation(rotation)
        if camera not in CAMERAS or good is None:
            problems.append(f"{TEE_SETTINGS_KEY}.rotations.{camera} is not 0 or 180")
            continue
        out["a" if camera == "a" else "b"] = good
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


@dataclass(frozen=True, slots=True)
class DelaySource:
    """Where a camera delay was measured: the camera mode and the camera identity (serial,
    USB path or name; None if not known)."""

    mode: str
    camera: str | None


def camera_delay_sources_from_json(d: Any) -> dict[CameraId, DelaySource]:
    """The sources of ``settings.tee_watch_camera_delay_source``; bad values are left out."""
    out: dict[CameraId, DelaySource] = {}
    if not isinstance(d, Mapping):
        return out
    for camera, value in d.items():
        if camera not in CAMERAS or not isinstance(value, Mapping):
            continue
        mode, ident = value.get("mode"), value.get("camera")
        if not isinstance(mode, str) or not (ident is None or isinstance(ident, str)):
            continue
        out["a" if camera == "a" else "b"] = DelaySource(mode, ident)
    return out


def read_camera_delay_sources(info: SessionInfo) -> dict[CameraId, DelaySource]:
    settings = info.extra.get("settings")
    if not isinstance(settings, Mapping):
        return {}
    return camera_delay_sources_from_json(settings.get(CAMERA_DELAY_SOURCE_KEY))


def with_camera_delays(
    extra: Mapping[str, Any],
    delays: Mapping[str, float],
    sources: Mapping[str, DelaySource] | None = None,
) -> dict[str, Any]:
    """A copy of ``SessionInfo.extra`` with ``settings.tee_watch_camera_delay_ms`` (and
    ``settings.tee_watch_camera_delay_source`` if ``sources`` is given)."""
    new = dict(extra)
    settings = dict(new.get("settings") or {})
    settings[CAMERA_DELAY_KEY] = {c: round(float(v), 3) for c, v in sorted(delays.items())}
    if sources is not None:
        settings[CAMERA_DELAY_SOURCE_KEY] = {
            c: {"mode": src.mode, "camera": src.camera} for c, src in sorted(sources.items())
        }
    new["settings"] = settings
    return new


DelayFilter = Callable[[CameraId, DelaySource | None], bool]


def camera_delay_candidates(
    data_root: Path, exclude: Path | None = None
) -> dict[CameraId, list[tuple[float, DelaySource | None]]]:
    """The camera delays (ms) and their sources of the earlier sessions in ``data_root``, for
    each camera, the newest first. Reads at most ``DELAY_SEARCH_SESSIONS`` session.json
    files of real sessions: a synthetic session (format section 6.1) does not count. Never
    raises."""
    out: dict[CameraId, list[tuple[float, DelaySource | None]]] = {}
    for settings in _recent_settings(data_root, exclude):
        delays = camera_delays_from_json(settings.get(CAMERA_DELAY_KEY))
        sources = camera_delay_sources_from_json(settings.get(CAMERA_DELAY_SOURCE_KEY))
        for camera, value in delays.items():
            out.setdefault(camera, []).append((value, sources.get(camera)))
    return out


def _recent_settings(data_root: Path, exclude: Path | None) -> list[Mapping[str, Any]]:
    try:
        folders = sorted(
            (p for p in Path(data_root).iterdir() if p.is_dir() and p != exclude),
            key=lambda p: p.name,
            reverse=True,
        )
    except OSError:
        return []
    out: list[Mapping[str, Any]] = []
    real = 0
    for folder in folders:
        if real >= DELAY_SEARCH_SESSIONS:
            break
        try:
            data = json.loads((folder / names.SESSION_JSON).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            real += 1
            continue
        if isinstance(data, dict) and synthetic_mark(data) is not None:
            continue  # a synthetic session has no camera delay (format section 6.1)
        real += 1
        settings = data.get("settings") if isinstance(data, dict) else None
        if isinstance(settings, Mapping):
            out.append(settings)
    return out


def latest_camera_delays(
    data_root: Path, exclude: Path | None = None, accept: DelayFilter | None = None
) -> dict[CameraId, float]:
    """For each camera, the camera delay of the newest earlier session in ``data_root`` that
    has one (the session folder names start with the date and time) and whose source
    ``accept`` accepts (without ``accept``: all). Reads at most ``DELAY_SEARCH_SESSIONS``
    session.json files. Empty if none; never raises."""
    found: dict[CameraId, float] = {}
    for camera, items in camera_delay_candidates(data_root, exclude).items():
        for value, source in items:
            if accept is None or accept(camera, source):
                found[camera] = value
                break
    return found
