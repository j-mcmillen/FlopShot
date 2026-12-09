"""The session settings of the tee watcher: session.json ``settings.tee_watch`` (shot record
format section 6.1; issues #53 and #54). Pure conversion, and one writer function.

    "tee_watch": {"enabled": true,
                  "zones": {"a": {"cx": 640.0, "cy": 520.0, "r": 60.0}},
                  "ball_r_min_px": 6.0, "ball_r_max_px": 60.0, "still_s": 1.0,
                  "still_px": 2.0, "stale_s": 0.5, "lit": true, "flash_min_delta": 8.0}

A value that is not there or not correct gets the default of ``TeeWatchConfig`` (the reader
gives a text for each one). Without ``tee_watch`` the tee watcher is off.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from typing import Any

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


def tee_settings_to_json(enabled: bool, config: TeeWatchConfig) -> dict[str, Any]:
    zones = {
        camera: {"cx": float(z.cx), "cy": float(z.cy), "r": float(z.r)}
        for camera, z in sorted(config.zones.items())
    }
    out: dict[str, Any] = {"enabled": bool(enabled), "zones": zones}
    for name in NUMBER_FIELDS:
        out[name] = float(getattr(config, name))
    out["lit"] = bool(config.lit)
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
    config = dataclasses.replace(default, **changes)
    if config.ball_r_min_px >= config.ball_r_max_px:
        problems.append(f"{TEE_SETTINGS_KEY}: ball_r_min_px is not less than ball_r_max_px")
        config = dataclasses.replace(
            config, ball_r_min_px=default.ball_r_min_px, ball_r_max_px=default.ball_r_max_px
        )
    return enabled, config, problems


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
