"""The effect of a calibration error on the shot values (task V3-T1, issue #75;
software/docs/calibration.md section 7, vision-design.md sections 8.3 and 9.6, open item 7).

A small error of the camera calibration gives a bias of each shot, not a random error: the fit
cannot average it away (vision-design.md section 8.3, "All these numbers assume an exact camera
calibration"). This module calculates that bias with a nominal shot, so that the tool can tell
it for a real calibration (from the uncertainty of its parameters) and the tests can compare a
calibration with the truth.

The nominal shot: the ball moves along the baseline direction (the cameras are side by side on
one bar, camera B toward the target: the target line is approximately parallel to the
baseline), 12 degrees up (vision-design.md section 9.1: ``vla`` 12 degrees), at the distance
``D`` from the centre of the baseline along the mean optical axis of the two cameras. Five ball
centres over 0.24 m, centred in the common view. ``effects(reference, other)`` projects the
centres with ``reference`` (the exact image positions), triangulates them with ``other``,
fits a straight line and gives the relative speed error and the errors of the two angles. The
sphere correction of the position step is not part of it: it is the same for both models.

The angles are relative to the calibration fixture, as in a real session (vision-design.md
sections 6.6 and 8.5): the fixture solver measures the aim and the level with the same camera
calibration as the shots. Thus an error that turns the whole reconstruction (for example the
principal point of camera A) turns the fixture too and does not change the angles. The nominal
fixture has the four balls of the fixture definition (calibration-fixture-spec.md section 5.1),
with ``B1`` at the first ball centre of the shot, the fixture X axis along the baseline, Z up
(the -y axis of camera A made perpendicular to the baseline) and Y away from the unit. The
nominal fixture solver is a rigid fit (Kabsch) of the defined ball centres to the triangulated
ball centres. It does not correct the scale: the speed error includes the scale error of the
calibration (conservative; the scale check of the fixture solver can find it,
calibration-fixture-spec.md section 14).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

#: The distances of the nominal shot (vision-design.md section 6.2: 0.5 m to 0.7 m).
DISTANCES_M: tuple[float, ...] = (0.5, 0.6, 0.7)
#: Length of the nominal shot path and its number of ball centres.
PATH_M = 0.24
PATH_POINTS = 5
VLA_NOMINAL_DEG = 12.0


@dataclass(frozen=True, slots=True, eq=False)
class StereoModel:
    """The values of a camera calibration that the budget needs (OpenCV form)."""

    k_a: np.ndarray
    dist_a: np.ndarray
    k_b: np.ndarray
    dist_b: np.ndarray
    #: ``p_unit = R_unit_cam_b @ p_cam_b + t_unit_cam_b`` (vision-frames.md section 5.2).
    R_unit_cam_b: np.ndarray
    t_unit_cam_b: np.ndarray

    def project(self, cam: str, p_unit: np.ndarray) -> np.ndarray:
        if cam == "a":
            rvec, tvec, k, d = np.zeros(3), np.zeros(3), self.k_a, self.dist_a
        else:
            r_bu = self.R_unit_cam_b.T
            rvec = cv2.Rodrigues(r_bu)[0].reshape(3)
            tvec = -r_bu @ self.t_unit_cam_b
            k, d = self.k_b, self.dist_b
        pts, _ = cv2.projectPoints(np.asarray(p_unit, dtype=np.float64), rvec, tvec, k, d)
        return pts.reshape(-1, 2)

    def rays(self, cam: str, px: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Origins (3,) and unit directions (N, 3) in the unit frame."""
        k, d = (self.k_a, self.dist_a) if cam == "a" else (self.k_b, self.dist_b)
        crit = (cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 50, 1e-14)
        n = cv2.undistortPoints(
            np.asarray(px, dtype=np.float64).reshape(-1, 1, 2), k, d, criteria=crit
        ).reshape(-1, 2)
        dirs = np.concatenate([n, np.ones((n.shape[0], 1))], axis=1)
        dirs /= np.linalg.norm(dirs, axis=1, keepdims=True)
        if cam == "a":
            return np.zeros(3), dirs
        return self.t_unit_cam_b.copy(), dirs @ self.R_unit_cam_b.T

    def triangulate(self, px_a: np.ndarray, px_b: np.ndarray) -> np.ndarray:
        """The mid-points of the shortest segments between the two lines of sight."""
        oa, da = self.rays("a", px_a)
        ob, db = self.rays("b", px_b)
        w0 = oa - ob
        a = np.einsum("ij,ij->i", da, da)
        b = np.einsum("ij,ij->i", da, db)
        c = np.einsum("ij,ij->i", db, db)
        d = da @ w0
        e = db @ w0
        den = a * c - b * b
        s = (b * e - c * d) / den
        t = (a * e - b * d) / den
        return 0.5 * ((oa + s[:, None] * da) + (ob + t[:, None] * db))


def shot_axes(model: StereoModel) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Target direction (baseline), up and depth axes of the nominal shot (module text)."""
    u = model.t_unit_cam_b / np.linalg.norm(model.t_unit_cam_b)
    up = np.array([0.0, -1.0, 0.0])
    up = up - (up @ u) * u
    up /= np.linalg.norm(up)
    w = np.cross(u, up)
    return u, up, w


def nominal_path(model: StereoModel, distance_m: float) -> np.ndarray:
    """The ball centres (PATH_POINTS, 3) of the nominal shot at ``distance_m``."""
    u, up, _w = shot_axes(model)
    axis = np.array([0.0, 0.0, 1.0]) + model.R_unit_cam_b[:, 2]
    axis /= np.linalg.norm(axis)
    centre = 0.5 * model.t_unit_cam_b + distance_m * axis
    a = math.radians(VLA_NOMINAL_DEG)
    direction = math.cos(a) * u + math.sin(a) * up
    s = np.linspace(-PATH_M / 2, PATH_M / 2, PATH_POINTS)
    return centre[None, :] + s[:, None] * direction[None, :]


def _velocity(points: np.ndarray) -> np.ndarray:
    t = np.arange(points.shape[0], dtype=np.float64)
    t -= t.mean()
    return (t[:, None] * (points - points.mean(axis=0))).sum(axis=0) / float(t @ t)


@dataclass(frozen=True, slots=True)
class ShotEffect:
    """The largest error over the distances of ``DISTANCES_M``: ball speed (percent of the
    speed) and the two launch angles (degrees), with sign at the distance of the largest
    absolute value, and the largest position error (mm)."""

    speed_pct: float
    vla_deg: float
    hla_deg: float
    position_mm: float

    def json(self) -> dict[str, float]:
        return {
            "speed_pct": self.speed_pct,
            "vla_deg": self.vla_deg,
            "hla_deg": self.hla_deg,
            "position_mm": self.position_mm,
        }


#: The ball centres of the nominal fixture in the fixture frame (calibration-fixture-spec.md
#: section 5.1, the defined positions of ``B1`` to ``B4``).
FIXTURE_BALLS_M = np.array(
    [[0.0, 0.0, 0.032], [0.13, 0.0, 0.032], [0.035, 0.08, 0.09], [0.095, 0.08, 0.115]]
)


def nominal_fixture(model: StereoModel, distance_m: float) -> tuple[np.ndarray, np.ndarray]:
    """``(R_unit_fixture, t_unit_fixture)`` of the nominal fixture (module text): ``B1`` at the
    first ball centre of the nominal shot at ``distance_m``."""
    u, up, w = shot_axes(model)
    r = np.stack([u, -w, up], axis=1)
    b1 = nominal_path(model, distance_m)[0]
    return r, b1 - r @ FIXTURE_BALLS_M[0]


def rigid_fit(src: np.ndarray, dst: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The rotation and translation that move ``src`` (N, 3) nearest to ``dst`` (Kabsch)."""
    cs, cd = src.mean(axis=0), dst.mean(axis=0)
    h = (src - cs).T @ (dst - cd)
    u, _s, vt = np.linalg.svd(h)
    d = np.sign(np.linalg.det(vt.T @ u.T))
    r = vt.T @ np.diag([1.0, 1.0, d]) @ u.T
    return r, cd - r @ cs


def _speed_angles(v: np.ndarray) -> tuple[float, float, float]:
    """Speed, VLA and HLA (degrees) of a velocity in the fixture frame."""
    vla = math.degrees(math.atan2(float(v[2]), math.hypot(float(v[0]), float(v[1]))))
    hla = math.degrees(math.atan2(float(v[1]), float(v[0])))
    return float(np.linalg.norm(v)), vla, hla


def effects(
    reference: StereoModel, other: StereoModel, distances_m: tuple[float, ...] = DISTANCES_M
) -> ShotEffect:
    """The errors of the shot values when the analysis (and the fixture solver) use ``other``
    and the images come from ``reference`` (see the module text)."""
    worst = {"speed": 0.0, "vla": 0.0, "hla": 0.0, "pos": 0.0}
    for d in distances_m:
        p = nominal_path(reference, d)
        q = other.triangulate(reference.project("a", p), reference.project("b", p))
        r_f, t_f = nominal_fixture(reference, d)
        balls = FIXTURE_BALLS_M @ r_f.T + t_f
        seen = other.triangulate(reference.project("a", balls), reference.project("b", balls))
        r_o, _t_o = rigid_fit(FIXTURE_BALLS_M, seen)
        s_r, vla_r, hla_r = _speed_angles(r_f.T @ _velocity(p))
        s_o, vla_o, hla_o = _speed_angles(r_o.T @ _velocity(q))
        values = {
            "speed": 100.0 * (s_o / s_r - 1.0),
            "vla": vla_o - vla_r,
            "hla": hla_o - hla_r,
            "pos": 1000.0 * float(np.max(np.linalg.norm(q - p, axis=1))),
        }
        for key, value in values.items():
            if abs(value) > abs(worst[key]):
                worst[key] = value
    return ShotEffect(worst["speed"], worst["vla"], worst["hla"], worst["pos"])
