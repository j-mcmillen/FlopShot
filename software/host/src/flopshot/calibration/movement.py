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


@dataclass(frozen=True, slots=True)
class _PatchShift:
    """The shift of one matched patch: ``dx`` / ``dy`` None when the peak of the correlation is
    not unique along that axis (or the patch has no structure along it)."""

    dx: float | None
    dy: float | None


@dataclass(frozen=True, slots=True)
class _CameraPatches:
    textured: int
    #: The number of positions of a complete patch in the region (before the texture test).
    in_region: int
    patches: tuple[_PatchShift, ...]


def _camera_patches(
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
) -> _CameraPatches:
    """The shift of each textured background patch (bright foreground objects and the floor
    near the unit are not used). ``region``: the background pixels (bool, the shape of the
    image); None: the upper ``FALLBACK_BACKGROUND_FRACTION`` of the image."""
    empty = _CameraPatches(0, 0, ())
    if ref_u8.ndim != 2 or cur_u8.ndim != 2 or ref_u8.shape != cur_u8.shape or ref_u8.size == 0:
        return empty
    h, w = ref_u8.shape
    if region is None:
        region = _fixed_mask((w, h))
    if region.shape != ref_u8.shape:
        return empty
    if h < patch_size + 24 or w < patch_size + 2 * search_pad:
        return empty

    # High-pass filtering removes stationary strobe vignetting gradients while keeping
    # subtle walls, corners, furniture, and room textures.
    ref_f = ref_u8.astype(np.float32)
    cur_f = cur_u8.astype(np.float32)
    hp_ref = ref_f - cv2.GaussianBlur(ref_f, (0, 0), 7.0)
    hp_cur = cur_f - cv2.GaussianBlur(cur_f, (0, 0), 7.0)

    fg = ((ref_u8 >= foreground_thr) | (cur_u8 >= foreground_thr)).astype(np.uint8)
    valid = ((1 - cv2.dilate(fg, np.ones((45, 45), np.uint8))) > 0) & region

    textured = 0
    in_region = 0
    out: list[_PatchShift] = []
    for y in range(24, h - patch_size - 24 + 1, step):
        y_lo = max(0, y - search_pad)
        y_hi = min(h, y + patch_size + search_pad)
        pad_top = y - y_lo
        for x in range(search_pad, w - patch_size - search_pad, step):
            if not valid[y : y + patch_size, x : x + patch_size].all():
                continue
            in_region += 1
            tpl = hp_ref[y : y + patch_size, x : x + patch_size]
            if float(np.std(tpl)) < min_patch_std:
                continue
            gx = float(np.mean(np.abs(np.diff(tpl, axis=1))))
            gy = float(np.mean(np.abs(np.diff(tpl, axis=0))))
            if max(gx, gy) < min_edge_grad:
                continue
            textured += 1
            search = hp_cur[y_lo:y_hi, x - search_pad : x + patch_size + search_pad]
            res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if max_val < min_corr:
                continue
            # A shift is used only along an axis on which the peak is unique: a patch with one
            # straight edge (the top of a wall) matches equally well at any place along the
            # edge, and noise then chooses the place.
            dx = dy = None
            if gx >= min_edge_grad and _peak_unique(res[max_loc[1], :], max_loc[0], max_val):
                dx = float(max_loc[0] - search_pad)
            if gy >= min_edge_grad and _peak_unique(res[:, max_loc[0]], max_loc[1], max_val):
                dy = float(max_loc[1] - pad_top)
            out.append(_PatchShift(dx, dy))
    return _CameraPatches(textured, in_region, tuple(out))


def _single_camera_shift(
    ref_u8: np.ndarray,
    cur_u8: np.ndarray,
    region: np.ndarray | None = None,
    **kwargs: Any,
) -> tuple[int, int, tuple[float, float] | None]:
    """``(textured, matched, (dx, dy))``: the median shift of the patches (0 for an axis with
    fewer than 2 unique values; None without a unique value). For diagnostics: the decision
    uses ``_camera_decision``."""
    cp = _camera_patches(ref_u8, cur_u8, region, **kwargs)
    dxs = [p.dx for p in cp.patches if p.dx is not None]
    dys = [p.dy for p in cp.patches if p.dy is not None]
    if not dxs and not dys:
        return cp.textured, 0, None
    dx = float(np.median(dxs)) if len(dxs) >= 2 else 0.0
    dy = float(np.median(dys)) if len(dys) >= 2 else 0.0
    return cp.textured, len(cp.patches), (dx, dy)


#: The decision of one camera (vision-design.md section 6.8).
#: An axis needs this number of patches with a unique shift along it.
MIN_AXIS_PATCHES = 2
#: A patch agrees with a shift if each of its known components is within this distance (px).
AGREE_PX = 2.0
#: "moved" needs this fraction of the informative patches in agreement with the median shift,
#: and at most ``ZERO_SUPPORT_MAX`` of them in agreement with no shift.
MOVE_SUPPORT_MIN = 0.6
ZERO_SUPPORT_MAX = 0.2


@dataclass(frozen=True, slots=True)
class _CameraDecision:
    state: MovementValue
    shift: tuple[float, float] | None
    reason: str | None


def _camera_decision(
    cam: str,
    cp: _CameraPatches,
    *,
    move_threshold_px: float,
    min_textured_patches: int,
    min_matched_patches: int,
) -> _CameraDecision:
    if cp.in_region == 0:
        return _CameraDecision("not_known", None, f"no_background_region_{cam}")
    if cp.textured < min_textured_patches:
        return _CameraDecision("not_known", None, f"no_texture_{cam}")
    if len(cp.patches) < min_matched_patches:
        return _CameraDecision("not_known", None, f"few_matched_patches_{cam}")
    dxs = [p.dx for p in cp.patches if p.dx is not None]
    dys = [p.dy for p in cp.patches if p.dy is not None]
    known_x = len(dxs) >= MIN_AXIS_PATCHES
    known_y = len(dys) >= MIN_AXIS_PATCHES
    mx = float(np.median(dxs)) if known_x else 0.0
    my = float(np.median(dys)) if known_y else 0.0
    shift = (mx, my)
    if math.hypot(mx, my) >= move_threshold_px:
        # A movement of the unit shifts all the background the same way. A patch is
        # informative if its known components tell the median shift from no shift.
        agree_move = agree_zero = other = 0
        for p in cp.patches:
            comps = [
                (v, m)
                for v, m, k in ((p.dx, mx, known_x), (p.dy, my, known_y))
                if v is not None and k
            ]
            if not comps or all(abs(m) < 2.0 * AGREE_PX for _v, m in comps):
                continue
            if all(abs(v - m) <= AGREE_PX for v, m in comps):
                agree_move += 1
            elif all(abs(v) <= AGREE_PX for v, _m in comps):
                agree_zero += 1
            else:
                other += 1
        n = agree_move + agree_zero + other
        if (
            agree_move >= min_matched_patches
            and agree_move >= MOVE_SUPPORT_MIN * n
            and agree_zero <= ZERO_SUPPORT_MAX * n
        ):
            return _CameraDecision("moved", shift, None)
        return _CameraDecision("not_known", shift, f"inconsistent_shift_{cam}")
    if not (known_x and known_y):
        axes = "".join(a for a, k in (("x", known_x), ("y", known_y)) if not k)
        return _CameraDecision("not_known", shift, f"no_unique_shift_{axes}_{cam}")
    return _CameraDecision("not_moved", shift, None)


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

    Returns ``"moved"`` when a camera sees a consistent background shift ``>= 4.0 px`` (a
    0.5 deg turn or tilt gives about 12 px) and no camera clearly sees no shift,
    ``"not_moved"`` when the textured background confirms the alignment along both axes, else
    ``"not_known"`` with the reasons (vision-design.md section 6.8: the decision of one camera,
    the agreement of the patches and of the two cameras).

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
    states: dict[str, MovementValue] = {}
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
        cp = _camera_patches(ref, cur, region)
        textured_out[cam] = cp.textured
        matched_out[cam] = len(cp.patches)
        dec = _camera_decision(
            cam,
            cp,
            move_threshold_px=move_threshold_px,
            min_textured_patches=min_textured_patches,
            min_matched_patches=min_matched_patches,
        )
        if dec.shift is not None:
            shifts_out[cam] = dec.shift
        if dec.reason:
            notes.append(dec.reason)
        states[cam] = dec.state

    moved = [c for c, s in states.items() if s == "moved"]
    still = [c for c, s in states.items() if s == "not_moved"]
    # A movement of the unit moves both cameras. A camera that sees clearly no shift (less than
    # half of the threshold) contradicts a camera that sees a movement. A shift between half the
    # threshold and the threshold does not contradict (a small turn near the threshold).
    clearly_still = [
        c for c in still if math.hypot(*shifts_out.get(c, (0.0, 0.0))) < 0.5 * move_threshold_px
    ]
    if moved and clearly_still:
        return result("not_known", [*notes, "cameras_disagree"])
    if moved:
        return result("moved", notes)
    return result("not_moved" if still else "not_known", notes)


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
