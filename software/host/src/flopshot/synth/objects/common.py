"""Helpers of the objects of task V2-T3: the hand of the player, JSON values, image points and
the part of a ball that an object covers."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np

from flopshot.synth.camera import Cam, StereoRig
from flopshot.synth.geometry import Hand, SessionGeometry
from flopshot.synth.projection import outline_points
from flopshot.synth.scene import SceneObject, sphere_hit


def hand_of(geometry: SessionGeometry) -> Hand:
    """The hand of the player from the position of the unit: the unit is on the side opposite
    the player, fixture -Y for a right-handed player (vision-frames.md sections 12, 13)."""
    return "right" if float(geometry.unit_origin_fixture()[1]) < 0.0 else "left"


def side_of_player(geometry: SessionGeometry) -> float:
    """+1: the player is on the +Y side of the target line (right-handed), else -1."""
    return 1.0 if hand_of(geometry) == "right" else -1.0


def vec(v: np.ndarray | Sequence[float]) -> list[float]:
    return [float(x) for x in np.asarray(v, dtype=np.float64).reshape(-1)]


def mat(m: np.ndarray) -> list[list[float]]:
    """A rotation matrix as a list of 3 rows (vision-frames.md section 3.1)."""
    return [[float(x) for x in row] for row in np.asarray(m, dtype=np.float64).reshape(3, 3)]


def num(v: float | None) -> float | None:
    if v is None:
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def image_point(rig: StereoRig, cam: Cam, p_unit_m: np.ndarray) -> tuple[float, float, float]:
    """``x_px``, ``y_px`` (with the lens distortion) and the depth of one point. A point behind
    the camera gives NaN for ``x_px`` and ``y_px``."""
    p_cam = rig.to_cam(cam, np.asarray(p_unit_m, dtype=np.float64))[0]
    if p_cam[2] <= 1e-9:
        return math.nan, math.nan, float(p_cam[2])
    xy = rig.model(cam).project_cam(p_cam[None, :])[0]
    return float(xy[0]), float(xy[1]), float(p_cam[2])


def in_image(rig: StereoRig, cam: Cam, x_px: float, y_px: float) -> bool:
    m = rig.model(cam)
    return bool(
        math.isfinite(x_px)
        and math.isfinite(y_px)
        and -0.5 <= x_px < m.width_px - 0.5
        and -0.5 <= y_px < m.height_px - 0.5
    )


def image_point_json(rig: StereoRig, cam: Cam, p_unit_m: np.ndarray) -> dict[str, Any]:
    """The image of one point: ``x_px``, ``y_px`` (null behind the camera), ``depth_m`` and
    ``in_image`` (the point is inside the image area)."""
    x, y, depth = image_point(rig, cam, p_unit_m)
    return {
        "x_px": num(x),
        "y_px": num(y),
        "depth_m": num(depth),
        "in_image": in_image(rig, cam, x, y),
    }


def covered_fraction(
    rig: StereoRig,
    cam: Cam,
    centre_unit_m: np.ndarray,
    radius_m: float,
    occluder: SceneObject,
    t_us: float,
    *,
    samples: int = 160,
) -> float | None:
    """The part (0 to 1) of the silhouette of a ball that ``occluder`` covers in camera
    ``cam`` at the time ``t_us``: an object point on a ray in front of the ball (occlusion by
    depth along each ray). The rays go through a grid of ``samples x samples`` points over the
    silhouette (also outside the image area). None if the ball is behind the camera."""
    centre = np.asarray(centre_unit_m, dtype=np.float64)
    c_cam = rig.to_cam(cam, centre)[0]
    if c_cam[2] <= radius_m * 1.5:
        return None
    pts = outline_points(rig.model(cam), c_cam, radius_m, 64)
    x0, y0 = pts.min(axis=0) - 1.0
    x1, y1 = pts.max(axis=0) + 1.0
    xs = np.linspace(x0, x1, samples)
    ys = np.linspace(y0, y1, samples)
    gx, gy = np.meshgrid(xs, ys)
    dirs = rig.rays_unit(cam, gx.ravel(), gy.ravel())
    origin = rig.pose(cam)[1]
    d_ball, _ = sphere_hit(origin, dirs, centre[None, :], radius_m)
    on_ball = np.isfinite(d_ball)
    n = int(np.count_nonzero(on_ball))
    if n == 0:
        return None
    sel = np.nonzero(on_ball)[0]
    hit = occluder.intersect(origin, dirs[sel], np.full(sel.size, float(t_us)))
    covered = hit.dist_m < d_ball[sel]
    return float(np.count_nonzero(covered)) / n
