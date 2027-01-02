"""How many ball flashes have the ball in the picture, before a shot (issue #683, vision-design.md
section 8.11).

The ball at rest, the calibrations and the times of the flashes tell where the ball is at each
flash of a shot with a given speed and launch angle. Thus the app can tell at the setup that the
ball is too near to the edge of the pictures, and how far the user must move it.

The functions are pure: no files, no Qt, no core. ``flopshot.core.ball_pictures`` has the use in
the app.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from flopshot.analysis.calibration import CameraCalibration, SessionCalibration
from flopshot.analysis.flight import GRAVITY_MPS2
from flopshot.analysis.flight.engine import FULL_MARGIN
from flopshot.analysis.flight.optics import View
from flopshot.analysis.geometry import triangulate_circles
from flopshot.analysis.types import CAMERAS, DISTANCE_MAX_M, DISTANCE_MIN_M, Camera

#: The ball at rest must be this far (m, along the target line) from the edge of the common view
#: from which the club comes: the club head must be in the pictures before the impact. The setup
#: requirement S3 of the camera geometry study.
CLUB_SIDE_M = 0.08
#: The steps of the search for a better place (m), and its largest move.
MOVE_STEP_M = 0.01
MOVE_MAX_M = 0.40
#: The advice goes this far (m) into the range of moves with the most flashes: a small error of the
#: user then does not put the ball out of the range.
MOVE_INTO_M = 0.03
#: The first step (m) on the way to a better place that is ``FIRST_STEP_FROM_M`` away or more.
FIRST_STEP_M = 0.10
FIRST_STEP_FROM_M = 0.15
#: A shorter move than this (m) gives no advice.
MOVE_MIN_M = 0.03
#: The two lines of sight to one ball meet: the largest difference of an image from it (px).
MISS_MAX_PX = 6.0
_ANGLE_MIN_RAD = np.radians(2.0)


@dataclass(frozen=True, slots=True, eq=False)
class Scene:
    """The two cameras and the fixture frame: +X is the target line, +Z is up."""

    views: dict[Camera, View]
    r_unit_fixture: np.ndarray


@dataclass(frozen=True, slots=True)
class BetterPlace:
    """A place of the ball with more ball flashes in the pictures."""

    #: The move along the target line (m). Negative: against the flight direction.
    move_m: float
    counts: dict[Camera, int]


def scene_of(camera: CameraCalibration, session: SessionCalibration) -> Scene | None:
    """The scene of two calibrations that belong together; None without the lens of a camera."""
    if any(c not in camera.cameras for c in CAMERAS):
        return None
    poses = {
        "a": (np.eye(3), np.zeros(3)),
        "b": (camera.R_unit_cam_b, session.t_unit_cam_b),
    }
    views = {c: View(c, camera.cameras[c], *poses[c]) for c in CAMERAS}
    return Scene(views, session.R_unit_fixture)


def ball_position(
    scene: Scene, circles: dict[Camera, tuple[float, float, float]]
) -> np.ndarray | None:
    """The centre of a ball (unit frame, m) from its circle (x, y, r: px) in the two cameras. None:
    the circles are not of one ball."""
    views = [scene.views[c] for c in CAMERAS]
    found = triangulate_circles(
        [v.model for v in views],
        [(v.r, v.t) for v in views],
        [np.array([circles[c]]) for c in CAMERAS],
        [np.ones(1)] * 2,
        angle_min_rad=_ANGLE_MIN_RAD,
    )
    if found.reason[0] or float(np.abs(found.residual_px[0]).max()) > MISS_MAX_PX:
        return None
    return found.p_unit_m[0]


def flight(
    scene: Scene, ball: np.ndarray, times_s: np.ndarray, speed_mps: float, angle_deg: float
) -> np.ndarray:
    """The positions (..., n, 3) of a ball that starts at ``ball`` (..., 3) along the target line,
    ``times_s`` after the impact. Without the air drag: some millimetres in this short time."""
    ahead, up = scene.r_unit_fixture[:, 0], scene.r_unit_fixture[:, 2]
    angle = np.radians(angle_deg)
    v = speed_mps * (np.cos(angle) * ahead + np.sin(angle) * up)
    t = np.maximum(np.asarray(times_s, dtype=np.float64), 0.0)[:, None]
    return np.asarray(ball)[..., None, :] + v * t - 0.5 * GRAVITY_MPS2 * up * t * t


def in_picture(view: View, p: np.ndarray) -> np.ndarray:
    """True for each ball (..., 3) that is completely in the picture: the rule of the flight fit."""
    return view.inside(view.project(p), FULL_MARGIN[0] * view.radius(p) + FULL_MARGIN[1])


def flash_counts(
    scene: Scene,
    ball: np.ndarray,
    times_s: Sequence[float],
    speeds_mps: Sequence[float],
    angles_deg: Sequence[float],
) -> dict[Camera, np.ndarray]:
    """For each camera: the number of the flashes ``times_s`` (after the impact) with the ball
    completely in the picture, for each speed (row) and each launch angle (column)."""
    times = np.asarray(times_s, dtype=np.float64)
    out = {c: np.zeros((len(speeds_mps), len(angles_deg)), dtype=int) for c in scene.views}
    for i, speed in enumerate(speeds_mps):
        for j, angle in enumerate(angles_deg):
            p = flight(scene, ball, times, speed, angle)
            for c, view in scene.views.items():
                out[c][i, j] = int(in_picture(view, p).sum())
    return out


def better_place(
    scene: Scene, ball: np.ndarray, times_s: Sequence[float], speed_mps: float, angle_deg: float
) -> BetterPlace | None:
    """The place on the target line through the ball with the most flashes in the pictures: first
    for the camera with fewer, then for the two together. Of the nearest range of such places, it
    is the place ``MOVE_INTO_M`` into the range, or the middle of a range that is shorter than two
    times that. None: no place is better than the present one, or the move is shorter than
    ``MOVE_MIN_M``.

    A place is permitted if the ball and the point ``CLUB_SIDE_M`` before it are in the two
    pictures, and if its distance is that of the setup (``DISTANCE_MIN_M`` to ``DISTANCE_MAX_M``),
    or between that and the present distance."""
    n = round(MOVE_MAX_M / MOVE_STEP_M)
    moves = np.arange(-n, n + 1) * MOVE_STEP_M
    ahead = scene.r_unit_fixture[:, 0]
    places = np.asarray(ball) + moves[:, None] * ahead
    distance = np.linalg.norm(places, axis=1)
    now = float(np.linalg.norm(ball))
    good = (distance >= min(DISTANCE_MIN_M, now)) & (distance <= max(DISTANCE_MAX_M, now))
    p = flight(scene, places, np.asarray(times_s, dtype=np.float64), speed_mps, angle_deg)
    counts = []
    for view in scene.views.values():
        good &= in_picture(view, places) & in_picture(view, places - CLUB_SIDE_M * ahead)
        counts.append(in_picture(view, p).sum(axis=1))
    both = np.array(counts)
    value = np.stack([both.min(axis=0), both.sum(axis=0)], axis=1)
    best = min(
        (k for k in range(len(moves)) if good[k]),
        key=lambda k: (-value[k][0], -value[k][1], abs(k - n)),
        default=n,
    )
    if tuple(value[best]) <= tuple(value[n]):
        return None
    way, last = (1 if best > n else -1), best
    while (
        0 <= last + way < len(moves)
        and good[last + way]
        and tuple(value[last + way]) == tuple(value[best])
    ):
        last += way
    best += way * min(round(MOVE_INTO_M / MOVE_STEP_M), abs(last - best) // 2)
    if abs(best - n) < round(MOVE_MIN_M / MOVE_STEP_M):
        return None
    return BetterPlace(
        float(moves[best]), {c: int(x) for c, x in zip(scene.views, both[:, best], strict=True)}
    )


def first_step(
    scene: Scene,
    ball: np.ndarray,
    times_s: Sequence[float],
    speed_mps: float,
    angle_deg: float,
    better: BetterPlace,
) -> BetterPlace | None:
    """The place ``FIRST_STEP_M`` from the ball on the way to ``better``. A large move can have a
    disadvantage that this module does not know (the radar), thus the user sees the gain of a
    smaller one. None: ``better`` is near, or the step gives no more flashes."""
    if abs(better.move_m) < FIRST_STEP_FROM_M:
        return None
    move = float(np.copysign(FIRST_STEP_M, better.move_m))
    places = (ball, np.asarray(ball) + move * scene.r_unit_fixture[:, 0])
    now, then = (
        {
            c: int(n[0, 0])
            for c, n in flash_counts(scene, p, times_s, [speed_mps], [angle_deg]).items()
        }
        for p in places
    )
    if (min(then.values()), sum(then.values())) <= (min(now.values()), sum(now.values())):
        return None
    return BetterPlace(move, then)


__all__ = [
    "BetterPlace",
    "Scene",
    "ball_position",
    "better_place",
    "first_step",
    "flash_counts",
    "flight",
    "in_picture",
    "scene_of",
]
