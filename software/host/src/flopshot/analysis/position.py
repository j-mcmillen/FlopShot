"""Step 3 of the analysis: the position of the ball at each flash (vision-design.md section 8.3).

Task V4-T3 (issue #85). Input: the ``Association`` of step 2 and the camera calibration (or
``None``). Output: ``BallPositions``. The geometry is in ``flopshot.analysis.geometry``
(``triangulate_circles``, ``radius_points``, ``ball_circles``).

- **Stereo** (section 8.3 step 2): each ``StereoPair`` gives a position from the two circles.
  The first value is the mid-point of the two lines of sight (with the sphere correction of
  step 1), then Gauss-Newton iterations of the reprojection error of the two centres. The
  radius does not go into the stereo position: the step gives its difference from the radius
  that the position predicts as a check for the quality step (``radius_chi2`` and the marker
  ``radius_contradiction``).
- **Radius** (step 3): one circle gives the distance ``BALL_RADIUS_M / sin(alpha)`` along the
  line of sight. It is less accurate in depth (section 9.5).
- **Covariance** (step 4): the uncertainty of ``x`` and ``y`` is
  ``max(centre_sigma_px, centre_sigma_floor_px)``, the uncertainty of ``r`` is
  ``max(r_sigma_px, centre_sigma_floor_px)``. A reported uncertainty of 0 gets the minimum; a
  negative one or one that is not finite gives the failure ``non_finite``. The step propagates
  them through the calculation.
- **Selection** (step 5): with 2 or more stereo positions, ``moving`` has only the stereo
  positions. Else it has the radius positions of the camera with more positions (camera A if
  equal). The other positions go to ``BallPositions.unused``. One flash gives one position at
  the most: of two pairs of one flash the one with the smaller reprojection chi-square stays,
  of two images of one flash in one camera the first in the association stays; the other gets
  the failure ``duplicate``.
- **Ball at rest** (step 6): stereo if the two cameras show it, else radius.

A failure is a result (section 4.3): a degenerate image, pair, image size or calibration gives
a ``PositionFailure`` with its reason, never an exception. The checks before the geometry: a
moving image without a flash number or a time (``no_flash``), a camera without a usable lens
(``no_lens``) or pose (``no_pose``), a value that is not finite (``non_finite``), a circle
that cannot be a ball image of the camera (``outside_image``), an uncertainty larger than the
radius (``large_sigma``). After the geometry: a stereo position with a reprojection chi-square
of more than ``reprojection_chi2_max`` or an RMS reprojection error of more than
``reprojection_max_px`` is removed (``reprojection``; its images then give radius positions in
``unused``), and a position outside ``position_distance_min_m`` to ``position_distance_max_m``
from camera A is removed (``out_of_range``).

The lens of each camera is the lens of the associate step (``associate._models``): the
calibrated lens if the calibration has the image size of the camera, else the default lens of
the image size (``default_lens``, section 11.4). A camera without a size in ``image_sizes``
takes the size of the calibration. Stereo positions and the positions of camera B need the
calibration of the two cameras and a valid pose of camera B; else only camera A gives
positions (radius method), camera B gives ``no_pose``, and ``nominal_lens`` is true.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

import numpy as np

from flopshot.analysis.calibration import CameraCalibration, CameraModel, SessionCalibration
from flopshot.analysis.default_lens import default_camera_model
from flopshot.analysis.geometry import (
    Pose,
    pose_of,
    radius_points,
    triangulate_circles,
)
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    CAMERAS,
    IMAGE_HEIGHT_PX,
    IMAGE_WIDTH_PX,
    Association,
    BallAtRest,
    BallImage,
    BallObservation,
    BallPosition,
    BallPositions,
    Camera,
    Circle,
    PositionFailure,
    StereoPair,
)

#: The tolerance of the check that ``R_unit_cam_b`` is a rotation (``R^T R = I``, det +1).
_ROTATION_TOL = 1e-6
#: The shortest baseline of a valid pose of camera B (m).
_BASELINE_MIN_M = 1e-3


def _finite_max(value: float, floor: float) -> float:
    """``max(value, floor)``; NaN if ``value`` is negative or not a finite number (the step then
    gives the failure ``non_finite``, it does not hide the bad value behind the floor). A value
    of 0 gets the floor: the detector found no fit error, the floor is the design minimum."""
    v = float(value)
    return max(v, floor) if math.isfinite(v) and v >= 0.0 else math.nan


def centre_sigma_px(obs: BallObservation, settings: AnalysisSettings) -> float:
    """The uncertainty of ``x`` and ``y`` of section 8.3 step 4 (px)."""
    return _finite_max(obs.centre_sigma_px, settings.centre_sigma_floor_px)


def radius_sigma_px(
    obs: BallObservation, settings: AnalysisSettings, at_rest: bool = False
) -> float:
    """The uncertainty of ``r`` of section 8.3 step 4 (px). A saturated ball at rest can have a
    radius that is too large (step 6): its uncertainty is then at least
    ``rest_saturated_r_sigma_ratio`` x ``r``."""
    s = _finite_max(obs.r_sigma_px, settings.centre_sigma_floor_px)
    if at_rest and obs.saturated_fraction > settings.rest_saturated_limit and math.isfinite(s):
        s = max(s, settings.rest_saturated_r_sigma_ratio * abs(float(obs.r)))
    return s


def _circle(obs: BallObservation) -> np.ndarray:
    return np.array([obs.x, obs.y, obs.r], dtype=np.float64)


def _size(value: object) -> tuple[int, int] | None:
    """A valid image size ``(width, height)`` (positive, finite), else ``None``."""
    try:
        w, h = (float(v) for v in value)  # type: ignore[attr-defined]
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(w) and math.isfinite(h)) or w < 1.0 or h < 1.0:
        return None
    return int(w), int(h)


def _valid_model(model: CameraModel) -> bool:
    values = (model.fx_px, model.fy_px, model.cx_px, model.cy_px, *model.dist)
    return all(math.isfinite(float(v)) for v in values) and model.fx_px > 0 and model.fy_px > 0


def _valid_pose(r: np.ndarray, t: np.ndarray) -> bool:
    """A rotation with det +1 and a finite baseline of at least ``_BASELINE_MIN_M``."""
    if not (np.all(np.isfinite(r)) and np.all(np.isfinite(t))):
        return False
    if np.max(np.abs(r.T @ r - np.eye(3))) > _ROTATION_TOL or np.linalg.det(r) <= 0.0:
        return False
    return float(np.linalg.norm(t)) >= _BASELINE_MIN_M


class _Lenses:
    """The lens and the pose of each camera that the step can use."""

    def __init__(
        self,
        calibration: CameraCalibration | None,
        session_calibration: SessionCalibration | None,
        image_sizes: Mapping[Camera, tuple[int, int]] | None,
    ) -> None:
        given = dict(image_sizes or {})
        self.models: dict[Camera, CameraModel] = {}
        self.poses: dict[Camera, Pose] = {}
        #: The reason of each camera without a position: ``no_lens`` or ``no_pose``.
        self.missing: dict[Camera, str] = {}
        calibrated: dict[Camera, bool] = {}
        for cam in CAMERAS:
            model = None if calibration is None else calibration.cameras.get(cam)
            if model is not None and not _valid_model(model):
                model = None
            size = (model.width_px, model.height_px) if model is not None else None
            if cam in given:
                size = _size(given[cam])
            elif size is None:
                size = (IMAGE_WIDTH_PX, IMAGE_HEIGHT_PX)
            calibrated[cam] = model is not None and size == (model.width_px, model.height_px)
            if calibrated[cam] and model is not None:
                self.models[cam] = model
            elif size is not None:
                self.models[cam] = default_camera_model(cam, *size)
        self.nominal = not all(calibrated.values())
        stereo = False
        if not self.nominal and calibration is not None:
            t_b = calibration.t_unit_cam_b
            if session_calibration is not None and session_calibration.status != "fail":
                t_b = session_calibration.t_unit_cam_b
            pose_b = pose_of(calibration, "b", t_b)
            stereo = _valid_pose(*pose_b)
            if stereo:
                self.poses["b"] = pose_b
        self.stereo = stereo
        if "a" in self.models:
            self.poses["a"] = (np.eye(3), np.zeros(3))
        else:
            self.missing["a"] = "no_lens"
        if not stereo:
            self.missing["b"] = "no_pose" if "b" in self.models else "no_lens"


def _image_reason(
    obs: BallObservation,
    model: CameraModel,
    settings: AnalysisSettings,
    *,
    radius: bool,
    at_rest: bool = False,
) -> str:
    """The reason why an observation cannot give a position, or ``""``. ``radius``: the
    radius method also uses the uncertainty of ``r``."""
    values = (obs.x, obs.y, obs.r)
    if not all(math.isfinite(float(v)) for v in values) or not obs.r > 0.0:
        return "non_finite"
    sigmas = [centre_sigma_px(obs, settings)]
    if radius:
        sigmas.append(radius_sigma_px(obs, settings, at_rest))
    if not all(math.isfinite(s) for s in sigmas):
        return "non_finite"
    x, y, r = float(obs.x), float(obs.y), float(obs.r)
    w, h = model.width_px, model.height_px
    if not (-r <= x <= w - 1 + r and -r <= y <= h - 1 + r) or r > h / 2.0:
        return "outside_image"
    if max(sigmas) > r:
        return "large_sigma"
    return ""


def _in_range(p: np.ndarray, settings: AnalysisSettings) -> bool:
    d = float(np.linalg.norm(p))
    return settings.position_distance_min_m <= d <= settings.position_distance_max_m


def _stereo(
    lenses: _Lenses,
    images: Sequence[tuple[BallImage, BallImage]],
    settings: AnalysisSettings,
) -> list[tuple[BallPosition | None, str]]:
    """The stereo positions of pairs of images (a, b): a position, or ``None`` and the reason."""
    out: list[tuple[BallPosition | None, str]] = [(None, "") for _ in images]
    live = []
    for i, (a, b) in enumerate(images):
        reason = _image_reason(a.obs, lenses.models["a"], settings, radius=False) or (
            _image_reason(b.obs, lenses.models["b"], settings, radius=False)
        )
        if reason:
            out[i] = (None, reason)
        else:
            live.append(i)
    if not live:
        return out
    pairs = [images[i] for i in live]
    circles = [np.array([_circle(p[k].obs) for p in pairs]) for k in (0, 1)]
    sigmas = [np.array([centre_sigma_px(p[k].obs, settings) for p in pairs]) for k in (0, 1)]
    sol = triangulate_circles(
        (lenses.models["a"], lenses.models["b"]),
        (lenses.poses["a"], lenses.poses["b"]),
        circles,
        sigmas,
        angle_min_rad=math.radians(settings.stereo_angle_min_deg),
    )
    reproj = sol.reprojection_px
    for j, i in enumerate(live):
        a, b = images[i]
        if sol.reason[j]:
            out[i] = (None, str(sol.reason[j]))
            continue
        if not (
            sol.chi2[j] <= settings.reprojection_chi2_max
            and reproj[j] <= settings.reprojection_max_px
        ):
            out[i] = (None, "reprojection")
            continue
        if not _in_range(sol.p_unit_m[j], settings):
            out[i] = (None, "out_of_range")
            continue
        r_sig = [radius_sigma_px(im.obs, settings, im.at_rest) for im in (a, b)]
        rad = sol.radius_residual_px[j]
        radius_chi2 = float((rad[0] / r_sig[0]) ** 2 + (rad[1] / r_sig[1]) ** 2)
        out[i] = (
            BallPosition(
                flash=a.flash,
                t_us=a.t_us,
                p_unit_m=sol.p_unit_m[j].copy(),
                p_unit_cov=sol.p_unit_cov[j].copy(),
                method="stereo",
                reprojection_px=float(reproj[j]),
                frame=a.obs.frame,
                images={"a": a, "b": b},
                reprojection_chi2=float(sol.chi2[j]),
                radius_residual_px={"a": float(rad[0]), "b": float(rad[1])},
                radius_chi2=radius_chi2,
                radius_contradiction=bool(radius_chi2 > settings.radius_chi2_max),
            ),
            "",
        )
    return out


def _radius(
    lenses: _Lenses, cam: Camera, images: Sequence[BallImage], settings: AnalysisSettings
) -> list[tuple[BallPosition | None, str]]:
    """The radius positions of images of one camera: a position, or ``None`` and the reason."""
    if cam in lenses.missing:
        return [(None, lenses.missing[cam]) for _ in images]
    out: list[tuple[BallPosition | None, str]] = [(None, "") for _ in images]
    live = []
    for i, im in enumerate(images):
        reason = _image_reason(
            im.obs, lenses.models[cam], settings, radius=True, at_rest=im.at_rest
        )
        if reason:
            out[i] = (None, reason)
        else:
            live.append(i)
    if not live:
        return out
    circles = np.array([_circle(images[i].obs) for i in live])
    sig = np.array(
        [
            [
                centre_sigma_px(images[i].obs, settings),
                centre_sigma_px(images[i].obs, settings),
                radius_sigma_px(images[i].obs, settings, images[i].at_rest),
            ]
            for i in live
        ]
    )
    sol = radius_points(lenses.models[cam], lenses.poses[cam], circles, sig)
    for j, i in enumerate(live):
        im = images[i]
        if sol.reason[j]:
            out[i] = (None, str(sol.reason[j]))
            continue
        if not _in_range(sol.p_unit_m[j], settings):
            out[i] = (None, "out_of_range")
            continue
        out[i] = (
            BallPosition(
                flash=im.flash,
                t_us=im.t_us,
                p_unit_m=sol.p_unit_m[j].copy(),
                p_unit_cov=sol.p_unit_cov[j].copy(),
                method="radius",
                reprojection_px=None,
                frame=im.obs.frame,
                images={cam: im},
            ),
            "",
        )
    return out


def _order(p: BallPosition) -> tuple[int, float]:
    return (p.frame, -math.inf if p.t_us is None else p.t_us)


def _timed(im: BallImage) -> bool:
    """A moving image with a flash number and a time."""
    return not im.at_rest and im.flash is not None and im.t_us is not None


def _at_rest(
    association: Association,
    lenses: _Lenses,
    session_calibration: SessionCalibration | None,
    settings: AnalysisSettings,
    failures: list[PositionFailure],
) -> BallAtRest:
    """Section 8.3 step 6: stereo if the two cameras show the ball at rest, else radius (the
    camera with the smaller uncertainty)."""
    rest = {c: association.at_rest.get(c) for c in CAMERAS}
    circles = {
        c: (None if im is None else Circle(im.obs.x, im.obs.y, im.obs.r)) for c, im in rest.items()
    }
    chosen: BallPosition | None = None
    a, b = rest["a"], rest["b"]
    if a is not None and b is not None and lenses.stereo:
        pos, reason = _stereo(lenses, [(a, b)], settings)[0]
        if pos is None:
            failures.append(PositionFailure(a.obs.frame, None, ("a", "b"), reason))  # type: ignore[arg-type]
        chosen = pos
    if chosen is None:
        options = []
        for cam, im in rest.items():
            if im is None:
                continue
            pos, reason = _radius(lenses, cam, [im], settings)[0]
            if pos is None:
                failures.append(PositionFailure(im.obs.frame, None, (cam,), reason))  # type: ignore[arg-type]
            else:
                options.append(pos)
        if options:
            chosen = min(options, key=lambda p: p.uncertainty_m)
    if chosen is None:
        return BallAtRest(
            p_unit_m=None,
            p_unit_cov=None,
            p_fixture_m=None,
            status="none",
            method=None,
            circles=circles,
            flashes_at_rest=association.flashes_at_rest,
        )
    p_fixture = None
    if session_calibration is not None and session_calibration.status != "fail":
        with np.errstate(invalid="ignore", over="ignore"):
            p_fixture = np.asarray(session_calibration.R_unit_fixture).T @ (
                chosen.p_unit_m - session_calibration.t_unit_fixture
            )
        if not np.all(np.isfinite(p_fixture)):
            p_fixture = None  # a session calibration with values that are not finite
    return BallAtRest(
        p_unit_m=chosen.p_unit_m,
        p_unit_cov=chosen.p_unit_cov,
        p_fixture_m=p_fixture,
        status="measured" if chosen.method == "stereo" else "estimated",
        method=chosen.method,
        circles=circles,
        flashes_at_rest=association.flashes_at_rest,
        reprojection_px=chosen.reprojection_px,
        radius_residual_px=dict(chosen.radius_residual_px),
        radius_contradiction=chosen.radius_contradiction,
    )


def position(
    association: Association,
    calibration: CameraCalibration | None,
    session_calibration: SessionCalibration | None = None,
    *,
    image_sizes: Mapping[Camera, tuple[int, int]] | None = None,
    settings: AnalysisSettings | None = None,
) -> BallPositions:
    """Step 3 (vision-design.md section 8.3): the positions of the ball in the unit frame.

    ``calibration``: the camera calibration (``None``: the default lens and the radius method
    of camera A). ``session_calibration``: if it applies, its ``t_unit_cam_b`` replaces the
    value of the camera calibration (section 8.3 step 2), and it gives ``p_fixture_m`` of the
    ball at rest. A session calibration with the status ``"fail"`` is not used (section 6.6).
    ``image_sizes``: the size (width, height) of the frames of each camera; the calibration of
    a camera of another size is not used (section 11.4). Keys other than ``"a"`` and ``"b"``
    are ignored; a size that is not positive gives the camera no lens (``no_lens``).
    """
    settings = settings or AnalysisSettings()
    lenses = _Lenses(calibration, session_calibration, image_sizes)
    failures: list[PositionFailure] = []

    def fail(frame: int, flash: int | None, cams: tuple[Camera, ...], reason: str) -> None:
        failures.append(PositionFailure(frame, flash, cams, reason))  # type: ignore[arg-type]

    # Stereo positions of the pairs. One position for each flash: the smallest chi-square.
    stereo: list[BallPosition] = []
    if lenses.stereo:
        pairs: list[StereoPair] = []
        for pair in association.pairs:
            if _timed(pair.a) and _timed(pair.b):
                pairs.append(pair)
            else:
                fail(pair.frame, pair.flash, ("a", "b"), "no_flash")
        best: dict[tuple[int, int | None], BallPosition] = {}
        for pair, (pos, reason) in zip(
            pairs, _stereo(lenses, [(p.a, p.b) for p in pairs], settings), strict=True
        ):
            if pos is None:
                fail(pair.frame, pair.flash, ("a", "b"), reason)
                continue
            key = (pos.frame, pos.flash)
            old = best.get(key)
            if old is None:
                best[key] = pos
                continue
            if float(pos.reprojection_chi2 or 0.0) < float(old.reprojection_chi2 or 0.0):
                best[key] = pos
            fail(pair.frame, pair.flash, ("a", "b"), "duplicate")
        stereo = list(best.values())

    # Radius positions of all the moving images of each camera. One for each flash: the first.
    single: dict[Camera, list[BallPosition]] = {}
    for cam in CAMERAS:
        images = []
        for im in association.moving.get(cam, ()):
            if _timed(im):
                images.append(im)
            else:
                fail(im.obs.frame, im.flash, (cam,), "no_flash")
        single[cam] = []
        seen: set[tuple[int, int | None]] = set()
        for im, (pos, reason) in zip(images, _radius(lenses, cam, images, settings), strict=True):
            if pos is None:
                fail(im.obs.frame, im.flash, (cam,), reason)
            elif (pos.frame, pos.flash) in seen:
                fail(im.obs.frame, im.flash, (cam,), "duplicate")
            else:
                seen.add((pos.frame, pos.flash))
                single[cam].append(pos)

    # Step 5: the selection. One method in ``moving``.
    radius_camera: Camera | None = None
    if len(stereo) >= 2:
        method = "stereo"
        moving = sorted(stereo, key=_order)
        done = {(p.frame, p.flash) for p in stereo}
        unused = [p for cam in CAMERAS for p in single[cam] if (p.frame, p.flash) not in done]
    else:
        counts = {cam: len(single[cam]) for cam in CAMERAS}
        chosen: Camera = "a" if counts["a"] >= counts["b"] else "b"
        moving = sorted(single[chosen], key=_order)
        method = "radius" if moving else "none"
        radius_camera = chosen if moving else None
        other: Camera = "b" if chosen == "a" else "a"
        unused = list(stereo) + single[other] + ([] if moving else single[chosen])
    unused.sort(key=_order)

    at_rest = _at_rest(association, lenses, session_calibration, settings, failures)
    return BallPositions(
        moving=tuple(moving),
        at_rest=at_rest,
        method=method,  # type: ignore[arg-type]
        radius_camera=radius_camera,
        unused=tuple(unused),
        failures=tuple(failures),
        nominal_lens=lenses.nominal,
        too_few_positions=len(moving) < 2,
        ambiguous=bool(association.ambiguous),
        ambiguous_reasons=tuple(getattr(association, "reasons", ())),
    )


def camera_lenses(
    calibration: CameraCalibration | None,
    session_calibration: SessionCalibration | None = None,
    image_sizes: Mapping[Camera, tuple[int, int]] | None = None,
) -> dict[Camera, tuple[CameraModel, Pose]]:
    """The lens and the pose of each camera that the position step uses, with the same rules
    as ``position`` (the default lens for a camera without a calibration of its image size).
    A camera without a pose (camera B without stereo) is not in the result. The quality step
    uses it for the flag ``club_overlap`` (section 10.1, task V4-T5)."""
    lenses = _Lenses(calibration, session_calibration, image_sizes)
    return {
        cam: (lenses.models[cam], lenses.poses[cam])
        for cam in CAMERAS
        if cam in lenses.models and cam in lenses.poses
    }


__all__ = ["camera_lenses", "centre_sigma_px", "position", "radius_sigma_px"]
