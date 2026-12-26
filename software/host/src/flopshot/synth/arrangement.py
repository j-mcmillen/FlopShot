"""Camera arrangements, their placement at a session distance, and the position of the strobe.

The arrangements and the placement come from the camera geometry study
(camera-geometry-study.md; the study scripts are in ``flopshot.synth.study``). The shot sets,
the measured unit, the calibration benchmark and the study use this module.

The enclosure is not designed (vision-design.md section 2). An arrangement is what the
enclosure fixes:

- ``baseline_m``: the distance between the optical centres of camera A and camera B. The
  baseline is horizontal and along the X axis of camera A (calibration-fixture-spec.md section
  6.1, vision-frames.md section 14): camera B is toward the target for a right-handed player.
- ``orientation``: ``"parallel"`` (the two optical axes are parallel) or ``"toed"`` (each
  camera is turned toward the other camera by the toe angle ``atan(b / 2 / converge_m)``, so
  that the two optical axes cross at ``converge_m`` in front of the centre of the baseline).

The placement at a session is what the user does (a setup requirement of this study, first
value). The cameras are level and at ``height_m`` above the mat (assumption A3 of
vision-design.md: camera A looks approximately horizontal and perpendicular to the target line).
The centre of the baseline is opposite the point ``view_centre_x_m`` of the target line. The
user puts the unit so that the tee is ``tee_margin_m`` from the left edge of the common view
(the side where the club comes from, vision-frames.md section 12). The session distance is
``|t_unit_fixture|``: from camera A to the reference point (vision-frames.md section 6.3).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import numpy as np

from flopshot.synth.camera import CameraModel, SensorModel, StereoRig, stereo_rig
from flopshot.synth.constants import BALL_RADIUS_M, IMAGE_HEIGHT_PX, IMAGE_WIDTH_PX
from flopshot.synth.geometry import SessionGeometry

Orientation = Literal["parallel", "toed"]

#: First values of the study (setup requirements, see the module text).
HEIGHT_M = 0.10
CONVERGE_M = 0.60
TEE_MARGIN_M = 0.08
#: Height of the centre of the ball at rest above the mat (ShotSpec default, on a tee).
BALL_HEIGHT_M = 0.030
#: The strobe between the two cameras, this distance above the optical centres (first value).
STROBE_ABOVE_M = 0.05
#: The strobe of the enclosure (camera bar of pull request #183, hardware/enclosure/README.md):
#: approximately this distance below the centre of the baseline (issue #188).
STROBE_BELOW_M = 0.10
#: The microphone (MK1) on the board of the unit, from the centre of the baseline: toward camera
#: A, below the optical centres, and behind them (away from the ball). From the board file of
#: revision N (``hardware/timing-strobe-board/archive/rev-N``) with the placement of the board on
#: camera bar revision 3 (``hardware/enclosure/README.md``, section "Geometry").
MIC_TOWARD_A_M = 0.0437
MIC_BELOW_M = 0.0241
MIC_BEHIND_M = 0.0082


@dataclass(frozen=True, slots=True)
class Arrangement:
    baseline_m: float
    orientation: Orientation = "toed"
    converge_m: float = CONVERGE_M
    height_m: float = HEIGHT_M

    @property
    def toe_deg(self) -> float:
        """The turn of each camera toward the other camera (0 for parallel cameras)."""
        if self.orientation == "parallel":
            return 0.0
        return math.degrees(math.atan(self.baseline_m / 2.0 / self.converge_m))

    @property
    def label(self) -> str:
        return f"b{self.baseline_m * 1000:.0f}-{self.orientation}"


@dataclass(frozen=True, slots=True, eq=False)
class Placement:
    """An arrangement at one session distance: the rig, the session geometry, and the
    positions of the two optical centres in the fixture frame."""

    arrangement: Arrangement
    distance_m: float
    rig: StereoRig
    geometry: SessionGeometry
    cam_a_fixture_m: np.ndarray
    cam_b_fixture_m: np.ndarray
    view_centre_x_m: float
    #: The up direction (fixture +Z) in the unit frame. ``None``: the cameras of an
    #: ``Arrangement`` are level, thus up is -y of camera A. A rig that is not an
    #: ``Arrangement`` (a measured unit, ``flopshot.synth.study.unit``) gives the direction.
    up_unit_m: np.ndarray | None = None


def _camera_axes(z: np.ndarray, y_rig: np.ndarray) -> np.ndarray:
    """Columns x, y, z of an upright camera with the optical axis ``z``: ``x = y_rig x z``."""
    z = z / np.linalg.norm(z)
    x = np.cross(y_rig, z)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    return np.stack([x, y, z], axis=1)


def _place(
    arr: Arrangement, distance_m: float, x_c: float, sensor: SensorModel | None = None
) -> Placement:
    h, b = arr.height_m, arr.baseline_m
    x_a = x_c - b / 2.0
    lat2 = distance_m**2 - x_a**2 - (h - 0.0) ** 2
    if lat2 <= 0:
        raise ValueError("the distance is too small for this placement")
    y_m = -math.sqrt(lat2)
    mid = np.array([x_c, y_m, h])
    z_rig = np.array([0.0, 1.0, 0.0])
    y_rig = np.array([0.0, 0.0, -1.0])
    x_rig = np.cross(y_rig, z_rig)
    a = mid - 0.5 * b * x_rig
    bb = mid + 0.5 * b * x_rig
    if arr.orientation == "parallel":
        ra = rb = _camera_axes(z_rig, y_rig)
    else:
        conv = mid + arr.converge_m * z_rig
        ra = _camera_axes(conv - a, y_rig)
        rb = _camera_axes(conv - bb, y_rig)
    r_unit_fixture = ra.T
    t_unit_fixture = -r_unit_fixture @ a
    rig = stereo_rig(R_unit_cam_b=ra.T @ rb, t_unit_cam_b=ra.T @ (bb - a), sensor=sensor)
    geom = SessionGeometry(r_unit_fixture, t_unit_fixture)
    return Placement(arr, distance_m, rig, geom, a, bb, x_c)


#: The points of the outline of a ball image for ``full_ball_in_image`` with lens distortion.
_OUTLINE_CHECK_POINTS = 16


def full_ball_in_image(model: CameraModel, p_cam_m: np.ndarray) -> np.ndarray:
    """Is the full image of a ball with its centre at ``p_cam_m`` (N, 3, camera frame) in the
    image of the camera? A bool array (N,).

    Without lens distortion: the rule of the study, the image of the centre with a margin of
    one pinhole ball radius ``f R / Z`` at each edge. With lens distortion: ``n`` points of the
    true outline (the rays that touch the sphere, with the points of the largest and the
    smallest x and y of the camera frame) are projected with the distortion, and each point
    must be in the image. The distortion of a wide lens makes the ball image smaller near the
    edges, thus the pinhole margin is too large there."""
    pc = np.atleast_2d(np.asarray(p_cam_m, dtype=np.float64))
    w, h = model.width_px, model.height_px
    if not model.has_distortion:
        uv = model.project_cam(pc)
        r_px = model.fx_px * BALL_RADIUS_M / pc[:, 2]
        return (
            (pc[:, 2] > 0.05)
            & (uv[:, 0] >= r_px - 0.5)
            & (uv[:, 0] <= w - 0.5 - r_px)
            & (uv[:, 1] >= r_px - 0.5)
            & (uv[:, 1] <= h - 0.5 - r_px)
        )
    rng = np.linalg.norm(pc, axis=1)
    front = (pc[:, 2] > 0.05) & (rng > BALL_RADIUS_M)
    safe = np.where(front[:, None], pc, np.array([0.0, 0.0, 1.0]))
    rng = np.linalg.norm(safe, axis=1)
    c = safe / rng[:, None]
    sin_a = BALL_RADIUS_M / rng
    cos_a = np.sqrt(1.0 - sin_a * sin_a)
    # e1: the x axis of the camera, made perpendicular to the line of sight; e2 = c x e1.
    e1 = np.array([1.0, 0.0, 0.0]) - c[:, :1] * c
    e1 /= np.linalg.norm(e1, axis=1, keepdims=True)
    e2 = np.cross(c, e1)
    ok = front.copy()
    for phi in np.linspace(0.0, 2.0 * math.pi, _OUTLINE_CHECK_POINTS, endpoint=False):
        d = cos_a[:, None] * c + sin_a[:, None] * (math.cos(phi) * e1 + math.sin(phi) * e2)
        uv = model.project_cam(d)
        ok &= (
            (d[:, 2] > 0.0)
            & (uv[:, 0] >= -0.5)
            & (uv[:, 0] <= w - 0.5)
            & (uv[:, 1] >= -0.5)
            & (uv[:, 1] <= h - 0.5)
        )
    return ok


def common_view_x(
    rig: StereoRig,
    geometry: SessionGeometry,
    *,
    z_m: float = BALL_HEIGHT_M,
    margin_px: float | None = None,
    y_m: float = 0.0,
) -> tuple[float, float]:
    """The interval of the line (X, ``y_m``, ``z_m``) of the fixture frame in which the centre
    of a ball is in the two images with a margin of one ball radius (the full ball in each
    image). The line is the target line for ``y_m`` = 0.

    The margin is the pinhole radius ``f R / Z`` (or ``margin_px``), also for a lens with
    distortion: ``place_rig`` and the shot set profiles of the measured unit use this rule, thus
    it does not change. ``full_ball_in_image`` gives the rule with the true outline."""
    xs = np.linspace(-1.5, 1.5, 6001)
    pts = np.stack([xs, np.full_like(xs, y_m), np.full_like(xs, z_m)], axis=1)
    p_unit = geometry.fixture_to_unit(pts)
    ok = np.ones(xs.size, dtype=bool)
    for cam in ("a", "b"):
        pc = rig.to_cam(cam, p_unit)
        uv = rig.model(cam).project_cam(pc)
        m = margin_px if margin_px is not None else rig.model(cam).fx_px * BALL_RADIUS_M / pc[:, 2]
        ok &= (
            (pc[:, 2] > 0.05)
            & (uv[:, 0] >= m - 0.5)
            & (uv[:, 0] <= IMAGE_WIDTH_PX - 0.5 - m)
            & (uv[:, 1] >= m - 0.5)
            & (uv[:, 1] <= IMAGE_HEIGHT_PX - 0.5 - m)
        )
    if not np.any(ok):
        return (math.nan, math.nan)
    idx = np.nonzero(ok)[0]
    return (float(xs[idx[0]]), float(xs[idx[-1]]))


def place(
    arr: Arrangement,
    distance_m: float,
    *,
    tee_margin_m: float = TEE_MARGIN_M,
    view_centre_x_m: float | None = None,
    sensor: SensorModel | None = None,
) -> Placement:
    """The arrangement at the session distance ``distance_m``.

    Without ``view_centre_x_m``, the placement moves the unit along the target line so that the
    left edge of the common view (for a full ball on the target line) is ``tee_margin_m``
    behind the tee (fixed-point iterations; the common view moves with the unit).
    ``sensor``: the sensor of the two cameras (default ``SensorModel()``).
    """
    if view_centre_x_m is not None:
        return _place(arr, distance_m, view_centre_x_m, sensor)

    def build(x_c: float) -> tuple[StereoRig, SessionGeometry]:
        p = _place(arr, distance_m, x_c)
        return p.rig, p.geometry

    return _place(arr, distance_m, _fit_view_centre(build, tee_margin_m), sensor)


def _fit_view_centre(
    build: Callable[[float], tuple[StereoRig, SessionGeometry]], tee_margin_m: float
) -> float:
    """The centre of the baseline along the target line (fixture X) that puts the left edge of
    the common view ``tee_margin_m`` behind the tee (fixed-point iterations; the common view
    moves with the unit). ``build(x_c)`` gives the rig and the geometry for a centre ``x_c``."""
    x_c = 0.15
    for _ in range(8):
        lo, _hi = common_view_x(*build(x_c))
        if not math.isfinite(lo):
            return x_c
        step = -tee_margin_m - lo
        x_c += step
        if abs(step) < 1e-5:
            break
    return x_c


#: The rig frame in the fixture frame (columns): rig x along fixture +X (toward the target for
#: a right-handed player), rig y down (fixture -Z), rig z toward the target line (fixture +Y).
_R_FIXTURE_RIG = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, -1.0, 0.0]])


def rig_frame(rig: StereoRig) -> np.ndarray:
    """``R_rig_unit`` (3 x 3): the rows are the axes of the rig frame in the unit frame.

    Rig x: along the baseline, from camera A to camera B. Rig z: the mean direction of the two
    optical axes, made perpendicular to the baseline. Rig y = z x x (down for upright cameras).
    For the arrangements of this module (``_place``) the rig frame is the frame of ``_place``:
    the baseline along the target line and the two optical axes symmetric about rig z. For a
    measured rig the two cameras are not symmetric; this frame is then the mean of the two.
    """
    t = np.asarray(rig.t_unit_cam_b, dtype=np.float64)
    b = float(np.linalg.norm(t))
    if b <= 0.0:
        raise ValueError("camera B must not be at the position of camera A")
    x = t / b
    z = np.array([0.0, 0.0, 1.0]) + rig.R_unit_cam_b[:, 2]
    z = z - float(z @ x) * x
    nz = float(np.linalg.norm(z))
    if nz < 1e-6:
        raise ValueError("the optical axes are along the baseline")
    z /= nz
    y = np.cross(z, x)
    return np.stack([x, y, z])


def _place_rig(
    rig: StereoRig, r_rig_unit: np.ndarray, distance_m: float, x_c: float, height_m: float
) -> SessionGeometry:
    b = float(np.linalg.norm(rig.t_unit_cam_b))
    x_a = x_c - b / 2.0
    lat2 = distance_m**2 - x_a**2 - height_m**2
    if lat2 <= 0:
        raise ValueError("the distance is too small for this placement")
    a = np.array([x_a, -math.sqrt(lat2), height_m])
    r_unit_fixture = (_R_FIXTURE_RIG @ r_rig_unit).T
    return SessionGeometry(r_unit_fixture, -r_unit_fixture @ a)


def place_rig(
    rig: StereoRig,
    distance_m: float,
    *,
    height_m: float = HEIGHT_M,
    tee_margin_m: float = TEE_MARGIN_M,
    view_centre_x_m: float | None = None,
) -> SessionGeometry:
    """The session geometry of a given rig (for example a measured rig) at ``distance_m``.

    The placement of ``place`` for a rig that is not an ``Arrangement``: the rig frame
    (``rig_frame``) is level, the baseline is along the target line with camera B toward the
    target, rig z goes horizontally toward the target line, and the centre of the baseline is
    ``height_m`` above the mat. Without ``view_centre_x_m``, the unit moves along the target
    line so that the left edge of the common view is ``tee_margin_m`` behind the tee. The rig
    must have the full image size (1280 x 800; ``common_view_x``): another size raises
    ``ValueError``. For the rig of an arrangement this gives the geometry of ``place``.
    """
    for cam in (rig.camera_a, rig.camera_b):
        if (cam.width_px, cam.height_px) != (IMAGE_WIDTH_PX, IMAGE_HEIGHT_PX):
            raise ValueError(
                f"place_rig needs the full image size {IMAGE_WIDTH_PX} x {IMAGE_HEIGHT_PX} "
                f"(a camera has {cam.width_px} x {cam.height_px}): place the full-size rig"
            )
    r_rig_unit = rig_frame(rig)
    if view_centre_x_m is None:
        view_centre_x_m = _fit_view_centre(
            lambda x_c: (rig, _place_rig(rig, r_rig_unit, distance_m, x_c, height_m)),
            tee_margin_m,
        )
    return _place_rig(rig, r_rig_unit, distance_m, view_centre_x_m, height_m)


def strobe_position(placement: Placement, mode: str) -> np.ndarray:
    """``"centre"``: at the centre of the baseline, ``STROBE_ABOVE_M`` above it. ``"side"``:
    0.10 m from camera A away from camera B and 0.08 m above it (the default of
    ``flopshot.synth.scene.Strobe``). ``"enclosure"``: at the centre of the baseline,
    ``STROBE_BELOW_M`` below it (in the plane of the optical centres)."""
    # The cameras of an arrangement are level: up is -y of camera A.
    level = placement.up_unit_m is None
    up = np.array([0.0, -1.0, 0.0]) if level else placement.up_unit_m
    if mode == "centre":
        return 0.5 * placement.rig.t_unit_cam_b + STROBE_ABOVE_M * up
    if mode == "enclosure":
        return 0.5 * placement.rig.t_unit_cam_b - STROBE_BELOW_M * up
    if mode == "side":
        return np.array([-0.10, -0.08, 0.0])
    raise ValueError(f"unknown strobe mode {mode!r}")


def microphone_position(rig: StereoRig) -> np.ndarray:
    """The microphone in the unit frame (m): ``MIC_TOWARD_A_M``, ``MIC_BELOW_M`` and
    ``MIC_BEHIND_M`` from the centre of the baseline. Down is the Y axis of camera A, made
    perpendicular to the baseline. The board does not change with the baseline: a rig with a
    shorter baseline (the profile ``default``) has the same distances from the centre."""
    toward_b = rig.t_unit_cam_b / np.linalg.norm(rig.t_unit_cam_b)
    down = np.array([0.0, 1.0, 0.0]) - toward_b[1] * toward_b
    down /= np.linalg.norm(down)
    forward = np.cross(toward_b, down)
    return (
        0.5 * rig.t_unit_cam_b
        - MIC_TOWARD_A_M * toward_b
        + MIC_BELOW_M * down
        - MIC_BEHIND_M * forward
    )
