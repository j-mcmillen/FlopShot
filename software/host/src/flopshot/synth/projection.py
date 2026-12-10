"""The exact image of a sphere: the truth in image coordinates, without a render.

A sphere that is not on the optical axis projects as an ellipse, not as a circle, and the
centre of the ellipse is not the image of the centre of the sphere (vision-frames.md section
4.3 note, vision-design.md section 9.6). ``project_ball`` gives both:

- ``x_px``, ``y_px``: the image of the centre of the sphere, with the lens distortion. This is
  the ball centre of the truth.
- The silhouette: the outline of the sphere. Without distortion it is the ellipse
  ``ellipse_*`` (exact: the cone of the rays that touch the sphere, cut by the image plane).
  With distortion, ``outline_points`` gives exact points of the distorted outline, and
  ``outline_*`` is the least-squares circle through them (the circle that an image label of the
  ball would give).

The calculation is closed form (a 3 x 3 conic) and costs microseconds. The camera geometry
study (task V2-T6) uses it as the truth of a centre error.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from flopshot.synth.camera import Cam, CameraModel, StereoRig
from flopshot.synth.constants import BALL_RADIUS_M

_OUTLINE_POINTS = 64


@dataclass(frozen=True, slots=True)
class Ellipse:
    """An ellipse in image coordinates: centre, semi-axes and the angle of the major axis
    (degrees from +x toward +y)."""

    x_px: float
    y_px: float
    semi_major_px: float
    semi_minor_px: float
    angle_deg: float


@dataclass(frozen=True, slots=True)
class BallProjection:
    """The image of a ball in one camera (see the module text)."""

    x_px: float
    y_px: float
    depth_m: float
    range_m: float
    ellipse: Ellipse
    outline_x_px: float
    outline_y_px: float
    outline_r_px: float
    visible: bool

    @property
    def nominal_r_px(self) -> float:
        """The pinhole radius of the ellipse: sqrt(semi-major x semi-minor)."""
        return math.sqrt(self.ellipse.semi_major_px * self.ellipse.semi_minor_px)


def sphere_conic_px(model: CameraModel, c_cam_m: np.ndarray, radius_m: float) -> np.ndarray:
    """The conic matrix ``A`` (3 x 3) of the silhouette in undistorted pixel coordinates.

    A pixel ``u = (x, y, 1)`` is inside the silhouette when ``u^T A u > 0``.
    Rays ``d`` that touch the sphere: ``(d . c)^2 = |d|^2 (|c|^2 - R^2)``.
    """
    c = np.asarray(c_cam_m, dtype=np.float64)
    k = float(c @ c) - radius_m * radius_m
    q = np.outer(c, c) - k * np.eye(3)
    kinv = np.linalg.inv(model.camera_matrix())
    return kinv.T @ q @ kinv


def ellipse_from_conic(a: np.ndarray) -> Ellipse:
    """Centre, semi-axes and angle of the ellipse ``u^T A u = 0``."""
    m = a[:2, :2]
    b = a[:2, 2]
    centre = -np.linalg.solve(m, b)
    # Value of the form at the centre: u^T A u = c + b . centre.
    f0 = float(a[2, 2] + b @ centre)
    w, v = np.linalg.eigh(m)
    # Inside: u^T A u > 0, thus m is negative definite and f0 > 0.
    axes = np.sqrt(f0 / -w)
    i_major = int(np.argmax(axes))
    vec = v[:, i_major]
    angle = math.degrees(math.atan2(vec[1], vec[0]))
    angle = (angle + 90.0) % 180.0 - 90.0
    return Ellipse(
        float(centre[0]),
        float(centre[1]),
        float(axes[i_major]),
        float(axes[1 - i_major]),
        angle,
    )


def ellipse_points(e: Ellipse, n: int = _OUTLINE_POINTS) -> np.ndarray:
    """``n`` points (n, 2) of the ellipse at equal parameter steps."""
    s = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
    ca, sa = math.cos(math.radians(e.angle_deg)), math.sin(math.radians(e.angle_deg))
    px = e.semi_major_px * np.cos(s)
    py = e.semi_minor_px * np.sin(s)
    return np.stack([e.x_px + ca * px - sa * py, e.y_px + sa * px + ca * py], axis=1)


def distort_pixels(model: CameraModel, pts_px: np.ndarray) -> np.ndarray:
    """Undistorted (pinhole) pixel coordinates to raw image coordinates with distortion."""
    p = np.asarray(pts_px, dtype=np.float64)
    xn = (p[:, 0] - model.cx_px) / model.fx_px
    yn = (p[:, 1] - model.cy_px) / model.fy_px
    xd, yd = model.distort(xn, yn)
    return np.stack([model.fx_px * xd + model.cx_px, model.fy_px * yd + model.cy_px], axis=1)


def fit_circle(points: np.ndarray) -> tuple[float, float, float]:
    """Algebraic least-squares circle (Kasa) through points (n, 2): ``(x, y, r)``."""
    x, y = points[:, 0], points[:, 1]
    mx, my = float(x.mean()), float(y.mean())
    u, v = x - mx, y - my
    a = np.stack([u, v, np.ones_like(u)], axis=1)
    rhs = u * u + v * v
    sol, *_ = np.linalg.lstsq(a, rhs, rcond=None)
    cx, cy = sol[0] / 2.0, sol[1] / 2.0
    r = math.sqrt(sol[2] + cx * cx + cy * cy)
    return mx + cx, my + cy, r


def project_sphere(
    model: CameraModel, c_cam_m: np.ndarray, radius_m: float = BALL_RADIUS_M
) -> BallProjection:
    """The image of a sphere with centre ``c_cam_m`` in the camera frame."""
    c = np.asarray(c_cam_m, dtype=np.float64).reshape(3)
    rng = float(np.linalg.norm(c))
    if c[2] <= radius_m or rng <= radius_m:
        nan = float("nan")
        e = Ellipse(nan, nan, nan, nan, nan)
        return BallProjection(nan, nan, float(c[2]), rng, e, nan, nan, nan, False)
    centre = model.project_cam(c[None, :])[0]
    ell = ellipse_from_conic(sphere_conic_px(model, c, radius_m))
    pts = ellipse_points(ell)
    if model.has_distortion:
        pts = distort_pixels(model, pts)
        ox, oy, orad = fit_circle(pts)
    else:
        ox, oy, orad = ell.x_px, ell.y_px, math.sqrt(ell.semi_major_px * ell.semi_minor_px)
    w, h = model.width_px, model.height_px
    inside_x = (pts[:, 0] >= -0.5) & (pts[:, 0] <= w - 0.5)
    inside_y = (pts[:, 1] >= -0.5) & (pts[:, 1] <= h - 0.5)
    visible = bool(np.any(inside_x & inside_y))
    return BallProjection(
        float(centre[0]),
        float(centre[1]),
        float(c[2]),
        rng,
        ell,
        float(ox),
        float(oy),
        float(orad),
        visible,
    )


def project_ball(
    rig: StereoRig, cam: Cam, p_unit_m: np.ndarray, radius_m: float = BALL_RADIUS_M
) -> BallProjection:
    """The image of a ball with its centre at ``p_unit_m`` (unit frame) in camera ``cam``."""
    return project_sphere(rig.model(cam), rig.to_cam(cam, p_unit_m)[0], radius_m)


def outline_points(
    model: CameraModel, c_cam_m: np.ndarray, radius_m: float = BALL_RADIUS_M, n: int = 64
) -> np.ndarray:
    """``n`` exact points (n, 2) of the outline in the raw (distorted) image."""
    ell = ellipse_from_conic(sphere_conic_px(model, c_cam_m, radius_m))
    pts = ellipse_points(ell, n)
    return distort_pixels(model, pts) if model.has_distortion else pts
