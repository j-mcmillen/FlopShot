"""The rotation helpers of the analysis, the calibration, the benchmarks and the study of the
calibration fixture (issue #375, item 27 of issue #346).

A rotation vector is the axis (a unit vector) x the angle in radians. A rotation matrix ``R``
turns column vectors: ``q = R @ p``. The module uses NumPy only and imports nothing of
``flopshot``, thus each package can import it.

``flopshot.cameras.rotation`` is a different thing: the turn of the frames of a camera by 180
degrees.

Two functions make a matrix from a rotation vector. They give the same rotation with a different
arithmetic (the results agree to approximately 1e-15 from the angle ``SMALL_ANGLE_RAD`` on):

- ``rotvec_to_matrix``: many vectors in one call (the search of the orientation of a marked ball).
  Below the angle ``SMALL_ANGLE_RAD`` its turn is too small (an error of less than 1e-12).
- ``exp_so3``: one vector. Below the angle ``SMALL_ANGLE_RAD`` it is ``I + skew(w)``, correct to
  the first order. The fixture solver uses it, and its results stay the same bit for bit.

The generator of the synthetic images does not use this module: ``flopshot.synth.geometry`` (the
position of the unit) and ``flopshot.synth.objects.shapes`` (the objects) have their own rotation
matrices on purpose. The generator is the independent truth for the tests of the analysis
(``tests/test_rotation.py`` compares them).

``flopshot.synth.study.marking.orient`` also keeps its own helpers (``rotvec_to_matrix``,
``matrix_to_rotvec``, ``angle_deg``, ``quat_to_matrix``) with a different arithmetic. This module
does not replace them: issue #375 does not name them, and a study keeps the arithmetic that made
its results.
"""

from __future__ import annotations

import math

import numpy as np

#: The limit of a very small angle (module text).
SMALL_ANGLE_RAD = 1e-12


def skew(v: np.ndarray) -> np.ndarray:
    """The matrix of the cross product: ``skew(v) @ p = v x p``."""
    return np.array(
        [[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]],
        dtype=np.float64,
    )


def exp_so3(w: np.ndarray) -> np.ndarray:
    """The rotation matrix (3, 3) of ONE rotation vector (3,) (Rodrigues:
    ``I + sin t [k]x + (1 - cos t) [k]x^2``), also for a very small angle (module text)."""
    ang = float(np.linalg.norm(w))
    if ang < SMALL_ANGLE_RAD:
        return np.eye(3) + skew(w)
    k = skew(w / ang)
    return np.eye(3) + math.sin(ang) * k + (1.0 - math.cos(ang)) * (k @ k)


def rotvec_to_matrix(v: np.ndarray) -> np.ndarray:
    """Rotation matrices (..., 3, 3) from rotation vectors (..., 3) (Rodrigues:
    ``cos t I + sin t [k]x + (1 - cos t) k k^T``)."""
    v = np.asarray(v, dtype=np.float64)
    t = np.sqrt(np.sum(v * v, axis=-1))
    k = v / np.maximum(t, SMALL_ANGLE_RAD)[..., None]
    c = np.cos(t)
    s = np.sin(t)
    c1 = 1.0 - c
    x, y, z = k[..., 0], k[..., 1], k[..., 2]
    out = np.empty((*v.shape[:-1], 3, 3))
    out[..., 0, 0] = c + c1 * x * x
    out[..., 0, 1] = c1 * x * y - s * z
    out[..., 0, 2] = c1 * x * z + s * y
    out[..., 1, 0] = c1 * x * y + s * z
    out[..., 1, 1] = c + c1 * y * y
    out[..., 1, 2] = c1 * y * z - s * x
    out[..., 2, 0] = c1 * x * z - s * y
    out[..., 2, 1] = c1 * y * z + s * x
    out[..., 2, 2] = c + c1 * z * z
    return out


def matrix_to_rotvec(r: np.ndarray) -> np.ndarray:
    """The rotation vector (3,) of a rotation matrix (angle 0 to pi), also near pi."""
    r = np.asarray(r, dtype=np.float64)
    c = np.clip((np.trace(r) - 1.0) / 2.0, -1.0, 1.0)
    th = math.acos(c)
    if th < 1e-9:
        return np.zeros(3)
    w = np.array([r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]])
    if th < math.pi - 1e-4:
        return th * w / (2.0 * math.sin(th))
    b = (r + np.eye(3)) / 2.0
    i = int(np.argmax(np.diag(b)))
    axis = b[:, i] / math.sqrt(max(b[i, i], 1e-12))
    axis /= np.linalg.norm(axis)
    if w @ axis < 0:
        axis = -axis
    return th * axis


def angle_deg(r1: np.ndarray, r2: np.ndarray) -> float:
    """The angle of the rotation ``r1 r2^T`` (degrees). It is also the angle of ``r1^T r2``: the
    angle between the two orientations. ``nan`` if a matrix has a value that is not finite."""
    c = (np.trace(np.asarray(r1) @ np.asarray(r2).T) - 1.0) / 2.0
    return math.degrees(math.acos(float(np.clip(c, -1.0, 1.0))))


def angles_deg(rs: np.ndarray, r: np.ndarray) -> np.ndarray:
    """``angle_deg`` of each matrix of ``rs`` (n, 3, 3) and ``r`` (3, 3)."""
    c = (np.einsum("kij,ij->k", rs, r) - 1.0) / 2.0
    return np.degrees(np.arccos(np.clip(c, -1.0, 1.0)))


def quat_to_matrix(q: np.ndarray) -> np.ndarray:
    """Rotation matrices (..., 3, 3) from quaternions (..., 4) (w, x, y, z) of any length."""
    q = np.asarray(q, dtype=np.float64)
    q = q / np.linalg.norm(q, axis=-1, keepdims=True)
    w, x, y, z = q[..., 0], q[..., 1], q[..., 2], q[..., 3]
    return np.stack(
        [
            np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)], -1),
            np.stack([2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)], -1),
            np.stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], -1),
        ],
        -2,
    )


def matrix_to_quat(r: np.ndarray) -> tuple[float, float, float, float]:
    """The unit quaternion (w, x, y, z) of a rotation matrix, with w >= 0."""
    v = matrix_to_rotvec(r)
    t = float(np.linalg.norm(v))
    if t < 1e-12:
        return (1.0, 0.0, 0.0, 0.0)
    a = v / t
    s = math.sin(t / 2.0)
    q = (math.cos(t / 2.0), float(a[0] * s), float(a[1] * s), float(a[2] * s))
    return q if q[0] >= 0.0 else tuple(-c for c in q)  # type: ignore[return-value]


def rigid_fit(src: np.ndarray, dst: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The rotation ``R`` and the translation ``t`` that move the points ``src`` (n, 3) nearest
    to ``dst`` (n, 3): ``dst ~ R @ src + t`` (least squares, Kabsch). ``R`` is always a rotation
    (its determinant is +1), also if a mirror fits better."""
    mu_s = src.mean(axis=0)
    mu_d = dst.mean(axis=0)
    u, _, vt = np.linalg.svd((dst - mu_d).T @ (src - mu_s))
    d = np.sign(np.linalg.det(u @ vt))
    rot = u @ np.diag([1.0, 1.0, 1.0 if d >= 0 else -1.0]) @ vt
    return rot, mu_d - rot @ mu_s


__all__ = [
    "SMALL_ANGLE_RAD",
    "angle_deg",
    "angles_deg",
    "exp_so3",
    "matrix_to_quat",
    "matrix_to_rotvec",
    "quat_to_matrix",
    "rigid_fit",
    "rotvec_to_matrix",
    "skew",
]
