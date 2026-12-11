"""Step 3 of the analysis: the position of the ball at each flash (vision-design.md section 8.3).

Task V4-T3 (issue #85). Input: the ``Association`` of step 2 and the camera calibration (or
``None``). Output: ``BallPositions``. The geometry is in ``flopshot.analysis.geometry``
(``triangulate_circles``, ``radius_points``, ``ball_circles``).

- **Stereo** (section 8.3 step 2): each ``StereoPair`` gives a position from the two circles.
  The first value is the mid-point of the two lines of sight (with the sphere correction of
  step 1), then Gauss-Newton iterations of the reprojection error of the two centres. The
  radius does not go into the stereo position: the step gives its difference from the radius
  that the position predicts as a check for the quality step.
- **Radius** (step 3): one circle gives the distance ``BALL_RADIUS_M / sin(alpha)`` along the
  line of sight. It is less accurate in depth (section 9.5).
- **Covariance** (step 4): the uncertainty of ``x`` and ``y`` is
  ``max(centre_sigma_px, centre_sigma_floor_px)``, the uncertainty of ``r`` is
  ``max(r_sigma_px, centre_sigma_floor_px)``. The step propagates them through the
  calculation.
- **Selection** (step 5): with 2 or more stereo positions, ``moving`` has only the stereo
  positions. Else it has the radius positions of the camera with more positions (camera A if
  equal). The other positions go to ``BallPositions.unused``.
- **Ball at rest** (step 6): stereo if the two cameras show it, else radius.

A failure is a result (section 4.3): a degenerate image or pair gives a ``PositionFailure``
with its reason, never an exception. A stereo position with an RMS reprojection error of more
than ``reprojection_max_px`` is removed (section 8.3, cases that fail); its images then give
radius positions in ``unused``.

Without a camera calibration, or with a calibration of another image size, the step uses the
nominal lens without distortion (section 11.4) and the radius method of camera A only: the
position of camera B in the unit frame is not known (``no_pose``).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

import numpy as np

from flopshot.analysis.calibration import CameraCalibration, CameraModel, SessionCalibration
from flopshot.analysis.geometry import (
    Pose,
    nominal_camera_model,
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


def _finite_max(value: float, floor: float) -> float:
    """``max(value, floor)``, NaN if ``value`` is not a finite number (the step then gives the
    failure ``non_finite``, it does not hide the bad value behind the floor)."""
    v = float(value)
    return max(v, floor) if math.isfinite(v) else math.nan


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


class _Lenses:
    """The lens and the pose of each camera that the step can use."""

    def __init__(
        self,
        calibration: CameraCalibration | None,
        session_calibration: SessionCalibration | None,
        image_sizes: Mapping[Camera, tuple[int, int]] | None,
    ) -> None:
        sizes = dict(image_sizes or {})
        usable = calibration is not None and all(c in calibration.cameras for c in CAMERAS)
        if usable and calibration is not None:
            for cam, (w, h) in sizes.items():
                model = calibration.cameras[cam]
                if (model.width_px, model.height_px) != (int(w), int(h)):
                    usable = False
        self.nominal = not usable
        self.models: dict[Camera, CameraModel] = {}
        self.poses: dict[Camera, Pose] = {}
        if usable and calibration is not None:
            t_b = calibration.t_unit_cam_b
            if session_calibration is not None and session_calibration.status != "fail":
                t_b = session_calibration.t_unit_cam_b
            for cam in CAMERAS:
                self.models[cam] = calibration.cameras[cam]
                self.poses[cam] = pose_of(calibration, cam, t_b)
        else:
            w, h = sizes.get("a", (IMAGE_WIDTH_PX, IMAGE_HEIGHT_PX))
            self.models["a"] = nominal_camera_model(int(w), int(h))
            self.poses["a"] = (np.eye(3), np.zeros(3))

    @property
    def stereo(self) -> bool:
        return not self.nominal


def _stereo(
    lenses: _Lenses,
    images: Sequence[tuple[BallImage, BallImage]],
    settings: AnalysisSettings,
) -> list[tuple[BallPosition | None, str]]:
    """The stereo positions of pairs of images (a, b): a position, or ``None`` and the reason."""
    if not images:
        return []
    circles = [np.array([_circle(p[k].obs) for p in images]) for k in (0, 1)]
    sigmas = [np.array([centre_sigma_px(p[k].obs, settings) for p in images]) for k in (0, 1)]
    sol = triangulate_circles(
        (lenses.models["a"], lenses.models["b"]),
        (lenses.poses["a"], lenses.poses["b"]),
        circles,
        sigmas,
        angle_min_rad=math.radians(settings.stereo_angle_min_deg),
    )
    reproj = sol.reprojection_px
    out: list[tuple[BallPosition | None, str]] = []
    for i, (a, b) in enumerate(images):
        if sol.reason[i]:
            out.append((None, str(sol.reason[i])))
            continue
        if not reproj[i] <= settings.reprojection_max_px:
            out.append((None, "reprojection"))
            continue
        r_sig = [radius_sigma_px(im.obs, settings, im.at_rest) for im in (a, b)]
        rad = sol.radius_residual_px[i]
        out.append(
            (
                BallPosition(
                    flash=a.flash,
                    t_us=a.t_us,
                    p_unit_m=sol.p_unit_m[i].copy(),
                    p_unit_cov=sol.p_unit_cov[i].copy(),
                    method="stereo",
                    reprojection_px=float(reproj[i]),
                    frame=a.obs.frame,
                    images={"a": a, "b": b},
                    reprojection_chi2=float(sol.chi2[i]),
                    radius_residual_px={"a": float(rad[0]), "b": float(rad[1])},
                    radius_chi2=float((rad[0] / r_sig[0]) ** 2 + (rad[1] / r_sig[1]) ** 2),
                ),
                "",
            )
        )
    return out


def _radius(
    lenses: _Lenses, cam: Camera, images: Sequence[BallImage], settings: AnalysisSettings
) -> list[tuple[BallPosition | None, str]]:
    """The radius positions of images of one camera: a position, or ``None`` and the reason."""
    if not images:
        return []
    if cam not in lenses.models:
        return [(None, "no_pose") for _ in images]
    circles = np.array([_circle(im.obs) for im in images])
    sig = np.array(
        [
            [
                centre_sigma_px(im.obs, settings),
                centre_sigma_px(im.obs, settings),
                radius_sigma_px(im.obs, settings, im.at_rest),
            ]
            for im in images
        ]
    )
    sol = radius_points(lenses.models[cam], lenses.poses[cam], circles, sig)
    out: list[tuple[BallPosition | None, str]] = []
    for i, im in enumerate(images):
        if sol.reason[i]:
            out.append((None, str(sol.reason[i])))
            continue
        out.append(
            (
                BallPosition(
                    flash=im.flash,
                    t_us=im.t_us,
                    p_unit_m=sol.p_unit_m[i].copy(),
                    p_unit_cov=sol.p_unit_cov[i].copy(),
                    method="radius",
                    reprojection_px=None,
                    frame=im.obs.frame,
                    images={cam: im},
                ),
                "",
            )
        )
    return out


def _order(p: BallPosition) -> tuple[int, float]:
    return (p.frame, -math.inf if p.t_us is None else p.t_us)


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
        p_fixture = session_calibration.R_unit_fixture.T @ (
            chosen.p_unit_m - session_calibration.t_unit_fixture
        )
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

    ``calibration``: the camera calibration (``None``: the nominal lens and the radius method
    of camera A). ``session_calibration``: if it applies, its ``t_unit_cam_b`` replaces the
    value of the camera calibration (section 8.3 step 2), and it gives ``p_fixture_m`` of the
    ball at rest. A session calibration with the status ``"fail"`` is not used (section 6.6).
    ``image_sizes``: the size (width, height) of the frames of each camera; a calibration of
    another size is not used (section 11.4).
    """
    settings = settings or AnalysisSettings()
    lenses = _Lenses(calibration, session_calibration, image_sizes)
    failures: list[PositionFailure] = []

    # Stereo positions of the pairs.
    stereo: list[BallPosition] = []
    if lenses.stereo:
        pairs: Sequence[StereoPair] = association.pairs
        for pair, (pos, reason) in zip(
            pairs, _stereo(lenses, [(p.a, p.b) for p in pairs], settings), strict=True
        ):
            if pos is None:
                failures.append(PositionFailure(pair.frame, pair.flash, ("a", "b"), reason))  # type: ignore[arg-type]
            else:
                stereo.append(pos)

    # Radius positions of all the moving images of each camera.
    single: dict[Camera, list[BallPosition]] = {}
    for cam in CAMERAS:
        images = tuple(association.moving.get(cam, ()))
        single[cam] = []
        for im, (pos, reason) in zip(images, _radius(lenses, cam, images, settings), strict=True):
            if pos is None:
                failures.append(PositionFailure(im.obs.frame, im.flash, (cam,), reason))  # type: ignore[arg-type]
            else:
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
        best: Camera = "a" if counts["a"] >= counts["b"] else "b"
        moving = sorted(single[best], key=_order)
        method = "radius" if moving else "none"
        radius_camera = best if moving else None
        other: Camera = "b" if best == "a" else "a"
        unused = list(stereo) + single[other] + ([] if moving else single[best])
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
    )


__all__ = ["centre_sigma_px", "position", "radius_sigma_px"]
