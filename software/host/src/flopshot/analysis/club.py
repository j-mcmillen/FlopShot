"""Step 6 of the analysis: the club speed and the impact time (vision-design.md section 8.6).

Task V6-T2 (issue #95). Input: the ``Association`` of step 2 (its club images), the
``BallFit`` of step 4, the ball at rest of step 3, the calibrations, the impact time of the
microphone and the radar values. Output: ``ClubResult``.

1. **Conditions.** Without an association or a ball at rest (a position of the ball at rest)
   the step gives no club speed (``no_ball_at_rest``): the ball at rest gives the frame, the
   direction "before" and the depth of the method ``"ball_depth"``.
2. **The flashes before the impact.** ``impact_us = launch_us - impact_before_launch_us``
   (section 8.6 step 5), with ``launch_us`` of a fit with the status ``ok``. The flashes of the
   frame of the ball at rest with ``t_us < impact_us`` are before the impact. Without a launch
   time: the first ``flashes_at_rest`` flashes of the frame, and ``impact_us`` is ``None``.
   Without both: no club speed (``no_launch``).
3. **The club images before the impact, in each camera.** The direction ``u`` of the movement
   in the image: from the centre of the ball at rest to the first moving ball image of the
   camera (else the direction of the other camera, else +x). The candidates are the club
   observations of the frame with a confidence of ``club_confidence_min`` or more and
   ``s = (p - rest) . u < -club_before_margin_radii x r_rest``. The candidate with the largest
   ``s`` (the nearest to the ball) gets the last flash before the impact, the next the flash
   before it, and so on. ``ClubImage.flash`` of the associate step is not used: it is not
   correct when the frame also has club images after the impact.
4. **Positions.** ``"stereo"``: the mid-point of the two lines of sight, with the epipolar
   check ``club_epipolar_max_px``, only if the last 2 flashes before the impact have a club
   image in the two cameras and a stereo point. Else ``"ball_depth"`` of camera A (if it has 2
   club images or more), else of camera B: the point on the line of sight at the depth (the
   ``z`` of the camera frame) of the ball at rest (assumption A8). One method only.
5. **Speed.** ``v = (p_k - p_(k-1)) / (t_k - t_(k-1))`` of the last 2 points. With 3 points or
   more, and the speeds of the last two intervals within ``club_spacing_tolerance``: the
   straight-line fit of the last 3.
6. **Uncertainty.** The numeric Jacobian of the velocity against each image coordinate
   (standard uncertainty ``club_point_sigma_px``), and for ``"ball_depth"`` against one depth
   offset that all points share (``club_depth_sigma_m``: the depth error is the same for the
   points, and it scales the displacement). For ``"stereo"`` the relative scale uncertainty of
   the session calibration (``scale_error_ratio_sigma``) adds to the speed, as for the ball.
7. **Times.** ``impact_sigma_us = hypot(launch_sigma_us, impact_before_launch_sigma_us)``.
   ``mic_difference_us = impact_us - mic_impact_us``.
8. **Radar.** ``radar_club_difference = (club speed - radar club speed) / radar club speed``,
   ``radar_ball_difference`` the same with the ball speed of the fit. ``club_differences``
   sets the null rules of ``analysis.json`` (section 12.7 of the shot record format) after the
   quality step.

A failure is a result (``ClubResult.reason``), never an exception.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace

import numpy as np

from flopshot.analysis.calibration import CameraCalibration, CameraModel, SessionCalibration
from flopshot.analysis.geometry import Pose, epipolar_distance_px, rays_cam
from flopshot.analysis.position import _Lenses
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    CAMERAS,
    Association,
    BallAtRest,
    BallFit,
    Camera,
    ClubMethod,
    ClubPosition,
    ClubReason,
    ClubResult,
    Flash,
    Quality,
    RadarValues,
)

#: The steps of the numeric derivatives: of an image coordinate (px) and of the depth (m).
_STEP_PX = 0.01
_STEP_M = 1e-4

_TEXT: dict[str, str] = {
    "no_ball_at_rest": "No ball at rest: no club speed from the images.",
    "no_launch": "No launch time and no count of the flashes before the impact: no club speed.",
    "few_club_images": (
        "Fewer than 2 club head images before the impact: no club speed from the images."
    ),
    "no_lens": "No usable lens for the club points: no club speed.",
    "no_pose": "No position of camera B for its club points: no club speed.",
    "parallel": "The lines of sight of the club points are almost parallel: no club speed.",
    "behind_camera": "A club point is not in front of the camera: no club speed.",
    "epipolar": "The club points of the two cameras do not agree (epipolar): no club speed.",
    "non_finite": "A club value is not a finite number: no club speed.",
}


def _num(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float | np.integer | np.floating):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


# ---------------------------------------------------------------- selection (steps 2 and 3)


def _rest_frame(association: Association) -> int | None:
    for cam in CAMERAS:
        image = association.at_rest.get(cam)
        if image is not None:
            return int(image.obs.frame)
    return None


def _before_flashes(
    association: Association, frame: int, impact_us: float | None
) -> list[Flash] | None:
    """The flashes of the frame before the impact, in the sequence of the time. ``None`` if
    not known (no impact time and no count of the flashes at rest)."""
    flashes = sorted((f for f in association.flashes if f.frame == frame), key=lambda f: f.t_us)
    if impact_us is not None:
        return [f for f in flashes if f.t_us < impact_us]
    k = association.flashes_at_rest
    if k is None or isinstance(k, bool) or k < 0:
        return None
    return flashes[: int(k)]


def _directions(association: Association, frame: int) -> dict[Camera, np.ndarray]:
    """The unit direction of the movement of the ball in each image (step 3)."""
    own: dict[Camera, np.ndarray] = {}
    for cam in CAMERAS:
        rest = association.at_rest.get(cam)
        if rest is None:
            continue
        moving = [m for m in association.moving.get(cam, ()) if m.obs.frame == frame]
        if not moving:
            continue
        first = min(moving, key=lambda m: math.inf if m.t_us is None else m.t_us)
        d = np.array([first.obs.x - rest.obs.x, first.obs.y - rest.obs.y], dtype=np.float64)
        n = float(np.linalg.norm(d))
        if math.isfinite(n) and n > 1e-9:
            own[cam] = d / n
    out: dict[Camera, np.ndarray] = {}
    for cam in CAMERAS:
        other: Camera = "b" if cam == "a" else "a"
        out[cam] = own.get(cam, own.get(other, np.array([1.0, 0.0])))
    return out


def _select(
    association: Association,
    frame: int,
    before: Sequence[Flash],
    settings: AnalysisSettings,
) -> dict[Camera, dict[int, tuple[float, float]]]:
    """Step 3: for each camera with a ball at rest, the club point (x, y) of each flash before
    the impact that got a club image (key: the index of the flash in ``before``)."""
    directions = _directions(association, frame)
    out: dict[Camera, dict[int, tuple[float, float]]] = {}
    for cam in CAMERAS:
        rest = association.at_rest.get(cam)
        if rest is None:
            continue
        rx, ry, rr = float(rest.obs.x), float(rest.obs.y), float(rest.obs.r)
        if not (math.isfinite(rx) and math.isfinite(ry) and math.isfinite(rr) and rr > 0.0):
            continue
        u = directions[cam]
        limit = -settings.club_before_margin_radii * rr
        candidates: list[tuple[float, float, float]] = []
        for image in association.club.get(cam, ()):
            obs = image.obs
            if obs.frame != frame:
                continue
            conf = _num(obs.confidence)
            x, y = _num(obs.x), _num(obs.y)
            if conf is None or conf < settings.club_confidence_min or x is None or y is None:
                continue
            s = (x - rx) * u[0] + (y - ry) * u[1]
            if s < limit:
                candidates.append((s, x, y))
        candidates.sort(key=lambda c: -c[0])
        mine: dict[int, tuple[float, float]] = {}
        for j, (_, x, y) in enumerate(candidates[: len(before)]):
            mine[len(before) - 1 - j] = (x, y)
        out[cam] = mine
    return out


# ---------------------------------------------------------------- positions (step 4)


def _ray(model: CameraModel, x: float, y: float) -> np.ndarray:
    dx, dy, dz = rays_cam(model, np.array([x]), np.array([y]))
    return np.array([float(dx[0]), float(dy[0]), float(dz[0])])


def _stereo_point(
    models: tuple[CameraModel, CameraModel],
    pose_b: Pose,
    xy_a: tuple[float, float],
    xy_b: tuple[float, float],
    angle_min_rad: float,
) -> tuple[np.ndarray | None, str]:
    """The mid-point of the two lines of sight (unit frame), or ``None`` and the reason."""
    da = _ray(models[0], *xy_a)
    db = pose_b[0] @ _ray(models[1], *xy_b)
    if not (np.all(np.isfinite(da)) and np.all(np.isfinite(db))):
        return None, "non_finite"
    t_b = pose_b[1]
    b = float(da @ db)
    if math.acos(min(1.0, abs(b))) < angle_min_rad:
        return None, "parallel"
    w0 = -t_b  # origin of A (0) minus origin of B
    d = float(da @ w0)
    e = float(db @ w0)
    den = 1.0 - b * b
    s = (b * e - d) / den
    t = (e - b * d) / den
    if not (s > 0.0 and t > 0.0):
        return None, "behind_camera"
    p = 0.5 * (s * da + (t_b + t * db))
    return (p, "") if np.all(np.isfinite(p)) else (None, "non_finite")


def _depth_point(
    model: CameraModel, pose: Pose, xy: tuple[float, float], z_m: float
) -> tuple[np.ndarray | None, str]:
    """The point of the line of sight with the camera-frame depth ``z_m`` (unit frame)."""
    d = _ray(model, *xy)
    if not np.all(np.isfinite(d)) or not math.isfinite(z_m):
        return None, "non_finite"
    if d[2] <= 0.0 or z_m <= 0.0:
        return None, "behind_camera"
    p = pose[0] @ (d * (z_m / d[2])) + pose[1]
    return (p, "") if np.all(np.isfinite(p)) else (None, "non_finite")


def _rest_depth(at_rest: BallAtRest, pose: Pose) -> float | None:
    """The z of the centre of the ball at rest in the frame of a camera (m)."""
    if at_rest.p_unit_m is None:
        return None
    p = np.asarray(at_rest.p_unit_m, dtype=np.float64).reshape(3)
    z = float((pose[0].T @ (p - pose[1]))[2])
    return z if math.isfinite(z) else None


# ---------------------------------------------------------------- speed (steps 5 and 6)


def _velocity(points: Sequence[np.ndarray], times_s: Sequence[float], fit3: bool) -> np.ndarray:
    """The velocity of the last 2 points, or the straight-line fit of the last 3."""
    if not fit3:
        return (points[-1] - points[-2]) / (times_s[-1] - times_s[-2])
    t = np.asarray(times_s[-3:], dtype=np.float64)
    p = np.asarray(points[-3:], dtype=np.float64)
    tc = t - t.mean()
    return (tc[:, None] * (p - p.mean(axis=0))).sum(axis=0) / float(tc @ tc)


def _fit3(points: Sequence[np.ndarray], times_s: Sequence[float], tolerance: float) -> bool:
    """True if 3 points or more exist and the speeds of the last two intervals agree."""
    if len(points) < 3:
        return False
    s1 = float(np.linalg.norm(points[-2] - points[-3])) / (times_s[-2] - times_s[-3])
    s2 = float(np.linalg.norm(points[-1] - points[-2])) / (times_s[-1] - times_s[-2])
    top = max(s1, s2)
    return top > 0.0 and abs(s1 - s2) <= tolerance * top


def _jacobian(
    f: Callable[[np.ndarray], np.ndarray], x0: np.ndarray, steps: np.ndarray
) -> np.ndarray | None:
    """The central-difference Jacobian of ``f`` at ``x0``; ``None`` if a value is not finite."""
    cols = []
    for i, h in enumerate(steps):
        up, down = x0.copy(), x0.copy()
        up[i] += h
        down[i] -= h
        fu, fd = f(up), f(down)
        if fu is None or fd is None:
            return None
        cols.append((fu - fd) / (2.0 * h))
    jac = np.stack(cols, axis=1)
    return jac if np.all(np.isfinite(jac)) else None


class _Model:
    """The club points of one method as a function of the image coordinates (and, for
    ``"ball_depth"``, of one depth offset): the base of the speed and of its Jacobian."""

    def __init__(
        self,
        method: ClubMethod,
        cams: tuple[Camera, ...],
        lenses: _Lenses,
        flashes: Sequence[int],
        xy: Mapping[Camera, Mapping[int, tuple[float, float]]],
        z_rest: float | None,
        settings: AnalysisSettings,
    ) -> None:
        self.method = method
        self.cams = cams
        self.lenses = lenses
        self.flashes = list(flashes)
        self.z_rest = z_rest
        self.settings = settings
        values = [c for j in self.flashes for cam in cams for c in xy[cam][j]]
        if method == "ball_depth":
            values.append(0.0)
        self.x0 = np.array(values, dtype=np.float64)
        self.sigmas = np.full(self.x0.size, settings.club_point_sigma_px)
        self.steps = np.full(self.x0.size, _STEP_PX)
        if method == "ball_depth":
            self.sigmas[-1] = settings.club_depth_sigma_m
            self.steps[-1] = _STEP_M
        self.per_flash = 2 * len(cams)

    def point(self, x: np.ndarray, i: int) -> tuple[np.ndarray | None, str]:
        """The point of the flash ``self.flashes[i]`` from the parameter vector ``x``."""
        k = i * self.per_flash
        if self.method == "stereo":
            models = (self.lenses.models["a"], self.lenses.models["b"])
            return _stereo_point(
                models,
                self.lenses.poses["b"],
                (float(x[k]), float(x[k + 1])),
                (float(x[k + 2]), float(x[k + 3])),
                math.radians(self.settings.stereo_angle_min_deg),
            )
        cam = self.cams[0]
        z = float(self.z_rest) + float(x[-1])  # type: ignore[arg-type]
        return _depth_point(
            self.lenses.models[cam], self.lenses.poses[cam], (float(x[k]), float(x[k + 1])), z
        )

    def points(self, x: np.ndarray) -> list[np.ndarray] | None:
        out = []
        for i in range(len(self.flashes)):
            p, _ = self.point(x, i)
            if p is None:
                return None
            out.append(p)
        return out

    def point_cov(self, i: int) -> np.ndarray | None:
        """The covariance of the point of one flash from its own parameters (m^2)."""
        idx = list(range(i * self.per_flash, (i + 1) * self.per_flash))
        if self.method == "ball_depth":
            idx.append(self.x0.size - 1)

        def f(sub: np.ndarray) -> np.ndarray | None:
            x = self.x0.copy()
            x[idx] = sub
            return self.point(x, i)[0]

        jac = _jacobian(f, self.x0[idx], self.steps[idx])
        if jac is None:
            return None
        return jac @ np.diag(self.sigmas[idx] ** 2) @ jac.T


# ---------------------------------------------------------------- the step


def _scale_sigma(session_calibration: SessionCalibration | None, method: str) -> float | None:
    """The relative scale uncertainty of stereo points (as ``pipeline._scale_sigma``)."""
    if method != "stereo" or session_calibration is None:
        return None
    value = _num(getattr(session_calibration, "scale_error_ratio_sigma", None))
    return value if value is not None and value >= 0.0 else None


def _ratio(value: float | None, reference: float | None) -> float | None:
    if value is None or reference is None or reference <= 0.0:
        return None
    r = (value - reference) / reference
    return r if math.isfinite(r) else None


def _times(
    fit: BallFit | None, mic_impact_us: float | None, settings: AnalysisSettings
) -> dict[str, float | None]:
    """``impact_us``, ``impact_sigma_us``, ``mic_impact_us`` and ``mic_difference_us``."""
    launch = _num(fit.launch_us) if fit is not None and fit.status == "ok" else None
    impact = None if launch is None else launch - settings.impact_before_launch_us
    sigma = None
    if impact is not None and fit is not None:
        launch_sigma = _num(fit.launch_sigma_us)
        if launch_sigma is not None:
            sigma = math.hypot(launch_sigma, settings.impact_before_launch_sigma_us)
    mic = _num(mic_impact_us)
    return {
        "impact_us": impact,
        "impact_sigma_us": sigma,
        "mic_impact_us": mic,
        "mic_difference_us": None if impact is None or mic is None else impact - mic,
    }


def club(
    association: Association | None,
    fit: BallFit | None,
    at_rest: BallAtRest | None,
    camera_calibration: CameraCalibration | None,
    session_calibration: SessionCalibration | None,
    *,
    image_sizes: Mapping[Camera, tuple[int, int]] | None,
    mic_impact_us: float | None,
    radar: RadarValues | None,
    settings: AnalysisSettings,
) -> ClubResult:
    """Step 6 (vision-design.md section 8.6): the club speed from the club images, the impact
    time and the differences to the microphone and the radar. See the module text."""
    times = _times(fit, mic_impact_us, settings)
    ball_speed = _num(fit.ball_speed_mps) if fit is not None and fit.status == "ok" else None
    radar_ball = _num(getattr(radar, "ball_speed_mps", None))
    base = ClubResult(
        impact_us=times["impact_us"],
        impact_sigma_us=times["impact_sigma_us"],
        mic_impact_us=times["mic_impact_us"],
        mic_difference_us=times["mic_difference_us"],
        radar_ball_difference=_ratio(ball_speed, radar_ball),
    )

    def fail(reason: ClubReason, images: Mapping[Camera, int] | None = None) -> ClubResult:
        return replace(base, reason=reason, text=_TEXT[reason], images_before=dict(images or {}))

    if (
        association is None
        or at_rest is None
        or at_rest.p_unit_m is None
        or not isinstance(association.at_rest, Mapping)
    ):
        return fail("no_ball_at_rest")
    frame = _rest_frame(association)
    if frame is None:
        return fail("no_ball_at_rest")
    before = _before_flashes(association, frame, times["impact_us"])
    if before is None:
        return fail("no_launch")
    xy = _select(association, frame, before, settings)
    counts = {cam: len(xy[cam]) for cam in xy}
    if all(n < 2 for n in counts.values()):
        return fail("few_club_images", counts)

    lenses = _Lenses(camera_calibration, session_calibration, image_sizes)
    times_s = [f.t_us * 1e-6 for f in before]
    last = len(before) - 1
    reason: ClubReason | None = None
    model: _Model | None = None
    flashes: list[int] = []

    # Stereo: the flashes with a club point in the two cameras, from the last one back.
    if lenses.stereo and counts.get("a", 0) >= 2 and counts.get("b", 0) >= 2:
        both = [j for j in range(last, -1, -1) if j in xy["a"] and j in xy["b"]]
        cal = camera_calibration
        ok: list[int] = []
        for j in both:
            p, why = _stereo_point(
                (lenses.models["a"], lenses.models["b"]),
                lenses.poses["b"],
                xy["a"][j],
                xy["b"][j],
                math.radians(settings.stereo_angle_min_deg),
            )
            if p is None:
                reason = reason or why  # type: ignore[assignment]
                break
            if cal is not None:
                epi_cal = replace(cal, t_unit_cam_b=lenses.poses["b"][1])
                da = _ray(lenses.models["a"], *xy["a"][j])
                db = _ray(lenses.models["b"], *xy["b"][j])
                epi = float(epipolar_distance_px(epi_cal, da, db)[0, 0])
                if not epi <= settings.club_epipolar_max_px:
                    reason = reason or "epipolar"
                    break
            ok.append(j)
        if len(ok) >= 2 and ok[0] == last:
            flashes = sorted(ok)
            model = _Model("stereo", CAMERAS, lenses, flashes, xy, None, settings)

    # Ball depth: camera A if it has 2 club points or more, else camera B.
    if model is None:
        for cam in CAMERAS:
            if counts.get(cam, 0) < 2:
                continue
            if cam in lenses.missing or cam not in lenses.poses:
                reason = reason or lenses.missing.get(cam, "no_pose")  # type: ignore[assignment]
                continue
            z = _rest_depth(at_rest, lenses.poses[cam])
            if z is None:
                reason = reason or "non_finite"
                continue
            mine = sorted(xy[cam])
            trial = _Model("ball_depth", (cam,), lenses, mine, xy, z, settings)
            pts_ok = True
            for i in range(len(mine)):
                p, why = trial.point(trial.x0, i)
                if p is None:
                    reason = reason or why  # type: ignore[assignment]
                    pts_ok = False
                    break
            if pts_ok:
                model, flashes = trial, mine
                break
    if model is None:
        return fail(reason or "non_finite", counts)

    ts = [times_s[j] for j in flashes]
    points = model.points(model.x0)
    if points is None:
        return fail("non_finite", counts)
    fit3 = _fit3(points, ts, settings.club_spacing_tolerance)

    def velocity(x: np.ndarray) -> np.ndarray | None:
        pts = model.points(x)
        return None if pts is None else _velocity(pts, ts, fit3)

    v = _velocity(points, ts, fit3)
    speed = float(np.linalg.norm(v))
    jac = _jacobian(velocity, model.x0, model.steps)
    if jac is None or not math.isfinite(speed) or speed <= 0.0:
        return fail("non_finite", counts)
    cov_v = jac @ np.diag(model.sigmas**2) @ jac.T
    u = v / speed
    var = float(u @ cov_v @ u)
    scale = _scale_sigma(session_calibration, model.method)
    if scale is not None:
        var += (scale * speed) ** 2
    sigma = math.sqrt(max(var, 0.0))
    if not math.isfinite(sigma):
        return fail("non_finite", counts)

    positions = []
    for i, j in enumerate(flashes):
        positions.append(
            ClubPosition(
                flash=int(before[j].flash),
                t_us=float(before[j].t_us),
                image_points={cam: xy[cam][j] for cam in model.cams},
                p_unit_m=points[i],
                p_unit_cov=model.point_cov(i),
                method=model.method,  # type: ignore[arg-type]
            )
        )
    radar_club = _num(getattr(radar, "club_speed_mps", None))
    used = 3 if fit3 else 2
    where = "the two cameras" if model.method == "stereo" else f"camera {model.cams[0].upper()}"
    return replace(
        base,
        club_speed_mps=speed,
        club_speed_sigma_mps=sigma,
        method=model.method,
        radar_club_difference=_ratio(speed, radar_club),
        camera=None if model.method == "stereo" else model.cams[0],
        v_unit_mps=v,
        positions=tuple(positions),
        images_before=counts,
        reason=None,
        text=f"Club speed from the last {used} club points before the impact ({where}).",
    )


def club_differences(
    club: ClubResult, q: Quality, fit: BallFit | None, radar: RadarValues | None
) -> ClubResult:
    """The null rules of ``analysis.json`` after the quality step (shot record format, section
    12.7): ``radar_club_difference`` is ``None`` if the club speed has the status ``none``,
    ``radar_ball_difference`` if the ball speed has the status ``none``; ``impact_us`` and
    ``mic_difference_us`` are ``None`` if the launch time has the status ``none``. A radar
    value that is ``None`` gives ``None`` (the radar status ``none``)."""
    values = q.values
    club_none = values["club_speed_mps"].status == "none"
    ball_none = values["ball_speed_mps"].status == "none"
    radar_club = _num(getattr(radar, "club_speed_mps", None))
    radar_ball = _num(getattr(radar, "ball_speed_mps", None))
    launch_none = q.launch_status == "none"
    return replace(
        club,
        radar_club_difference=None
        if club_none or radar_club is None
        else club.radar_club_difference,
        radar_ball_difference=None
        if ball_none or radar_ball is None
        else club.radar_ball_difference,
        impact_us=None if launch_none else club.impact_us,
        impact_sigma_us=None if launch_none else club.impact_sigma_us,
        mic_difference_us=None if launch_none else club.mic_difference_us,
    )


__all__ = ["club", "club_differences"]
