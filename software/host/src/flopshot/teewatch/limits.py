"""The allowed ranges of the tee watcher settings (review finding m2). Qt-free.

``checked_config`` gives a ``TeeWatchConfig`` with each value in its range: a value out of
its range is clamped, a value that is not a finite number takes the default. The detector
(``TeeWatcher.configure``) and the UI (the remembered settings, ui/tee_settings.py) use it.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from typing import Any

from flopshot.teewatch.types import CameraId, TeeWatchConfig, TeeZone

CAMERAS: tuple[CameraId, ...] = ("a", "b")

#: Still time (s): the settings window gives the same range.
STILL_S_MIN = 0.5
STILL_S_MAX = 3.0
#: Still distance (px).
STILL_PX_MIN = 0.5
STILL_PX_MAX = 10.0
#: Strobe light level that shows a watch flash (grey levels).
FLASH_MIN_DELTA_MIN = 1.0
#: Ball radius values (px), also the measured reference radius.
BALL_R_MAX_PX = 400.0
#: Largest image side (px) of a remembered image size.
IMAGE_SIDE_MAX_PX = 65535
#: The rotations of a camera (degrees; the same values as cameras/rotation.py).
ROTATIONS: tuple[int, ...] = (0, 180)


def finite(value: Any) -> bool:
    """True for an int or float (not a bool) that is finite."""
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _clamped(value: float, low: float, high: float) -> float:
    return min(max(float(value), low), high)


def checked_zone(zone: Any) -> TeeZone | None:
    """The zone with float values, or None if it is not a correct zone."""
    if not isinstance(zone, TeeZone):
        return None
    if not (finite(zone.cx) and finite(zone.cy) and finite(zone.r)) or zone.r <= 0:
        return None
    return TeeZone(float(zone.cx), float(zone.cy), float(zone.r))


def checked_size(value: Any) -> tuple[int, int] | None:
    """(width, height) as two positive integers, or None."""
    if not isinstance(value, tuple | list) or len(value) != 2:
        return None
    out: list[int] = []
    for item in value:
        if not finite(item) or float(item) != int(item):
            return None
        side = int(item)
        if not 0 < side <= IMAGE_SIDE_MAX_PX:
            return None
        out.append(side)
    return out[0], out[1]


def checked_rotation(value: Any) -> int | None:
    """The rotation of a camera (0 or 180 degrees) as an int, or None."""
    if not finite(value) or float(value) != int(value):
        return None
    return int(value) if int(value) in ROTATIONS else None


def checked_config(config: TeeWatchConfig) -> tuple[TeeWatchConfig, list[str]]:
    """The config with each value in its range, and a text for each value that changed."""
    default = TeeWatchConfig()
    problems: list[str] = []
    values: dict[str, Any] = {}

    def number(name: str, low: float, high: float) -> None:
        value = getattr(config, name)
        if not finite(value):
            problems.append(f"bad {name} {value!r}: the default {getattr(default, name)!r}")
            values[name] = getattr(default, name)
            return
        clamped = _clamped(value, low, high)
        if clamped != value:
            problems.append(f"{name} {value!r} is out of range: {clamped!r} is used")
        values[name] = clamped

    number("still_s", STILL_S_MIN, STILL_S_MAX)
    number("still_px", STILL_PX_MIN, STILL_PX_MAX)
    number("flash_min_delta", FLASH_MIN_DELTA_MIN, math.inf)
    for name in ("ball_r_min_px", "ball_r_max_px", "stale_s"):
        value = getattr(config, name)
        ok = finite(value) and value > 0
        if ok and name.startswith("ball_r") and value > BALL_R_MAX_PX:
            ok = False
        if ok:
            values[name] = float(value)
        else:
            problems.append(f"bad {name} {value!r}: the default {getattr(default, name)!r}")
            values[name] = getattr(default, name)
    if values["ball_r_min_px"] >= values["ball_r_max_px"]:
        problems.append("ball_r_min_px is not less than ball_r_max_px: the defaults")
        values["ball_r_min_px"] = default.ball_r_min_px
        values["ball_r_max_px"] = default.ball_r_max_px

    zones: dict[CameraId, TeeZone] = {}
    raw_zones = config.zones if isinstance(config.zones, Mapping) else {}
    for cam, zone in raw_zones.items():
        good = checked_zone(zone)
        if cam in CAMERAS and good is not None:
            zones[cam] = good
        else:
            problems.append(f"bad zone {zone!r} for camera {cam!r}: ignored")

    refs: dict[CameraId, float] = {}
    raw_refs = config.ball_r_ref_px if isinstance(config.ball_r_ref_px, Mapping) else {}
    for cam, r in raw_refs.items():
        if cam in CAMERAS and finite(r) and 0 < r <= BALL_R_MAX_PX:
            refs[cam] = float(r)
        else:
            problems.append(f"bad ball radius {r!r} for camera {cam!r}: ignored")

    sizes: dict[CameraId, tuple[int, int]] = {}
    raw_sizes = config.image_sizes if isinstance(config.image_sizes, Mapping) else {}
    for cam, size in raw_sizes.items():
        good_size = checked_size(size)
        if cam in CAMERAS and good_size is not None:
            sizes[cam] = good_size
        else:
            problems.append(f"bad image size {size!r} for camera {cam!r}: ignored")

    rotations: dict[CameraId, int] = {}
    raw_rotations = config.rotations if isinstance(config.rotations, Mapping) else {}
    for cam, rotation in raw_rotations.items():
        good_rotation = checked_rotation(rotation)
        if cam in CAMERAS and good_rotation is not None:
            rotations[cam] = good_rotation
        else:
            problems.append(f"bad rotation {rotation!r} for camera {cam!r}: ignored")

    out = dataclasses.replace(
        config,
        zones=zones,
        ball_r_ref_px=refs,
        image_sizes=sizes,
        rotations=rotations,
        lit=bool(config.lit),
        **values,
    )
    return out, problems
