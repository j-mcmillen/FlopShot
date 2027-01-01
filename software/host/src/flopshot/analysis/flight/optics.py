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
    #: The position of the lamp of the strobe (unit frame, m). ``None``: ``measure`` does not
    #: correct the edges for the direction of the light.
    lamp: np.ndarray | None = None

    @property
    def size(self) -> tuple[int, int]:
        return self.model.width_px, self.model.height_px

    def project(self, p_unit: np.ndarray) -> np.ndarray:
        """The image points (..., 2) of points (..., 3). NaN for a point that is not in front."""
        return self.image(self.to_cam(p_unit))

    def project_each(self, p_unit: np.ndarray) -> np.ndarray:
        """``project`` of each point (n, 3) alone. The last bits of a product of matrices depend on
        the number of its rows: with this function, a list of points gives the same bits as a loop
        over them."""
        return self.image(self.to_cam(np.asarray(p_unit)[:, None, :])[:, 0])

    def to_cam(self, p_unit: np.ndarray) -> np.ndarray:
        """The points (..., 3) in the camera frame."""
        return (np.asarray(p_unit, dtype=np.float64) - self.t) @ self.r

    def image(self, q: np.ndarray) -> np.ndarray:
        """The image points (..., 2) of points (..., 3) of the camera frame."""
        z = np.where(q[..., 2] > _Z_MIN, q[..., 2], np.nan)
        x, y = q[..., 0] / z, q[..., 1] / z
        k1, k2, p1, p2, k3 = self.model.dist
        r2 = x * x + y * y
        rc = np.minimum(r2, _R2_MAX)
        f = 1.0 + rc * (k1 + rc * (k2 + rc * k3))
        xd = x * f + 2.0 * p1 * x * y + p2 * (r2 + 2.0 * x * x)
        yd = y * f + p1 * (r2 + 2.0 * y * y) + 2.0 * p2 * x * y
        m = self.model
        out = np.empty((*xd.shape, 2))
        out[..., 0] = m.fx_px * xd + m.cx_px
        out[..., 1] = m.fy_px * yd + m.cy_px
        return out

    def rays(self, xy: np.ndarray) -> np.ndarray:
        """The unit directions (n, 3), in the unit frame, of image points (n, 2)."""
        xy = np.atleast_2d(np.asarray(xy, dtype=np.float64))
        d = np.stack(rays_cam(self.model, xy[:, 0], xy[:, 1]), axis=-1)
        return d @ self.r.T

    def radius(self, p_unit: np.ndarray) -> np.ndarray:
        """The approximate radius (px) of the images of balls at ``p_unit`` (..., 3)."""
        d = np.asarray(p_unit, dtype=np.float64) - self.t
        d = np.sqrt((d * d).sum(axis=-1))
        return self.model.fx_px * BALL_RADIUS_M / np.maximum(d, _Z_MIN)

    def outline(self, p_unit: np.ndarray) -> np.ndarray:
        """The outline (n, ``OUTLINE_POINTS``, 2) of balls at ``p_unit`` (n, 3)."""
        return self.project(self._limb(np.atleast_2d(np.asarray(p_unit, dtype=np.float64))))

    def _limb(self, p: np.ndarray) -> np.ndarray:
        """The points (n, ``OUTLINE_POINTS``, 3) of the balls at ``p`` (n, 3) on the outline."""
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
        return centre[:, None, :] + rad[:, None, :] * ring

    def lit_outline(self, p_unit: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
        """``outline`` of balls at ``p_unit`` (n, 3), and for each point (n, ``OUTLINE_POINTS``)
        the light on it as a part of the light toward the camera (``shade.edge_offsets``).
        ``None``: no lamp."""
        p = np.asarray(p_unit, dtype=np.float64)
        limb = self._limb(p)
        outline = self.project(limb)
        if self.lamp is None:
            return outline, None
        light = self.lamp - limb
        sight = self.t - limb
        sight /= np.linalg.norm(sight, axis=-1, keepdims=True)
        across = ((limb - p[:, None, :]) * light).sum(axis=-1) / BALL_RADIUS_M
        return outline, across / np.maximum((sight * light).sum(axis=-1), 1e-9)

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
