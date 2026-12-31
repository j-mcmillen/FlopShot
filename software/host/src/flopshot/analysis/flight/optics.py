"""The projection of a ball for the flight fit (issue #627): fast and for many positions at once.

``View`` has the lens and the pose of one camera. The functions use the lens model of
``flopshot.analysis.geometry`` (OpenCV: k1, k2, p1, p2, k3).

Two sizes of a ball image are in use:

- ``View.circles`` gives the circle of ``geometry.sphere_circles`` (the definition of the image
  labels). The results of the fit use it.
- ``View.outline`` gives points of the real outline. The image of a ball is not a full circle far
  from the optical axis, thus the measurement of the edge uses the outline.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.geometry import ball_circles, rays_cam
from flopshot.analysis.types import BALL_RADIUS_M, Camera

#: The points of an outline.
OUTLINE_POINTS = 48
_ANGLES = np.linspace(0.0, 2.0 * np.pi, OUTLINE_POINTS, endpoint=False)
_COS, _SIN = np.cos(_ANGLES), np.sin(_ANGLES)
#: A larger distance from the optical axis (normalised, squared) is outside each image. The
#: polynomial of the distortion is not usable there, thus the radial factor stays constant.
_R2_MAX = 0.6
#: A position nearer to the camera than this (m, along the optical axis) has no image.
_Z_MIN = 0.1


@dataclass(frozen=True, slots=True, eq=False)
class View:
    """One camera: its lens and its pose (``p_unit = r @ p_cam + t``)."""

    camera: Camera
    model: CameraModel
    r: np.ndarray
    t: np.ndarray

    @property
    def size(self) -> tuple[int, int]:
        return self.model.width_px, self.model.height_px

    def project(self, p_unit: np.ndarray) -> np.ndarray:
        """The image points (..., 2) of points (..., 3). NaN for a point that is not in front."""
        q = (np.asarray(p_unit, dtype=np.float64) - self.t) @ self.r
        z = np.where(q[..., 2] > _Z_MIN, q[..., 2], np.nan)
        x, y = q[..., 0] / z, q[..., 1] / z
        k1, k2, p1, p2, k3 = self.model.dist
        r2 = x * x + y * y
        rc = np.minimum(r2, _R2_MAX)
        f = 1.0 + rc * (k1 + rc * (k2 + rc * k3))
        xd = x * f + 2.0 * p1 * x * y + p2 * (r2 + 2.0 * x * x)
        yd = y * f + p1 * (r2 + 2.0 * y * y) + 2.0 * p2 * x * y
        m = self.model
        return np.stack([m.fx_px * xd + m.cx_px, m.fy_px * yd + m.cy_px], axis=-1)

    def rays(self, xy: np.ndarray) -> np.ndarray:
        """The unit directions (n, 3), in the unit frame, of image points (n, 2)."""
        xy = np.atleast_2d(np.asarray(xy, dtype=np.float64))
        d = np.stack(rays_cam(self.model, xy[:, 0], xy[:, 1]), axis=-1)
        return d @ self.r.T

    def radius(self, p_unit: np.ndarray) -> np.ndarray:
        """The approximate radius (px) of the images of balls at ``p_unit`` (..., 3)."""
        d = np.linalg.norm(np.asarray(p_unit, dtype=np.float64) - self.t, axis=-1)
        return self.model.fx_px * BALL_RADIUS_M / np.maximum(d, _Z_MIN)

    def outline(self, p_unit: np.ndarray) -> np.ndarray:
        """The outline (n, ``OUTLINE_POINTS``, 2) of balls at ``p_unit`` (n, 3)."""
        p = np.atleast_2d(np.asarray(p_unit, dtype=np.float64))
        v = p - self.t
        d = np.linalg.norm(v, axis=1, keepdims=True)
        z = v / d
        s = BALL_RADIUS_M / d
        # The circle where the cone of the lines of sight touches the ball.
        centre = p - z * BALL_RADIUS_M * s
        rad = BALL_RADIUS_M * np.sqrt(np.maximum(1.0 - s * s, 0.0))
        a = np.cross(z, self.r[:, 1])
        a /= np.linalg.norm(a, axis=1, keepdims=True)
        b = np.cross(z, a)
        ring = _COS[None, :, None] * a[:, None, :] + _SIN[None, :, None] * b[:, None, :]
        return self.project(centre[:, None, :] + rad[:, None, :] * ring)

    def circles(self, p_unit: np.ndarray) -> np.ndarray:
        """The circles (n, 3: x, y, r) of ``geometry.sphere_circles``."""
        return ball_circles(self.model, (self.r, self.t), p_unit)

    def inside(self, xy: np.ndarray, margin: np.ndarray | float) -> np.ndarray:
        """True for each point (..., 2) that is ``margin`` px or more from the edge."""
        w, h = self.size
        x, y = xy[..., 0], xy[..., 1]
        with np.errstate(invalid="ignore"):
            return (x >= margin) & (x <= w - 1 - margin) & (y >= margin) & (y <= h - 1 - margin)


def midpoint(o1: np.ndarray, d1: np.ndarray, o2: np.ndarray, d2: np.ndarray):
    """The middle of the shortest line between the lines ``o1 + s d1`` and ``o2 + s d2``, for all
    the pairs of ``d1`` (n, 3) and ``d2`` (m, 3): the points (n, m, 3), and the length of that
    line (n, m)."""
    b = o2 - o1
    c = d1 @ d2.T
    p, q = d1 @ b, d2 @ b
    den = np.maximum(1.0 - c * c, 1e-9)
    s = (p[:, None] - c * q[None, :]) / den
    u = (c * p[:, None] - q[None, :]) / den
    x1 = o1 + s[..., None] * d1[:, None, :]
    x2 = o2 + u[..., None] * d2[None, :, :]
    return 0.5 * (x1 + x2), np.linalg.norm(x1 - x2, axis=-1)


def turned(r: np.ndarray, pitch_rad: float) -> np.ndarray:
    """The pose rotation ``r`` of a camera after a turn about the X axis of the camera. A positive
    turn moves the image of a fixed point down (increasing y)."""
    c, s = math.cos(pitch_rad), math.sin(pitch_rad)
    return r @ np.array([[1.0, 0.0, 0.0], [0.0, c, s], [0.0, -s, c]])
