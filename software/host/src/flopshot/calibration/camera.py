"""Stereo camera calibration from chessboard or circle-grid captures (V3-T1)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import cv2
import numpy as np

from flopshot.analysis.calibration import CameraCalibration, CameraModel
from flopshot.analysis.types import CAMERAS


@dataclass(frozen=True, slots=True)
class ChessboardTarget:
    """Internal-corner chessboard geometry (columns x rows, square side in metres)."""

    cols: int = 8
    rows: int = 5
    square_m: float = 0.025

    def object_points(self) -> np.ndarray:
        obj = np.zeros((self.rows * self.cols, 3), dtype=np.float32)
        grid = np.mgrid[0 : self.cols, 0 : self.rows].T.reshape(-1, 2)
        obj[:, :2] = grid * float(self.square_m)
        return obj


@dataclass(frozen=True, slots=True)
class CircleGridTarget:
    """Circle-grid geometry matching ``synth.objects.target.CircleGrid``."""

    cols: int = 7
    rows: int = 5
    spacing_m: float = 0.030
    asymmetric: bool = False

    def object_points(self) -> np.ndarray:
        pts: list[tuple[float, float, float]] = []
        if self.asymmetric:
            for j in range(self.rows):
                for i in range(self.cols):
                    pts.append(
                        ((2 * i + (j % 2)) * 0.5 * self.spacing_m, j * 0.5 * self.spacing_m, 0.0)
                    )
        else:
            for j in range(self.rows):
                for i in range(self.cols):
                    pts.append((i * self.spacing_m, j * self.spacing_m, 0.0))
        return np.asarray(pts, dtype=np.float32)


TargetSpec = ChessboardTarget | CircleGridTarget


def target_from_mapping(d: Mapping[str, Any]) -> TargetSpec:
    """Build a target specification from a JSON/truth mapping."""
    kind = str(d.get("kind", "chessboard"))
    if kind == "chessboard":
        return ChessboardTarget(
            cols=int(d.get("cols", 8)),
            rows=int(d.get("rows", 5)),
            square_m=float(d.get("square_m", 0.025)),
        )
    if kind == "circle_grid":
        return CircleGridTarget(
            cols=int(d.get("cols", 7)),
            rows=int(d.get("rows", 5)),
            spacing_m=float(d.get("spacing_m", 0.030)),
            asymmetric=bool(d.get("asymmetric", False)),
        )
    raise ValueError(f"unsupported target kind: {kind!r}")


def _to_gray_u8(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return image.astype(np.uint8, copy=False)
    if image.ndim == 3 and image.shape[2] == 1:
        return image[:, :, 0].astype(np.uint8, copy=False)
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def detect_target_corners(image: np.ndarray, target: TargetSpec) -> np.ndarray | None:
    """Detect chessboard inner corners or circle-grid centres in one grayscale frame."""
    gray = _to_gray_u8(image)
    if gray.size == 0:
        return None
    pattern = (target.cols, target.rows)
    if isinstance(target, ChessboardTarget):
        flags = (
            cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_NORMALIZE_IMAGE | cv2.CALIB_CB_FAST_CHECK
        )
        ok, corners = cv2.findChessboardCorners(gray, pattern, flags=flags)
        if not ok or corners is None:
            ok, corners = cv2.findChessboardCorners(gray, pattern)
        if not ok or corners is None:
            return None
        crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_MAX_ITER, 30, 0.001)
        refined = cv2.cornerSubPix(gray, corners.astype(np.float32), (7, 7), (-1, -1), crit)
        return refined.reshape(-1, 1, 2).astype(np.float32)

    flags = cv2.CALIB_CB_ASYMMETRIC_GRID if target.asymmetric else cv2.CALIB_CB_SYMMETRIC_GRID
    ok, centers = cv2.findCirclesGrid(gray, pattern, flags=flags)
    if not ok or centers is None:
        return None
    return centers.reshape(-1, 1, 2).astype(np.float32)


@dataclass(frozen=True, slots=True)
class CameraCalibrateResult:
    """Output of stereo camera calibration (V3-T1)."""

    calibration: CameraCalibration
    pairs_total: int
    pairs_used: int
    per_camera_used: Mapping[str, int]
    stereo_rms_px: float
    epipolar_rms_px: float
    baseline_m: float
    created_utc: str
    quality_ok: bool = True
    quality_reasons: tuple[str, ...] = ()


def _dist_tuple(d: np.ndarray) -> tuple[float, float, float, float, float]:
    flat = [float(x) for x in np.asarray(d, dtype=np.float64).ravel()]
    while len(flat) < 5:
        flat.append(0.0)
    return (flat[0], flat[1], flat[2], flat[3], flat[4])


def _mean_epipolar_error(
    pts_a: Sequence[np.ndarray],
    pts_b: Sequence[np.ndarray],
    k_a: np.ndarray,
    d_a: np.ndarray,
    k_b: np.ndarray,
    d_b: np.ndarray,
    fundamental: np.ndarray,
) -> float:
    errs: list[float] = []
    for pa, pb in zip(pts_a, pts_b, strict=True):
        ua = cv2.undistortPoints(pa, k_a, d_a, P=k_a).reshape(-1, 2)
        ub = cv2.undistortPoints(pb, k_b, d_b, P=k_b).reshape(-1, 2)
        for p1, p2 in zip(ua, ub, strict=True):
            line = fundamental @ np.array([p1[0], p1[1], 1.0], dtype=np.float64)
            denom = float(np.hypot(line[0], line[1]))
            if denom > 1e-12:
                errs.append(abs(float(line[0] * p2[0] + line[1] * p2[1] + line[2])) / denom)
    return float(np.sqrt(np.mean(np.square(errs)))) if errs else 0.0


def calibrate_stereo_cameras(
    pairs: Sequence[tuple[np.ndarray, np.ndarray]],
    target: TargetSpec,
    *,
    calibration_id: str | None = None,
    created_utc: str | None = None,
    fix_k3: bool = True,
) -> CameraCalibrateResult:
    """Calibrate intrinsics and stereo extrinsics from captured target image pairs."""
    if not pairs:
        raise ValueError("at least one stereo image pair is required")

    obj = target.object_points()
    size_a = (int(_to_gray_u8(pairs[0][0]).shape[1]), int(_to_gray_u8(pairs[0][0]).shape[0]))
    size_b = (int(_to_gray_u8(pairs[0][1]).shape[1]), int(_to_gray_u8(pairs[0][1]).shape[0]))

    obj_a: list[np.ndarray] = []
    img_a: list[np.ndarray] = []
    obj_b: list[np.ndarray] = []
    img_b: list[np.ndarray] = []
    stereo_obj: list[np.ndarray] = []
    stereo_a: list[np.ndarray] = []
    stereo_b: list[np.ndarray] = []

    for frame_a, frame_b in pairs:
        ga = _to_gray_u8(frame_a)
        gb = _to_gray_u8(frame_b)
        if (ga.shape[1], ga.shape[0]) != size_a or (gb.shape[1], gb.shape[0]) != size_b:
            raise ValueError("all frames for a camera must have the same dimensions")
        ca = detect_target_corners(ga, target)
        cb = detect_target_corners(gb, target)
        if ca is not None:
            obj_a.append(obj)
            img_a.append(ca)
        if cb is not None:
            obj_b.append(obj)
            img_b.append(cb)
        if ca is not None and cb is not None:
            stereo_obj.append(obj)
            stereo_a.append(ca)
            stereo_b.append(cb)

    if len(stereo_obj) < 3:
        raise ValueError(
            "need at least 3 stereo pairs with target visible in both cameras "
            f"(found {len(stereo_obj)})"
        )

    calib_flags = cv2.CALIB_FIX_K3 if fix_k3 else 0
    rms_a, k_a, d_a, _, _ = cv2.calibrateCamera(obj_a, img_a, size_a, None, None, flags=calib_flags)
    rms_b, k_b, d_b, _, _ = cv2.calibrateCamera(obj_b, img_b, size_b, None, None, flags=calib_flags)

    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_MAX_ITER, 100, 1e-6)
    stereo_flags = (
        cv2.CALIB_USE_INTRINSIC_GUESS if len(stereo_obj) >= 8 else cv2.CALIB_FIX_INTRINSIC
    ) | (cv2.CALIB_FIX_K3 if fix_k3 else 0)
    stereo_rms, k_a, d_a, k_b, d_b, r_mat, t_vec, _e_mat, f_mat = cv2.stereoCalibrate(
        stereo_obj,
        stereo_a,
        stereo_b,
        k_a,
        d_a,
        k_b,
        d_b,
        size_a,
        criteria=crit,
        flags=stereo_flags,
    )

    # OpenCV stereoCalibrate returns p_b = R @ p_a + T; FlopShot stores p_unit = R_ub @ p_b + t_ub.
    r_unit_cam_b = np.asarray(r_mat, dtype=np.float64).T
    t_unit_cam_b = (-r_unit_cam_b @ np.asarray(t_vec, dtype=np.float64).reshape(3)).reshape(3)

    models = {
        "a": CameraModel(
            fx_px=float(k_a[0, 0]),
            fy_px=float(k_a[1, 1]),
            cx_px=float(k_a[0, 2]),
            cy_px=float(k_a[1, 2]),
            dist=_dist_tuple(d_a),
            width_px=size_a[0],
            height_px=size_a[1],
        ),
        "b": CameraModel(
            fx_px=float(k_b[0, 0]),
            fy_px=float(k_b[1, 1]),
            cx_px=float(k_b[0, 2]),
            cy_px=float(k_b[1, 2]),
            dist=_dist_tuple(d_b),
            width_px=size_b[0],
            height_px=size_b[1],
        ),
    }

    now_utc = created_utc or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    cal_id = calibration_id or f"cam-{now_utc[:10]}-1"
    rms_map = {c: float(rms) for c, rms in (("a", rms_a), ("b", rms_b)) if c in CAMERAS}
    cal = CameraCalibration(
        calibration_id=cal_id,
        cameras=models,
        R_unit_cam_b=r_unit_cam_b,
        t_unit_cam_b=t_unit_cam_b,
        rms_px=rms_map,
    )
    epi_rms = _mean_epipolar_error(stereo_a, stereo_b, k_a, d_a, k_b, d_b, f_mat)
    baseline_m = float(np.linalg.norm(t_unit_cam_b))

    reasons: list[str] = []
    if len(stereo_obj) < 5:
        reasons.append(f"too_few_pairs:{len(stereo_obj)}")
    if float(rms_a) > 1.5 or float(rms_b) > 1.5:
        reasons.append("intrinsic_rms_high")
    if float(stereo_rms) > 2.0:
        reasons.append("stereo_rms_high")
    if epi_rms > 2.0:
        reasons.append("epipolar_rms_high")
    if baseline_m < 0.02:
        reasons.append("baseline_too_small")

    return CameraCalibrateResult(
        calibration=cal,
        pairs_total=len(pairs),
        pairs_used=len(stereo_obj),
        per_camera_used={"a": len(img_a), "b": len(img_b)},
        stereo_rms_px=float(stereo_rms),
        epipolar_rms_px=epi_rms,
        baseline_m=baseline_m,
        created_utc=now_utc,
        quality_ok=not reasons,
        quality_reasons=tuple(reasons),
    )
