"""Hint texts of the tee watcher (ASD-STE100 style, short).

The directions are image directions: left, right, up and down in the image of camera A (of
camera B when camera A has no zone). They are not directions on the mat: the owner learns the
relation once for his setup.
"""

from __future__ import annotations

from flopshot.teewatch.types import CameraId, TeeState

# An offset on one axis smaller than this (mm, after rounding) is not in the hint.
HINT_MIN_MM = 2.0

HINT_NO_BALL = "Put a ball on the tee"
HINT_MOVING = "Keep the ball still"
HINT_SEVERAL = "More than one ball in the zone"
HINT_DARK = "No light in the tee zone"
HINT_INTO_ZONE = "Move the ball into the tee zone"
HINT_HAND = "Take your hand away from the ball"


def stale_hint(camera: CameraId) -> str:
    return f"No frames from camera {camera.upper()}"


def flash_missed_hint(camera: CameraId) -> str:
    return f"Camera {camera.upper()} did not see the last watch flashes"


def move_hint(dx_mm: float, dy_mm: float) -> str:
    """The hint that moves a ball at offset (dx_mm, dy_mm) to the zone centre.

    +x is right in the image, +y is down. A ball right of the centre must move left.
    """
    parts: list[str] = []
    x = round(abs(dx_mm))
    y = round(abs(dy_mm))
    if x >= HINT_MIN_MM:
        parts.append(f"{x} mm {'left' if dx_mm > 0 else 'right'}")
    if y >= HINT_MIN_MM:
        parts.append(f"{y} mm {'up' if dy_mm > 0 else 'down'}")
    if not parts:
        return HINT_INTO_ZONE
    return "Move the ball " + " and ".join(parts)


def hint_for(
    state: TeeState,
    offset: tuple[float, float] | None,
    stale_camera: CameraId | None = None,
    *,
    hand: bool = False,
    flash_missed: bool = False,
    reason: str = "",
) -> str:
    """The hint for a status. ``offset``: the ball offset (mm) in the image of the hint
    camera, or None if that camera does not see one ball. ``hand``: a camera sees a hand on
    the ball (or the scene around the ball moves). ``flash_missed``: the stale camera gives
    frames, but without a watch flash. ``reason``: why a camera is dark (for
    example a wrong image size), shown in place of the dark hint."""
    if state == "stale" and stale_camera is not None:
        return flash_missed_hint(stale_camera) if flash_missed else stale_hint(stale_camera)
    if state == "dark":
        return reason or HINT_DARK
    if state == "several":
        return HINT_SEVERAL
    if state == "no_ball":
        return HINT_NO_BALL
    if state == "outside":
        return HINT_INTO_ZONE if offset is None else move_hint(*offset)
    if state == "moving":
        return HINT_HAND if hand else HINT_MOVING
    return ""
