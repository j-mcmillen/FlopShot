"""The calculation of the camera calibration (task V3-T1, issue #75; software/docs/calibration.md
sections 4, 6 and 7).

Input: the detections of the board in the pictures (``Detection``, ``flopshot.calibration.
detect``), as ``Picture`` items: one name and the detection of camera A, of camera B, or of the
two cameras when they took the picture at the same time (a pair). Output: a
``CalibrationResult`` (``flopshot.calibration.result``).

Steps:

1. **Lens of each camera.** ``cv2.calibrateCameraExtended`` with all the accepted pictures of
   the camera (also the pictures that only this camera has). The corners have the positions of
   the board numbers (``BoardSpec.corner_points_m``): thus the scale comes only from the board
   numbers. The distortion model is a setting (``DISTORTION_MODELS``): the 5 coefficients k1,
   k2, p1, p2, k3 of vision-design.md section 6.5 (default), or the same with k3 = 0.
2. **Camera B.** ``cv2.stereoCalibrateExtended`` with the lenses of step 1 fixed, from the
   pairs; the corners of a pair are matched by their identifiers, thus a part of the board is
   sufficient. OpenCV gives ``p_cam_b = R p_cam_a + T``; the result keeps
   ``R_unit_cam_b = R^T`` and ``t_unit_cam_b = -R^T T`` (vision-frames.md section 5.2).
3. **Quality numbers.** Reprojection errors (each camera, each picture), the epipolar error of
   the pairs, the coverage of the image by corners (a grid), the distance and the tilt of the
   board in each picture, the standard deviations of the solver, and a jackknife over the
   pictures for the position of camera B and for the effect on the shot values
   (``flopshot.calibration.budget``).
4. **Status.** ``"refused"`` if a refusal rule applies, ``"warning"`` if only warnings apply,
   else ``"ok"``. Each reason tells the problem in plain words (and the picture, for an
   outlier). The limits are in ``CalibrationSettings`` (first values; software/docs/
   calibration.md section 6 gives their sources).

No random numbers and no clock time in the calculation: the same detections give the same
result (the caller gives ``created_utc``).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import cv2
import numpy as np

from flopshot.calibration.board import BoardSpec
from flopshot.calibration.budget import StereoModel, effects
from flopshot.calibration.detect import DEFAULT_DETECT, Detection, DetectSettings, detect_board
from flopshot.calibration.result import (
    CAMERAS,
    CalibrationResult,
    LensResult,
    Optics,
    PictureQuality,
    Reason,
    StereoResult,
)

#: The distortion models: the name and the flags of OpenCV. The analysis takes 5 coefficients
#: (vision-design.md section 6.5); both models give 5 values.
DISTORTION_MODELS: dict[str, int] = {
    # k1, k2, p1, p2, k3: the model of the vision design (default).
    "radial3": 0,
    # k1, k2, p1, p2 and k3 = 0: for pictures that do not cover the corners of the image.
    "radial2": cv2.CALIB_FIX_K3,
}
DEFAULT_DISTORTION_MODEL = "radial3"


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
    #: Tilt of the board: a picture with this tilt or more counts as tilted; the number of
    #: tilted pictures that each camera needs; the tilt that each axis needs at least once.
    tilt_deg: float = 20.0
    min_tilted_views: int = 3
    min_axis_tilt_deg: float = 15.0
    #: The board distances must cover this range (m) for each camera; else a warning.
    min_distance_range_m: float = 0.15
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
    #: The lens model does not fit when the RMS at the edge is more than this factor times the
    #: RMS at the centre and more than ``rms_warning_px``: a warning.
    edge_factor: float = 2.0
    #: The mechanical baseline (m) of the design (vision-design.md section 9.11: 0.25 m), or
    #: None. A relative difference of more than the first value gives a warning, of more than
    #: the second a refusal (a wrong square size of the board).
    mechanical_baseline_m: float | None = 0.25
    baseline_warning: float = 0.01
    baseline_limit: float = 0.05
    #: The jackknife over the pictures (groups), and the limits of the shot-value effect of the
    #: uncertainty: 2 standard deviations must be less than these values.
    jackknife_groups: int = 10
    budget_speed_pct: float = 0.1
    budget_vla_deg: float = 0.1
    budget_hla_deg: float = 0.1

    def __post_init__(self) -> None:
        if self.distortion_model not in DISTORTION_MODELS:
            raise ValueError(
                f"distortion model must be one of {', '.join(DISTORTION_MODELS)}, "
                f"not {self.distortion_model!r}"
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
    names: list[str]
    rvecs: list[np.ndarray]
    tvecs: list[np.ndarray]
    per_view: np.ndarray
    sigma: np.ndarray
    rms: float


def _obj_img(spec: BoardSpec, det: Detection, ids: np.ndarray | None = None):
    pts = spec.corner_points_m()
    if ids is None:
        return pts[det.ids].astype(np.float32), det.corners_px.astype(np.float32)
    m = det.corner_map()
    return pts[ids].astype(np.float32), np.array([m[int(i)] for i in ids], dtype=np.float32)


def _calibrate_lens(
    spec: BoardSpec,
    dets: Sequence[Detection],
    size: tuple[int, int],
    model: str,
    guess: _Lens | None = None,
) -> _Lens:
    objs, imgs = zip(*(_obj_img(spec, d) for d in dets), strict=True)
    flags = DISTORTION_MODELS[model]
    k0 = None
    d0 = None
    if guess is not None:
        flags |= cv2.CALIB_USE_INTRINSIC_GUESS
        k0, d0 = guess.k.copy(), guess.dist.copy()
    rms, k, dist, rvecs, tvecs, std_in, _std_ex, per_view = cv2.calibrateCameraExtended(
        list(objs), list(imgs), size, k0, d0, flags=flags, criteria=_CRITERIA
    )
    dist = np.zeros(5) if dist is None else np.asarray(dist, dtype=np.float64).reshape(-1)[:5]
    if dist.size < 5:
        dist = np.concatenate([dist, np.zeros(5 - dist.size)])
    std = np.asarray(std_in, dtype=np.float64).reshape(-1)
    return _Lens(
        np.asarray(k, dtype=np.float64),
        dist,
        [d.name for d in dets],
        [np.asarray(r, dtype=np.float64).reshape(3) for r in rvecs],
        [np.asarray(t, dtype=np.float64).reshape(3) for t in tvecs],
        np.asarray(per_view, dtype=np.float64).reshape(-1),
        std,
        float(rms),
    )


def _pair_points(spec: BoardSpec, pairs: Sequence[Picture], min_common: int):
    objs, img_a, img_b, names = [], [], [], []
    for p in pairs:
        da, db = p.detections["a"], p.detections["b"]
        common = np.intersect1d(da.ids, db.ids)
        if common.size < min_common:
            continue
        o, ia = _obj_img(spec, da, common)
        _, ib = _obj_img(spec, db, common)
        objs.append(o)
        img_a.append(ia)
        img_b.append(ib)
        names.append(p.name)
    return objs, img_a, img_b, names


def _stereo(
    spec: BoardSpec,
    pairs: Sequence[Picture],
    lens_a: _Lens,
    lens_b: _Lens,
    size: tuple[int, int],
    min_common: int,
):
    objs, img_a, img_b, names = _pair_points(spec, pairs, min_common)
    if len(objs) < 1:
        return None
    rms, _ka, _da, _kb, _db, r, t, _e, _f, _rv, _tv, per_view = cv2.stereoCalibrateExtended(
        objs,
        img_a,
        img_b,
        lens_a.k,
        lens_a.dist,
        lens_b.k,
        lens_b.dist,
        size,
        None,
        None,
        flags=cv2.CALIB_FIX_INTRINSIC,
        criteria=_CRITERIA,
    )
    r = np.asarray(r, dtype=np.float64).reshape(3, 3)
    t = np.asarray(t, dtype=np.float64).reshape(3)
    return {
        "R_unit_cam_b": r.T,
        "t_unit_cam_b": -r.T @ t,
        "rms": float(rms),
        "per_view": np.asarray(per_view, dtype=np.float64).reshape(len(names), -1),
        "names": names,
        "img_a": img_a,
        "img_b": img_b,
        "R": r,
        "T": t,
    }


def _skew(v: np.ndarray) -> np.ndarray:
    return np.array([[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]])


def _epipolar(st: dict[str, Any], lens_a: _Lens, lens_b: _Lens) -> tuple[float, float]:
    """RMS and largest distance (px) of the corners from their epipolar lines, in the
    undistorted pixel coordinates of each camera (the two directions)."""
    if not st["img_a"]:
        return math.nan, math.nan
    pa = np.concatenate(st["img_a"]).reshape(-1, 1, 2).astype(np.float64)
    pb = np.concatenate(st["img_b"]).reshape(-1, 1, 2).astype(np.float64)
    crit = (cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 50, 1e-14)
    ua = cv2.undistortPoints(pa, lens_a.k, lens_a.dist, R=None, P=lens_a.k, criteria=crit).reshape(
        -1, 2
    )
    ub = cv2.undistortPoints(pb, lens_b.k, lens_b.dist, R=None, P=lens_b.k, criteria=crit).reshape(
        -1, 2
    )
    f = np.linalg.inv(lens_b.k).T @ _skew(st["T"]) @ st["R"] @ np.linalg.inv(lens_a.k)
    ha = np.concatenate([ua, np.ones((ua.shape[0], 1))], axis=1)
    hb = np.concatenate([ub, np.ones((ub.shape[0], 1))], axis=1)
    lb = ha @ f.T  # lines in B
    la = hb @ f  # lines in A
    db = np.abs(np.einsum("ij,ij->i", hb, lb)) / np.hypot(lb[:, 0], lb[:, 1])
    da = np.abs(np.einsum("ij,ij->i", ha, la)) / np.hypot(la[:, 0], la[:, 1])
    d = np.concatenate([da, db])
    return float(np.sqrt(np.mean(d * d))), float(d.max())


def _residuals(spec: BoardSpec, det: Detection, lens: _Lens, i: int) -> np.ndarray:
    obj, img = _obj_img(spec, det)
    proj, _ = cv2.projectPoints(
        obj.astype(np.float64), lens.rvecs[i], lens.tvecs[i], lens.k, lens.dist
    )
    return np.linalg.norm(proj.reshape(-1, 2) - img.astype(np.float64), axis=1)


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


def empty_regions(cover: np.ndarray) -> list[str]:
    """The names of the parts of the image (3 x 3 parts) that have an empty cell, the corner
    parts first."""
    rows, cols = cover.shape
    found: set[str] = set()
    for iy in range(rows):
        for ix in range(cols):
            if cover[iy, ix] == 0:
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
    r = np.linalg.norm((pts - c) / np.array([w / 2, h / 2]), axis=1) / math.sqrt(2)
    return r > 0.6


def _rotation_angle_deg(r1: np.ndarray, r2: np.ndarray) -> float:
    c = (np.trace(r1.T @ r2) - 1.0) / 2.0
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


# ---------------------------------------------------------------------------- main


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
) -> CalibrationResult:
    """The camera calibration from the detections of the pictures (see the module text).

    ``rotation``: the rotation of the camera layer of each camera (0 or 180) at the pictures.
    ``exclude``: the names of pictures that the calculation must not use (an outlier that the
    user removed). ``jackknife`` False: no uncertainty of the position of camera B and of the
    shot values (faster; the status then has the warning ``no_uncertainty``).
    """
    rotation = {c: int((rotation or {}).get(c, 0)) for c in CAMERAS}
    optics = optics or Optics()
    when = (created_utc or datetime.now(UTC)).astimezone(UTC)
    excluded = set(exclude)
    reasons: list[Reason] = []
    quality: dict[tuple[str, str], PictureQuality] = {}

    # Sizes and the accepted detections of each camera.
    sizes: dict[str, tuple[int, int]] = {}
    accepted: dict[str, list[Detection]] = {c: [] for c in CAMERAS}
    names_seen: set[str] = set()
    for pic in pictures:
        if pic.name in names_seen:
            raise ValueError(f"two pictures have the name {pic.name!r}")
        names_seen.add(pic.name)
        for cam, det in pic.detections.items():
            if det.name != pic.name:
                # The calculation names a detection by its picture.
                det = replace(det, name=pic.name)
            if cam not in CAMERAS:
                raise ValueError(f"camera must be 'a' or 'b', not {cam!r}")
            size = (det.width_px, det.height_px)
            if sizes.setdefault(cam, size) != size:
                raise ValueError(
                    f"camera {cam.upper()}: the pictures have different sizes "
                    f"({sizes[cam]} and {size})"
                )
            rejected = "excluded" if pic.name in excluded else det.reason
            quality[(pic.name, cam)] = PictureQuality(
                pic.name, cam, det.count, rejected, sharpness=det.sharpness
            )
            if rejected is None:
                accepted[cam].append(det)

    # Step 1: the lens of each camera.
    lenses: dict[str, _Lens] = {}
    for cam in CAMERAS:
        n = len(accepted[cam])
        if n < settings.min_views:
            reasons.append(
                Reason(
                    "refuse",
                    "few_pictures",
                    f"camera {cam.upper()} has {n} usable pictures; it needs "
                    f"{settings.min_views} or more",
                    camera=cam,
                )
            )
        if n >= 3:
            lenses[cam] = _calibrate_lens(
                board, accepted[cam], sizes[cam], settings.distortion_model
            )

    lens_results: dict[str, LensResult] = {}
    for cam, lens in lenses.items():
        dets = accepted[cam]
        size = sizes[cam]
        all_res, inner, outer = [], [], []
        for i, det in enumerate(dets):
            res = _residuals(board, det, lens, i)
            all_res.append(res)
            edge = _edge_mask(det.corners_px, size)
            inner.append(res[~edge])
            outer.append(res[edge])
            pose = _pose_numbers(board, lens.rvecs[i], lens.tvecs[i])
            q = quality[(det.name, cam)]
            quality[(det.name, cam)] = PictureQuality(
                q.name,
                cam,
                q.corners,
                None,
                float(np.sqrt(np.mean(res * res))),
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
            rms_px=float(np.sqrt(np.mean(res_all * res_all))),
            max_px=float(res_all.max()),
            rms_inner_px=float(np.sqrt(np.mean(res_in * res_in))) if res_in.size else math.nan,
            rms_outer_px=float(np.sqrt(np.mean(res_out * res_out))) if res_out.size else math.nan,
            sigma=sigma,
            views=len(dets),
            corners=int(res_all.size),
            coverage=tuple(tuple(int(v) for v in row) for row in cover),
            coverage_fraction=float(np.count_nonzero(cover)) / cover.size,
        )
        reasons.extend(_lens_reasons(cam, lens_results[cam], cover, settings))
        reasons.extend(_pose_reasons(cam, [quality[(d.name, cam)] for d in dets], settings))
        reasons.extend(_outlier_reasons(cam, [quality[(d.name, cam)] for d in dets], settings))

    # Step 2: camera B.
    pairs = [
        p
        for p in pictures
        if p.name not in excluded and p.is_pair and all(p.detections[c].accepted for c in CAMERAS)
    ]
    stereo: StereoResult | None = None
    st = None
    if "a" in lenses and "b" in lenses:
        if sizes["a"] != sizes["b"]:
            reasons.append(
                Reason(
                    "refuse",
                    "sizes",
                    f"the pictures of camera A ({sizes['a'][0]} x {sizes['a'][1]} px) and "
                    f"camera B ({sizes['b'][0]} x {sizes['b'][1]} px) have different sizes",
                )
            )
        else:
            st = _stereo(
                board, pairs, lenses["a"], lenses["b"], sizes["a"], settings.min_pair_corners
            )
    n_pairs = 0 if st is None else len(st["names"])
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
    if st is not None:
        epi_rms, epi_max = _epipolar(st, lenses["a"], lenses["b"])
        stereo = StereoResult(
            st["R_unit_cam_b"],
            st["t_unit_cam_b"],
            st["rms"],
            epi_rms,
            epi_max,
            n_pairs,
            int(sum(len(o) for o in st["img_a"])),
        )
        reasons.extend(_stereo_reasons(stereo, settings))

    # Step 3: the uncertainty (jackknife) and the effect on the shot values.
    budget_sigma: dict[str, float] | None = None
    if stereo is not None and jackknife and n_pairs >= 2:
        sigma, budget_sigma = _jackknife(
            board, pictures, excluded, accepted, sizes, settings, lenses, stereo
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
        reasons.extend(_budget_reasons(budget_sigma, settings))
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
            f"design value is {mech * 1000:.1f} mm ({rel * 100:+.1f} %)"
        )
        if abs(rel) > settings.baseline_limit:
            reasons.append(
                Reason(
                    "refuse",
                    "baseline",
                    text + ": the board numbers (the square size) are probably wrong. Measure "
                    "the printed board and give the measured numbers",
                )
            )
        elif abs(rel) > settings.baseline_warning:
            reasons.append(
                Reason(
                    "warning",
                    "baseline",
                    text + ": measure the square size of the printed board and the camera bar",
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
        capture=dict(capture or {}),
    )
    return result.with_identifier()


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
    cam: str, lens: LensResult, cover: np.ndarray, s: CalibrationSettings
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
    corner_cells = [cover[0, 0], cover[0, -1], cover[-1, 0], cover[-1, -1]]
    missing = empty_regions(cover)
    if lens.coverage_fraction < s.min_coverage or min(corner_cells) == 0:
        where = ", ".join(missing) if missing else "the edges"
        out.append(
            Reason(
                "refuse",
                "coverage",
                f"camera {c}: the corners cover {lens.coverage_fraction * 100:.0f} % of the "
                f"image (limit {s.min_coverage * 100:.0f} %, and each corner of the image): "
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


def _outlier_reasons(cam: str, pics: list[PictureQuality], s: CalibrationSettings) -> list[Reason]:
    errs = np.array([p.rms_px for p in pics if math.isfinite(p.rms_px)])
    if errs.size < 3:
        return []
    med = float(np.median(errs))
    out = []
    for p in pics:
        if p.rms_px > max(s.outlier_factor * med, s.outlier_min_px):
            out.append(
                Reason(
                    "refuse",
                    "outlier",
                    f"camera {cam.upper()}: the picture {p.name} has an error of "
                    f"{p.rms_px:.2f} px, the median is {med:.2f} px: remove this picture "
                    "(the board moved or bent, or the detection is wrong)",
                    picture=p.name,
                    camera=cam,
                )
            )
    return out


def _stereo_reasons(st: StereoResult, s: CalibrationSettings) -> list[Reason]:
    out = []
    if st.epipolar_rms_px > s.epipolar_limit_px:
        out.append(
            Reason(
                "refuse",
                "epipolar",
                f"the two cameras do not agree: the epipolar error is {st.epipolar_rms_px:.2f} px "
                f"(limit {s.epipolar_limit_px:g} px). The pictures of a pair must be taken at "
                "the same time, with the board still",
            )
        )
    elif st.epipolar_rms_px > s.epipolar_warning_px:
        out.append(
            Reason(
                "warning",
                "epipolar",
                f"the epipolar error is {st.epipolar_rms_px:.2f} px (more than "
                f"{s.epipolar_warning_px:g} px)",
            )
        )
    return out


def _budget_reasons(b: dict[str, float], s: CalibrationSettings) -> list[Reason]:
    out = []
    checks = (
        ("speed_pct", s.budget_speed_pct, "%", "the ball speed"),
        ("vla_deg", s.budget_vla_deg, " degrees", "the vertical launch angle"),
        ("hla_deg", s.budget_hla_deg, " degrees", "the horizontal launch angle"),
    )
    for key, limit, unit, what in checks:
        value = 2.0 * abs(b.get(key, math.nan))
        if not math.isfinite(value) or value > limit:
            out.append(
                Reason(
                    "refuse",
                    "uncertain",
                    f"the calibration is not certain enough: it can change {what} by "
                    f"{value:.3f}{unit} (2 standard deviations; limit {limit:g}{unit}). Take "
                    "more pictures, with the board near the corners and tilted",
                )
            )
    return out


# ---------------------------------------------------------------------------- jackknife


def _jackknife(
    board: BoardSpec,
    pictures: Sequence[Picture],
    excluded: set[str],
    accepted: dict[str, list[Detection]],
    sizes: dict[str, tuple[int, int]],
    s: CalibrationSettings,
    lenses: dict[str, _Lens],
    stereo: StereoResult,
) -> tuple[dict[str, float], dict[str, float]]:
    """Grouped jackknife over the picture names: each group of pictures is left out one time;
    the spread of the results gives the standard deviations."""
    names = sorted({p.name for p in pictures if p.name not in excluded})
    g = max(2, min(s.jackknife_groups, len(names)))
    groups = [set(names[i::g]) for i in range(g)]
    full = StereoModel(
        lenses["a"].k,
        lenses["a"].dist,
        lenses["b"].k,
        lenses["b"].dist,
        stereo.R_unit_cam_b,
        stereo.t_unit_cam_b,
    )
    rows = []
    for group in groups:
        sub_lens: dict[str, _Lens] = {}
        for cam in CAMERAS:
            dets = [d for d in accepted[cam] if d.name not in group]
            if len(dets) < 3:
                break
            sub_lens[cam] = _calibrate_lens(
                board, dets, sizes[cam], s.distortion_model, lenses[cam]
            )
        if len(sub_lens) < 2:
            continue
        pairs = [
            p
            for p in pictures
            if p.name not in excluded
            and p.name not in group
            and p.is_pair
            and all(p.detections[c].accepted for c in CAMERAS)
        ]
        st = _stereo(board, pairs, sub_lens["a"], sub_lens["b"], sizes["a"], s.min_pair_corners)
        if st is None:
            continue
        model = StereoModel(
            sub_lens["a"].k,
            sub_lens["a"].dist,
            sub_lens["b"].k,
            sub_lens["b"].dist,
            st["R_unit_cam_b"],
            st["t_unit_cam_b"],
        )
        e = effects(full, model)
        t = st["t_unit_cam_b"]
        rows.append(
            [
                1000.0 * float(np.linalg.norm(t)),
                1000.0 * t[0],
                1000.0 * t[1],
                1000.0 * t[2],
                _rotation_angle_deg(stereo.R_unit_cam_b, st["R_unit_cam_b"]),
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
