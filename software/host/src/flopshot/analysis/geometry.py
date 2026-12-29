"""The lens model and the geometry of the two cameras (vision-design.md sections 6.5, 8.2, 8.3
and 12.1).

Task V4-T1 (issue #83) makes this module with the lens model that the detector needs: the
distortion of OpenCV (k1, k2, p1, p2, k3) and its inverse, and the unit rays of image points.
Task V4-T2 (issue #84) adds what the associate step needs (section 8.2):

- ``sphere_from_circles``: the line of sight to the centre of a ball and the half-angle of its
  cone, from the circle of the ball image (the sphere correction of section 8.3 step 1). It
  is the exact inverse of ``sphere_circles``, also with lens distortion.
- ``sphere_circles``: the circle of the image of a ball at a known position, with the
  definition of the synthetic truth (``flopshot.synth.projection``).
- ``epipolar_distance_px``: the distance of a ball centre in camera B from the epipolar line of
  a ball centre in camera A (section 8.2 step 7).
- ``down_cam``: the nominal direction of gravity in a camera frame.

Task V4-T3 (issue #85) adds what the position step needs (section 8.3):

- ``ball_circles``: the circles of the images of balls at known positions in the unit frame,
  NaN for a ball that is not in front of the camera.
- ``triangulate_circles``: the stereo position of a ball from its circles in the two cameras,
  with its covariance and its residuals (section 8.3 steps 2 and 4).
- ``radius_points``: the position of a ball from its circle in one camera and the known ball
  radius, with its covariance (section 8.3 steps 3 and 4).

Image coordinates: (0, 0) is the centre of the top-left pixel, x to the right, y down
(vision-frames.md section 4.1). Normalised coordinates: ``(X / Z, Y / Z)`` in the camera frame.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from flopshot import native
from flopshot.analysis.calibration import CameraCalibration, CameraModel
from flopshot.analysis.types import BALL_RADIUS_M, FOCAL_NOMINAL_PX, IMAGE_WIDTH_PX, Camera

_NEWTON_ITERATIONS = 12
#: The fixed-point iterations of ``sphere_from_circles``. The correction is small (less than
#: 1.5 px at the edge of the image), thus a few iterations converge to far below 0.001 px.
_SPHERE_ITERATIONS = 8
#: With lens distortion: the fixed-point iterations of ``sphere_from_circles`` against the
#: forward model ``sphere_circles``. The first inversion is wrong by up to approximately 1.3 px
#: (k1 = -0.3); each iteration reduces the error by a factor of approximately 100.
_DISTORTED_ITERATIONS = 4
#: The points of the distorted outline for the least-squares circle (as the synthetic truth).
_OUTLINE_POINTS = 64
_OUTLINE_ANGLES = np.linspace(0.0, 2.0 * np.pi, _OUTLINE_POINTS, endpoint=False)
_OUTLINE_COS = np.cos(_OUTLINE_ANGLES)[None, :]
_OUTLINE_SIN = np.sin(_OUTLINE_ANGLES)[None, :]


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
    """The inverse of ``distort`` (Newton iterations with the analytic Jacobian).

    The compiled kernel (``flopshot.native``) does the work if it is there. It gives the same
    bits as the NumPy code below, which is the reference."""
    if not has_distortion(model):
        return xd, yd
    done = native.undistort(model.dist, xd, yd, _NEWTON_ITERATIONS)
    if done is not None:
        return done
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
    centre, radial, across = _half_axes(theta, alpha)
    prod = radial * across
    return centre, np.sqrt(np.where(prod >= 0.0, prod, np.nan))


def _half_axes(theta: np.ndarray, alpha: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The ellipse of a sphere on the normalised image plane: the distance of its centre from
    the principal point, the radial half axis and the other half axis. With
    ``A = cos(theta)^2 - sin(alpha)^2``: centre ``sin(theta) cos(theta) / A``, radial half axis
    ``sin(alpha) cos(alpha) / A``, other half axis ``sin(alpha) / sqrt(A)`` (the section of the
    cone that touches the sphere by the plane ``Z = 1``). NaN if ``A <= 0`` (the outline is not
    an ellipse on the plane: not a ball image)."""
    sa = np.sin(alpha)
    a = np.cos(theta) ** 2 - sa * sa
    a = np.where(a > 0.0, a, np.nan)
    return np.sin(theta) * np.cos(theta) / a, sa * np.cos(alpha) / a, sa / np.sqrt(a)


def sphere_from_circles(
    model: CameraModel, x_px: np.ndarray, y_px: np.ndarray, r_px: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """The line of sight to the centre of a ball and the half-angle of its cone, from the
    circle of the ball image (vision-design.md section 8.3 step 1).

    The image of a sphere is an ellipse. Its centre is not the image of the centre of the
    sphere, and its circle is not the radial half axis. In the normalised image plane, a sphere
    at the angle ``theta`` from the optical axis with the cone half-angle ``alpha`` gives an
    ellipse with the centre at ``(tan(theta + alpha) + tan(theta - alpha)) / 2`` on the radial
    line, the radial half axis ``(tan(theta + alpha) - tan(theta - alpha)) / 2`` and the other
    half axis ``sin(alpha) / sqrt(cos(theta)^2 - sin(alpha)^2)`` (``_half_axes``).

    The circle of a ball image has the definition of ``sphere_circles``. This function is its
    inverse:

    - Without lens distortion the inversion is exact (closed-form relation, fixed-point
      iterations to far below 0.001 px).
    - With lens distortion, a first inversion removes the distortion from the centre and from
      four points of the circle (the local scale of the distortion). Then fixed-point
      iterations with ``sphere_circles`` remove the rest of the error. The result agrees with
      the circle of ``sphere_circles`` to below 0.001 px (test
      ``test_the_sphere_inversion_is_exact_with_a_strong_lens_distortion``).

    Returns ``(d, alpha)``: ``d`` (n, 3) the unit directions to the centres in the camera frame,
    ``alpha`` (n,) in radians. The distance to the centre of a ball is
    ``BALL_RADIUS_M / sin(alpha)``.
    """
    x = np.atleast_1d(np.asarray(x_px, dtype=np.float64))
    y = np.atleast_1d(np.asarray(y_px, dtype=np.float64))
    r = np.atleast_1d(np.asarray(r_px, dtype=np.float64))
    d, alpha = _sphere_first(model, x, y, r)
    if not has_distortion(model) or x.size == 0:
        return d, alpha
    # Fixed-point iterations: correct the input circle by the error of the forward model.
    xi, yi, ri = x.copy(), y.copy(), r.copy()
    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(r) & (r > 0.0)
    for _ in range(_DISTORTED_ITERATIONS):
        dist = BALL_RADIUS_M / np.sin(np.where(ok, alpha, 0.1))
        pred = sphere_circles(model, d * dist[:, None], BALL_RADIUS_M)
        ex, ey, er = x - pred[:, 0], y - pred[:, 1], r - pred[:, 2]
        good = ok & np.isfinite(ex) & np.isfinite(ey) & np.isfinite(er)
        if not np.any(good):
            break
        xi = np.where(good, xi + ex, xi)
        yi = np.where(good, yi + ey, yi)
        ri = np.where(good, ri + er, ri)
        d, alpha = _sphere_first(model, xi, yi, ri)
        if max(float(np.max(np.abs(ex[good]))), float(np.max(np.abs(ey[good])))) < 1e-6:
            break
    return d, alpha


def _sphere_first(
    model: CameraModel, x: np.ndarray, y: np.ndarray, r: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """The inversion of the circle of an undistorted image (exact), with the distortion removed
    from the centre and from four points of the circle (an approximation with distortion)."""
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
    centres ``p_cam_m`` (n, 3, camera frame): the inverse of ``sphere_from_circles``.

    The definition of the circle is the definition of the synthetic truth
    (``flopshot.synth.projection``; the circle that an image label of the ball gives):

    - Without lens distortion: the centre of the ellipse and the square root of the product
      of its half axes.
    - With lens distortion: the least-squares circle (Kasa) through 64 points of the distorted
      outline (points at equal steps of the parameter of the undistorted ellipse).

    The detector fits a circle to the edge points of the image (section 7.3). Its circle has a
    small bias of its own relative to this definition.
    """
    p = np.atleast_2d(np.asarray(p_cam_m, dtype=np.float64))
    px_c, py_c, pz_c = p[:, 0], p[:, 1], p[:, 2]
    dist = np.sqrt(px_c * px_c + py_c * py_c + pz_c * pz_c)
    alpha = np.arcsin(np.clip(radius_m / dist, 0.0, 1.0))
    theta = np.arccos(np.clip(pz_c / dist, -1.0, 1.0))
    lateral = np.hypot(px_c, py_c)
    safe = np.where(lateral > 0.0, lateral, 1.0)
    ux = np.where(lateral > 0.0, px_c / safe, 1.0)
    uy = np.where(lateral > 0.0, py_c / safe, 0.0)
    centre, radius = _outline(theta, alpha)
    cx, cy = centre * ux, centre * uy
    if not has_distortion(model):
        return np.column_stack(
            [model.fx_px * cx + model.cx_px, model.fy_px * cy + model.cy_px, radius * model.fx_px]
        )
    _, radial, across = _half_axes(theta, alpha)
    cs, sn = _OUTLINE_COS, _OUTLINE_SIN
    px = cx[:, None] + radial[:, None] * cs * ux[:, None] - across[:, None] * sn * uy[:, None]
    py = cy[:, None] + radial[:, None] * cs * uy[:, None] + across[:, None] * sn * ux[:, None]
    xd, yd = distort(model, px, py)
    return _kasa(model.fx_px * xd + model.cx_px, model.fy_px * yd + model.cy_px)


def _kasa(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """The algebraic least-squares circles (Kasa) through the points of each row: (n, 3)."""
    mx, my = x.mean(axis=1, keepdims=True), y.mean(axis=1, keepdims=True)
    u, v = x - mx, y - my
    suu, svv, suv = (u * u).mean(axis=1), (v * v).mean(axis=1), (u * v).mean(axis=1)
    rr = u * u + v * v
    bu, bv = (u * rr).mean(axis=1) / 2.0, (v * rr).mean(axis=1) / 2.0
    det = suu * svv - suv * suv
    safe = np.where(det != 0.0, det, np.nan)
    ox = (bu * svv - bv * suv) / safe
    oy = (bv * suu - bu * suv) / safe
    r = np.sqrt(ox * ox + oy * oy + suu + svv)
    return np.column_stack([mx[:, 0] + ox, my[:, 0] + oy, r])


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


# --- The position of a ball (section 8.3, task V4-T3) -------------------------------------------

#: The pose of a camera in the unit frame: ``(R_unit_cam, t_unit_cam)``, with
#: ``p_unit = R_unit_cam @ p_cam + t_unit_cam``.
Pose = tuple[np.ndarray, np.ndarray]

#: The largest number of Gauss-Newton iterations of a stereo position. The mid-point of the
#: two lines of sight is already exact for perfect circles (the sphere correction is exact),
#: thus 2 iterations converge for real circles; the loop stops when the step is less than
#: ``_GN_STEP_M``.
_GN_ITERATIONS_MAX = 5
_GN_STEP_M = 1e-10
#: The steps of the numerical derivatives: of a position (m) and of a circle (px). The
#: forward model (``sphere_circles``) is smooth; the inverse (``sphere_from_circles``) is exact
#: to approximately 1e-8 px with distortion, thus 0.01 px gives the derivative to 1e-6.
_DIFF_STEP_M = 1e-6
_DIFF_STEP_PX = 0.01
#: The largest condition number of the normal matrix of a stereo position.
_COND_MAX = 1e12


def pose_of(calibration: CameraCalibration, camera: Camera, t_unit_cam_b: np.ndarray) -> Pose:
    """The pose of a camera: the identity for camera A (the unit frame is camera frame A),
    ``R_unit_cam_b`` and ``t_unit_cam_b`` for camera B (vision-frames.md section 5.2)."""
    if camera == "a":
        return np.eye(3), np.zeros(3)
    return (
        np.asarray(calibration.R_unit_cam_b, dtype=np.float64),
        np.asarray(t_unit_cam_b, dtype=np.float64).reshape(3),
    )


def ball_circles(
    model: CameraModel, pose: Pose, p_unit_m: np.ndarray, radius_m: float = BALL_RADIUS_M
) -> np.ndarray:
    """The circles (n, 3: ``x``, ``y``, ``r`` in px) of the images of balls with the centres
    ``p_unit_m`` (n, 3), with the definition of ``sphere_circles``. NaN for a ball whose
    centre is not more than one ball radius in front of the camera (no image)."""
    r_uc, t_uc = pose
    p = np.atleast_2d(np.asarray(p_unit_m, dtype=np.float64))
    pc = (p - t_uc) @ r_uc
    with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
        out = sphere_circles(model, pc, radius_m)
        front = pc[:, 2] > radius_m
    out[~front] = np.nan
    return out


@dataclass(frozen=True, slots=True, eq=False)
class StereoSolution:
    """The result of ``triangulate_circles`` for n pairs of circles."""

    #: The centres of the balls in the unit frame (n, 3) (m). NaN where ``reason`` is set.
    p_unit_m: np.ndarray
    #: Their covariances (n, 3, 3) (m^2).
    p_unit_cov: np.ndarray
    #: The observed centre less the centre of the circle of the position (n, 2, 2) (px): the
    #: cameras A and B, then ``x`` and ``y``.
    residual_px: np.ndarray
    #: The sum of the squared residuals, each divided by its uncertainty (n,).
    chi2: np.ndarray
    #: The observed radius less the radius of the circle of the position (n, 2) (px).
    radius_residual_px: np.ndarray
    #: ``""`` for a position, else the reason of the failure (n,): ``non_finite``,
    #: ``parallel`` or ``behind_camera``.
    reason: np.ndarray

    @property
    def reprojection_px(self) -> np.ndarray:
        """The RMS reprojection error (n,) (px): the root of the mean over the two cameras of
        the squared distance between the observed and the predicted centre."""
        return np.sqrt(np.sum(self.residual_px**2, axis=(1, 2)) / 2.0)


def _valid_circles(c: np.ndarray, sigma: np.ndarray) -> np.ndarray:
    with np.errstate(invalid="ignore"):
        return (
            np.all(np.isfinite(c), axis=1)
            & (c[:, 2] > 0.0)
            & np.all(np.isfinite(sigma), axis=1)
            & np.all(sigma > 0.0, axis=1)
        )


def _safe_circles(model: CameraModel, c: np.ndarray, ok: np.ndarray) -> np.ndarray:
    """The circles with a harmless circle at the principal point where ``ok`` is false (the
    vectorised calculation must not see NaN or a zero radius)."""
    dummy = np.array([model.cx_px, model.cy_px, 10.0])
    return np.where(ok[:, None], c, dummy)


def triangulate_circles(
    models: Sequence[CameraModel],
    poses: Sequence[Pose],
    circles: Sequence[np.ndarray],
    sigma_px: Sequence[np.ndarray],
    *,
    angle_min_rad: float,
) -> StereoSolution:
    """The stereo positions of balls from their circles in two cameras (vision-design.md
    section 8.3 steps 1, 2 and 4).

    ``models``, ``poses``, ``circles`` and ``sigma_px`` have one item for each of the two
    cameras. ``circles[k]`` is (n, 3) (``x``, ``y``, ``r`` in px), ``sigma_px[k]`` (n,) the
    standard uncertainty of ``x`` and of ``y``.

    1. The line of sight of each circle: ``sphere_from_circles`` (the sphere correction).
    2. The first value: the mid-point of the shortest segment between the two lines.
    3. Gauss-Newton iterations that make the sum of the squared normalised differences between
       the observed centres and the centres of the circles of the position a minimum (the
       forward model ``ball_circles``, with the distortion). The radius is not used: it is a
       separate check (``radius_residual_px``).
    4. The covariance ``(J^T J)^-1`` of the normalised residuals: this is
       ``J_p · diag(sigma^2) · J_p^T`` of section 8.3 step 4 for this estimate.

    No exception for bad input: a pair with a value that is not finite gives ``non_finite``;
    lines of sight with an angle less than ``angle_min_rad`` give ``parallel``; lines that
    meet behind a camera, or a position that is not in front of the two cameras, give
    ``behind_camera``.
    """
    m_a, m_b = models
    c_a = np.atleast_2d(np.asarray(circles[0], dtype=np.float64)).reshape(-1, 3)
    c_b = np.atleast_2d(np.asarray(circles[1], dtype=np.float64)).reshape(-1, 3)
    n = c_a.shape[0]
    s_a = np.broadcast_to(np.asarray(sigma_px[0], dtype=np.float64), (n,))
    s_b = np.broadcast_to(np.asarray(sigma_px[1], dtype=np.float64), (n,))
    reason = np.full(n, "", dtype=object)
    ok = _valid_circles(c_a, s_a[:, None]) & _valid_circles(c_b, s_b[:, None])
    reason[~ok] = "non_finite"
    p = np.full((n, 3), np.nan)
    cov = np.full((n, 3, 3), np.nan)
    res_px = np.full((n, 2, 2), np.nan)
    chi2 = np.full(n, np.nan)
    rad = np.full((n, 2), np.nan)
    if n == 0:
        return StereoSolution(p, cov, res_px, chi2, rad, reason)

    # Steps 1 and 2: the lines of sight in the unit frame and their mid-point.
    lines = []
    for model, (r_uc, t_uc), c in ((m_a, poses[0], c_a), (m_b, poses[1], c_b)):
        safe = _safe_circles(model, c, ok)
        d, _ = sphere_from_circles(model, safe[:, 0], safe[:, 1], safe[:, 2])
        lines.append((np.asarray(t_uc, dtype=np.float64), d @ np.asarray(r_uc).T))
    (o_a, d_a), (o_b, d_b) = lines
    # A line of sight that is not finite (for example a lens model whose undistortion does not
    # converge) is not a parallel line.
    no_line = ok & ~(np.all(np.isfinite(d_a), axis=1) & np.all(np.isfinite(d_b), axis=1))
    reason[no_line] = "non_finite"
    ok &= ~no_line
    with np.errstate(invalid="ignore", divide="ignore"):
        cos_ab = np.einsum("ij,ij->i", d_a, d_b)
        den = 1.0 - cos_ab * cos_ab
        parallel = ok & ~(den > np.sin(angle_min_rad) ** 2)
        reason[parallel] = "parallel"
        w0 = o_a - o_b
        da_w, db_w = d_a @ w0, d_b @ w0
        s = (cos_ab * db_w - da_w) / den
        u = (db_w - cos_ab * da_w) / den
        behind = (reason == "") & ~((s > 0.0) & (u > 0.0))
    reason[behind] = "behind_camera"
    live = reason == ""
    p[live] = 0.5 * ((o_a + s[live, None] * d_a[live]) + (o_b + u[live, None] * d_b[live]))

    obs = np.concatenate([c_a[:, :2], c_b[:, :2]], axis=1)
    sig = np.stack([s_a, s_a, s_b, s_b], axis=1)

    def predict(pp: np.ndarray, rows: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        pa = ball_circles(m_a, poses[0], pp)
        pb = ball_circles(m_b, poses[1], pp)
        k = np.tile(rows, pp.shape[0] // rows.size)
        res = (np.concatenate([pa[:, :2], pb[:, :2]], axis=1) - obs[k]) / sig[k]
        return res, np.stack([pa[:, 2], pb[:, 2]], axis=1)

    def jacobian(pp: np.ndarray, rows: np.ndarray) -> np.ndarray:
        steps = np.concatenate([np.eye(3), -np.eye(3)]) * _DIFF_STEP_M
        shifted = (pp[None, :, :] + steps[:, None, :]).reshape(-1, 3)
        res, _ = predict(shifted, rows)
        res = res.reshape(6, pp.shape[0], 4)
        return np.transpose((res[:3] - res[3:]) / (2.0 * _DIFF_STEP_M), (1, 2, 0))

    # Step 3: Gauss-Newton.
    for _ in range(_GN_ITERATIONS_MAX):
        rows = np.flatnonzero(reason == "")
        if rows.size == 0:
            break
        res, _ = predict(p[rows], rows)
        jac = jacobian(p[rows], rows)
        jtj = np.einsum("nki,nkj->nij", jac, jac)
        good = np.all(np.isfinite(res), axis=1) & np.all(np.isfinite(jtj), axis=(1, 2))
        reason[rows[~good]] = "behind_camera"
        rows, res, jac, jtj = rows[good], res[good], jac[good], jtj[good]
        if rows.size == 0:
            break
        cond = np.linalg.cond(jtj)
        solvable = np.isfinite(cond) & (cond < _COND_MAX)
        reason[rows[~solvable]] = "parallel"
        rows, res, jac, jtj = rows[solvable], res[solvable], jac[solvable], jtj[solvable]
        if rows.size == 0:
            break
        jtr = np.einsum("nki,nk->ni", jac, res)
        step = np.linalg.solve(jtj, jtr[:, :, None])[:, :, 0]
        p[rows] -= step
        if float(np.max(np.abs(step))) < _GN_STEP_M:
            break

    # Step 4: the covariance and the residuals at the final position.
    rows = np.flatnonzero(reason == "")
    if rows.size:
        res, r_pred = predict(p[rows], rows)
        jac = jacobian(p[rows], rows)
        jtj = np.einsum("nki,nkj->nij", jac, jac)
        good = np.all(np.isfinite(res), axis=1) & np.all(np.isfinite(jtj), axis=(1, 2))
        cond = np.where(good, np.linalg.cond(np.where(good[:, None, None], jtj, np.eye(3))), 0)
        good &= np.isfinite(cond) & (cond < _COND_MAX)
        bad_rows = rows[~good]
        reason[bad_rows] = np.where(
            np.all(np.isfinite(res[~good]), axis=1), "parallel", "behind_camera"
        )
        rows, res, jtj, r_pred = rows[good], res[good], jtj[good], r_pred[good]
        cov[rows] = np.linalg.inv(jtj)
        res_px[rows] = (-res * sig[rows]).reshape(-1, 2, 2)
        chi2[rows] = np.sum(res * res, axis=1)
        rad[rows] = np.stack([c_a[rows, 2], c_b[rows, 2]], axis=1) - r_pred
    failed = reason != ""
    p[failed] = np.nan
    cov[failed] = np.nan
    return StereoSolution(p, cov, res_px, chi2, rad, reason)


@dataclass(frozen=True, slots=True, eq=False)
class RadiusSolution:
    """The result of ``radius_points`` for n circles of one camera."""

    #: The centres of the balls in the unit frame (n, 3) (m). NaN where ``reason`` is set.
    p_unit_m: np.ndarray
    #: Their covariances (n, 3, 3) (m^2).
    p_unit_cov: np.ndarray
    #: ``""`` for a position, else ``non_finite`` or ``behind_camera`` (n,).
    reason: np.ndarray


def radius_points(
    model: CameraModel, pose: Pose, circles: np.ndarray, sigma_px: np.ndarray
) -> RadiusSolution:
    """The positions of balls from their circles in one camera and the known ball radius
    (vision-design.md section 8.3 steps 1, 3 and 4).

    ``circles`` (n, 3): ``x``, ``y``, ``r`` (px). ``sigma_px`` (n, 3): the standard uncertainty
    of ``x``, ``y`` and ``r``. The distance from the optical centre to the centre of the ball is
    ``BALL_RADIUS_M / sin(alpha)`` along the line of sight (``sphere_from_circles``). The
    covariance is ``J · diag(sigma^2) · J^T`` with the derivatives ``J`` of the position for
    ``x``, ``y`` and ``r`` (numerical, central differences of 0.01 px).
    """
    c = np.atleast_2d(np.asarray(circles, dtype=np.float64)).reshape(-1, 3)
    n = c.shape[0]
    sig = np.broadcast_to(np.asarray(sigma_px, dtype=np.float64), (n, 3))
    reason = np.full(n, "", dtype=object)
    ok = _valid_circles(c, sig)
    reason[~ok] = "non_finite"
    p = np.full((n, 3), np.nan)
    cov = np.full((n, 3, 3), np.nan)
    if n == 0 or not np.any(ok):
        return RadiusSolution(p, cov, reason)
    r_uc, t_uc = (np.asarray(v, dtype=np.float64) for v in pose)
    safe = _safe_circles(model, c, ok)

    def points(cc: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        with np.errstate(invalid="ignore", divide="ignore"):
            d, alpha = sphere_from_circles(model, cc[:, 0], cc[:, 1], cc[:, 2])
            dist = BALL_RADIUS_M / np.sin(alpha)
        p_cam = d * dist[:, None]
        return p_cam @ r_uc.T + t_uc, p_cam[:, 2]

    p_all, z = points(safe)
    steps = np.concatenate([np.eye(3), -np.eye(3)]) * _DIFF_STEP_PX
    shifted = (safe[None, :, :] + steps[:, None, :]).reshape(-1, 3)
    q, _ = points(shifted)
    q = q.reshape(6, n, 3)
    jac = np.transpose((q[:3] - q[3:]) / (2.0 * _DIFF_STEP_PX), (1, 2, 0))  # (n, 3 pos, 3 in)
    cov_all = np.einsum("nij,nj,nkj->nik", jac, sig * sig, jac)
    with np.errstate(invalid="ignore"):
        front = z > BALL_RADIUS_M
    finite = np.all(np.isfinite(p_all), axis=1) & np.all(np.isfinite(cov_all), axis=(1, 2))
    reason[ok & ~finite] = "non_finite"
    reason[ok & finite & ~front] = "behind_camera"
    good = reason == ""
    p[good] = p_all[good]
    cov[good] = cov_all[good]
    return RadiusSolution(p, cov, reason)
