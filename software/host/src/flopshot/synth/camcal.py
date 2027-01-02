"""Synthetic pictures of the calibration board with known truth, for the camera calibration
tool (task V3-T1, issue #75; software/docs/calibration.md section 9).

- ``calibration_rig``: a rig with a known lens for each camera (a wide M12 lens: barrel
  distortion of about 8 % at the corners of the image, a principal point that is not at the
  centre, fx and fy a little different) and the camera arrangement of the owner decision of
  10 December 2026 (baseline 0.25 m, each camera turned 11.8 degrees toward the other,
  vision-design.md section 9.11), with a small pitch and roll of camera B.
- ``board_poses``: a plan of board poses that a careful user makes: the board in each part
  of the image of each camera, at 0.35 m to 0.8 m, tilted up, down and to the sides.
- ``truth_pictures``: the ``Picture`` items of the calibration from the exact image positions
  of the corners (projections with the truth lens), with noise and with only the corners that
  are in the image (partial views). Fast: no render.
- ``rendered_pictures``: the same poses rendered with the synthetic renderer
  (``flopshot.synth.objects.target.Charuco``) as 8-bit grey pictures, for the detection.
- ``turn_180``: a picture and its truth turned by 180 degrees, as the camera layer turns the
  frames of a camera that is mounted upside down (shot-record-format.md section 5.4).
- ``exact_result``: a calibration file with the exact values of a synthetic rig (for the
  tests of the calibration store, the core and the analysis).
"""

from __future__ import annotations

import functools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from flopshot.calibration.board import DEFAULT_BOARD, BoardSpec
from flopshot.calibration.detect import DEFAULT_DETECT, DetectSettings, from_points
from flopshot.calibration.solve import Picture
from flopshot.synth.arrangement import Arrangement, place
from flopshot.synth.camera import CAMERAS, CameraModel, StereoRig
from flopshot.synth.flash import FlashPattern
from flopshot.synth.objects.shapes import rotation
from flopshot.synth.objects.target import Charuco, make_target, render_target_frame
from flopshot.synth.render import Renderer, RenderSettings
from flopshot.synth.scene import Strobe

#: The truth lenses (first values: a wide M12 lens; the real lens is not measured).
LENS_A = CameraModel(
    fx_px=1340.0,
    fy_px=1341.6,
    cx_px=646.3,
    cy_px=394.1,
    dist=(-0.30, 0.12, 0.0006, -0.0004, -0.02),
)
LENS_B = CameraModel(
    fx_px=1327.5,
    fy_px=1328.4,
    cx_px=633.2,
    cy_px=405.7,
    dist=(-0.28, 0.10, -0.0003, 0.0005, -0.01),
)


def scaled_lens(model: CameraModel, scale: float) -> CameraModel:
    """The same lens for an image ``scale`` times the size (the same view)."""
    w = round(model.width_px * scale)
    h = round(model.height_px * scale)
    return CameraModel(
        fx_px=model.fx_px * scale,
        fy_px=model.fy_px * scale,
        cx_px=(model.cx_px + 0.5) * scale - 0.5,
        cy_px=(model.cy_px + 0.5) * scale - 0.5,
        dist=model.dist,
        width_px=w,
        height_px=h,
    )


def calibration_rig(
    scale: float = 1.0,
    *,
    lens_a: CameraModel = LENS_A,
    lens_b: CameraModel = LENS_B,
    baseline_m: float = 0.25,
    pitch_deg: float = 0.3,
    roll_deg: float = -0.2,
) -> StereoRig:
    """The rig of the module text (``scale``: the image size, 1 = 1280 x 800)."""
    p = place(Arrangement(baseline_m, "toed"), 0.6, view_centre_x_m=0.0)
    r = (
        p.rig.R_unit_cam_b
        @ rotation(np.array([1.0, 0.0, 0.0]), math.radians(pitch_deg))
        @ rotation(np.array([0.0, 0.0, 1.0]), math.radians(roll_deg))
    )
    a, b = scaled_lens(lens_a, scale), scaled_lens(lens_b, scale)
    from flopshot.synth.camera import SensorModel

    return StereoRig(
        camera_a=a,
        camera_b=b,
        R_unit_cam_b=r,
        t_unit_cam_b=p.rig.t_unit_cam_b,
        sensor_a=SensorModel(width_px=a.width_px, height_px=a.height_px),
        sensor_b=SensorModel(width_px=b.width_px, height_px=b.height_px),
    )


@dataclass(frozen=True, slots=True)
class BoardPose:
    """One pose of the board: the camera that it is aimed at, the image point (as a part of
    the width and the height) where the centre of the board appears, the distance along the
    optical axis of that camera, and the tilts (degrees)."""

    name: str
    camera: str
    u: float
    v: float
    distance_m: float
    tilt_x_deg: float = 0.0
    tilt_y_deg: float = 0.0
    roll_deg: float = 0.0


def board_poses(count: int = 24, *, seed: int = 1, tilt_deg: float = 25.0) -> list[BoardPose]:
    """A plan of ``count`` poses (see the module text). Fixed seed: the same plan each time."""
    rng = np.random.default_rng(seed)
    spots = [(0.15, 0.17), (0.85, 0.17), (0.15, 0.83), (0.85, 0.83)]
    spots += [(0.5, 0.17), (0.5, 0.83), (0.15, 0.5), (0.85, 0.5), (0.5, 0.5)]
    tilts = [(0.0, 0.0), (tilt_deg, 0.0), (0.0, tilt_deg), (-tilt_deg, 0.0), (0.0, -tilt_deg)]
    tilts += [(0.7 * tilt_deg, 0.7 * tilt_deg), (-0.7 * tilt_deg, 0.7 * tilt_deg)]
    distances = (0.40, 0.55, 0.70, 0.48, 0.62, 0.78, 0.36)
    out = []
    for k in range(count):
        cam = CAMERAS[k % 2]
        u, v = spots[(k // 2) % len(spots)]
        u = float(np.clip(u + rng.normal(0.0, 0.03), 0.08, 0.92))
        v = float(np.clip(v + rng.normal(0.0, 0.03), 0.08, 0.92))
        tx, ty = tilts[k % len(tilts)]
        out.append(
            BoardPose(
                f"pair_{k + 1:04d}",
                cam,
                u,
                v,
                distances[k % len(distances)],
                tx,
                ty,
                float(rng.uniform(-10.0, 10.0)),
            )
        )
    return out


def pose_matrix(
    rig: StereoRig, pose: BoardPose, spec: BoardSpec = DEFAULT_BOARD
) -> tuple[np.ndarray, np.ndarray]:
    """``(R_unit_target, t_unit_target)`` of a pose: the board faces the camera of the pose,
    then turns by the roll, the tilt about x and the tilt about y; its centre is on the ray of
    the image point at the distance of the pose."""
    m = rig.model(pose.camera)  # type: ignore[arg-type]
    r_cam, t_cam = rig.pose(pose.camera)  # type: ignore[arg-type]
    x = pose.u * m.width_px - 0.5
    y = pose.v * m.height_px - 0.5
    ray = m.rays_cam(np.array([x]), np.array([y]))[0]
    centre_cam = ray / ray[2] * pose.distance_m
    r_board_cam = (
        rotation(np.array([0.0, 0.0, 1.0]), math.radians(pose.roll_deg))
        @ rotation(np.array([1.0, 0.0, 0.0]), math.radians(pose.tilt_x_deg))
        @ rotation(np.array([0.0, 1.0, 0.0]), math.radians(pose.tilt_y_deg))
    )
    r = r_cam @ r_board_cam
    w, h = spec.size_m
    centre_t = np.array([w / 2.0, h / 2.0, 0.0])
    centre_u = r_cam @ centre_cam + t_cam
    return r, centre_u - r @ centre_t


@dataclass(frozen=True, slots=True)
class EquidistantLens:
    """A lens outside the model of the calibration (a test of the model, finding M5 of the
    review of pull request #201): the equidistant fisheye projection ``r = f theta`` (``theta``
    the angle of the ray from the optical axis), no other distortion."""

    fx_px: float
    fy_px: float
    cx_px: float
    cy_px: float
    width_px: int = 1280
    height_px: int = 800

    def project_cam(self, p_cam: np.ndarray) -> np.ndarray:
        p = np.asarray(p_cam, dtype=np.float64).reshape(-1, 3)
        rho = np.hypot(p[:, 0], p[:, 1])
        theta = np.arctan2(rho, p[:, 2])
        with np.errstate(divide="ignore", invalid="ignore"):
            k = np.where(rho > 0, theta / rho, 1.0 / p[:, 2])
        return np.column_stack(
            [self.cx_px + self.fx_px * k * p[:, 0], self.cy_px + self.fy_px * k * p[:, 1]]
        )

    def field_of_view_deg(self) -> float:
        """The horizontal field of view."""
        return math.degrees(self.width_px / self.fx_px)


def bent_corner_points(spec: BoardSpec = DEFAULT_BOARD, sag_m: float = 0.0) -> np.ndarray:
    """The inner corners ``(N, 3)`` of a board that is bent to a cylinder about its y axis.

    The flat print is bent: each corner keeps its distance along the board (the arc length)
    from the centre line ``x = w / 2`` (``w``: the width of the squares). The two edges of the
    squares (x = 0 and x = w) stay at z = 0; the centre line moves by ``sag_m`` along +z of
    the board frame (away from the cameras for a positive value). ``sag_m`` 0: the flat board.
    """
    pts = spec.corner_points_m()
    if sag_m == 0.0:
        return pts
    half = spec.size_m[0] / 2.0
    radius = (half * half + sag_m * sag_m) / (2.0 * abs(sag_m))
    s = pts[:, 0] - half
    out = pts.copy()
    out[:, 0] = half + radius * np.sin(s / radius)
    # z of the arc relative to the chord between the two edges (x = 0 and x = w).
    edge = radius * math.cos(half / radius)
    out[:, 2] = math.copysign(1.0, sag_m) * (radius * np.cos(s / radius) - edge)
    return out


def printed_corner_points(
    spec: BoardSpec = DEFAULT_BOARD,
    *,
    scale: tuple[float, float] = (1.0, 1.0),
    sag_m: float = 0.0,
    faults: Mapping[int, tuple[float, float]] | None = None,
) -> np.ndarray:
    """The inner corners ``(N, 3)`` of a board that is not as its numbers: ``scale`` along the
    rows and along the columns (the shrinkage of a 3D print), a bend (``bent_corner_points``) and
    ``faults``: the movement (x, y) in metres of single corners, by their identifiers."""
    pts = bent_corner_points(spec, sag_m).copy()
    pts[:, :2] *= np.asarray(scale)
    for corner, move in (faults or {}).items():
        pts[corner, :2] += move
    return pts


def corner_truth(
    rig: StereoRig,
    pose: BoardPose,
    spec: BoardSpec = DEFAULT_BOARD,
    margin_px: float = 3.0,
    *,
    sag_m: float = 0.0,
    points_m: np.ndarray | None = None,
    lenses: Mapping[str, Any] | None = None,
) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """The exact image positions of the corners that are in each image (with a margin):
    ``{camera: (ids, points (N, 2))}``. A board seen from its back gives no corner.
    ``sag_m``: a bent board (``bent_corner_points``). ``points_m``: the real places of the corners
    in the board frame, in place of ``sag_m`` (``printed_corner_points``). ``lenses``: another
    lens for a camera (an object with ``project_cam``, ``width_px`` and ``height_px``, for example
    ``EquidistantLens``) in place of the lens of the rig; the poses stay those of the rig."""
    r, t = pose_matrix(rig, pose, spec)
    pts_u = (bent_corner_points(spec, sag_m) if points_m is None else points_m) @ r.T + t
    normal_u = r[:, 2]
    out = {}
    for cam in CAMERAS:
        m = (lenses or {}).get(cam) or rig.model(cam)
        origin = rig.pose(cam)[1]
        p_cam = rig.to_cam(cam, pts_u)
        front = p_cam[:, 2] > 0.05
        # The print is on the side of -z of the board frame: the camera must be on that side.
        facing = float(normal_u @ (pts_u.mean(axis=0) - origin)) > 0.0
        xy = np.full((pts_u.shape[0], 2), np.nan)
        xy[front] = m.project_cam(p_cam[front])
        inside = (
            front
            & (xy[:, 0] >= margin_px - 0.5)
            & (xy[:, 0] <= m.width_px - 0.5 - margin_px)
            & (xy[:, 1] >= margin_px - 0.5)
            & (xy[:, 1] <= m.height_px - 0.5 - margin_px)
        )
        if not facing:
            inside[:] = False
        ids = np.nonzero(inside)[0]
        out[cam] = (ids, xy[ids])
    return out


def truth_pictures(
    rig: StereoRig,
    poses: Sequence[BoardPose],
    spec: BoardSpec = DEFAULT_BOARD,
    *,
    noise_px: float = 0.1,
    seed: int = 7,
    settings: DetectSettings = DEFAULT_DETECT,
    sag_m: float = 0.0,
    points_m: np.ndarray | None = None,
    lenses: Mapping[str, Any] | None = None,
) -> list[Picture]:
    """``Picture`` items from the exact corner positions with Gaussian noise (``noise_px`` in
    x and in y). A camera that sees no corner of a pose has no detection in the picture.
    ``sag_m``, ``points_m`` and ``lenses``: see ``corner_truth``."""
    rng = np.random.default_rng(seed)
    out = []
    for pose in poses:
        dets = {}
        truth = corner_truth(rig, pose, spec, sag_m=sag_m, points_m=points_m, lenses=lenses)
        for cam, (ids, xy) in truth.items():
            if ids.size == 0:
                continue
            m = (lenses or {}).get(cam) or rig.model(cam)
            noisy = xy + rng.normal(0.0, noise_px, xy.shape)
            dets[cam] = from_points(
                pose.name, cam, (m.width_px, m.height_px), ids, noisy, spec, settings
            )
        out.append(Picture(pose.name, dets))
    return out


#: The strobe of the rendered calibration pictures: the light of the room lamp is not modelled;
#: the strobe of the synthetic scene gives the light (``Strobe`` with less light than for a
#: ball, so that a white board at 0.35 m is not saturated).
CALIBRATION_STROBE = Strobe(position_unit_m=np.array([0.125, -0.10, 0.0]), e_per_us_at_ref=420.0)


def rendered_pictures(
    rig: StereoRig,
    poses: Sequence[BoardPose],
    spec: BoardSpec = DEFAULT_BOARD,
    *,
    seed: int = 11,
    supersample: int = 4,
    renderer: Renderer | None = None,
) -> list[tuple[str, dict[str, np.ndarray]]]:
    """The two pictures of each pose, rendered (8-bit grey, with the sensor noise)."""
    r = renderer or Renderer(rig, RenderSettings(supersample=supersample, blur_samples=1))
    flashes = FlashPattern(first_us=1000, count=1, width_us=12).flashes()
    layout = Charuco(spec)
    out = []
    for k, pose in enumerate(poses):
        target = make_target(layout, *pose_matrix(rig, pose, spec))
        frame = render_target_frame(
            target, rig, flashes, seed=seed + k, renderer=r, strobe=CALIBRATION_STROBE
        )
        out.append((pose.name, {c: frame.images[c] for c in CAMERAS}))
    return out


@functools.lru_cache(maxsize=4)
def _board_texture(spec: BoardSpec, px_per_mm: float) -> np.ndarray:
    from flopshot.calibration.board import board_image

    out = board_image(spec, px_per_mm).astype(np.float32) / 255.0
    out.flags.writeable = False
    return out


class FastBoardRenderer:
    """A fast picture of the board (for the tests of the capture and of the command): each
    pixel of the image (``supersample`` x ``supersample`` samples) looks along its ray of the
    truth lens (with the distortion) to the plane of the board and takes the value of the board
    image there. Light: a white of ``white``, a black of ``black``, Gaussian noise of ``noise``
    (grey levels) and an optional Gaussian blur (``blur_px``, sigma in image pixels). No strobe
    and no shading: for the accuracy of the detection the tests use ``rendered_pictures``."""

    def __init__(
        self,
        rig: StereoRig,
        spec: BoardSpec = DEFAULT_BOARD,
        *,
        supersample: int = 2,
        px_per_mm: float = 8.0,
        white: float = 190.0,
        black: float = 25.0,
        noise: float = 1.5,
    ) -> None:
        self.rig, self.spec, self.ss = rig, spec, int(supersample)
        self.white, self.black, self.noise = white, black, noise
        self.px_per_mm = px_per_mm
        self.board = _board_texture(spec, px_per_mm)
        self._rays: dict[str, np.ndarray] = {}

    def _rays_cam(self, cam: str) -> np.ndarray:
        """The ray directions of the samples in the camera frame, shape (H*ss, W*ss, 3)."""
        if cam not in self._rays:
            import cv2

            m = self.rig.model(cam)  # type: ignore[arg-type]
            s = self.ss
            nx, ny = m.width_px * s, m.height_px * s
            # The undistortion on a coarse grid of samples (each k-th sample), then a bilinear
            # interpolation in float64: the distortion is smooth (interpolation error about
            # 0.001 px), and this is much faster than the undistortion of each sample.
            k = 4
            cx = np.arange(0, nx + k, k)
            cy = np.arange(0, ny + k, k)
            gx, gy = np.meshgrid((cx + 0.5) / s - 0.5, (cy + 0.5) / s - 0.5)
            pts = np.stack([gx.ravel(), gy.ravel()], axis=1).reshape(-1, 1, 2)
            crit = (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 40, 1e-12)
            coarse = cv2.undistortPoints(pts, m.camera_matrix(), np.array(m.dist), criteria=crit)
            coarse = coarse.reshape(gx.shape + (2,))
            iy, fy = np.divmod(np.arange(ny), k)
            ix, fx = np.divmod(np.arange(nx), k)
            wy = (fy / k)[:, None, None]
            wx = (fx / k)[None, :, None]
            c00 = coarse[iy][:, ix]
            c01 = coarse[iy][:, ix + 1]
            c10 = coarse[iy + 1][:, ix]
            c11 = coarse[iy + 1][:, ix + 1]
            n = (1 - wy) * ((1 - wx) * c00 + wx * c01) + wy * ((1 - wx) * c10 + wx * c11)
            self._rays[cam] = np.concatenate([n, np.ones((ny, nx, 1))], axis=2)
        return self._rays[cam]

    def image(self, cam: str, pose: BoardPose, *, seed: int = 0, blur_px: float = 0.0):
        import cv2

        r_t, t_t = pose_matrix(self.rig, pose, self.spec)
        r_c, t_c = self.rig.pose(cam)  # type: ignore[arg-type]
        # The board plane in the camera frame: origin o, axes ex, ey (board x and y).
        r = r_c.T @ r_t
        o = r_c.T @ (t_t - t_c)
        ex, ey, nz = r[:, 0], r[:, 1], r[:, 2]
        rays = self._rays_cam(cam)
        denom = rays @ nz
        with np.errstate(divide="ignore", invalid="ignore"):
            lam = float(o @ nz) / denom
        p = rays * lam[..., None] - o
        bx = (p @ ex).astype(np.float32)
        by = (p @ ey).astype(np.float32)
        step = 1.0 / (self.px_per_mm * 1000.0)
        mx = (bx + self.spec.margin_m) / step - 0.5
        my = (by + self.spec.margin_m) / step - 0.5
        bad = ~np.isfinite(lam) | (lam <= 0)
        mx[bad] = -10.0
        my[bad] = -10.0
        value = cv2.remap(
            self.board,
            mx.astype(np.float32),
            my.astype(np.float32),
            cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=0.35,
        )
        m = self.rig.model(cam)  # type: ignore[arg-type]
        value = cv2.resize(value, (m.width_px, m.height_px), interpolation=cv2.INTER_AREA)
        grey = self.black + (self.white - self.black) * value
        if blur_px > 0:
            grey = cv2.GaussianBlur(grey, (0, 0), blur_px)
        rng = np.random.default_rng(seed)
        grey = grey + rng.normal(0.0, self.noise, grey.shape)
        return np.clip(np.rint(grey), 0, 255).astype(np.uint8)

    def pictures(
        self, poses: Sequence[BoardPose], *, seed: int = 0, blur_px: float = 0.0
    ) -> list[tuple[str, dict[str, np.ndarray]]]:
        return [
            (
                pose.name,
                {
                    c: self.image(c, pose, seed=seed + 2 * k + i, blur_px=blur_px)
                    for i, c in enumerate(CAMERAS)
                },
            )
            for k, pose in enumerate(poses)
        ]


def turn_180(image: np.ndarray) -> np.ndarray:
    """The picture turned by 180 degrees (the camera layer, ``rotation`` 180)."""
    return np.ascontiguousarray(np.asarray(image)[::-1, ::-1])


def turned_lens(model: CameraModel) -> CameraModel:
    """The lens of the turned picture: a turn of 180 degrees about the optical axis moves the
    principal point to ``(w - 1 - cx, h - 1 - cy)`` and changes the sign of p1 and p2."""
    k1, k2, p1, p2, k3 = model.dist
    return replace(
        model,
        cx_px=model.width_px - 1 - model.cx_px,
        cy_px=model.height_px - 1 - model.cy_px,
        dist=(k1, k2, -p1, -p2, k3),
    )


def turned_rig(rig: StereoRig) -> StereoRig:
    """The rig of the turned pictures of both cameras: each camera frame turns by 180 degrees
    about its z axis, ``R' = Rz R Rz`` and ``t' = Rz t``."""
    rz = np.diag([-1.0, -1.0, 1.0])
    return StereoRig(
        camera_a=turned_lens(rig.camera_a),
        camera_b=turned_lens(rig.camera_b),
        R_unit_cam_b=rz @ rig.R_unit_cam_b @ rz,
        t_unit_cam_b=rz @ rig.t_unit_cam_b,
        sensor_a=rig.sensor_a,
        sensor_b=rig.sensor_b,
    )


def exact_result(
    calibration: Any,
    *,
    rotation: dict[str, int] | None = None,
    created_utc: str = "2026-12-12T00:00:00.000000Z",
    devices: Any = None,
) -> Any:
    """A camera calibration file (``CalibrationResult``, status "ok", provisional optics) with
    the exact values of a ``CameraCalibration`` (for example
    ``flopshot.synth.calibration.synthetic_camera_calibration``), for the tests of the store,
    the core and the analysis. The quality numbers are 0; ``settings.source`` tells that the
    values are synthetic. The identifier is that of its content (``with_identifier``).
    ``devices``: the identity of each camera (None: no such field, as an old file)."""
    from flopshot.calibration.result import CalibrationResult, LensResult, Optics, StereoResult

    cams = {
        cam: LensResult(
            camera=cam,
            fx_px=float(m.fx_px),
            fy_px=float(m.fy_px),
            cx_px=float(m.cx_px),
            cy_px=float(m.cy_px),
            dist=tuple(float(v) for v in m.dist),  # type: ignore[arg-type]
            width_px=int(m.width_px),
            height_px=int(m.height_px),
            rms_px=0.0,
            max_px=0.0,
            rms_inner_px=0.0,
            rms_outer_px=0.0,
            sigma={},
            views=0,
            corners=0,
            coverage=(),
            coverage_fraction=1.0,
        )
        for cam, m in sorted(calibration.cameras.items())
    }
    return CalibrationResult(
        status="ok",
        reasons=(),
        board=DEFAULT_BOARD,
        distortion_model="radial3",
        optics=Optics("provisional", "synthetic exact calibration"),
        rotation=dict(rotation or {"a": 0, "b": 0}),
        cameras=cams,
        stereo=StereoResult(
            R_unit_cam_b=calibration.R_unit_cam_b,
            t_unit_cam_b=calibration.t_unit_cam_b,
            rms_px=0.0,
            epipolar_rms_px=0.0,
            epipolar_max_px=0.0,
            pairs=0,
            corners=0,
        ),
        pictures=(),
        budget_sigma=None,
        baseline_check=None,
        settings={"source": f"synthetic exact values of {calibration.calibration_id}"},
        created_utc=created_utc,
        devices=devices,
    ).with_identifier()


__all__ = [
    "CALIBRATION_STROBE",
    "LENS_A",
    "LENS_B",
    "BoardPose",
    "EquidistantLens",
    "FastBoardRenderer",
    "bent_corner_points",
    "board_poses",
    "calibration_rig",
    "corner_truth",
    "exact_result",
    "pose_matrix",
    "printed_corner_points",
    "rendered_pictures",
    "scaled_lens",
    "truth_pictures",
    "turn_180",
    "turned_lens",
    "turned_rig",
]
