"""Lens, sensor and the two cameras (vision-frames.md sections 4 and 5, vision-design.md 6.5).

``CameraModel`` has exactly the fields of ``CameraModel`` in vision-design.md section 6.5. The
type of the analysis is ``flopshot.analysis.calibration.CameraModel``. There are two copies of the
lens distortion and of its inverse on purpose: ``CameraModel.distort`` and ``undistort`` here, and
the functions with the same names in ``flopshot.analysis.geometry`` (a decision of the owner,
issue #375). The generator of the synthetic images is the independent truth for the tests of the
analysis, thus neither copy imports the other. ``tests/test_lens_distortion_copies.py`` compares
the two over the image and over the lenses that the project uses.

Projection (vision-frames.md section 4.3) with the lens distortion of OpenCV, order
k1, k2, p1, p2, k3. Image coordinates: (0, 0) is the centre of the top-left pixel, x to the
right, y down (vision-frames.md section 4.1).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from flopshot.synth.constants import (
    FOCAL_NOMINAL_PX,
    IMAGE_HEIGHT_PX,
    IMAGE_WIDTH_PX,
    PIXEL_PITCH_NOMINAL_UM,
)

Cam = Literal["a", "b"]
CAMERAS: tuple[Cam, Cam] = ("a", "b")

_NEWTON_ITERATIONS = 12


@dataclass(frozen=True, slots=True)
class CameraModel:
    """Lens data of one camera (vision-design.md section 6.5, same field names)."""

    fx_px: float = FOCAL_NOMINAL_PX
    fy_px: float = FOCAL_NOMINAL_PX
    cx_px: float = (IMAGE_WIDTH_PX - 1) / 2
    cy_px: float = (IMAGE_HEIGHT_PX - 1) / 2
    dist: tuple[float, float, float, float, float] = (0.0, 0.0, 0.0, 0.0, 0.0)
    width_px: int = IMAGE_WIDTH_PX
    height_px: int = IMAGE_HEIGHT_PX

    def __post_init__(self) -> None:
        if len(self.dist) != 5:
            raise ValueError("dist must have 5 values: k1, k2, p1, p2, k3")
        if self.fx_px <= 0 or self.fy_px <= 0 or self.width_px <= 0 or self.height_px <= 0:
            raise ValueError("focal lengths and image size must be positive")

    @property
    def has_distortion(self) -> bool:
        return any(v != 0.0 for v in self.dist)

    def camera_matrix(self) -> np.ndarray:
        return np.array(
            [[self.fx_px, 0.0, self.cx_px], [0.0, self.fy_px, self.cy_px], [0.0, 0.0, 1.0]]
        )

    def distort(self, xn: np.ndarray, yn: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Normalised undistorted coordinates (X/Z, Y/Z) to normalised distorted coordinates."""
        k1, k2, p1, p2, k3 = self.dist
        if not self.has_distortion:
            return xn, yn
        r2 = xn * xn + yn * yn
        radial = 1.0 + r2 * (k1 + r2 * (k2 + r2 * k3))
        xd = xn * radial + 2.0 * p1 * xn * yn + p2 * (r2 + 2.0 * xn * xn)
        yd = yn * radial + p1 * (r2 + 2.0 * yn * yn) + 2.0 * p2 * xn * yn
        return xd, yd

    def undistort(self, xd: np.ndarray, yd: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Inverse of ``distort`` (Newton iterations with the analytic Jacobian)."""
        if not self.has_distortion:
            return xd, yd
        k1, k2, p1, p2, k3 = self.dist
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
            if (
                float(np.max(np.abs(dx), initial=0.0)) < 1e-15
                and float(np.max(np.abs(dy), initial=0.0)) < 1e-15
            ):
                break
        return x, y

    def project_cam(self, p_cam_m: np.ndarray) -> np.ndarray:
        """Points (N, 3) of the camera frame to image coordinates (N, 2), with distortion."""
        p = np.atleast_2d(np.asarray(p_cam_m, dtype=np.float64))
        xn = p[:, 0] / p[:, 2]
        yn = p[:, 1] / p[:, 2]
        xd, yd = self.distort(xn, yn)
        return np.stack([self.fx_px * xd + self.cx_px, self.fy_px * yd + self.cy_px], axis=1)

    def rays_cam(self, x_px: np.ndarray, y_px: np.ndarray) -> np.ndarray:
        """Image coordinates to unit ray directions (N, 3) in the camera frame (section 4.3)."""
        xn, yn = self.undistort(
            (np.asarray(x_px, dtype=np.float64) - self.cx_px) / self.fx_px,
            (np.asarray(y_px, dtype=np.float64) - self.cy_px) / self.fy_px,
        )
        d = np.stack([xn, yn, np.ones_like(xn)], axis=-1)
        return d / np.linalg.norm(d, axis=-1, keepdims=True)


def scaled_image_size(scale: float) -> tuple[int, int]:
    """The image size (width, height) for an image scale (more than 0 to 1): 1280 x 800
    multiplied by ``scale``, rounded (16 x 10 or more)."""
    if not 0.0 < scale <= 1.0:
        raise ValueError("the scale must be more than 0 and 1 or less")
    return max(16, round(IMAGE_WIDTH_PX * scale)), max(10, round(IMAGE_HEIGHT_PX * scale))


def scaled_lens(model: CameraModel, width_px: int, height_px: int) -> CameraModel:
    """The lens ``model`` for an image of another size with the same view.

    The image coordinates scale about the outer edge of the image: pixel (0, 0) has its centre
    at 0 (vision-frames.md section 4.1), thus ``x' = k (x + 0.5) - 0.5`` with
    ``k = width_px / model.width_px`` (``height_px`` for y). ``fx_px`` and ``fy_px`` scale with
    ``k``. The distortion coefficients do not change: they apply to normalised coordinates.
    """
    if (width_px, height_px) == (model.width_px, model.height_px):
        return model
    kx = width_px / model.width_px
    ky = height_px / model.height_px
    return CameraModel(
        fx_px=model.fx_px * kx,
        fy_px=model.fy_px * ky,
        cx_px=kx * (model.cx_px + 0.5) - 0.5,
        cy_px=ky * (model.cy_px + 0.5) - 0.5,
        dist=model.dist,
        width_px=width_px,
        height_px=height_px,
    )


@dataclass(frozen=True, slots=True)
class SensorModel:
    """Sensor of one camera: size, pixel pitch, 8-bit output, saturation and noise.

    The renderer gives the signal of each pixel in electrons. ``to_dn`` gives the grey level:
    ``black_level_dn + gain_dn_per_e x min(electrons, full_well_e)``, rounded and limited to
    0 to 255 (8 bits). First values: a 1280 x 800 global-shutter sensor with 3 micrometre pixels.
    """

    width_px: int = IMAGE_WIDTH_PX
    height_px: int = IMAGE_HEIGHT_PX
    pixel_pitch_um: float = PIXEL_PITCH_NOMINAL_UM
    full_well_e: float = 9000.0
    gain_dn_per_e: float = 255.0 / 9000.0
    read_noise_e: float = 4.0
    black_level_dn: float = 0.0
    bit_depth: int = 8

    def __post_init__(self) -> None:
        if self.bit_depth != 8:
            raise ValueError("only 8-bit sensors are modelled (shot record format png-gray8)")

    @property
    def max_dn(self) -> int:
        return (1 << self.bit_depth) - 1

    @property
    def saturation_e(self) -> float:
        """Electrons that give the largest grey level (full well or 255, the smaller)."""
        to_max = (self.max_dn - self.black_level_dn) / self.gain_dn_per_e
        return min(self.full_well_e, to_max)

    def focal_length_mm(self, model: CameraModel) -> float:
        """The focal length of the lens in millimetres (``fx_px`` x pixel pitch)."""
        return model.fx_px * self.pixel_pitch_um * 1e-3


@dataclass(frozen=True, slots=True, eq=False)
class StereoRig:
    """The two cameras. Unit frame = camera frame A (vision-frames.md section 5.2).

    ``p_unit = R_unit_cam_b @ p_cam_b + t_unit_cam_b``. The default is the assumption of
    vision-frames.md section 14: camera B parallel to camera A, 0.10 m toward the target.
    """

    camera_a: CameraModel = field(default_factory=CameraModel)
    camera_b: CameraModel = field(default_factory=CameraModel)
    R_unit_cam_b: np.ndarray = field(default_factory=lambda: np.eye(3))
    t_unit_cam_b: np.ndarray = field(default_factory=lambda: np.array([0.10, 0.0, 0.0]))
    sensor_a: SensorModel = field(default_factory=SensorModel)
    sensor_b: SensorModel = field(default_factory=SensorModel)

    def __post_init__(self) -> None:
        r = np.asarray(self.R_unit_cam_b, dtype=np.float64).reshape(3, 3)
        t = np.asarray(self.t_unit_cam_b, dtype=np.float64).reshape(3)
        if not np.allclose(r.T @ r, np.eye(3), atol=1e-9) or np.linalg.det(r) < 0:
            raise ValueError("R_unit_cam_b must be a rotation matrix")
        object.__setattr__(self, "R_unit_cam_b", r)
        object.__setattr__(self, "t_unit_cam_b", t)
        for cam in CAMERAS:
            m, s = self.model(cam), self.sensor(cam)
            if (m.width_px, m.height_px) != (s.width_px, s.height_px):
                raise ValueError(f"camera {cam}: lens and sensor image sizes differ")

    def model(self, cam: Cam) -> CameraModel:
        return self.camera_a if cam == "a" else self.camera_b

    def sensor(self, cam: Cam) -> SensorModel:
        return self.sensor_a if cam == "a" else self.sensor_b

    def pose(self, cam: Cam) -> tuple[np.ndarray, np.ndarray]:
        """``(R_unit_cam, t_unit_cam)``: camera frame to unit frame."""
        if cam == "a":
            return np.eye(3), np.zeros(3)
        return self.R_unit_cam_b, self.t_unit_cam_b

    def to_cam(self, cam: Cam, p_unit_m: np.ndarray) -> np.ndarray:
        """Points (N, 3) of the unit frame to the camera frame: ``R^T (p - t)``."""
        r, t = self.pose(cam)
        return (np.atleast_2d(np.asarray(p_unit_m, dtype=np.float64)) - t) @ r

    def project(self, cam: Cam, p_unit_m: np.ndarray) -> np.ndarray:
        """Points (N, 3) of the unit frame to image coordinates (N, 2) of camera ``cam``."""
        return self.model(cam).project_cam(self.to_cam(cam, p_unit_m))

    def rays_unit(self, cam: Cam, x_px: np.ndarray, y_px: np.ndarray) -> np.ndarray:
        """Unit ray directions (N, 3) in the unit frame. The origin is ``pose(cam)[1]``."""
        r, _ = self.pose(cam)
        return self.model(cam).rays_cam(x_px, y_px) @ r.T


def stereo_rig(
    baseline_m: float = 0.10,
    *,
    R_unit_cam_b: np.ndarray | None = None,
    t_unit_cam_b: np.ndarray | None = None,
    camera: CameraModel | None = None,
    sensor: SensorModel | None = None,
) -> StereoRig:
    """A rig with the same lens and sensor for the two cameras.

    Without ``t_unit_cam_b``, camera B is at ``(baseline_m, 0, 0)`` (vision-frames section 14).
    """
    cam = camera or CameraModel()
    sen = sensor or SensorModel(width_px=cam.width_px, height_px=cam.height_px)
    return StereoRig(
        camera_a=cam,
        camera_b=cam,
        R_unit_cam_b=np.eye(3) if R_unit_cam_b is None else R_unit_cam_b,
        t_unit_cam_b=np.array([baseline_m, 0.0, 0.0]) if t_unit_cam_b is None else t_unit_cam_b,
        sensor_a=sen,
        sensor_b=sen,
    )
