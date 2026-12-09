"""Ball-gone decision after a shot: from the views of the first watch frames after the shot.

All values are FIRST VALUES: check them with real shots and real false triggers.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from flopshot.teewatch.types import (
    BALL_DIAMETER_MM,
    CameraId,
    GoneResult,
    TeeStatus,
    TeeZone,
    ViewState,
)

# A ball within this distance (mm) of the ball position before the shot is "at the tee".
GONE_NEAR_MM = 5.0
# The check needs at least this many frames with light (all cameras with a zone together).
# 0.5 s of watch frames at 20 Hz with a watch flash on every 2nd frame gives 5 lit frames for
# each camera.
GONE_MIN_FRAMES = 3
# "still_there": the ball is at the tee in more than this fraction of the frames with light.
GONE_STILL_THERE_FRACTION = 0.5
# "unknown": more than this fraction of the frames are dark.
GONE_MAX_DARK_FRACTION = 0.5
# Frames kept for the check after a reset (the first ones). The core feeds 0.5 s.
GONE_MAX_FRAMES = 200


@dataclass(frozen=True, slots=True)
class Seen:
    """What one counted frame of one camera showed: its state and the ball images near the
    zone (x, y, r in pixels)."""

    camera: CameraId
    state: ViewState
    spots: tuple[tuple[float, float, float], ...]


def _targets(
    zones: Mapping[CameraId, TeeZone], before: TeeStatus | None
) -> dict[CameraId, tuple[float, float, float]]:
    """For each camera: the tee position (x, y) and the distance limit (px).

    The ball of ``before`` when that camera saw one; else the zone (centre and radius).
    """
    out: dict[CameraId, tuple[float, float, float]] = {}
    for cam, zone in zones.items():
        view = None if before is None else before.views.get(cam)
        ball = None if view is None else view.ball
        if ball is not None and ball.r > 0 and math.isfinite(ball.x) and math.isfinite(ball.y):
            px_per_mm = 2.0 * ball.r / BALL_DIAMETER_MM
            out[cam] = (ball.x, ball.y, GONE_NEAR_MM * px_per_mm)
        else:
            out[cam] = (zone.cx, zone.cy, zone.r)
    return out


def decide_gone(
    seen: Sequence[Seen], zones: Mapping[CameraId, TeeZone], before: TeeStatus | None
) -> GoneResult:
    """Decide if the ball left the tee (see ``TeeWatcher.gone``)."""
    frames = [s for s in seen if s.camera in zones]
    if not frames:
        return GoneResult("unknown", "No frames after the shot", 0)
    targets = _targets(zones, before)
    where = "at the tee position" if before is not None else "in the zone"
    dark = there = 0
    for s in frames:
        if s.state == "dark":
            dark += 1
            continue
        x, y, limit = targets[s.camera]
        if any(math.dist((x, y), (sx, sy)) <= limit for sx, sy, _ in s.spots):
            there += 1
    total = len(frames)
    usable = total - dark
    if usable == 0 or dark > GONE_MAX_DARK_FRACTION * total:
        return GoneResult("unknown", f"No light in the tee zone in {dark} of {total} frames", total)
    if usable < GONE_MIN_FRAMES:
        return GoneResult("unknown", f"Only {usable} frames with light", usable)
    if there == 0:
        return GoneResult("gone", f"No ball {where} in {usable} frames", usable)
    if there > GONE_STILL_THERE_FRACTION * usable:
        return GoneResult("still_there", f"Ball {where} in {there} of {usable} frames", usable)
    return GoneResult("unknown", f"Ball {where} in {there} of {usable} frames", usable)
