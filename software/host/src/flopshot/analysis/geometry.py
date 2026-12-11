"""The lens model of the analysis (vision-design.md sections 6.5 and 12.1).

Task V4-T1 (issue #83) makes this module with the lens model that the detector needs: the
distortion of OpenCV (k1, k2, p1, p2, k3) and its inverse, and the unit rays of image points.
Task V4-T3 adds the sphere correction, the triangulation and the epipolar distance (section
12.1).

Image coordinates: (0, 0) is the centre of the top-left pixel, x to the right, y down
(vision-frames.md section 4.1). Normalised coordinates: ``(X / Z, Y / Z)`` in the camera frame.
"""

from __future__ import annotations

import numpy as np

from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.types import FOCAL_NOMINAL_PX, IMAGE_WIDTH_PX

_NEWTON_ITERATIONS = 12


def nominal_camera_model(width_px: int, height_px: int) -> CameraModel:
    """The nominal lens for an image of this size: ``FOCAL_NOMINAL_PX`` x width / 1280, the
    principal point at the centre of the image, no distortion (section 11.4)."""
    f = FOCAL_NOMINAL_PX * width_px / IMAGE_WIDTH_PX
    return CameraModel(
        fx_px=f,
        fy_px=f,
        cx_px=(width_px - 1) / 2.0,
        cy_px=(height_px - 1) / 2.0,
        width_px=width_px,
        height_px=height_px,
    )


def has_distortion(model: CameraModel) -> bool:
    return any(v != 0.0 for v in model.dist)


def distort(model: CameraModel, xn: np.ndarray, yn: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Normalised undistorted coordinates to normalised distorted coordinates (OpenCV)."""
    if not has_distortion(model):
        return xn, yn
    k1, k2, p1, p2, k3 = model.dist
    r2 = xn * xn + yn * yn
    radial = 1.0 + r2 * (k1 + r2 * (k2 + r2 * k3))
    xd = xn * radial + 2.0 * p1 * xn * yn + p2 * (r2 + 2.0 * xn * xn)
    yd = yn * radial + p1 * (r2 + 2.0 * yn * yn) + 2.0 * p2 * xn * yn
    return xd, yd


def undistort(model: CameraModel, xd: np.ndarray, yd: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The inverse of ``distort`` (Newton iterations with the analytic Jacobian)."""
    if not has_distortion(model):
        return xd, yd
    k1, k2, p1, p2, k3 = model.dist
    x = np.array(xd, dtype=np.float64, copy=True)
    y = np.array(yd, dtype=np.float64, copy=True)
    for _ in range(_NEWTON_ITERATIONS):
        r2 = x * x + y * y
        radial = 1.0 + r2 * (k1 + r2 * (k2 + r2 * k3))
        g = 2.0 * k1 + r2 * (4.0 * k2 + 6.0 * k3 * r2)
        fx = x * radial + 2.0 * p1 * x * y + p2 * (r2 + 2.0 * x * x) - xd
        fy = y * radial + p1 * (r2 + 2.0 * y * y) + 2.0 * p2 * x * y - yd
        a = radial + g * x * x + 2.0 * p1 * y + 6.0 * p2 * x
        b = g * x * y + 2.0 * p1 * x + 2.0 * p2 * y
        d = radial + g * y * y + 6.0 * p1 * y + 2.0 * p2 * x
        det = a * d - b * b
        dx = (d * fx - b * fy) / det
        dy = (a * fy - b * fx) / det
        x -= dx
        y -= dy
        if max(float(np.max(np.abs(dx), initial=0.0)), float(np.max(np.abs(dy), initial=0.0))) < (
            1e-15
        ):
            break
    return x, y


def rays_cam(
    model: CameraModel, x_px: np.ndarray, y_px: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The unit rays (camera frame) of image points, as three component arrays."""
    xn, yn = undistort(
        model,
        (np.asarray(x_px, dtype=np.float64) - model.cx_px) / model.fx_px,
        (np.asarray(y_px, dtype=np.float64) - model.cy_px) / model.fy_px,
    )
    n = 1.0 / np.sqrt(xn * xn + yn * yn + 1.0)
    return xn * n, yn * n, n


def to_pixels(model: CameraModel, xn: np.ndarray, yn: np.ndarray) -> np.ndarray:
    """Normalised undistorted coordinates to image coordinates (n, 2), with the distortion."""
    xd, yd = distort(model, np.asarray(xn, dtype=np.float64), np.asarray(yn, dtype=np.float64))
    return np.stack([model.fx_px * xd + model.cx_px, model.fy_px * yd + model.cy_px], axis=1)
