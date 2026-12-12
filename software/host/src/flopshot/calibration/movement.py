"""Background movement check against session calibration reference frames (V3-T6)."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from flopshot.analysis.calibration import MovementStatus
from flopshot.analysis.types import CAMERAS


@dataclass(frozen=True, slots=True)
class MovementCheckResult:
    """Result of comparing current frame background against reference background."""

    status: MovementStatus
    shift_px_by_cam: Mapping[str, tuple[float, float]]
    matched_patches_by_cam: Mapping[str, int]
    textured_patches_by_cam: Mapping[str, int]


def _single_camera_shift(
    ref_u8: np.ndarray,
    cur_u8: np.ndarray,
    *,
    foreground_thr: float = 35.0,
    patch_size: int = 64,
    search_pad: int = 80,
    step: int = 40,
    min_patch_std: float = 0.30,
    min_edge_grad: float = 0.16,
    min_corr: float = 0.45,
) -> tuple[int, int, tuple[float, float] | None]:
    """Measure rigid background shift ignoring bright foreground objects and floor mat."""
    if ref_u8.ndim != 2 or cur_u8.ndim != 2 or ref_u8.shape != cur_u8.shape or ref_u8.size == 0:
        return 0, 0, None

    h, w = ref_u8.shape
    # Stay above the foreground mat (~0.62*h) while capturing far wall/posts/edge (~0.45..0.58*h).
    bg_y_max = int(round(0.59 * h))
    if bg_y_max <= patch_size or w < patch_size + 2 * search_pad:
        return 0, 0, None

    # High-pass filtering removes stationary strobe vignetting gradients while keeping
    # subtle walls, corners, furniture, and room textures.
    ref_f = ref_u8.astype(np.float32)
    cur_f = cur_u8.astype(np.float32)
    hp_ref = ref_f - cv2.GaussianBlur(ref_f, (0, 0), 7.0)
    hp_cur = cur_f - cv2.GaussianBlur(cur_f, (0, 0), 7.0)

    fg = ((ref_u8 >= foreground_thr) | (cur_u8 >= foreground_thr)).astype(np.uint8)
    valid = (1 - cv2.dilate(fg, np.ones((45, 45), np.uint8))) > 0

    textured = 0
    dx_vals: list[float] = []
    dy_vals: list[float] = []
    matched = 0
    for y in range(24, bg_y_max - patch_size + 1, step):
        y_lo = max(0, y - search_pad)
        y_hi = min(h, y + patch_size + search_pad)
        pad_top = y - y_lo
        for x in range(search_pad, w - patch_size - search_pad, step):
            if not valid[y : y + patch_size, x : x + patch_size].all():
                continue
            tpl = hp_ref[y : y + patch_size, x : x + patch_size]
            if float(np.std(tpl)) < min_patch_std:
                continue
            gx = float(np.mean(np.abs(np.diff(tpl, axis=1))))
            gy = float(np.mean(np.abs(np.diff(tpl, axis=0))))
            if max(gx, gy) < min_edge_grad:
                continue
            textured += 1
            search = hp_cur[
                y_lo:y_hi,
                x - search_pad : x + patch_size + search_pad,
            ]
            res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if max_val >= min_corr:
                matched += 1
                if gx >= min_edge_grad:
                    dx_vals.append(float(max_loc[0] - search_pad))
                if gy >= min_edge_grad:
                    dy_vals.append(float(max_loc[1] - pad_top))

    if not dx_vals and not dy_vals:
        return textured, 0, None
    dx = float(np.median(dx_vals)) if len(dx_vals) >= 2 else 0.0
    dy = float(np.median(dy_vals)) if len(dy_vals) >= 2 else 0.0
    return textured, matched, (dx, dy)


def check_movement(
    reference_images: Mapping[str, np.ndarray],
    current_images: Mapping[str, np.ndarray],
    *,
    session_calibration_id: str | None = None,
    move_threshold_px: float = 4.0,
    min_textured_patches: int = 4,
    min_matched_patches: int = 3,
) -> MovementCheckResult:
    """Detect camera/unit movement from static background texture (V3-T6).

    Returns ``"moved"`` when any camera sees a consistent background shift ``>= 4.0 px``
    (well below a 0.5 deg turn/tilt ~11.6 px at nominal focal length), ``"not_moved"`` when
    textured background confirms alignment, or ``"not_known"`` when background lacks texture.
    """
    shifts_out: dict[str, tuple[float, float]] = {}
    matched_out: dict[str, int] = {}
    textured_out: dict[str, int] = {}

    saw_known_stationary = False
    for cam in CAMERAS:
        ref = reference_images.get(cam)
        cur = current_images.get(cam)
        if ref is None or cur is None:
            continue
        tex, matched, shift = _single_camera_shift(ref, cur)
        textured_out[cam] = tex
        matched_out[cam] = matched
        if shift is not None:
            shifts_out[cam] = shift

        if tex < min_textured_patches:
            continue
        if matched >= min_matched_patches and shift is not None:
            dist = math.hypot(shift[0], shift[1])
            if dist >= move_threshold_px:
                return MovementCheckResult(
                    status=MovementStatus(
                        movement="moved", session_calibration_id=session_calibration_id
                    ),
                    shift_px_by_cam=shifts_out,
                    matched_patches_by_cam=matched_out,
                    textured_patches_by_cam=textured_out,
                )
            saw_known_stationary = True

    movement_state = "not_moved" if saw_known_stationary else "not_known"
    return MovementCheckResult(
        status=MovementStatus(
            movement=movement_state, session_calibration_id=session_calibration_id
        ),
        shift_px_by_cam=shifts_out,
        matched_patches_by_cam=matched_out,
        textured_patches_by_cam=textured_out,
    )


def evaluate_record_movement(
    reference_images: Mapping[str, np.ndarray],
    frames_by_cam: Mapping[str, Sequence[np.ndarray]],
    *,
    session_calibration_id: str | None = None,
) -> MovementCheckResult:
    """Run ``check_movement`` using the first valid frame of each camera in a shot record."""
    cur: dict[str, np.ndarray] = {}
    for cam in CAMERAS:
        frs = frames_by_cam.get(cam) or ()
        if frs:
            cur[cam] = frs[0]
    return check_movement(reference_images, cur, session_calibration_id=session_calibration_id)
