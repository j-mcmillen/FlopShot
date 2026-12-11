"""The lens model and the geometry of the two cameras (vision-design.md sections 6.5, 8.2, 8.3
and 12.1).

Task V4-T1 (issue #83) makes this module with the lens model that the detector needs: the
distortion of OpenCV (k1, k2, p1, p2, k3) and its inverse, and the unit rays of image points.
Task V4-T2 (issue #84) adds what the associate step needs (section 8.2):

- ``sphere_from_circles``: the line of sight to the centre of a ball and the half-angle of its
  cone, from the circle of the ball image (the sphere correction of section 8.3 step 1, with
  the exact relation between the outline circle and the sphere).
- ``sphere_circles``: the inverse (the circle of the image of a ball at a known position).
- ``epipolar_distance_px``: the distance of a ball centre in camera B from the epipolar line of
  a ball centre in camera A (section 8.2 step 7).
- ``down_cam``: the nominal direction of gravity in a camera frame.

Task V4-T3 adds the triangulation (section 12.1).

Image coordinates: (0, 0) is the centre of the top-left pixel, x to the right, y down
(vision-frames.md section 4.1). Normalised coordinates: ``(X / Z, Y / Z)`` in the camera frame.
"""

from __future__ import annotations

import numpy as np

from flopshot.analysis.calibration import CameraCalibration, CameraModel
from flopshot.analysis.types import FOCAL_NOMINAL_PX, IMAGE_WIDTH_PX, Camera

_NEWTON_ITERATIONS = 12
#: The fixed-point iterations of ``sphere_from_circles``. The correction is small (less than
#: 1.5 px at the edge of the image), thus a few iterations converge to far below 0.001 px.
_SPHERE_ITERATIONS = 8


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


def _normalised(model: CameraModel, x_px: np.ndarray, y_px: np.ndarray) -> np.ndarray:
    """Image coordinates to normalised undistorted coordinates, (n, 2)."""
    xn, yn = undistort(
        model,
        (np.asarray(x_px, dtype=np.float64) - model.cx_px) / model.fx_px,
        (np.asarray(y_px, dtype=np.float64) - model.cy_px) / model.fy_px,
    )
    return np.stack([np.atleast_1d(xn), np.atleast_1d(yn)], axis=-1)


def _outline(theta: np.ndarray, alpha: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The outline of a sphere on the normalised image plane: the distance of the centre of the
    ellipse from the principal point, and the radius of its circle (the square root of the
    product of the half axes). ``theta``: the angle of the centre of the sphere from the optical
    axis; ``alpha``: the half-angle of the cone that touches the sphere."""
    t_out, t_in = np.tan(theta + alpha), np.tan(theta - alpha)
    centre = 0.5 * (t_out + t_in)
    radial = 0.5 * (t_out - t_in)
    across = np.tan(alpha) / np.cos(theta)
    return centre, np.sqrt(radial * across)


def sphere_from_circles(
    model: CameraModel, x_px: np.ndarray, y_px: np.ndarray, r_px: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """The line of sight to the centre of a ball and the half-angle of its cone, from the
    circle of the ball image (vision-design.md section 8.3 step 1).

    The image of a sphere is an ellipse. Its centre is not the image of the centre of the
    sphere, and its circle (the circle of the detector, section 7.2: the square root of the
    product of the half axes) is not the radial half axis. This function inverts the exact
    relation: in the normalised image plane, a sphere at the angle ``theta`` from the optical
    axis with the cone half-angle ``alpha`` gives an ellipse with the centre at
    ``(tan(theta + alpha) + tan(theta - alpha)) / 2`` on the radial line, the radial half axis
    ``(tan(theta + alpha) - tan(theta - alpha)) / 2`` and the other half axis
    ``tan(alpha) / cos(theta)``. The lens distortion is removed from the centre and from four
    points of the circle (the local scale of the distortion).

    Returns ``(d, alpha)``: ``d`` (n, 3) the unit directions to the centres in the camera frame,
    ``alpha`` (n,) in radians. The distance to the centre of a ball is
    ``BALL_RADIUS_M / sin(alpha)``.
    """
    x = np.atleast_1d(np.asarray(x_px, dtype=np.float64))
    y = np.atleast_1d(np.asarray(y_px, dtype=np.float64))
    r = np.atleast_1d(np.asarray(r_px, dtype=np.float64))
    c = _normalised(model, x, y)
    rho = np.hypot(c[:, 0], c[:, 1])
    on_axis = rho < 1e-12
    u = np.where(on_axis[:, None], np.array([1.0, 0.0]), c / np.where(on_axis, 1.0, rho)[:, None])
    # The radius on the normalised plane: four points of the circle, radial and across, in
    # pixels (the radial direction in pixels has the direction of u for fx = fy).
    up = np.stack([u[:, 0] * model.fx_px, u[:, 1] * model.fy_px], axis=1)
    up /= np.linalg.norm(up, axis=1, keepdims=True)
    vp = np.stack([-up[:, 1], up[:, 0]], axis=1)
    half = []
    for e in (up, vp):
        p1 = _normalised(model, x + r * e[:, 0], y + r * e[:, 1])
        p0 = _normalised(model, x - r * e[:, 0], y - r * e[:, 1])
        half.append(0.5 * np.linalg.norm(p1 - p0, axis=1))
    r_n = np.sqrt(half[0] * half[1])
    theta = np.arctan(rho)
    alpha = np.arctan(r_n * np.cos(theta) ** 1.5)
    for _ in range(_SPHERE_ITERATIONS):
        centre, radius = _outline(theta, alpha)
        alpha = alpha * r_n / radius
        theta = theta + (rho - centre) * np.cos(theta) ** 2
    s = np.sin(theta)
    d = np.stack([s * u[:, 0], s * u[:, 1], np.cos(theta)], axis=1)
    return d, alpha


def sphere_circles(model: CameraModel, p_cam_m: np.ndarray, radius_m: float) -> np.ndarray:
    """The circles (n, 3: ``x``, ``y``, ``r`` in pixels) of the images of spheres with the
    centres ``p_cam_m`` (n, 3, camera frame): the inverse of ``sphere_from_circles``. The
    radius has the local scale of the distortion (four points of the circle, as in
    ``sphere_from_circles``)."""
    p = np.atleast_2d(np.asarray(p_cam_m, dtype=np.float64))
    dist = np.linalg.norm(p, axis=1)
    alpha = np.arcsin(np.clip(radius_m / dist, 0.0, 1.0))
    theta = np.arccos(np.clip(p[:, 2] / dist, -1.0, 1.0))
    lateral = np.hypot(p[:, 0], p[:, 1])
    safe = np.where(lateral > 0.0, lateral, 1.0)
    ux = np.where(lateral > 0.0, p[:, 0] / safe, 1.0)
    uy = np.where(lateral > 0.0, p[:, 1] / safe, 0.0)
    centre, radius = _outline(theta, alpha)
    cx, cy = centre * ux, centre * uy
    xy = to_pixels(model, cx, cy)
    if not has_distortion(model):
        return np.column_stack([xy, radius * model.fx_px])
    half = []
    for ex, ey in ((ux, uy), (-uy, ux)):
        p1 = to_pixels(model, cx + radius * ex, cy + radius * ey)
        p0 = to_pixels(model, cx - radius * ex, cy - radius * ey)
        half.append(0.5 * np.linalg.norm(p1 - p0, axis=1))
    return np.column_stack([xy, np.sqrt(half[0] * half[1])])


def camera_pose(calibration: CameraCalibration | None, camera: Camera) -> np.ndarray:
    """``R_unit_cam`` of a camera: the identity for camera A (the unit frame is camera frame A,
    vision-frames.md section 5.2), ``R_unit_cam_b`` for camera B (the identity without a
    camera calibration)."""
    if camera == "a" or calibration is None:
        return np.eye(3)
    return np.array(calibration.R_unit_cam_b, dtype=np.float64)


def down_cam(calibration: CameraCalibration | None, camera: Camera) -> np.ndarray:
    """The nominal direction of gravity (a unit vector, down) in the frame of a camera.

    Nominal orientation (vision-frames.md section 12): camera A is upright, thus down is its +Y
    axis. Camera B: the same direction, turned into camera frame B with ``R_unit_cam_b``. The
    level of the session calibration is not an input of the associate step: the step uses this
    nominal direction. A tilt of a few degrees changes the gravity term by less than 0.2 px.
    """
    return camera_pose(calibration, camera).T @ np.array([0.0, 1.0, 0.0])


def epipolar_distance_px(
    calibration: CameraCalibration, d_a: np.ndarray, d_b: np.ndarray
) -> np.ndarray:
    """The distance (px of camera B) of the ball centres in camera B from the epipolar lines of
    the ball centres in camera A (vision-design.md section 8.2 step 7).

    ``d_a`` (n, 3) and ``d_b`` (m, 3) are the lines of sight to the centres of the balls in
    camera frame A and camera frame B (``sphere_from_circles``: undistorted and with the sphere
    correction). The result has the shape (n, m). The plane through the two optical centres and
    the line ``d_a`` cuts the normalised image plane of camera B in the epipolar line.
    """
    a = np.atleast_2d(np.asarray(d_a, dtype=np.float64))
    b = np.atleast_2d(np.asarray(d_b, dtype=np.float64))
    t = np.asarray(calibration.t_unit_cam_b, dtype=np.float64)
    r = np.asarray(calibration.R_unit_cam_b, dtype=np.float64)
    normals_b = np.cross(t[None, :], a) @ r  # the plane normals in camera frame B, (n, 3)
    pts = b / b[:, 2:3]  # the points on the normalised plane of camera B, (m, 3)
    num = np.abs(normals_b @ pts.T)
    den = np.hypot(normals_b[:, 0], normals_b[:, 1])[:, None]
    model = calibration.cameras.get("b")
    focal = model.fx_px if model is not None else FOCAL_NOMINAL_PX
    return num / np.where(den > 0.0, den, np.inf) * focal
