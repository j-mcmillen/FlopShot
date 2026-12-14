"""Requirement FX-1 and the view of the calibration fixture for a camera arrangement.

calibration-fixture-spec.md section 5.4 and appendix A.2: a linear least-squares model of the
fit of the fixture solver (section 14.2 step 8). Observations: the image positions of the
centres of the four balls in the two cameras (16 values), each with the error ``sigma_c``.
Unknowns: three small turns about the fixture axes, three positions, and the scale error
``epsilon`` (camera B at ``t_unit_cam_b / (1 + epsilon)``). The covariance is
``sigma_c^2 (J^T J)^-1`` with a numerical Jacobian. ``aim = sqrt(turn Z^2 + tilt Y^2)``,
``level = sqrt(tilt X^2 + tilt Y^2)`` (section 14.2 step 10).

FX-1 is the largest ``sigma_c`` that gives an aim and a level of 0.1 degree or less and
3 x the uncertainty of ``epsilon`` of 0.3 % or less (section 5.4).

``spec_placement`` is the camera placement of the specification (appendix A.1: camera A on the
perpendicular from the reference point, 0.10 m above the mat, the optical axes parallel and
pointed at the point (65, 40, 65) mm of the fixture, camera B at ``b`` along the X axis of
camera A). It lets the tests reproduce the printed numbers.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from flopshot.synth.camera import StereoRig, stereo_rig
from flopshot.synth.constants import BALL_RADIUS_M, IMAGE_HEIGHT_PX, IMAGE_WIDTH_PX
from flopshot.synth.geometry import SessionGeometry, place_unit
from flopshot.synth.objects.fixture import default_fixture_definition
from flopshot.synth.projection import outline_points, project_ball
from flopshot.synth.study.arrangement import Arrangement, Placement, place

AIM_LIMIT_DEG = 0.1
LEVEL_LIMIT_DEG = 0.1
SCALE_LIMIT = 0.003  # 3 x sigma of epsilon (section 14.3, "scale check possible")
FIXTURE_CENTRE_M = (0.065, 0.040, 0.065)


def design_balls() -> dict[str, np.ndarray]:
    """The design positions of calibration-fixture-spec.md section 5.1 (fixture frame)."""
    d = default_fixture_definition()
    return {n: np.asarray(d.design_positions_m[n], dtype=np.float64) for n in d.ball_names}


def spec_placement(distance_m: float, baseline_m: float) -> tuple[StereoRig, SessionGeometry]:
    geom = place_unit(distance_m, height_m=0.10, along_m=0.0, look_at_fixture_m=FIXTURE_CENTRE_M)
    return stereo_rig(baseline_m=baseline_m), geom


def _rot(w: np.ndarray) -> np.ndarray:
    """Rotation of the small turns ``w`` (radians) about X, Y and Z (Rodrigues)."""
    th = float(np.linalg.norm(w))
    if th < 1e-15:
        return np.eye(3)
    k = w / th
    kx = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]])
    return np.eye(3) + math.sin(th) * kx + (1.0 - math.cos(th)) * (kx @ kx)


def _observations(
    rig: StereoRig, geom: SessionGeometry, balls: dict[str, np.ndarray], params: np.ndarray
) -> np.ndarray:
    w, dt, eps = params[:3], params[3:6], params[6]
    r = geom.R_unit_fixture @ _rot(w)
    t = geom.t_unit_fixture + dt
    rig_e = StereoRig(
        camera_a=rig.camera_a,
        camera_b=rig.camera_b,
        R_unit_cam_b=rig.R_unit_cam_b,
        t_unit_cam_b=rig.t_unit_cam_b / (1.0 + eps),
        sensor_a=rig.sensor_a,
        sensor_b=rig.sensor_b,
    )
    out = []
    for p in balls.values():
        pu = r @ p + t
        for cam in ("a", "b"):
            out.append(rig_e.project(cam, pu[None])[0])
    return np.concatenate(out)


@dataclass(frozen=True, slots=True)
class FixtureAccuracy:
    """For ``sigma_c`` = 1 px: degrees and the 1 sigma of epsilon (a ratio)."""

    turn_z_deg: float
    tilt_y_deg: float
    tilt_x_deg: float
    aim_deg: float
    level_deg: float
    distance_mm: float
    scale: float

    def fx1_px(self) -> float:
        return min(
            AIM_LIMIT_DEG / self.aim_deg,
            LEVEL_LIMIT_DEG / self.level_deg,
            SCALE_LIMIT / 3.0 / self.scale,
        )


def _jacobian(rig: StereoRig, geom: SessionGeometry) -> np.ndarray:
    """d(observations) / d(turns, positions, epsilon): (16, 7). The observations are in the
    order of ``design_balls()``; for each ball camera A then camera B; x then y."""
    balls = design_balls()
    p0 = np.zeros(7)
    steps = np.array([1e-6] * 3 + [1e-7] * 3 + [1e-7])
    j = np.zeros((4 * len(balls), 7))
    for i in range(7):
        dp = np.zeros(7)
        dp[i] = steps[i]
        j[:, i] = (
            _observations(rig, geom, balls, p0 + dp) - _observations(rig, geom, balls, p0 - dp)
        ) / (2.0 * steps[i])
    return j


@dataclass(frozen=True, slots=True)
class FitError:
    """The error of the fixture fit that given centre errors cause (degrees, a ratio)."""

    aim_deg: float
    level_deg: float
    scale: float


def fit_error(rig: StereoRig, geom: SessionGeometry, delta_obs_px: np.ndarray) -> FitError:
    """The change of the fit of the fixture solver (section 14.2 step 8, linear) when the ball
    centres have the errors ``delta_obs_px`` (16 values, the order of ``_jacobian``)."""
    j = _jacobian(rig, geom)
    dp, *_ = np.linalg.lstsq(j, np.asarray(delta_obs_px, dtype=np.float64), rcond=None)
    tx, ty, tz = (math.degrees(v) for v in dp[:3])
    return FitError(math.hypot(tz, ty), math.hypot(tx, ty), float(dp[6]))


def fixture_accuracy(rig: StereoRig, geom: SessionGeometry) -> FixtureAccuracy:
    j = _jacobian(rig, geom)
    cov = np.linalg.inv(j.T @ j)
    sd = np.sqrt(np.diag(cov))
    tx, ty, tz = (math.degrees(v) for v in sd[:3])
    # Distance error: the uncertainty of |t_unit_fixture| along its direction.
    u = geom.t_unit_fixture / np.linalg.norm(geom.t_unit_fixture)
    dist = math.sqrt(float(u @ cov[3:6, 3:6] @ u)) * 1000.0
    return FixtureAccuracy(
        turn_z_deg=tz,
        tilt_y_deg=ty,
        tilt_x_deg=tx,
        aim_deg=math.hypot(tz, ty),
        level_deg=math.hypot(tx, ty),
        distance_mm=dist,
        scale=float(sd[6]),
    )


@dataclass(frozen=True, slots=True)
class FixtureView:
    all_in_view: bool
    min_gap_ratio: float
    min_edge_px: float


def fixture_view(rig: StereoRig, geom: SessionGeometry) -> FixtureView:
    """Are the four balls fully in the two images, and the smallest gap between the outlines
    of two ball images (in units of the smaller radius; calibration-fixture-spec.md 6.3)."""
    balls = design_balls()
    ok = True
    gap = math.inf
    edge = math.inf
    for cam in ("a", "b"):
        imgs = []
        for p in balls.values():
            pr = project_ball(rig, cam, geom.fixture_to_unit(p), BALL_RADIUS_M)
            if rig.model(cam).has_distortion:
                # The true outline in the raw image (64 points with the lens distortion).
                pts = outline_points(rig.model(cam), rig.to_cam(cam, geom.fixture_to_unit(p))[0])
                m = min(
                    float(pts[:, 0].min()) + 0.5,
                    IMAGE_WIDTH_PX - 0.5 - float(pts[:, 0].max()),
                    float(pts[:, 1].min()) + 0.5,
                    IMAGE_HEIGHT_PX - 0.5 - float(pts[:, 1].max()),
                )
                imgs.append((pr.outline_x_px, pr.outline_y_px, pr.outline_r_px))
            else:
                e = pr.ellipse
                r = max(e.semi_major_px, e.semi_minor_px)
                m = min(
                    e.x_px - r + 0.5,
                    IMAGE_WIDTH_PX - 0.5 - (e.x_px + r),
                    e.y_px - r + 0.5,
                    IMAGE_HEIGHT_PX - 0.5 - (e.y_px + r),
                )
                imgs.append((e.x_px, e.y_px, pr.nominal_r_px))
            edge = min(edge, m)
            ok &= m >= 0.0
        for i in range(len(imgs)):
            for k in range(i + 1, len(imgs)):
                (x1, y1, r1), (x2, y2, r2) = imgs[i], imgs[k]
                g = math.hypot(x1 - x2, y1 - y2) - r1 - r2
                gap = min(gap, g / min(r1, r2))
    return FixtureView(bool(ok), gap, edge)


def arrangement_view_check(
    arr: Arrangement,
    distances_m: tuple[float, ...] = (0.5, 0.6, 0.7),
    heights_m: tuple[float, ...] = (0.05, 0.10, 0.20, 0.30),
    shifts_m: tuple[float, ...] = (-0.10, 0.0, 0.10),
) -> list[tuple[float, float, float, FixtureView]]:
    """The fixture view for the placements of the arrangement, with the camera height and the
    position of the unit along the target line changed from the nominal placement (a user who
    does not put the unit exactly at the nominal place)."""
    out = []
    for d in distances_m:
        nominal: Placement = place(arr, d)
        for h in heights_m:
            for s in shifts_m:
                a2 = Arrangement(arr.baseline_m, arr.orientation, arr.converge_m, h)
                try:
                    p = place(a2, d, view_centre_x_m=nominal.view_centre_x_m + s)
                except ValueError:
                    continue
                out.append((d, h, s, fixture_view(p.rig, p.geometry)))
    return out
