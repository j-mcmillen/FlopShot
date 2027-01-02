"""The calculation of the camera calibration (task V3-T1, issue #75; software/docs/calibration.md
sections 4, 6 and 7).

Input: the detections of the board in the pictures (``Detection``, ``flopshot.calibration.
detect``), as ``Picture`` items: one name and the detection of camera A, of camera B, or of the
two cameras when they took the picture at the same time (a pair). Output: a
``CalibrationResult`` (``flopshot.calibration.result``).

Steps:

0. **Order and copies.** The pictures are sorted by name: the order of the input does not
   change the result or its identifier. A picture that shows the same view as an earlier
   picture (in name order) in each camera is a copy (the rule of ``guidance.check_picture``):
   the calculation does not use it, and a warning names it. Copies would make the jackknife
   uncertainty too small.
1. **First values.** ``cv2.calibrateCamera`` with all the accepted pictures of each camera (also
   the pictures that only this camera has) and a flat board.
2. **The common solution** (``flopshot.calibration.bundle``, issue #679): the two lenses, the
   position of camera B, the poses and the shape of the board in one least-squares calculation,
   with a small weight for single wrong corners. The corners have the positions of the board
   numbers (``BoardSpec.corner_points_m``): the scale comes only from them. The distortion model is
   a setting (``DISTORTION_MODELS``): the 5 coefficients k1, k2, p1, p2, k3 of vision-design.md
   section 6.5 (default), or the same with k3 = 0. The shape is a setting too (``BOARD_SHAPES``).
   Without pairs (or with an error in the common solution) the lenses come from a solution
   without the position of camera B. The result has ``R_unit_cam_b`` and ``t_unit_cam_b``
   (vision-frames.md section 5.2). Then the wrong corners are marked (``_wrong_corners``): the
   errors of the result do not contain them, and ``capture["wrong_corners"]`` counts them.
3. **Quality numbers.** Reprojection errors (each camera, each picture), the epipolar error of
   the pairs, the coverage of the image by corners (a grid), the distance and the tilt of the
   board in each picture, the standard deviations of the solver, and a jackknife over the
   pictures for the position of camera B and for the effect on the shot values
   (``flopshot.calibration.budget``).
4. **Status.** ``"refused"`` if a refusal rule applies, ``"warning"`` if only warnings apply,
   else ``"ok"``. Each reason tells the problem in plain words (and the picture, for an
   outlier). The limits are in ``CalibrationSettings`` (first values; software/docs/
   calibration.md section 6 gives their sources). An error of OpenCV in a step is a refusal
   (``failed``) that names the step, not an exception.

No random numbers and no clock time in the calculation: the same detections give the same
result (the caller gives ``created_utc``).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import cv2
import numpy as np

from flopshot.blasthreads import one_blas_thread
from flopshot.calibration.board import BoardSpec
from flopshot.calibration.budget import ShotEffect, StereoModel, effects
from flopshot.calibration.bundle import (
    BoardShape,
    Solution,
    View,
    epipolar_matrix,
    shape_basis,
    solve_bundle,
)
from flopshot.calibration.detect import DEFAULT_DETECT, Detection, DetectSettings, detect_board
from flopshot.calibration.devices import names_text
from flopshot.calibration.reach import corner_cells, required_cells
from flopshot.calibration.result import (
    CAMERAS,
    CalibrationResult,
    LensResult,
    Optics,
    PictureQuality,
    Reason,
    StereoResult,
)
from flopshot.cameras.identity import CameraIdentity
from flopshot.rotation import angle_deg

#: The distortion models: the name and the flags of OpenCV. The analysis takes 5 coefficients
#: (vision-design.md section 6.5); both models give 5 values.
DISTORTION_MODELS: dict[str, int] = {
    # k1, k2, p1, p2, k3: the model of the vision design (default).
    "radial3": 0,
    # k1, k2, p1, p2 and k3 = 0: for pictures that do not cover the corners of the image.
    "radial2": cv2.CALIB_FIX_K3,
}
DEFAULT_DISTORTION_MODEL = "radial3"

#: The board shape models (``flopshot.calibration.bundle``): "corners" estimates a smooth bend and
#: the place of each corner in the plane of the board, "quadratic" the bend only, "flat" takes the
#: board numbers as they are (z = 0).
BOARD_SHAPES: tuple[str, ...] = ("corners", "quadratic", "flat")
DEFAULT_BOARD_SHAPE = "corners"
#: The expected distance between the cameras (m) of a unit with the camera bar of 250 mm.
DEFAULT_BASELINE_M = 0.25
#: The permitted height of the cameras above the mat (m): the range of the app.
CAMERA_HEIGHT_M = (0.040, 0.500)


@dataclass(frozen=True, slots=True)
class CalibrationSettings:
    """The limits and options of the calculation (first values; software/docs/calibration.md
    section 6 gives the source of each value)."""

    distortion_model: str = DEFAULT_DISTORTION_MODEL
    #: Pictures with an accepted detection for each camera, and pairs for camera B.
    min_views: int = 12
    min_pairs: int = 8
    #: Corners that both pictures of a pair must have in common.
    min_pair_corners: int = 8
    #: The coverage grid (columns, rows) and the part of its cells that must have corners.
    grid: tuple[int, int] = (8, 5)
    min_coverage: float = 0.7
    #: The height of the cameras above the mat (m), or None (not known). The coverage rule asks
    #: only for the cells that a board on the mat can reach (``reach.required_cells``).
    camera_height_m: float | None = None
    #: Tilt of the board: a picture with this tilt or more counts as tilted; the number of
    #: tilted pictures that each camera needs; the tilt that each axis needs at least once.
    tilt_deg: float = 20.0
    min_tilted_views: int = 3
    min_axis_tilt_deg: float = 15.0
    #: The board distances must cover this range (m) for each camera; else a warning.
    #: 0.25 m: a plan with all the boards at 0.6 m from the camera that they face gives 0.18 m
    #: (the other camera sees them nearer or farther); the plan of section 4.1 gives 0.4 m.
    min_distance_range_m: float = 0.25
    #: Reprojection error of each camera (px): warning above the first, refusal above the second.
    rms_warning_px: float = 0.3
    rms_limit_px: float = 0.5
    #: Epipolar error of the pairs (px): the same rule.
    epipolar_warning_px: float = 0.3
    epipolar_limit_px: float = 0.5
    #: A picture is an outlier when its RMS error is more than this factor times the median of
    #: the pictures and more than ``outlier_min_px``.
    outlier_factor: float = 3.0
    outlier_min_px: float = 0.3
    #: A corner is wrong when its error is more than the first value (px) and more than the second
    #: value times the standard deviation that the median of all the errors gives.
    wrong_corner_px: float = 0.8
    wrong_corner_factor: float = 4.0
    #: A picture with more than this part of wrong corners is an outlier. The same part over all
    #: the pictures of a camera: warning above the second value, refusal above the third.
    wrong_part_picture: float = 1.0 / 3.0
    wrong_part_warning: float = 0.05
    wrong_part_limit: float = 0.15
    #: The lens model does not fit when the RMS at the edge is more than this factor times the
    #: RMS at the centre and more than ``rms_warning_px``: a warning.
    edge_factor: float = 2.0
    #: The mechanical baseline (m): the expected distance between the cameras of the unit
    #: (vision-design.md section 9.11: 0.25 m; the user can change it, issue #658), or None. A
    #: relative difference of more than the first value gives a warning, of more than the second a
    #: refusal (a wrong square size of the board). The refusal limit is the tolerance of the
    #: mechanical baseline (software/docs/calibration.md section 6.3): a smaller scale error is not
    #: found here, the scale check of the fixture must find it.
    mechanical_baseline_m: float | None = DEFAULT_BASELINE_M
    baseline_warning: float = 0.01
    baseline_limit: float = 0.02
    #: The board shape model (``BOARD_SHAPES``).
    board_shape: str = DEFAULT_BOARD_SHAPE
    #: The limits of the bend of the board. The number is the change of the shot values that
    #: the bend gives (the calibration with a flat board against the corrected calibration),
    #: as a part of the budget (``budget_speed_pct`` and the angles; the largest of the three).
    #: Above the first value a warning, above the second a refusal: the correction models a
    #: smooth bend only.
    bend_warning: float = 0.5
    bend_limit: float = 5.0
    #: A warning when one corner of the board is more than the first value (mm) from its place in
    #: the plane of the board, the RMS of the other corners is more than the second value (mm), or
    #: the board is more than the third value (mm) out of a plane. The result is corrected.
    print_max_mm: float = 0.3
    print_rms_mm: float = 0.15
    flat_max_mm: float = 0.5
    #: The difference between the scale of the board along its rows and along its columns (percent,
    #: ``_scale_direction``): a warning above the first value, a refusal above the second. The
    #: picture shows the difference, but not which of the two is wrong: the speed error is up to
    #: approximately 0.8 times the difference, thus 0.32 % at the second value.
    direction_warning_pct: float = 0.15
    direction_limit_pct: float = 0.4
    #: A picture is a copy of an earlier picture when the median distance of the common corners is
    #: less than this (px): ``guidance.same_pose``, the value of ``GuidanceSettings.duplicate_px``.
    duplicate_px: float = 25.0
    #: The jackknife over the pictures (groups), and the limits of the shot-value effect of the
    #: uncertainty (2 standard deviations). ``budget_...``: the target; above it a warning.
    #: ``limit_...``: above it a refusal (owner decision, issue #679).
    jackknife_groups: int = 10
    budget_speed_pct: float = 0.1
    budget_vla_deg: float = 0.1
    budget_hla_deg: float = 0.1
    limit_speed_pct: float = 0.3
    limit_vla_deg: float = 0.3
    limit_hla_deg: float = 0.3

    def __post_init__(self) -> None:
        if self.distortion_model not in DISTORTION_MODELS:
            raise ValueError(
                f"distortion model must be one of {', '.join(DISTORTION_MODELS)}, "
                f"not {self.distortion_model!r}"
            )
        if self.board_shape not in BOARD_SHAPES:
            raise ValueError(
                f"board shape must be one of {', '.join(BOARD_SHAPES)}, not {self.board_shape!r}"
            )
        height = self.camera_height_m
        if height is not None and not CAMERA_HEIGHT_M[0] <= height <= CAMERA_HEIGHT_M[1]:
            raise ValueError(
                "the height of the cameras above the mat (camera_height_m) must be "
                f"{CAMERA_HEIGHT_M[0] * 1000:.0f} mm to {CAMERA_HEIGHT_M[1] * 1000:.0f} mm, "
                f"not {height * 1000:g} mm"
            )

    def json(self) -> dict[str, Any]:
        out = asdict(self)
        out["grid"] = list(self.grid)
        return out


DEFAULT_SETTINGS = CalibrationSettings()


@dataclass(frozen=True, slots=True, eq=False)
class Picture:
    """One picture: a name and the detection of each camera that took it (a pair has two)."""

    name: str
    detections: dict[str, Detection] = field(default_factory=dict)

    @property
    def is_pair(self) -> bool:
        return all(c in self.detections for c in CAMERAS)


# ---------------------------------------------------------------------------- helpers


_CRITERIA = (cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 200, 1e-12)
_SIGMA_NAMES = ("fx_px", "fy_px", "cx_px", "cy_px", "k1", "k2", "p1", "p2", "k3")


@dataclass(slots=True)
class _Lens:
    k: np.ndarray
    dist: np.ndarray
    rvecs: list[np.ndarray]
    tvecs: list[np.ndarray]
    sigma: np.ndarray

    def values(self) -> np.ndarray:
        k = self.k
        return np.concatenate([[k[0, 0], k[1, 1], k[0, 2], k[1, 2]], self.dist])


def _calibrate_lens(
    pts: np.ndarray, dets: Sequence[Detection], size: tuple[int, int], model: str
) -> _Lens:
    """The first values of a lens (module text, step 1)."""
    objs = [pts[d.ids].astype(np.float32) for d in dets]
    imgs = [d.corners_px.astype(np.float32) for d in dets]
    _rms, k, dist, rvecs, tvecs = cv2.calibrateCamera(
        objs, imgs, size, None, None, flags=DISTORTION_MODELS[model], criteria=_CRITERIA
    )
    dist = np.asarray(dist, dtype=np.float64).reshape(-1)[:5]
    return _Lens(
        np.asarray(k, dtype=np.float64),
        np.concatenate([dist, np.zeros(5 - dist.size)]),
        [np.asarray(r, dtype=np.float64).reshape(3) for r in rvecs],
        [np.asarray(t, dtype=np.float64).reshape(3) for t in tvecs],
        np.full(9, math.nan),
    )


def _solved_lens(sol: Solution, views: Sequence[View], cam: str) -> _Lens:
    """The lens of a camera in the common solution, with the poses of its views."""
    v = sol.lenses[cam]
    k = np.array([[v[0], 0.0, v[2]], [0.0, v[1], v[3]], [0.0, 0.0, 1.0]])
    poses = [p for p, view in zip(sol.poses, views, strict=True) if view.camera == cam]
    return _Lens(
        k,
        v[4:].copy(),
        [cv2.Rodrigues(r)[0].reshape(3) for r, _ in poses],
        [t for _, t in poses],
        sol.sigma[cam],
    )


def _joint(
    board: BoardSpec,
    views: Sequence[View],
    first: Mapping[str, _Lens],
    s: CalibrationSettings,
    shape_model: str,
    joined: bool,
    start: Solution | None = None,
) -> Solution:
    """The common solution (module text, step 2). ``start``: see ``solve_bundle``; the jackknife
    uses it, with a tolerance that changes its sigma by less than 1 %."""
    return solve_bundle(
        board,
        views,
        {c: lens.values() for c, lens in first.items()},
        joined=joined,
        fixed_k3=bool(DISTORTION_MODELS[s.distortion_model] & cv2.CALIB_FIX_K3),
        shape_model=shape_model,
        start=start,
        tolerance=1e-10 if start is None else 1e-6,
    )


def _wrong_corners(errors: Sequence[np.ndarray], s: CalibrationSettings) -> list[np.ndarray]:
    """For each view: True for the wrong corners. The median of the errors of all the corners
    gives the usual error: when most of the corners have a large error (pairs that were not taken
    at the same time), the limit is large too, and the errors stay in the quality numbers."""
    size = [np.linalg.norm(e, axis=1) for e in errors]
    # The median length of a 2D error is 1.177 times the standard deviation in x and in y.
    usual = float(np.median(np.concatenate(size))) / 1.177
    limit = max(s.wrong_corner_px, s.wrong_corner_factor * usual)
    return [e > limit for e in size]


def _bend(spec: BoardSpec, coef: np.ndarray, cov: np.ndarray | None) -> dict[str, float]:
    """The bend numbers of a shape: ``bend_mm``, the height range of the corners over their
    best plane (and its standard deviation ``bend_sigma_mm``); ``sag_x_mm`` and ``sag_y_mm``,
    the centre line of the squares relative to the two edges (x = 0 and x = w; y = 0 and
    y = h; positive: away from the cameras); ``twist_mm``, the coefficient of ``u v``."""
    basis = shape_basis(spec)
    pts = spec.corner_points_m()
    a = np.column_stack([np.ones(pts.shape[0]), pts[:, 0], pts[:, 1]])
    # The basis without its best plane: the bend that a pose cannot give.
    flat_basis = basis - a @ np.linalg.lstsq(a, basis, rcond=None)[0]
    z = flat_basis @ coef
    hi, lo = int(np.argmax(z)), int(np.argmin(z))
    sigma = math.nan
    if cov is not None:
        g = flat_basis[hi] - flat_basis[lo]
        sigma = 1000.0 * math.sqrt(max(0.0, float(g @ cov @ g)))
    return {
        "bend_mm": 1000.0 * float(z[hi] - z[lo]),
        "bend_sigma_mm": sigma,
        "sag_x_mm": -1000.0 * float(coef[0]),
        "sag_y_mm": -1000.0 * float(coef[1]),
        "twist_mm": 1000.0 * float(coef[2]),
    }


def _print_numbers(spec: BoardSpec, shape: BoardShape) -> dict[str, Any]:
    """The places of the corners in the plane of the board against the board numbers:
    ``print_rms_mm`` (RMS of the corners without a fault), ``print_max_mm`` and its corner
    (``print_max_row``, ``print_max_col``, from 1 at the top left of the board), and
    ``corner_offsets_mm``: x, y and z of each corner, in the order of the identifiers."""
    length = 1000.0 * np.linalg.norm(shape.offsets, axis=1)
    worst = int(np.argmax(length))
    good = length[shape.anchor]
    z = shape_basis(spec) @ shape.bend
    return {
        "print_rms_mm": float(np.sqrt(np.mean(good * good))),
        "print_max_mm": float(length[worst]),
        "print_max_row": worst // (spec.cols - 1) + 1,
        "print_max_col": worst % (spec.cols - 1) + 1,
        "corner_offsets_mm": [
            [round(1000.0 * float(v), 4) for v in (x, y, h)]
            for (x, y), h in zip(shape.offsets, z, strict=True)
        ],
    }


def _scale_direction(spec: BoardSpec, sol: Solution) -> float:
    """The scale of the board along its rows divided by the scale along its columns, minus 1
    (percent; negative: the squares are too short along the rows). NaN without the two lenses.

    The pixels of the cameras are square, thus fx and fy are equal. When the board is upright in the
    pictures, a large part of the difference goes into ``fx / fy`` of the two cameras; when it is
    turned by 90 degrees in some of them, all of it goes into the places of the corners. The sum of
    the two parts is almost the same in the two cases. The part of the lenses is the smaller of the
    two values, and 0 when they have different signs: the board is the same for the cameras."""
    if set(sol.lenses) != set(CAMERAS):
        return math.nan
    a, b = (float(sol.lenses[c][0] / sol.lenses[c][1]) - 1.0 for c in CAMERAS)
    lens = min(a, b, key=abs) if a * b > 0 else 0.0
    good = sol.shape.anchor
    pts, move = spec.corner_points_m()[good, :2], sol.shape.offsets[good]
    pts = pts - pts.mean(axis=0)
    along = (pts * move).sum(axis=0) / (pts * pts).sum(axis=0)
    return 100.0 * (lens + float(along[0] - along[1]))


def _pair_names(pairs: Sequence[Picture], min_common: int) -> list[str]:
    """The pairs with ``min_common`` common corners or more."""
    return [
        p.name
        for p in pairs
        if np.intersect1d(p.detections["a"].ids, p.detections["b"].ids).size >= min_common
    ]


def _epipolar(
    sol: Solution,
    views: Sequence[View],
    wrong: Sequence[np.ndarray],
    names: Iterable[str],
    lenses: Mapping[str, _Lens],
) -> tuple[float, float, int]:
    """RMS and largest distance (px) of the corners of the pairs ``names`` from their epipolar
    lines, in the undistorted pixel coordinates of each camera (the two directions), without the
    wrong corners; and the number of the common corners."""
    wanted = set(names)
    found: dict[str, dict[str, tuple[np.ndarray, np.ndarray]]] = {}
    for v, bad in zip(views, wrong, strict=True):
        if v.name in wanted:
            found.setdefault(v.name, {})[v.camera] = (v.ids[~bad], v.px[~bad])
    img: dict[str, list[np.ndarray]] = {"a": [], "b": []}
    for pair in found.values():
        _, ia, ib = np.intersect1d(pair["a"][0], pair["b"][0], return_indices=True)
        img["a"].append(pair["a"][1][ia])
        img["b"].append(pair["b"][1][ib])
    count = sum(len(x) for x in img["a"])
    if count == 0 or sol.r_ba is None or sol.t_ba is None:
        return math.nan, math.nan, 0
    crit = (cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 50, 1e-14)
    h = {}
    for cam, parts in img.items():
        lens = lenses[cam]
        u = cv2.undistortPoints(
            np.concatenate(parts).reshape(-1, 1, 2), lens.k, lens.dist, P=lens.k, criteria=crit
        ).reshape(-1, 2)
        h[cam] = np.column_stack([u, np.ones(count)])
    essential = epipolar_matrix(sol.r_ba, sol.t_ba)
    f = np.linalg.inv(lenses["b"].k).T @ essential @ np.linalg.inv(lenses["a"].k)
    lb = h["a"] @ f.T  # lines in B
    la = h["b"] @ f  # lines in A
    db = np.abs(np.einsum("ij,ij->i", h["b"], lb)) / np.hypot(lb[:, 0], lb[:, 1])
    da = np.abs(np.einsum("ij,ij->i", h["a"], la)) / np.hypot(la[:, 0], la[:, 1])
    d = np.concatenate([da, db])
    return float(np.sqrt(np.mean(d * d))), float(d.max()), count


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x * x))) if x.size else math.nan


def _pose_numbers(spec: BoardSpec, rvec: np.ndarray, tvec: np.ndarray) -> dict[str, float]:
    r = cv2.Rodrigues(rvec)[0]
    w, h = spec.size_m
    centre = r @ np.array([w / 2, h / 2, 0.0]) + tvec
    n = r[:, 2]
    if n[2] < 0:
        n = -n
    return {
        "distance_m": float(np.linalg.norm(centre)),
        "tilt_deg": math.degrees(math.acos(min(1.0, abs(float(n[2]))))),
        "tilt_x_deg": math.degrees(math.atan2(float(n[1]), float(n[2]))),
        "tilt_y_deg": math.degrees(math.atan2(float(n[0]), float(n[2]))),
    }


def coverage_grid(
    detections: Iterable[Detection], size: tuple[int, int], grid: tuple[int, int]
) -> np.ndarray:
    """Corners in each cell of a ``grid`` (columns, rows) over the image: shape (rows, cols)."""
    cols, rows = grid
    out = np.zeros((rows, cols), dtype=np.int64)
    w, h = size
    for d in detections:
        if d.count == 0:
            continue
        ix = np.clip(((d.corners_px[:, 0] + 0.5) * cols / w).astype(np.int64), 0, cols - 1)
        iy = np.clip(((d.corners_px[:, 1] + 0.5) * rows / h).astype(np.int64), 0, rows - 1)
        np.add.at(out, (iy, ix), 1)
    return out


_REGIONS = (
    ("top left", "top", "top right"),
    ("left", "centre", "right"),
    ("bottom left", "bottom", "bottom right"),
)


def empty_regions(cover: np.ndarray, required: np.ndarray | None = None) -> list[str]:
    """The names of the parts of the image (3 x 3 parts) that have an empty cell, the corner
    parts first. ``required`` (``reach.required_cells``): only these cells count."""
    rows, cols = cover.shape
    found: set[str] = set()
    for iy in range(rows):
        for ix in range(cols):
            if cover[iy, ix] == 0 and (required is None or required[iy, ix]):
                ry = min(2, iy * 3 // rows)
                rx = min(2, ix * 3 // cols)
                found.add(_REGIONS[ry][rx])
    order = ["top left", "top right", "bottom left", "bottom right"]
    order += ["top", "bottom", "left", "right", "centre"]
    return [r for r in order if r in found]


def _edge_mask(pts: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    """True for the points in the outer part of the image (more than 60 % of the half
    diagonal from the centre)."""
    w, h = size
    c = np.array([(w - 1) / 2, (h - 1) / 2])
    r = np.linalg.norm(pts - c, axis=1) / math.hypot(w / 2, h / 2)
    return r > 0.6


# ---------------------------------------------------------------------------- main


@one_blas_thread()
def calibrate(
    pictures: Sequence[Picture],
    board: BoardSpec,
    *,
    rotation: Mapping[str, int] | None = None,
    optics: Optics | None = None,
    settings: CalibrationSettings = DEFAULT_SETTINGS,
    created_utc: datetime | None = None,
    exclude: Iterable[str] = (),
    capture: Mapping[str, Any] | None = None,
    jackknife: bool = True,
    devices: Mapping[str, CameraIdentity | None] | None = None,
) -> CalibrationResult:
    """The camera calibration from the detections of the pictures (see the module text).

    ``rotation``: the rotation of the camera layer of each camera (0 or 180) at the pictures.
    ``exclude``: the names of pictures that the calculation must not use (an outlier that the
    user removed). ``jackknife`` False: no uncertainty of the position of camera B and of the
    shot values (faster; the status then has the warning ``no_uncertainty``).
    ``devices``: the identity of each camera at the pictures. A camera with None (or not there)
    gives the warning ``no_camera_identity``. ``devices`` None: the result has no field
    ``devices`` and no warning (for pictures that have no camera, for example synthetic data).

    The calculation uses one BLAS thread (``flopshot.blasthreads``): the matrices are small.
    """
    rotation = {c: int((rotation or {}).get(c, 0)) for c in CAMERAS}
    optics = optics or Optics()
    when = (created_utc or datetime.now(UTC)).astimezone(UTC)
    excluded = set(exclude)
    reasons: list[Reason] = []
    quality: dict[tuple[str, str], PictureQuality] = {}
    capture_out: dict[str, Any] = dict(capture or {})

    # Step 0: the pictures in the order of their names, each detection named by its picture.
    sizes: dict[str, tuple[int, int]] = {}
    names_seen: set[str] = set()
    ordered: list[Picture] = []
    for pic in sorted(pictures, key=lambda p: p.name):
        if pic.name in names_seen:
            raise ValueError(f"two pictures have the name {pic.name!r}")
        names_seen.add(pic.name)
        dets: dict[str, Detection] = {}
        for cam, det in sorted(pic.detections.items()):
            if cam not in CAMERAS:
                raise ValueError(f"camera must be 'a' or 'b', not {cam!r}")
            if det.name != pic.name:
                # The calculation names a detection by its picture.
                det = replace(det, name=pic.name)
            size = (det.width_px, det.height_px)
            if sizes.setdefault(cam, size) != size:
                raise ValueError(
                    f"camera {cam.upper()}: the pictures have different sizes "
                    f"({sizes[cam]} and {size})"
                )
            dets[cam] = det
        ordered.append(Picture(pic.name, dets))

    copies = _copies([p for p in ordered if p.name not in excluded], settings.duplicate_px)
    if copies:
        listed = ", ".join(f"{c} (= {o})" for c, o in list(copies.items())[:8])
        more = f" and {len(copies) - 8} more" if len(copies) > 8 else ""
        reasons.append(
            Reason(
                "warning",
                "copies",
                f"{len(copies)} pictures show the same pose of the board as an earlier picture "
                f"(copies): the calculation does not use them: {listed}{more}. A copy "
                "adds no information and makes the uncertainty look too small",
            )
        )
    dropped = excluded | set(copies)

    accepted: dict[str, list[Detection]] = {c: [] for c in CAMERAS}
    for pic in ordered:
        for cam, det in pic.detections.items():
            if pic.name in excluded:
                rejected: str | None = "excluded"
            elif pic.name in copies:
                rejected = "copy"
            else:
                rejected = det.reason
            quality[(pic.name, cam)] = PictureQuality(
                pic.name, cam, det.count, rejected, sharpness=det.sharpness
            )
            if rejected is None:
                accepted[cam].append(det)

    # Step 1: the lens of each camera and the shape of the board.
    for cam in CAMERAS:
        n = len(accepted[cam])
        if n < settings.min_views:
            extra = f" ({len(copies)} copies are not counted)" if copies else ""
            reasons.append(
                Reason(
                    "refuse",
                    "few_pictures",
                    f"camera {cam.upper()} has {n} usable pictures{extra}; it needs "
                    f"{settings.min_views} or more",
                    camera=cam,
                )
            )
    first: dict[str, _Lens] = {}
    for cam in CAMERAS:
        if len(accepted[cam]) >= 3:
            try:
                first[cam] = _calibrate_lens(
                    board.corner_points_m(), accepted[cam], sizes[cam], settings.distortion_model
                )
            except cv2.error as exc:
                reasons.append(_failed(f"the lens of camera {cam.upper()}", exc, cam))

    # Step 2: the common solution.
    views = [
        View(d.name, cam, d.ids, d.corners_px, r, t)
        for cam, lens in first.items()
        for d, r, t in zip(accepted[cam], lens.rvecs, lens.tvecs, strict=True)
    ]
    pair_names = _pair_names(
        [
            p
            for p in ordered
            if p.name not in dropped
            and p.is_pair
            and all(p.detections[c].accepted for c in CAMERAS)
        ],
        settings.min_pair_corners,
    )
    joined = len(first) == 2 and bool(pair_names)
    if len(first) == 2 and sizes["a"] != sizes["b"]:
        joined = False
        pair_names = []
        reasons.append(
            Reason(
                "refuse",
                "sizes",
                f"the pictures of camera A ({sizes['a'][0]} x {sizes['a'][1]} px) and "
                f"camera B ({sizes['b'][0]} x {sizes['b'][1]} px) have different sizes",
            )
        )
    sol: Solution | None = None
    if joined:
        try:
            sol = _joint(board, views, first, settings, settings.board_shape, True)
        except (cv2.error, np.linalg.LinAlgError) as exc:
            reasons.append(_failed("the position of camera B", exc))
            joined = False
    if sol is None and first:
        try:
            sol = _joint(board, views, first, settings, settings.board_shape, False)
        except (cv2.error, np.linalg.LinAlgError) as exc:
            reasons.append(_failed("the lenses and the shape of the board", exc))
    lenses = {} if sol is None else {c: _solved_lens(sol, views, c) for c in first}
    wrong = [] if sol is None else _wrong_corners(sol.errors, settings)

    lens_results: dict[str, LensResult] = {}
    for cam, lens in lenses.items():
        dets = accepted[cam]
        size = sizes[cam]
        all_res, inner, outer = [], [], []
        bad_part: dict[str, tuple[int, int]] = {}
        assert sol is not None
        mine = [i for i, v in enumerate(views) if v.camera == cam]
        for i, (det, k) in enumerate(zip(dets, mine, strict=True)):
            every = np.linalg.norm(sol.errors[k], axis=1)
            res = every[~wrong[k]]
            bad_part[det.name] = (int(np.count_nonzero(wrong[k])), det.count)
            all_res.append(res)
            edge = _edge_mask(det.corners_px[~wrong[k]], size)
            inner.append(res[~edge])
            outer.append(res[edge])
            if _mostly_wrong(bad_part[det.name], settings):
                res = every
            pose = _pose_numbers(board, lens.rvecs[i], lens.tvecs[i])
            q = quality[(det.name, cam)]
            quality[(det.name, cam)] = PictureQuality(
                q.name,
                cam,
                q.corners,
                None,
                _rms(res),
                pose["distance_m"],
                pose["tilt_deg"],
                pose["tilt_x_deg"],
                pose["tilt_y_deg"],
                q.sharpness,
            )
        res_all = np.concatenate(all_res)
        res_in = np.concatenate(inner)
        res_out = np.concatenate(outer)
        cover = coverage_grid(dets, size, settings.grid)
        required = required_cells(
            size,
            settings.grid,
            focal_px=float(lens.k[1, 1]),
            principal_row=float(lens.k[1, 2]),
            camera_height_m=settings.camera_height_m,
        )
        sigma = {
            name: float(lens.sigma[i]) if i < lens.sigma.size else math.nan
            for i, name in enumerate(_SIGMA_NAMES)
        }
        lens_results[cam] = LensResult(
            camera=cam,
            fx_px=float(lens.k[0, 0]),
            fy_px=float(lens.k[1, 1]),
            cx_px=float(lens.k[0, 2]),
            cy_px=float(lens.k[1, 2]),
            dist=tuple(float(v) for v in lens.dist[:5]),  # type: ignore[arg-type]
            width_px=size[0],
            height_px=size[1],
            rms_px=_rms(res_all),
            max_px=float(res_all.max()),
            rms_inner_px=_rms(res_in),
            rms_outer_px=_rms(res_out),
            sigma=sigma,
            views=len(dets),
            corners=int(res_all.size),
            coverage=tuple(tuple(int(v) for v in row) for row in cover),
            coverage_fraction=float(np.count_nonzero((cover > 0) & required))
            / max(1, int(np.count_nonzero(required))),
        )
        reasons.extend(_lens_reasons(cam, lens_results[cam], cover, required, settings))
        reasons.extend(_pose_reasons(cam, [quality[(d.name, cam)] for d in dets], settings))
        reasons.extend(
            _outlier_reasons(cam, [quality[(d.name, cam)] for d in dets], bad_part, settings)
        )
        reasons.extend(_wrong_corner_reasons(cam, bad_part, settings))
    if wrong:
        listed_wrong: dict[str, dict[str, int]] = {}
        for v, bad in zip(views, wrong, strict=True):
            if bad.any():
                listed_wrong.setdefault(v.name, {})[v.camera] = int(np.count_nonzero(bad))
        capture_out["wrong_corners"] = {
            "count": int(sum(np.count_nonzero(bad) for bad in wrong)),
            "corners": int(sum(bad.size for bad in wrong)),
            "pictures": listed_wrong,
        }

    # Camera B.
    stereo: StereoResult | None = None
    n_pairs = len(pair_names) if joined else 0
    if n_pairs < settings.min_pairs:
        reasons.append(
            Reason(
                "refuse",
                "few_pairs",
                f"{n_pairs} pictures show the board in both cameras at the same time (with "
                f"{settings.min_pair_corners} common corners or more); the position of camera B "
                f"needs {settings.min_pairs} or more: both cameras must see the board",
            )
        )
    if joined and sol is not None and sol.r_ba is not None and sol.t_ba is not None:
        epi_rms, epi_max, n_common = _epipolar(sol, views, wrong, pair_names, lenses)
        in_pairs = set(pair_names)
        errors = [
            np.linalg.norm(e[~bad], axis=1)
            for e, bad, v in zip(sol.errors, wrong, views, strict=True)
            if v.name in in_pairs
        ]
        stereo = StereoResult(
            sol.r_ba.T,
            -sol.r_ba.T @ sol.t_ba,
            _rms(np.concatenate(errors)),
            epi_rms,
            epi_max,
            n_pairs,
            n_common,
        )
        alone = None
        if epi_rms > settings.epipolar_warning_px:
            # Is the error also there when each camera has its own poses of the board?
            try:
                apart = _joint(board, views, first, settings, settings.board_shape, False)
                alone = _median_error(apart) / _median_error(sol)
            except (cv2.error, np.linalg.LinAlgError):
                alone = None
        reasons.extend(_stereo_reasons(stereo, settings, alone))
        reasons.extend(_orientation_reasons(stereo))

    # The shape of the board: its numbers, and its effect on the shot values (the calibration
    # with a flat board against the corrected calibration).
    direction = math.nan if sol is None else _scale_direction(board, sol)
    direction_reasons = _direction_reasons(direction, settings)
    reasons.extend(direction_reasons)
    if settings.board_shape != "flat" and sol is not None:
        shape: dict[str, Any] = dict(_bend(board, sol.shape.bend, sol.bend_cov))
        if math.isfinite(direction):
            shape["direction_pct"] = direction
        places: float | None = None
        if settings.board_shape == "corners":
            shape.update(_print_numbers(board, sol.shape))
        if stereo is not None:
            try:
                flat = _joint(board, views, first, settings, "flat", True)
            except (cv2.error, np.linalg.LinAlgError):
                flat = None
            if flat is not None:
                effect = effects(_solution_model(sol), _solution_model(flat))
                shape.update(
                    {
                        "effect_speed_pct": effect.speed_pct,
                        "effect_vla_deg": effect.vla_deg,
                        "effect_hla_deg": effect.hla_deg,
                    }
                )
                if (
                    settings.board_shape == "corners"
                    and _times_budget(effect, settings) > settings.bend_warning
                ):
                    places = _places_part(board, views, first, settings, sol, flat)
        capture_out["board_shape"] = shape
        corrected = not direction_reasons
        reasons.extend(_bend_reasons(shape, settings, places, corrected))
        reasons.extend(_print_reasons(shape, settings, corrected))

    # Step 3: the uncertainty (jackknife) and the effect on the shot values.
    budget_sigma: dict[str, float] | None = None
    if stereo is not None and sol is not None and jackknife and n_pairs >= 2:
        whole = sol
        now = [
            replace(v, rvec=cv2.Rodrigues(r)[0].reshape(3), tvec=t)
            for v, (r, t) in zip(views, sol.poses, strict=True)
        ]

        def without(group: set[str]) -> StereoModel | None:
            rest = [v for v in now if v.name not in group]
            counts = [sum(v.camera == c for v in rest) for c in CAMERAS]
            if min(counts) < 3 or not set(pair_names) - group:
                return None
            return _solution_model(
                _joint(board, rest, first, settings, settings.board_shape, True, whole)
            )

        names = sorted({v.name for v in views})
        sigma, budget_sigma = _jackknife(
            names, settings.jackknife_groups, _solution_model(sol), without
        )
        stereo = StereoResult(
            stereo.R_unit_cam_b,
            stereo.t_unit_cam_b,
            stereo.rms_px,
            stereo.epipolar_rms_px,
            stereo.epipolar_max_px,
            stereo.pairs,
            stereo.corners,
            sigma,
        )
        high = stereo.epipolar_rms_px > settings.epipolar_warning_px or any(
            lr.rms_px > settings.rms_warning_px for lr in lens_results.values()
        )
        reasons.extend(_budget_reasons(budget_sigma, settings, high))
    elif stereo is not None:
        reasons.append(
            Reason(
                "warning",
                "no_uncertainty",
                "the uncertainty of the calibration was not calculated",
            )
        )

    baseline_check = None
    if stereo is not None and settings.mechanical_baseline_m:
        mech = float(settings.mechanical_baseline_m)
        rel = stereo.baseline_m / mech - 1.0
        baseline_check = {
            "mechanical_m": mech,
            "calibrated_m": stereo.baseline_m,
            "difference_mm": 1000.0 * (stereo.baseline_m - mech),
            "relative": rel,
        }
        text = (
            f"the distance between the cameras is {stereo.baseline_m * 1000:.1f} mm, the "
            f"expected value is {mech * 1000:.1f} mm ({rel * 100:+.1f} %)"
        )
        if abs(rel) > settings.baseline_limit:
            reasons.append(
                Reason(
                    "refuse",
                    "baseline",
                    text + f": more than the tolerance of the camera bar "
                    f"({settings.baseline_limit * 100:g} %). The square size of the board or "
                    "the expected camera spacing is wrong. Measure the printed board first",
                )
            )
        elif abs(rel) > settings.baseline_warning:
            reasons.append(
                Reason(
                    "warning",
                    "baseline",
                    text + ": measure the square size of the printed board and the camera bar. "
                    "A scale error goes fully into the ball speed",
                )
            )

    if optics.state != "final":
        reasons.append(
            Reason(
                "warning",
                "provisional_optics",
                "the optics are provisional (no infrared filters or the focus is not locked): "
                "do the calibration again with the final optics",
            )
        )

    unknown = [c for c in CAMERAS if devices is not None and devices.get(c) is None]
    if unknown:
        reasons.append(
            Reason(
                "warning",
                "no_camera_identity",
                f"the pictures have no identity of {names_text(unknown)}: the app cannot check "
                "later that camera A and camera B did not change places. Take the pictures with "
                "flopshot-calibrate capture",
                camera=unknown[0] if len(unknown) == 1 else None,
            )
        )

    status = "ok"
    if any(r.level == "refuse" for r in reasons):
        status = "refused"
    elif reasons:
        status = "warning"
    pics = tuple(quality[k] for k in sorted(quality, key=lambda k: (k[0], k[1])))
    result = CalibrationResult(
        status=status,  # type: ignore[arg-type]
        reasons=tuple(reasons),
        board=board,
        distortion_model=settings.distortion_model,
        optics=optics,
        rotation=rotation,
        cameras=lens_results,
        stereo=stereo,
        pictures=pics,
        budget_sigma=budget_sigma,
        baseline_check=baseline_check,
        settings=settings.json(),
        created_utc=when.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        capture=capture_out,
        devices=None if devices is None else {c: devices.get(c) for c in CAMERAS},
    )
    return result.with_identifier()


def _solution_model(sol: Solution) -> StereoModel:
    assert sol.r_ba is not None and sol.t_ba is not None
    a, b = (sol.lenses[c] for c in CAMERAS)

    def matrix(v: np.ndarray) -> np.ndarray:
        return np.array([[v[0], 0.0, v[2]], [0.0, v[1], v[3]], [0.0, 0.0, 1.0]])

    return StereoModel(matrix(a), a[4:], matrix(b), b[4:], sol.r_ba.T, -sol.r_ba.T @ sol.t_ba)


def _median_error(sol: Solution) -> float:
    return float(np.median(np.linalg.norm(np.concatenate(sol.errors), axis=1)))


def _failed(step: str, exc: Exception, camera: str | None = None) -> Reason:
    """The refusal for an error of OpenCV in a step of the calculation."""
    first = str(exc).strip().splitlines()
    detail = first[-1].strip() if first else type(exc).__name__
    return Reason(
        "refuse",
        "failed",
        f"the calculation of {step} failed ({detail}). The pictures do not give this value: "
        "take more pictures with the full board, tilted, in all parts of the image",
        camera=camera,
    )


def _copies(pictures: Sequence[Picture], limit_px: float) -> dict[str, str]:
    """The copies among ``pictures`` (in their order): ``{copy name: name of the earlier
    picture}``. The rule of ``guidance.check_picture``: ``guidance.same_pose``."""
    from flopshot.calibration.guidance import same_pose

    kept: list[tuple[str, dict[str, Detection]]] = []
    out: dict[str, str] = {}
    for p in pictures:
        ok = {c: d for c, d in p.detections.items() if d.accepted}
        if not ok:
            continue
        for name, prev in kept:
            if same_pose(ok, prev, limit_px):
                out[p.name] = name
                break
        else:
            kept.append((p.name, ok))
    return out


def calibrate_images(
    images: Sequence[tuple[str, Mapping[str, np.ndarray]]],
    board: BoardSpec,
    *,
    detect_settings: DetectSettings = DEFAULT_DETECT,
    **kwargs: Any,
) -> CalibrationResult:
    """``calibrate`` from pictures: a name and the grey image of each camera that has it."""
    pictures = [
        Picture(
            name,
            {
                cam: detect_board(img, board, name=name, camera=cam, settings=detect_settings)
                for cam, img in imgs.items()
            },
        )
        for name, imgs in images
    ]
    return calibrate(pictures, board, **kwargs)


# ---------------------------------------------------------------------------- rules


def _lens_reasons(
    cam: str,
    lens: LensResult,
    cover: np.ndarray,
    required: np.ndarray,
    s: CalibrationSettings,
) -> list[Reason]:
    out: list[Reason] = []
    c = cam.upper()
    if lens.rms_px > s.rms_limit_px:
        out.append(
            Reason(
                "refuse",
                "high_error",
                f"camera {c}: the reprojection error is {lens.rms_px:.2f} px (limit "
                f"{s.rms_limit_px:g} px)",
                camera=cam,
            )
        )
    elif lens.rms_px > s.rms_warning_px:
        out.append(
            Reason(
                "warning",
                "high_error",
                f"camera {c}: the reprojection error is {lens.rms_px:.2f} px (more than "
                f"{s.rms_warning_px:g} px)",
                camera=cam,
            )
        )
    corner_empty = any(cover[cell] == 0 for cell in corner_cells(required))
    missing = empty_regions(cover, required)
    if lens.coverage_fraction < s.min_coverage or corner_empty:
        where = ", ".join(missing) if missing else "the edges"
        out.append(
            Reason(
                "refuse",
                "coverage",
                f"camera {c}: the corners cover {lens.coverage_fraction * 100:.0f} % of the "
                f"image{'' if required.all() else ' that a board on the mat can reach'} (limit "
                f"{s.min_coverage * 100:.0f} %, and each corner of "
                f"{'the image' if required.all() else 'this part'}): "
                f"show the board in the {where} of the image",
                camera=cam,
            )
        )
    if (
        math.isfinite(lens.rms_outer_px)
        and math.isfinite(lens.rms_inner_px)
        and lens.rms_outer_px > s.edge_factor * lens.rms_inner_px
        and lens.rms_outer_px > s.rms_warning_px
    ):
        out.append(
            Reason(
                "warning",
                "edge_error",
                f"camera {c}: the error at the edge of the image ({lens.rms_outer_px:.2f} px) "
                f"is much larger than at the centre ({lens.rms_inner_px:.2f} px): the lens "
                "model does not fit the lens well",
                camera=cam,
            )
        )
    return out


def _pose_reasons(cam: str, pics: list[PictureQuality], s: CalibrationSettings) -> list[Reason]:
    out: list[Reason] = []
    c = cam.upper()
    tilts = [p.tilt_deg for p in pics if math.isfinite(p.tilt_deg)]
    tilted = sum(1 for t in tilts if t >= s.tilt_deg)
    tx = max((abs(p.tilt_x_deg) for p in pics if math.isfinite(p.tilt_x_deg)), default=0.0)
    ty = max((abs(p.tilt_y_deg) for p in pics if math.isfinite(p.tilt_y_deg)), default=0.0)
    if tilted < s.min_tilted_views or tx < s.min_axis_tilt_deg or ty < s.min_axis_tilt_deg:
        out.append(
            Reason(
                "refuse",
                "no_tilt",
                f"camera {c}: {tilted} pictures have a tilt of the board of "
                f"{s.tilt_deg:g} degrees or more (needed {s.min_tilted_views}); the largest "
                f"tilt up or down is {tx:.0f} degrees and to the side {ty:.0f} degrees (needed "
                f"{s.min_axis_tilt_deg:g} each): tilt the board",
                camera=cam,
            )
        )
    dists = [p.distance_m for p in pics if math.isfinite(p.distance_m)]
    if dists and max(dists) - min(dists) < s.min_distance_range_m:
        out.append(
            Reason(
                "warning",
                "one_distance",
                f"camera {c}: the board is at {min(dists):.2f} m to {max(dists):.2f} m only: "
                "show it nearer and farther too",
                camera=cam,
            )
        )
    return out


def _mostly_wrong(part: tuple[int, int], s: CalibrationSettings) -> bool:
    return part[0] > s.wrong_part_picture * part[1]


def _outlier_reasons(
    cam: str,
    pics: list[PictureQuality],
    wrong: Mapping[str, tuple[int, int]],
    s: CalibrationSettings,
) -> list[Reason]:
    """``wrong``: the number of the wrong corners and of all the corners of each picture."""
    errs = np.array([p.rms_px for p in pics if math.isfinite(p.rms_px)])
    if errs.size < 3:
        return []
    med = float(np.median(errs))
    out = []
    for p in pics:
        bad, count = wrong.get(p.name, (0, p.corners))
        if _mostly_wrong((bad, count), s):
            what = f"{bad} of its {count} corners are wrong (error {p.rms_px:.2f} px)"
        elif p.rms_px > max(s.outlier_factor * med, s.outlier_min_px):
            what = f"it has an error of {p.rms_px:.2f} px, the median is {med:.2f} px"
        else:
            continue
        out.append(
            Reason(
                "refuse",
                "outlier",
                f"camera {cam.upper()}: the picture {p.name}: {what}: remove this picture "
                "(a glare or a hand on the board, or the two cameras did not take it at the same "
                "time)",
                picture=p.name,
                camera=cam,
            )
        )
    return out


def _wrong_corner_reasons(
    cam: str, wrong: Mapping[str, tuple[int, int]], s: CalibrationSettings
) -> list[Reason]:
    bad = sum(b for b, _ in wrong.values())
    count = sum(n for _, n in wrong.values())
    part = bad / count if count else 0.0
    if part <= s.wrong_part_warning:
        return []
    return [
        Reason(
            "refuse" if part > s.wrong_part_limit else "warning",
            "wrong_corners",
            f"camera {cam.upper()}: {bad} of {count} corners are wrong ({part * 100:.0f} %; "
            f"warning above {s.wrong_part_warning * 100:g} %, limit "
            f"{s.wrong_part_limit * 100:g} %). The calculation does not use them. Turn the board "
            "so that it does not reflect the light into the cameras, and do not cover the squares",
            camera=cam,
        )
    ]


def _stereo_reasons(
    st: StereoResult, s: CalibrationSettings, alone: float | None = None
) -> list[Reason]:
    """``alone``: the median error when each camera has its own poses of the board, divided by
    the median error of the common solution. A small value: each camera agrees with the board, and
    only the two together do not."""
    if not st.epipolar_rms_px > s.epipolar_warning_px:
        return []
    refuse = st.epipolar_rms_px > s.epipolar_limit_px
    limit = s.epipolar_limit_px if refuse else s.epipolar_warning_px
    if alone is not None and alone < 0.67:
        why = (
            "Each camera alone agrees with the board: the board moved between the two pictures of "
            "a pair, or a camera moved. The pictures of a pair must be taken at the same time"
        )
    else:
        why = (
            "Each camera alone has this error too: it does not come from a movement of the board "
            "between the two pictures. Look for a glare, a covered board or wrong board numbers"
        )
    return [
        Reason(
            "refuse" if refuse else "warning",
            "epipolar",
            f"the two cameras do not agree: the epipolar error is {st.epipolar_rms_px:.2f} px "
            f"({'limit' if refuse else 'more than'} {limit:g} px). {why}",
        )
    ]


def _orientation_reasons(st: StereoResult) -> list[Reason]:
    """The images as the analysis expects them (vision-frames.md sections 4.4 and 14): camera B
    on the +x side of camera A (toward the target), and the two images upright to each other.
    A camera image that is turned by 180 degrees or mirrored, or cameras A and B exchanged,
    break this."""
    out = []
    roll = st.angles_deg["roll_deg"]
    if abs(roll) > 90.0:
        out.append(
            Reason(
                "refuse",
                "orientation",
                f"camera B is turned by {roll:.0f} degrees about its optical axis relative to "
                "camera A: the image of one camera is upside down (turned by 180 degrees) or "
                "mirrored. Set the rotation of that camera (0 or 180) so that its image is "
                "upright, then take the pictures again",
            )
        )
    tx = float(st.t_unit_cam_b[0])
    if tx < 0.0:
        out.append(
            Reason(
                "refuse",
                "orientation",
                f"camera B is on the left side of camera A in the image of camera A (x = "
                f"{tx * 1000:.0f} mm; it must be on the right, toward the target): the images "
                "of the two cameras are upside down (turned by 180 degrees), or cameras A and B "
                "are exchanged. Correct the rotation or the camera assignment, then take the "
                "pictures again",
            )
        )
    return out


def _direction_reasons(direction_pct: float, s: CalibrationSettings) -> list[Reason]:
    """The limits of the difference between the two directions of the board
    (``CalibrationSettings.direction_warning_pct`` and ``direction_limit_pct``)."""
    size = abs(direction_pct)
    if not size > s.direction_warning_pct:  # also NaN
        return []
    refuse = size > s.direction_limit_pct
    text = (
        f"the squares of the board are {size:.2f} % {'shorter' if direction_pct < 0 else 'longer'} "
        "along the rows than along the columns. The calculation cannot tell which of the two is "
        f"wrong: the ball speed can be wrong by up to approximately {0.8 * size:.1f} %. Measure "
        "the squares along the rows and along the columns, over many squares. "
    )
    if refuse:
        text += (
            f"More than {s.direction_limit_pct:g} % is not permitted: print the board again with "
            "the scale of each direction corrected"
        )
    else:
        text += (
            "Enter the mean of the two as the square size, and turn the board by 90 degrees in "
            "some of the pictures; or print the board again with the scale of each direction "
            "corrected"
        )
    return [Reason("refuse" if refuse else "warning", "board_scale_direction", text)]


def _times_budget(effect: ShotEffect, s: CalibrationSettings) -> float:
    """The largest of the three effects, as a part of its budget."""
    parts = (
        (effect.speed_pct, s.budget_speed_pct),
        (effect.vla_deg, s.budget_vla_deg),
        (effect.hla_deg, s.budget_hla_deg),
    )
    return max((abs(e) / b for e, b in parts if b > 0), default=0.0)


def _places_part(
    board: BoardSpec,
    views: Sequence[View],
    first: Mapping[str, _Lens],
    s: CalibrationSettings,
    sol: Solution,
    flat: Solution,
) -> float | None:
    """The part (0 to 1) of the effect of the shape that comes from the places of the corners in
    the plane of the board, and not from the bend: a calculation with the bend only divides the
    effect. None when this calculation fails."""
    try:
        bent = _solution_model(_joint(board, views, first, s, "quadratic", True))
    except (cv2.error, np.linalg.LinAlgError):
        return None
    places = _times_budget(effects(_solution_model(sol), bent), s)
    bend = _times_budget(effects(bent, _solution_model(flat)), s)
    return places / (places + bend) if places + bend > 0 else None


def _bend_reasons(
    shape: Mapping[str, float],
    s: CalibrationSettings,
    places: float | None = None,
    corrected: bool = True,
) -> list[Reason]:
    """The limits of the effect of the shape (``CalibrationSettings.bend_warning`` and
    ``bend_limit``). ``places``: ``_places_part``; above one half the cause is not the bend, and the
    code is ``board_places``. ``corrected`` False: the board has a scale error that the calculation
    does not correct (``_direction_reasons``), and the text does not tell that it is corrected."""
    if not all(k in shape for k in ("effect_speed_pct", "effect_vla_deg", "effect_hla_deg")):
        return []
    effect = ShotEffect(
        shape["effect_speed_pct"], shape["effect_vla_deg"], shape["effect_hla_deg"], 0.0
    )
    ratio = _times_budget(effect, s)
    if not math.isfinite(ratio) or not ratio > s.bend_warning:
        return []
    change = (
        f"would change the ball speed by {effect.speed_pct:+.3f} %, the VLA by "
        f"{effect.vla_deg:+.3f} degrees and the HLA by {effect.hla_deg:+.3f} degrees "
        f"({ratio:.1f} times the budget)"
    )
    if places is not None and places > 0.5:
        code = "board_places"
        text = (
            f"the corners of the board are not at the places of the board numbers "
            f"({shape['print_rms_mm']:.2f} mm RMS in the plane of the board). A calculation with "
            f"the board numbers {change}; {places * 100:.0f} % of this comes from these places and "
            "not from a bend"
        )
        name = "the places of the corners"
        advice = (
            "Examine the print, and measure the square size along the rows and along the columns"
        )
    else:
        code = "bend"
        text = (
            f"the board is bent: its corners are {shape['bend_mm']:.2f} mm out of a plane (sag "
            f"{shape['sag_x_mm']:+.2f} mm along the rows, {shape['sag_y_mm']:+.2f} mm along the "
            f"columns). A calculation with a flat board {change}"
        )
        name = "the bend"
        advice = "Make the board flatter (glue it to a flat, stiff plate)"
    if ratio > s.bend_limit:
        text += (
            f". The tool corrects a small, smooth error only; more than {s.bend_limit:g} times the "
            f"budget is not safe. {advice}, and take the pictures again"
        )
        return [Reason("refuse", code, text)]
    if corrected:
        text += f". The result is corrected for {name}"
    return [Reason("warning", code, f"{text}. {advice}")]


def _print_reasons(
    shape: Mapping[str, Any], s: CalibrationSettings, corrected: bool = True
) -> list[Reason]:
    """The places of the corners against the board numbers (``print_max_mm``, ``print_rms_mm``,
    ``flat_max_mm``). ``corrected``: see ``_bend_reasons``."""
    if "print_max_mm" not in shape:
        return []
    fault = shape["print_max_mm"] > s.print_max_mm
    bent = shape["bend_mm"] > s.flat_max_mm
    if not fault and not bent and shape["print_rms_mm"] <= s.print_rms_mm:
        return []
    advice = ". The result is corrected for this" if corrected else ""
    if fault and corrected:
        advice += ". Look for a fault of the print at that corner"
    if bent:
        advice += ". Glue the board to a flat, stiff plate"
    return [
        Reason(
            "warning",
            "board_print",
            f"the board is not exactly as its numbers: the corner in row "
            f"{shape['print_max_row']}, column {shape['print_max_col']} (from the top left of the "
            f"board) is {shape['print_max_mm']:.2f} mm from its place, the other corners "
            f"{shape['print_rms_mm']:.2f} mm (RMS), and the board is {shape['bend_mm']:.2f} mm out "
            f"of a plane{advice}",
        )
    ]


def _budget_reasons(
    b: dict[str, float], s: CalibrationSettings, errors_high: bool = False
) -> list[Reason]:
    """The target and the limit of the uncertainty. ``errors_high``: the reprojection or the
    epipolar error is above its warning limit too; then the text tells it."""
    out = []
    checks = (
        ("speed_pct", s.budget_speed_pct, s.limit_speed_pct, "%", "the ball speed"),
        ("vla_deg", s.budget_vla_deg, s.limit_vla_deg, " degrees", "the vertical launch angle"),
        ("hla_deg", s.budget_hla_deg, s.limit_hla_deg, " degrees", "the horizontal launch angle"),
    )
    for key, target, limit, unit, what in checks:
        value = 2.0 * abs(b.get(key, math.nan))
        if value <= target:
            continue
        advice = "Take more pictures, with the board near the corners and tilted"
        if errors_high:
            advice = (
                "The reprojection or the epipolar error is high too: more pictures of the same "
                "kind do not help. First remove the cause of these errors (see the other reasons)"
            )
        if not math.isfinite(value):  # for example too few pictures (issue #639)
            level, start = "refuse", "the calibration is not certain enough"
            why = f"its effect on {what} cannot be calculated from these pictures"
        elif value > limit:
            level, start = "refuse", "the calibration is not certain enough"
            why = (
                f"it can change {what} by {value:.3f}{unit} (2 standard deviations; limit "
                f"{limit:g}{unit})"
            )
        else:
            level, start = (
                "warning",
                "the calibration is used, but it is less certain than the target",
            )
            why = (
                f"it can change {what} by {value:.3f}{unit} (2 standard deviations; target "
                f"{target:g}{unit}, limit {limit:g}{unit})"
            )
        out.append(Reason(level, "uncertain", f"{start}: {why}. {advice}"))  # type: ignore[arg-type]
    return out


# ---------------------------------------------------------------------------- jackknife


def _jackknife(
    names: Sequence[str],
    group_count: int,
    full: StereoModel,
    without: Callable[[set[str]], StereoModel | None],
) -> tuple[dict[str, float], dict[str, float]]:
    """Grouped jackknife over the picture names: each group of pictures is left out one time; the
    spread of the results gives the standard deviations. ``without(group)`` is the complete
    calculation without the pictures of ``group`` (the lenses, camera B and the shape of the
    board), or None when the other pictures are not sufficient; ``full`` has all the pictures."""
    g = max(2, min(group_count, len(names)))
    rows = []
    for i in range(g):
        try:
            model = without(set(names[i::g]))
        except (cv2.error, np.linalg.LinAlgError):
            # A group without a solution gives no row; fewer than 2 rows give NaN (a refusal
            # ``uncertain``).
            continue
        if model is None:
            continue
        e = effects(full, model)
        t = model.t_unit_cam_b
        rows.append(
            [
                1000.0 * float(np.linalg.norm(t)),
                1000.0 * t[0],
                1000.0 * t[1],
                1000.0 * t[2],
                # The angle of ``R1^T R2`` (the same angle as ``R1 R2^T``).
                angle_deg(full.R_unit_cam_b.T, model.R_unit_cam_b.T),
                e.speed_pct,
                e.vla_deg,
                e.hla_deg,
            ]
        )
    if len(rows) < 2:
        nan = math.nan
        return (
            {"baseline_mm": nan, "t_x_mm": nan, "t_y_mm": nan, "t_z_mm": nan, "rotation_deg": nan},
            {"speed_pct": nan, "vla_deg": nan, "hla_deg": nan},
        )
    a = np.array(rows)
    k = a.shape[0]
    mean = a.mean(axis=0)
    # The rotation column is already a distance from the full estimate (not a value): use
    # its RMS; the effects are differences from the full estimate too.
    sd = np.sqrt((k - 1) / k * np.sum((a - mean) ** 2, axis=0))
    rms_dist = np.sqrt((k - 1) / k * np.sum(a**2, axis=0))
    return (
        {
            "baseline_mm": float(sd[0]),
            "t_x_mm": float(sd[1]),
            "t_y_mm": float(sd[2]),
            "t_z_mm": float(sd[3]),
            "rotation_deg": float(rms_dist[4]),
        },
        {
            "speed_pct": float(rms_dist[5]),
            "vla_deg": float(rms_dist[6]),
            "hla_deg": float(rms_dist[7]),
        },
    )
