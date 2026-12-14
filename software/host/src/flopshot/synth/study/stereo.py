"""Triangulation, the fit and the launch angles, vectorized over many trials (study only).

This is a reference implementation of vision-design.md sections 8.3 (steps 1, 2 and 4), 8.4
(steps 1 and 2) and 8.5 (steps 2 and 3) for the camera geometry study. It is not the analysis
(Vision 4 writes ``flopshot.analysis.position`` and ``fit``). The cameras of the arrangements
of the study have no lens distortion (the nominal lens of vision-design.md section 6.5). For a
rig with lens distortion (the measured unit, ``flopshot.synth.study.unit``) the projection, its
Jacobian and the correction of the sphere image include the distortion of each camera.

Shapes: ``M`` points, or ``T`` trials of ``K`` flashes.
"""

from __future__ import annotations

import numpy as np

from flopshot.analysis import geometry as analysis_geometry
from flopshot.synth.camera import Cam, StereoRig

_GN_ITERATIONS = 2


def project(rig: StereoRig, cam: Cam, p_unit: np.ndarray) -> np.ndarray:
    """Points (..., 3) of the unit frame to image coordinates (..., 2)."""
    p = np.asarray(p_unit, dtype=np.float64)
    flat = p.reshape(-1, 3)
    return rig.project(cam, flat).reshape(*p.shape[:-1], 2)


def projection_jacobian(rig: StereoRig, cam: Cam, p_unit: np.ndarray) -> np.ndarray:
    """d(x, y) / d(p_unit) for points (M, 3): (M, 2, 3). The pinhole, and for a lens with
    distortion also the derivative of the distortion (OpenCV model, analytic)."""
    r, _t = rig.pose(cam)
    m = rig.model(cam)
    pc = rig.to_cam(cam, p_unit)
    x, y, z = pc[:, 0], pc[:, 1], pc[:, 2]
    j = np.zeros((pc.shape[0], 2, 3))
    if m.has_distortion:
        k1, k2, p1, p2, k3 = m.dist
        xn, yn = x / z, y / z
        r2 = xn * xn + yn * yn
        radial = 1.0 + r2 * (k1 + r2 * (k2 + r2 * k3))
        g = 2.0 * k1 + r2 * (4.0 * k2 + 6.0 * k3 * r2)
        # d(xd, yd) / d(xn, yn): [[a, b], [b, d]].
        a = radial + g * xn * xn + 2.0 * p1 * yn + 6.0 * p2 * xn
        b = g * xn * yn + 2.0 * p1 * xn + 2.0 * p2 * yn
        d = radial + g * yn * yn + 6.0 * p1 * yn + 2.0 * p2 * xn
        j[:, 0, 0] = m.fx_px * a / z
        j[:, 0, 1] = m.fx_px * b / z
        j[:, 0, 2] = -m.fx_px * (a * xn + b * yn) / z
        j[:, 1, 0] = m.fy_px * b / z
        j[:, 1, 1] = m.fy_px * d / z
        j[:, 1, 2] = -m.fy_px * (b * xn + d * yn) / z
        return j @ r.T
    j[:, 0, 0] = m.fx_px / z
    j[:, 0, 2] = -m.fx_px * x / (z * z)
    j[:, 1, 1] = m.fy_px / z
    j[:, 1, 2] = -m.fy_px * y / (z * z)
    # p_cam = R^T (p - t), thus d p_cam / d p = R^T.
    return j @ r.T


def sphere_corrected_centre(
    rig: StereoRig, cam: Cam, x_px: np.ndarray, y_px: np.ndarray, r_px: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """vision-design.md section 8.3 step 1: from the circle of the ball image to the image of
    the line of sight to the centre of the sphere.

    Without lens distortion: the closed form of the study. With lens distortion: the circle is
    in the raw image, and the result is the raw image point of the centre of the sphere. The
    function then uses the inversion of the analysis
    (``flopshot.analysis.geometry.sphere_from_circles``, exact also with distortion)."""
    m = rig.model(cam)
    if m.has_distortion:
        shape = np.shape(x_px)
        d, _alpha = analysis_geometry.sphere_from_circles(m, x_px, y_px, r_px)
        uv = m.project_cam(d)
        return uv[:, 0].reshape(shape), uv[:, 1].reshape(shape)
    dx = (np.asarray(x_px, dtype=np.float64) - m.cx_px) / m.fx_px
    dy = (np.asarray(y_px, dtype=np.float64) - m.cy_px) / m.fy_px
    rn = np.asarray(r_px, dtype=np.float64) / m.fx_px
    rho = np.hypot(dx, dy)
    t1 = np.arctan(rho - rn)
    t2 = np.arctan(rho + rn)
    theta = 0.5 * (t1 + t2)
    with np.errstate(invalid="ignore", divide="ignore"):
        scale = np.where(rho > 1e-12, np.tan(theta) / rho, 1.0)
    return m.cx_px + m.fx_px * dx * scale, m.cy_px + m.fy_px * dy * scale


def triangulate(rig: StereoRig, xa: np.ndarray, xb: np.ndarray) -> np.ndarray:
    """vision-design.md section 8.3 step 2: the mid-point of the shortest segment between the
    two lines of sight, then Gauss-Newton iterations of the reprojection error. ``xa``, ``xb``:
    image points (M, 2) of the same flash in camera A and camera B. Result (M, 3)."""
    xa = np.asarray(xa, dtype=np.float64).reshape(-1, 2)
    xb = np.asarray(xb, dtype=np.float64).reshape(-1, 2)
    oa = rig.pose("a")[1]
    ob = rig.pose("b")[1]
    da = rig.rays_unit("a", xa[:, 0], xa[:, 1])
    db = rig.rays_unit("b", xb[:, 0], xb[:, 1])
    w0 = oa - ob
    a = np.einsum("ij,ij->i", da, da)
    b = np.einsum("ij,ij->i", da, db)
    c = np.einsum("ij,ij->i", db, db)
    d = da @ w0
    e = db @ w0
    den = a * c - b * b
    s = (b * e - c * d) / den
    t = (a * e - b * d) / den
    p = 0.5 * ((oa + s[:, None] * da) + (ob + t[:, None] * db))
    obs = np.concatenate([xa, xb], axis=1)
    for _ in range(_GN_ITERATIONS):
        res = np.concatenate([project(rig, "a", p), project(rig, "b", p)], axis=1) - obs
        j = np.concatenate(
            [projection_jacobian(rig, "a", p), projection_jacobian(rig, "b", p)], axis=1
        )
        jtj = np.einsum("mki,mkj->mij", j, j)
        jtr = np.einsum("mki,mk->mi", j, res)
        p = p - np.linalg.solve(jtj, jtr[:, :, None])[:, :, 0]
    return p


def position_cov(rig: StereoRig, p_unit: np.ndarray, sigma_px: float) -> np.ndarray:
    """vision-design.md section 8.3 step 4: ``sigma^2 (J^T J)^-1`` of a stereo position,
    with the same ``sigma`` for ``x`` and ``y`` of the two cameras. (M, 3, 3)."""
    p = np.asarray(p_unit, dtype=np.float64).reshape(-1, 3)
    j = np.concatenate([projection_jacobian(rig, "a", p), projection_jacobian(rig, "b", p)], axis=1)
    return sigma_px**2 * np.linalg.inv(np.einsum("mki,mkj->mij", j, j))


def fit_velocity(
    times_s: np.ndarray,
    positions: np.ndarray,
    covs: np.ndarray,
    used: np.ndarray,
    g_unit: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """vision-design.md section 8.4 steps 1 and 2: ``p(t) = p0 + v t + g t^2 / 2`` by
    generalised least squares with the covariance of each position.

    ``times_s`` (T, K): seconds from the reference time (the launch). ``positions`` (T, K, 3),
    ``covs`` (T, K, 3, 3), ``used`` (T, K) bool. Result: ``p0`` (T, 3), ``v`` (T, 3) and the
    covariance of ``v`` (T, 3, 3). A trial with fewer than 2 used positions gives NaN.
    """
    t = np.asarray(times_s, dtype=np.float64)
    w = np.linalg.inv(np.where(used[..., None, None], covs, np.eye(3)))
    w = np.where(used[..., None, None], w, 0.0)
    y = positions - 0.5 * g_unit * (t * t)[..., None]
    s0 = w.sum(axis=1)
    s1 = (w * t[..., None, None]).sum(axis=1)
    s2 = (w * (t * t)[..., None, None]).sum(axis=1)
    b0 = np.einsum("tkij,tkj->ti", w, y)
    b1 = np.einsum("tkij,tkj->ti", w * t[..., None, None], y)
    n = np.zeros((t.shape[0], 6, 6))
    n[:, :3, :3] = s0
    n[:, :3, 3:] = s1
    n[:, 3:, :3] = s1
    n[:, 3:, 3:] = s2
    rhs = np.concatenate([b0, b1], axis=1)
    ok = used.sum(axis=1) >= 2
    n[~ok] = np.eye(6)
    sol = np.linalg.solve(n, rhs[:, :, None])[:, :, 0]
    cov = np.linalg.inv(n)
    p0, v = sol[:, :3], sol[:, 3:]
    cov_v = cov[:, 3:, 3:]
    p0[~ok] = np.nan
    v[~ok] = np.nan
    cov_v[~ok] = np.nan
    return p0, v, cov_v


def shot_values(v_target: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Ball speed, vertical and horizontal launch angle in degrees (vision-frames.md section
    8.2) of velocities (T, 3) in the target frame."""
    vx, vy, vz = v_target[..., 0], v_target[..., 1], v_target[..., 2]
    speed = np.linalg.norm(v_target, axis=-1)
    vla = np.degrees(np.arctan2(vz, np.hypot(vx, vy)))
    hla = np.degrees(np.arctan2(-vy, vx))
    return speed, vla, hla


def shot_value_sigmas(
    v_target: np.ndarray, cov_target: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Linear propagation of the velocity covariance to the speed (m/s), the VLA and the HLA
    (degrees): vision-design.md section 8.5 step 4 (the fit part)."""
    vx, vy, vz = v_target[:, 0], v_target[:, 1], v_target[:, 2]
    s2 = vx * vx + vy * vy + vz * vz
    s = np.sqrt(s2)
    h2 = vx * vx + vy * vy
    h = np.sqrt(h2)
    js = v_target / s[:, None]
    jv = np.stack([-vz * vx / (h * s2), -vz * vy / (h * s2), h / s2], axis=1)
    jh = np.stack([vy / h2, -vx / h2, np.zeros_like(vx)], axis=1)

    def var(j: np.ndarray) -> np.ndarray:
        return np.einsum("ti,tij,tj->t", j, cov_target, j)

    return (
        np.sqrt(var(js)),
        np.degrees(np.sqrt(var(jv))),
        np.degrees(np.sqrt(var(jh))),
    )
