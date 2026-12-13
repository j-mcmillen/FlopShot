"""Background movement check against session calibration reference frames (V3-T6).

The method is in vision-design.md section 6.8. In short:

- The region of the background comes from the geometry when the caller gives the camera
  calibration and the session calibration: an image point is background if its line of sight
  does not meet the floor (the plane of the mat, fixture Z = 0) within
  ``FLOOR_EXCLUDE_RADIUS_M`` of the reference point. The region thus follows the orientation
  of the image (a camera that is turned by 180 degrees, or tilted).
- Without that geometry, the region is the upper ``FALLBACK_BACKGROUND_FRACTION`` of the image.
  This is correct only for an image in which the scene is upright: the camera layer turns the
  frames of a camera with ``rotation`` 180 (shot-record-format.md section 5.4), and the fixture
  solver refuses a session calibration from a camera that is not upright (``not_upright``,
  vision-frames.md section 12).
- The reference records the rotation and the image size of each camera
  (``reference_geometry``). A reference with another rotation or another size than the current
  frame gives ``"not_known"`` with a reason, never ``"moved"``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from flopshot.analysis import geometry
from flopshot.analysis.calibration import (
    CameraCalibration,
    MovementStatus,
    MovementValue,
    SessionCalibration,
)
from flopshot.analysis.types import CAMERAS

#: The floor within this horizontal distance (m) of the reference point of the fixture is not
#: background: the mat and the floor near the unit can move without a movement of the unit
#: (vision-plan.md section 4.5). First value, not measured in a real room.
FLOOR_EXCLUDE_RADIUS_M = 1.5
#: Without the geometry: the upper part of an upright image that is background (the mat of the
#: synthetic arrangement starts at approximately 0.61 of the image height).
FALLBACK_BACKGROUND_FRACTION = 0.59
#: The step (px) of the grid on which the geometric region is calculated.
_MASK_STEP_PX = 4
#: The permitted values of ``rotation`` (shot-record-format.md section 5.4).
ROTATIONS = (0, 180)


@dataclass(frozen=True, slots=True)
class MovementCheckResult:
    """Result of comparing current frame background against reference background."""

    status: MovementStatus
    shift_px_by_cam: Mapping[str, tuple[float, float]]
    matched_patches_by_cam: Mapping[str, int]
    textured_patches_by_cam: Mapping[str, int]
    #: Why the comparison was not done or not complete (for example ``rotation_mismatch_a``,
    #: ``size_mismatch_b``, ``calibration_size_mismatch_a``). A reason of a mismatch always
    #: comes with ``"not_known"``.
    reasons: tuple[str, ...] = ()
    #: The source of the background region of each compared camera: ``"geometry"`` or
    #: ``"fixed"`` (``FALLBACK_BACKGROUND_FRACTION``).
    region_by_cam: Mapping[str, str] = field(default_factory=dict)


def _rotation_value(value: Any) -> int | None:
    """``0`` or ``180``; ``None`` for another value."""
    try:
        v = int(value)
    except (TypeError, ValueError):
        return None
    if isinstance(value, float) and value != v:
        return None
    return v if v in ROTATIONS else None


def _image_size(image: Any) -> tuple[int, int] | None:
    """``(width, height)`` of a 2D image, else None."""
    if not isinstance(image, np.ndarray) or image.ndim != 2 or image.size == 0:
        return None
    return int(image.shape[1]), int(image.shape[0])


def reference_geometry(
    reference_images: Mapping[str, np.ndarray],
    rotations: Mapping[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    """The record of the reference for each camera: ``{"rotation": 0 or 180, "width_px": w,
    "height_px": h}``. A camera without a rotation in ``rotations`` has rotation 0 (a camera
    that reported no ``rotation``, shot-record-format.md section 5.4). The session calibration
    keeps this record with the reference images; ``check_movement`` compares it with the
    current frames (arguments ``reference_rotations`` and ``reference_sizes``)."""
    out: dict[str, dict[str, Any]] = {}
    rot = rotations or {}
    for cam in CAMERAS:
        size = _image_size(reference_images.get(cam))
        if size is None:
            continue
        r = _rotation_value(rot.get(cam, 0))
        out[cam] = {"rotation": 0 if r is None else r, "width_px": size[0], "height_px": size[1]}
    return out


def background_mask(
    camera_calibration: CameraCalibration,
    session_calibration: SessionCalibration,
    camera: str,
    size: tuple[int, int],
    *,
    floor_radius_m: float = FLOOR_EXCLUDE_RADIUS_M,
) -> np.ndarray | None:
    """The background region of one camera (bool, shape ``(h, w)``) from the geometry.

    A pixel is background if its line of sight does not meet the floor (fixture Z = 0) at a
    horizontal distance of ``floor_radius_m`` or less from the reference point. The image
    coordinates are those of the calibration, thus of the frames as the camera layer gives them
    (after its rotation). Returns None if the calibration has no lens for the camera or its image
    size is not ``size``.
    """
    model = camera_calibration.cameras.get(camera)  # type: ignore[call-overload]
    w, h = size
    if model is None or (model.width_px, model.height_px) != (w, h):
        return None
    xs = np.arange(0, w, _MASK_STEP_PX, dtype=np.float64)
    ys = np.arange(0, h, _MASK_STEP_PX, dtype=np.float64)
    gx, gy = np.meshgrid(xs, ys)
    rx, ry, rz = geometry.rays_cam(model, gx.ravel(), gy.ravel())
    d_cam = np.stack([rx, ry, rz], axis=0)
    if camera == "a":
        r_unit_cam = np.eye(3)
        c_unit = np.zeros(3)
    else:
        r_unit_cam = np.asarray(camera_calibration.R_unit_cam_b, dtype=np.float64)
        c_unit = np.asarray(session_calibration.t_unit_cam_b, dtype=np.float64).reshape(3)
    r_uf = np.asarray(session_calibration.R_unit_fixture, dtype=np.float64)
    t_uf = np.asarray(session_calibration.t_unit_fixture, dtype=np.float64).reshape(3)
    d_fix = r_uf.T @ (r_unit_cam @ d_cam)
    c_fix = r_uf.T @ (c_unit - t_uf)
    dz = d_fix[2]
    floor = np.zeros(dz.shape, dtype=bool)
    down = dz < -1e-9
    s = np.where(down, -c_fix[2] / np.where(down, dz, -1.0), -1.0)
    hit = down & (s > 0.0)
    hx = c_fix[0] + s * d_fix[0]
    hy = c_fix[1] + s * d_fix[1]
    floor[hit] = np.hypot(hx[hit], hy[hit]) <= floor_radius_m
    coarse = (~floor).reshape(gy.shape).astype(np.uint8)
    full = np.repeat(np.repeat(coarse, _MASK_STEP_PX, axis=0), _MASK_STEP_PX, axis=1)
    return full[:h, :w] > 0


def _fixed_mask(size: tuple[int, int]) -> np.ndarray:
    w, h = size
    m = np.zeros((h, w), dtype=bool)
    m[: int(round(FALLBACK_BACKGROUND_FRACTION * h)), :] = True
    return m


#: A peak of the correlation is unique along one axis if each value at ``_PEAK_EXCLUDE_PX`` or
#: more from it, on the same line, is lower by ``_PEAK_MARGIN`` or more.
_PEAK_EXCLUDE_PX = 4
_PEAK_MARGIN = 0.05


def _peak_unique(line: np.ndarray, at: int, peak: float) -> bool:
    far = np.ones(line.shape[0], dtype=bool)
    far[max(0, at - _PEAK_EXCLUDE_PX + 1) : at + _PEAK_EXCLUDE_PX] = False
    if not far.any():
        return True
    return float(np.max(line[far])) <= peak - _PEAK_MARGIN


def _single_camera_shift(
    ref_u8: np.ndarray,
    cur_u8: np.ndarray,
    region: np.ndarray | None = None,
    *,
    foreground_thr: float = 35.0,
    patch_size: int = 64,
    search_pad: int = 80,
    step: int = 40,
    min_patch_std: float = 0.30,
    min_edge_grad: float = 0.16,
    min_corr: float = 0.45,
) -> tuple[int, int, tuple[float, float] | None]:
    """Measure rigid background shift ignoring bright foreground objects and the floor near the
    unit. ``region``: the background pixels (bool, the shape of the image); None: the upper
    ``FALLBACK_BACKGROUND_FRACTION`` of the image."""
    if ref_u8.ndim != 2 or cur_u8.ndim != 2 or ref_u8.shape != cur_u8.shape or ref_u8.size == 0:
        return 0, 0, None

    h, w = ref_u8.shape
    if region is None:
        region = _fixed_mask((w, h))
    if region.shape != ref_u8.shape:
        return 0, 0, None
    if h < patch_size + 24 or w < patch_size + 2 * search_pad:
        return 0, 0, None

    # High-pass filtering removes stationary strobe vignetting gradients while keeping
    # subtle walls, corners, furniture, and room textures.
    ref_f = ref_u8.astype(np.float32)
    cur_f = cur_u8.astype(np.float32)
    hp_ref = ref_f - cv2.GaussianBlur(ref_f, (0, 0), 7.0)
    hp_cur = cur_f - cv2.GaussianBlur(cur_f, (0, 0), 7.0)

    fg = ((ref_u8 >= foreground_thr) | (cur_u8 >= foreground_thr)).astype(np.uint8)
    valid = ((1 - cv2.dilate(fg, np.ones((45, 45), np.uint8))) > 0) & region

    textured = 0
    dx_vals: list[float] = []
    dy_vals: list[float] = []
    matched = 0
    for y in range(24, h - patch_size - 24 + 1, step):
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
                # A shift is used only along an axis on which the peak is unique: a patch with
                # one straight edge (the top of a wall) matches equally well at any place along
                # the edge, and noise then chooses the place.
                if gx >= min_edge_grad and _peak_unique(res[max_loc[1], :], max_loc[0], max_val):
                    dx_vals.append(float(max_loc[0] - search_pad))
                if gy >= min_edge_grad and _peak_unique(res[:, max_loc[0]], max_loc[1], max_val):
                    dy_vals.append(float(max_loc[1] - pad_top))

    if not dx_vals and not dy_vals:
        return textured, 0, None
    dx = float(np.median(dx_vals)) if len(dx_vals) >= 2 else 0.0
    dy = float(np.median(dy_vals)) if len(dy_vals) >= 2 else 0.0
    return textured, matched, (dx, dy)


def _mismatch_reasons(
    reference_images: Mapping[str, np.ndarray],
    current_images: Mapping[str, np.ndarray],
    reference_rotations: Mapping[str, Any] | None,
    current_rotations: Mapping[str, Any] | None,
    reference_sizes: Mapping[str, Any] | None,
) -> list[str]:
    """The reasons why the reference does not apply to the current frames."""
    reasons: list[str] = []
    check_rot = reference_rotations is not None or current_rotations is not None
    for cam in CAMERAS:
        ref = reference_images.get(cam)
        cur = current_images.get(cam)
        if ref is None or cur is None:
            continue
        if check_rot:
            r_ref = _rotation_value((reference_rotations or {}).get(cam, 0))
            r_cur = _rotation_value((current_rotations or {}).get(cam, 0))
            if r_ref is None or r_cur is None or r_ref != r_cur:
                reasons.append(f"rotation_mismatch_{cam}")
        s_ref = _image_size(ref)
        s_cur = _image_size(cur)
        if reference_sizes is not None and cam in reference_sizes:
            rs = reference_sizes[cam]
            try:
                s_rec = (int(rs[0]), int(rs[1]))
            except (TypeError, ValueError, IndexError, KeyError):
                s_rec = None
            if s_rec != s_ref:
                reasons.append(f"size_mismatch_{cam}")
                continue
        if s_ref is None or s_cur is None or s_ref != s_cur:
            reasons.append(f"size_mismatch_{cam}")
    return reasons


def check_movement(
    reference_images: Mapping[str, np.ndarray],
    current_images: Mapping[str, np.ndarray],
    *,
    session_calibration_id: str | None = None,
    move_threshold_px: float = 4.0,
    min_textured_patches: int = 4,
    min_matched_patches: int = 3,
    reference_rotations: Mapping[str, Any] | None = None,
    current_rotations: Mapping[str, Any] | None = None,
    reference_sizes: Mapping[str, Any] | None = None,
    camera_calibration: CameraCalibration | None = None,
    session_calibration: SessionCalibration | None = None,
) -> MovementCheckResult:
    """Detect camera/unit movement from static background texture (V3-T6).

    Returns ``"moved"`` when any camera sees a consistent background shift ``>= 4.0 px``
    (well below a 0.5 deg turn/tilt ~11.6 px at nominal focal length), ``"not_moved"`` when
    textured background confirms alignment, or ``"not_known"`` when background lacks texture.

    Optional arguments (vision-design.md section 6.8):

    - ``reference_rotations`` / ``current_rotations``: ``{camera: 0 or 180}``, the rotation of
      the camera layer when the reference was made and now. If one of them is given, a missing
      camera has rotation 0. A difference gives ``"not_known"`` (reason
      ``rotation_mismatch_<camera>``), never ``"moved"``.
    - ``reference_sizes``: ``{camera: (width_px, height_px)}`` as recorded with the reference.
      The sizes of the images are always compared; a difference gives ``"not_known"`` (reason
      ``size_mismatch_<camera>``).
    - ``camera_calibration`` and ``session_calibration``: the background region comes from the
      geometry (``background_mask``). Without them: the fixed upper part of the image.
    """
    shifts_out: dict[str, tuple[float, float]] = {}
    matched_out: dict[str, int] = {}
    textured_out: dict[str, int] = {}
    region_out: dict[str, str] = {}

    def result(state: MovementValue, reasons: Sequence[str] = ()) -> MovementCheckResult:
        return MovementCheckResult(
            status=MovementStatus(movement=state, session_calibration_id=session_calibration_id),
            shift_px_by_cam=shifts_out,
            matched_patches_by_cam=matched_out,
            textured_patches_by_cam=textured_out,
            reasons=tuple(reasons),
            region_by_cam=region_out,
        )

    mismatch = _mismatch_reasons(
        reference_images, current_images, reference_rotations, current_rotations, reference_sizes
    )
    if mismatch:
        return result("not_known", mismatch)

    notes: list[str] = []
    saw_known_stationary = False
    for cam in CAMERAS:
        ref = reference_images.get(cam)
        cur = current_images.get(cam)
        if ref is None or cur is None:
            continue
        size = _image_size(ref)
        region: np.ndarray | None = None
        if size is not None and camera_calibration is not None and session_calibration is not None:
            region = background_mask(camera_calibration, session_calibration, cam, size)
            if region is None:
                # The calibration is for another image size: no geometry, no comparison.
                notes.append(f"calibration_size_mismatch_{cam}")
                continue
            region_out[cam] = "geometry"
        else:
            region_out[cam] = "fixed"
        tex, matched, shift = _single_camera_shift(ref, cur, region)
        textured_out[cam] = tex
        matched_out[cam] = matched
        if shift is not None:
            shifts_out[cam] = shift

        if tex < min_textured_patches:
            continue
        if matched >= min_matched_patches and shift is not None:
            dist = math.hypot(shift[0], shift[1])
            if dist >= move_threshold_px:
                return result("moved", notes)
            saw_known_stationary = True

    return result("not_moved" if saw_known_stationary else "not_known", notes)


def evaluate_record_movement(
    reference_images: Mapping[str, np.ndarray],
    frames_by_cam: Mapping[str, Sequence[np.ndarray]],
    *,
    session_calibration_id: str | None = None,
    **kwargs: Any,
) -> MovementCheckResult:
    """Run ``check_movement`` using the first valid frame of each camera in a shot record.
    ``kwargs``: the optional arguments of ``check_movement``."""
    cur: dict[str, np.ndarray] = {}
    for cam in CAMERAS:
        frs = frames_by_cam.get(cam) or ()
        if frs:
            cur[cam] = frs[0]
    return check_movement(
        reference_images, cur, session_calibration_id=session_calibration_id, **kwargs
    )
