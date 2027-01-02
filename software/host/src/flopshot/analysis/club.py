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
3. **The club images before the impact and their flash numbers, in each camera.** The
   direction ``u`` of the movement in the image: from the centre of the ball at rest to the
   first moving ball image of the camera (else the direction of the other camera, else +x).
   The candidates are the club observations of the frame with a confidence of
   ``club_confidence_min`` or more whose box has its leading edge (the largest ``s = (p -
   rest) . u`` of its corners: the face side) more than ``club_before_margin_radii`` x
   ``r_rest`` behind the centre of the ball at rest. After the impact the face is ahead of the
   back of the ball; the centroid of a long head can still be far behind (review finding
   B1). In the sequence of ``s`` (nearest first), the candidates get the last flash before
   the impact, the flash before it, and so on, only if the numbers are certain:

   - With the impact time: the nearest image is the last flash only if its leading edge is
     not farther from the back of the ball than ``spacing x (impact - t_k) / (t_k -
     t_(k-1))`` + ``club_spacing_tolerance`` x the spacing (the spacing of the two nearest
     images). Else that image of the last flash is missing, and the nearest image is not
     used (the next pair is checked).
   - The count: the numbers are certain if each flash before the impact has one image, or if
     the images that are missing are outside the image (the position of the earlier flash,
     from the last spacing, is outside the image). A box that touches the edge of the image
     (a cut head) counts for the numbers but gives no point. Else only the nearest image has
     a certain number (with the impact time), or none.

   ``ClubImage.flash`` of the associate step is not used: it is not correct when the frame
   also has club images after the impact.
4. **Positions.** ``"stereo"``: the mid-point of the two lines of sight, only for the flashes
   whose numbers are certain in the two cameras (consecutive, from the latest one back, 2 or
   more), with the epipolar check ``epipolar_limit_px`` (the larger of
   ``club_epipolar_max_px`` and 4 sqrt(2) x ``club_point_sigma_px``). Else ``"ball_depth"``
   of camera A (2 certain points or more), else of camera B: the point of the line of sight
   on the vertical plane through the ball at rest along the target line (from the session
   calibration, else from the nominal orientation of section 8.5; assumption A8). One method
   only.
5. **Speed.** ``v = (p_k - p_(k-1)) / (t_k - t_(k-1))`` of the last 2 points: the mean speed
   of the last interval. With 3 points or more, and the speeds of the last two intervals
   within ``club_spacing_tolerance``: the straight-line fit of the last 3.
6. **Uncertainty.** The numeric Jacobian of the velocity against each image coordinate
   (standard uncertainty ``club_point_sigma_px``), and for ``"ball_depth"`` against two depth
   parameters of all the points: an offset from the plane (``club_depth_sigma_m``) and a
   change of the offset with the distance from the ball (``club_depth_slope_sigma``, with the
   aim uncertainty ``club_nominal_aim_sigma_deg`` of the nominal orientation added). For
   ``"stereo"`` the relative scale uncertainty of the session calibration
   (``scale_error_ratio_sigma``) adds to the speed, as for the ball.
7. **Times.** ``impact_sigma_us = hypot(launch_sigma_us, impact_before_launch_sigma_us)``.
   ``mic_difference_us = impact_us - mic_impact_us``.
8. **Radar.** ``radar_club_difference = (club speed - radar club speed) / radar club speed``,
   ``radar_ball_difference`` the same with the ball speed of the fit. ``club_differences``
   sets the null rules of ``analysis.json`` (section 12.7 of the shot record format) after the
   quality step.

**A stream window** (issue #514). With ``heads`` (``flopshot.analysis.clubframes``), steps 2 and 3
are not necessary: the flash and the time of each head are known, also for the club flashes, and
each head has points that are the same point of the club in each image (the face, the heel). The
points come from one part of the club, only from the heads before the impact: the leading edge of
the box obeys the rule of step 3, and the flash is before ``impact_us`` if that time is known. A
launch time is not necessary. The flashes of the points do not have to be consecutive. Steps 4 to 8
do not change, but the uncertainty of the speed of one camera is larger: it contains the depth of
the part (``_PART_DEPTH_SIGMA_M``), the turn of the cameras if no calibration tells it
(``_HEAD_AIM_SIGMA_DEG``), and the difference to the speed of the other part. ``ClubResult.part``
tells the part, ``ClubResult.warnings`` tells a change of the part, two parts with different
speeds, and flashes that are not certain. If no camera with heads gives 2 points, a camera
without a stream window uses steps 2 and 3.

A failure is a result (``ClubResult.reason``), never an exception.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace

import numpy as np

from flopshot.analysis.calibration import CameraCalibration, CameraModel, SessionCalibration
from flopshot.analysis.clubframes import ClubHead, HeadFlash, Part
from flopshot.analysis.geometry import Pose, epipolar_distance_px, rays_cam
from flopshot.analysis.lenses import Lenses, nominal_r_unit_fixture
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
#: A point of a club head nearer to the edge of the image than this (px) is cut.
_EDGE_PX = 6.0
_STEP_M = 1e-4
#: The speed of one camera from the heads of a stream window (issue #514). The standard uncertainty
#: of the depth of each part from the plane of the ball (m): the largest distance of a nominal
#: stereo calculation on 4 real shots (the heel is 33 mm to 75 mm behind the plane, the bright
#: edge of the face 25 mm to 45 mm in front of it).
_PART_DEPTH_SIGMA_M: Mapping[Part, float] = {"heel": 0.075, "face": 0.045}
#: The same, for the aim (degrees) if the plane is perpendicular to the axis of camera A, because
#: no calibration tells the angle between the cameras. The cameras of the bench are turned toward
#: each other by approximately 11.4 degrees each.
_HEAD_AIM_SIGMA_DEG = 12.0
#: The face and the heel give different speeds if the difference is larger than this part.
_PARTS_DIFFERENCE = 0.15

#: The texts of ``ClubResult.warnings``.
WARNING_TEXT: dict[str, str] = {
    "part_changed": "a club image near the impact shows only the other part of the club",
    "parts_disagree": "the face and the heel of the club give different speeds",
    "flash_shift": "the flash times of the club images are possibly wrong by one flash",
}

_TEXT: dict[str, str] = {
    "no_ball_at_rest": "No ball at rest: no club speed from the images.",
    "no_launch": "No launch time and no count of the flashes before the impact: no club speed.",
    "ambiguous": (
        "The flash numbers of the club head images before the impact are not certain: no "
        "club speed from the images."
    ),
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


@dataclass(frozen=True, slots=True)
class _Candidate:
    x: float
    y: float
    #: The centre along the direction of the movement, from the centre of the ball at rest.
    s: float
    #: The leading edge of the box (the largest ``s`` of its corners).
    lead: float
    #: The box touches the edge of the image: the head is cut, its centre is not the centre of
    #: the head. The image counts for the flash numbers, it gives no point.
    cut: bool


@dataclass(frozen=True, slots=True)
class _Selection:
    """The club points of one camera: the index of the flash in ``before`` to (x, y), only for
    the flash numbers that are certain; ``candidates``: the club images before the impact."""

    points: dict[int, tuple[float, float]]
    candidates: int
    observations: int


def _candidates(
    association: Association,
    cam: Camera,
    frame: int,
    u: np.ndarray,
    size: tuple[int, int] | None,
    settings: AnalysisSettings,
) -> tuple[list[_Candidate], int]:
    """The club images before the impact (the leading-edge rule of step 3), nearest to the
    ball first, and the number of club observations of the frame."""
    rest = association.at_rest[cam]
    assert rest is not None
    rx, ry, rr = float(rest.obs.x), float(rest.obs.y), float(rest.obs.r)
    limit = -settings.club_before_margin_radii * rr
    out: list[_Candidate] = []
    seen = 0
    for image in association.club.get(cam, ()):
        obs = image.obs
        if obs.frame != frame:
            continue
        seen += 1
        conf = _num(obs.confidence)
        values = [
            _num(v)
            for v in (obs.x, obs.y, obs.box_x_min, obs.box_y_min, obs.box_x_max, obs.box_y_max)
        ]
        if conf is None or conf < settings.club_confidence_min or any(v is None for v in values):
            continue
        x, y, bx0, by0, bx1, by1 = (float(v) for v in values)  # type: ignore[arg-type]
        cut = False
        if size is not None:
            w, h = size
            cut = bx0 <= 0.0 or by0 <= 0.0 or bx1 >= w - 1.0 or by1 >= h - 1.0
        s = (x - rx) * u[0] + (y - ry) * u[1]
        lead = max((cx - rx) * u[0] + (cy - ry) * u[1] for cx in (bx0, bx1) for cy in (by0, by1))
        if lead < limit:
            out.append(_Candidate(x, y, s, lead, cut))
    out.sort(key=lambda c: -c.s)
    return out, seen


def _last_is_missing(
    c0: _Candidate,
    c1: _Candidate,
    r: float,
    t_k: float,
    t_k1: float,
    impact_us: float,
    tolerance: float,
) -> bool:
    """The check of the nearest club image with the impact time (step 3). If it is the image
    of the last flash before the impact, the face moves on at the speed of the last interval:
    the leading edge of its box is ``spacing x (impact - t_k) / (t_k - t_(k-1))`` behind the
    back of the ball, or less (the box of a head is ahead of the face point: the sole of a
    lofted face, the toe). If it is farther behind by more than ``tolerance`` x the spacing,
    the image of the last flash is missing (a spacing more)."""
    spacing = c0.s - c1.s
    if not spacing > 0.0 or not t_k > t_k1:
        return True
    expected = spacing * (impact_us - t_k) / (t_k - t_k1)
    measured = -r - c0.lead
    return measured - expected > tolerance * spacing


def _outside(x: float, y: float, size: tuple[int, int] | None) -> bool:
    if size is None:
        return False
    w, h = size
    return not (0.0 <= x <= w - 1.0 and 0.0 <= y <= h - 1.0)


def _select(
    association: Association,
    frame: int,
    before: Sequence[Flash],
    impact_us: float | None,
    sizes: Mapping[Camera, tuple[int, int]],
    settings: AnalysisSettings,
) -> dict[Camera, _Selection]:
    """Step 3: the club points with a certain flash number, for each camera with a ball at
    rest. See the module text."""
    directions = _directions(association, frame)
    out: dict[Camera, _Selection] = {}
    n = len(before)
    for cam in CAMERAS:
        rest = association.at_rest.get(cam)
        if rest is None:
            continue
        rr = float(rest.obs.r)
        if not (
            math.isfinite(float(rest.obs.x))
            and math.isfinite(float(rest.obs.y))
            and math.isfinite(rr)
            and rr > 0.0
        ):
            continue
        size = sizes.get(cam)
        cands, seen = _candidates(association, cam, frame, directions[cam], size, settings)
        found = len(cands)
        # 1. The impact time checks the nearest image: an image farther than the impact time
        #    permits is not the last flash (that image is missing), and the nearest image
        #    gets no number.
        checked = False
        if n >= 2 and impact_us is not None:
            t_k, t_k1 = before[-1].t_us, before[-2].t_us
            while len(cands) >= 2 and not cands[0].cut and not cands[1].cut:
                if not _last_is_missing(
                    cands[0], cands[1], rr, t_k, t_k1, impact_us, settings.club_spacing_tolerance
                ):
                    checked = True
                    break
                cands = cands[1:]
        # 2. The count: the numbers are certain if each flash before the impact has one
        #    image (a cut image counts), or the images that are missing are outside the
        #    image (the earlier flashes, predicted with the last spacing).
        m = len(cands)
        explained = m == n
        if 2 <= m < n and not cands[-1].cut and not cands[-2].cut:
            last, prev = cands[-1], cands[-2]
            explained = _outside(2.0 * last.x - prev.x, 2.0 * last.y - prev.y, size)
        certain = 0
        if explained and (impact_us is None or checked or n < 2 or cands[0].cut):
            certain = m
        elif checked:
            certain = 1  # only the nearest image: the number of an earlier one is not known
        points: dict[int, tuple[float, float]] = {}
        for j, c in enumerate(cands[: min(certain, n)]):
            if not c.cut:
                points[n - 1 - j] = (c.x, c.y)
        out[cam] = _Selection(points, found, seen)
    return out


def _number(flash: Flash | HeadFlash) -> int:
    return flash.number if isinstance(flash, HeadFlash) else flash.flash


def _run(indices: Sequence[int], known: bool) -> list[int]:
    """The flash indices for the speed. With known flashes a flash without an image is no
    problem; else the numbers are certain only for consecutive images."""
    return sorted(indices) if known else _chain(indices)


def _chain(indices: Sequence[int]) -> list[int]:
    """The consecutive flash indices that end at the largest one, in the sequence of time."""
    if not indices:
        return []
    top = max(indices)
    out = [top]
    while out[-1] - 1 in indices:
        out.append(out[-1] - 1)
    return sorted(out)


def _select_heads(
    association: Association,
    heads: Mapping[Camera, Sequence[ClubHead]],
    impact_us: float | None,
    sizes: Mapping[Camera, tuple[int, int]],
    settings: AnalysisSettings,
) -> tuple[list[HeadFlash], dict[Part, dict[Camera, dict[int, tuple[float, float]]]], dict]:
    """Steps 2 and 3 with known flashes: the flashes of the heads before the impact in the
    sequence of the time; for each part of the club, the points of each camera by the index of
    the flash in that list; and the number of the heads before the impact in each camera."""
    frame = _rest_frame(association)
    directions = _directions(association, frame) if frame is not None else {}
    before: dict[Camera, list[ClubHead]] = {}
    for cam in CAMERAS:
        rest = association.at_rest.get(cam)
        if rest is None:
            continue
        rx, ry, rr = float(rest.obs.x), float(rest.obs.y), float(rest.obs.r)
        if not (math.isfinite(rx) and math.isfinite(ry) and math.isfinite(rr) and rr > 0.0):
            continue
        u = directions[cam]
        before[cam] = []
        for h in heads.get(cam, ()):
            x0, y0, x1, y1 = h.box
            lead = max((x - rx) * u[0] + (y - ry) * u[1] for x in (x0, x1) for y in (y0, y1))
            if h.confidence < settings.club_confidence_min:
                continue
            if lead >= -settings.club_before_margin_radii * rr:
                continue
            if impact_us is None or h.flash.t_us < impact_us:
                before[cam].append(h)
    flashes = sorted({h.flash for hs in before.values() for h in hs}, key=lambda f: f.t_us)
    index = {f: k for k, f in enumerate(flashes)}
    points: dict[Part, dict[Camera, dict[int, tuple[float, float]]]] = {}
    for cam, hs in before.items():
        w, h_px = sizes.get(cam, (math.inf, math.inf))
        for h in hs:
            for part, (x, y) in h.parts.items():
                # A part at the edge of the image is cut: it is not the same point of the club.
                m = _EDGE_PX
                if m <= x <= w - 1 - m and m <= y <= h_px - 1 - m:
                    points.setdefault(part, {}).setdefault(cam, {})[index[h.flash]] = (x, y)
    return flashes, points, {cam: len(hs) for cam, hs in before.items()}


def _best_part(
    points: Mapping[Part, Mapping[Camera, Mapping[int, tuple[float, float]]]],
    cams: Sequence[Camera],
) -> Part | None:
    """The part of the club with 2 points or more in each camera of ``cams`` whose last point is
    the nearest to the impact; for equal parts: more points, then the face."""
    best: tuple[tuple[int, int, bool], Part] | None = None
    for part, of in points.items():
        common = set.intersection(*(set(of.get(c, {})) for c in cams))
        if len(common) >= 2:
            key = (max(common), len(common), part == "face")
            if best is None or key > best[0]:
                best = (key, part)
    return None if best is None else best[1]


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


@dataclass(frozen=True, slots=True, eq=False)
class _Plane:
    """The depth surface of ``"ball_depth"``: the vertical plane through the ball at rest along
    the target line (unit frame). ``normal``: across the target line, horizontal."""

    point: np.ndarray
    normal: np.ndarray
    #: ``"session_calibration"`` or ``"nominal"`` (section 8.5).
    source: str


def _plane(
    at_rest: BallAtRest,
    camera_calibration: CameraCalibration | None,
    session_calibration: SessionCalibration | None,
) -> _Plane | None:
    p0 = np.asarray(at_rest.p_unit_m, dtype=np.float64).reshape(3)
    if session_calibration is not None and session_calibration.status != "fail":
        r = np.asarray(session_calibration.R_unit_fixture, dtype=np.float64).reshape(3, 3)
        source = "session_calibration"
    else:
        r = (
            nominal_r_unit_fixture(camera_calibration.R_unit_cam_b, camera_calibration.t_unit_cam_b)
            if camera_calibration is not None
            else nominal_r_unit_fixture()
        )
        source = "nominal"
    n = r[:, 1]
    norm = float(np.linalg.norm(n))
    if not (np.all(np.isfinite(p0)) and math.isfinite(norm) and norm > 0.0):
        return None
    return _Plane(p0, n / norm, source)


def _depth_point(
    model: CameraModel, pose: Pose, xy: tuple[float, float], plane: _Plane, offset_m: float
) -> tuple[np.ndarray | None, str]:
    """The point of the line of sight on the plane moved by ``offset_m`` along its normal."""
    d = pose[0] @ _ray(model, *xy)
    if not np.all(np.isfinite(d)) or not math.isfinite(offset_m):
        return None, "non_finite"
    o = pose[1]
    den = float(plane.normal @ d)
    if abs(den) < 1e-6:
        return None, "parallel"
    t = float(plane.normal @ (plane.point + plane.normal * offset_m - o)) / den
    if not t > 0.0:
        return None, "behind_camera"
    p = o + t * d
    return (p, "") if np.all(np.isfinite(p)) else (None, "non_finite")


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
    f: Callable[[np.ndarray], np.ndarray | None], x0: np.ndarray, steps: np.ndarray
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
    """The club points of one method as a function of the image coordinates, and for
    ``"ball_depth"`` of two depth parameters: the offset ``a`` of all the points from the
    plane, and the change ``b`` of the offset for each metre of distance from the ball (the
    offset of a point is ``a + b x distance``). The base of the speed and of its Jacobian."""

    def __init__(
        self,
        method: ClubMethod,
        cams: tuple[Camera, ...],
        lenses: Lenses,
        flashes: Sequence[int],
        xy: Mapping[Camera, Mapping[int, tuple[float, float]]],
        plane: _Plane | None,
        settings: AnalysisSettings,
        part: Part | None = None,
    ) -> None:
        self.method = method
        self.cams = cams
        self.lenses = lenses
        self.flashes = list(flashes)
        self.plane = plane
        self.settings = settings
        values = [c for j in self.flashes for cam in cams for c in xy[cam][j]]
        n_img = len(values)
        if method == "ball_depth":
            values += [0.0, 0.0]
        self.x0 = np.array(values, dtype=np.float64)
        self.sigmas = np.full(self.x0.size, settings.club_point_sigma_px)
        self.steps = np.full(self.x0.size, _STEP_PX)
        self.per_flash = 2 * len(cams)
        self.distances = [0.0] * len(self.flashes)
        if method == "ball_depth":
            slope = settings.club_depth_slope_sigma
            depth, aim = settings.club_depth_sigma_m, settings.club_nominal_aim_sigma_deg
            if part is not None:
                depth = max(depth, _PART_DEPTH_SIGMA_M[part])
                if plane is not None and abs(plane.normal[2]) > math.cos(math.radians(1.0)):
                    aim = max(aim, _HEAD_AIM_SIGMA_DEG)
            if plane is not None and plane.source == "nominal":
                slope = math.hypot(slope, math.tan(math.radians(aim)))
            self.sigmas[n_img:] = (depth, slope)
            self.steps[n_img:] = (_STEP_M, _STEP_M)
            # The distance of each point from the ball at rest, from the points on the plane.
            for i in range(len(self.flashes)):
                p, _ = self.point(self.x0, i)
                if p is not None and plane is not None:
                    self.distances[i] = float(np.linalg.norm(p - plane.point))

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
        assert self.plane is not None
        cam = self.cams[0]
        offset = float(x[-2]) + float(x[-1]) * self.distances[i]
        return _depth_point(
            self.lenses.models[cam],
            self.lenses.poses[cam],
            (float(x[k]), float(x[k + 1])),
            self.plane,
            offset,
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
            idx += [self.x0.size - 2, self.x0.size - 1]

        def f(sub: np.ndarray) -> np.ndarray | None:
            x = self.x0.copy()
            x[idx] = sub
            return self.point(x, i)[0]

        jac = _jacobian(f, self.x0[idx], self.steps[idx])
        if jac is None:
            return None
        return jac @ np.diag(self.sigmas[idx] ** 2) @ jac.T

    def points_cov(self) -> np.ndarray | None:
        """The covariance of all the points together (3n x 3n, m^2): the depth parameters are the
        same for all the points."""

        def f(x: np.ndarray) -> np.ndarray | None:
            points = self.points(x)
            return None if points is None else np.concatenate(points)

        jac = _jacobian(f, self.x0, self.steps)
        return None if jac is None else jac @ np.diag(self.sigmas**2) @ jac.T


def _point_warnings(
    heads: Sequence[ClubHead],
    part: Part,
    before: Sequence[Flash | HeadFlash],
    flashes: Sequence[int],
) -> tuple[str, ...]:
    """The warnings of the points of ``flashes`` (indices of ``before``): a head from the first of
    these flashes on without the ``part``, and a flash of a point that is not certain."""
    after = {f for f in before[flashes[0] :] if isinstance(f, HeadFlash)}
    near = [h for h in heads if h.flash in after and h.parts]
    out = []
    if any(part not in h.parts for h in near):
        out.append("part_changed")
    used = {before[j] for j in flashes}
    if any(h.flash in used and not h.flash_certain for h in near):
        out.append("flash_shift")
    return tuple(out)


def _other_speed(
    model: _Model,
    parts: Mapping[Part, Mapping[Camera, Mapping[int, tuple[float, float]]]],
    part: Part,
    lenses: Lenses,
    times_s: Sequence[float],
    settings: AnalysisSettings,
) -> float | None:
    """The speed that the other part of the club gives in the same camera on the same plane.
    ``None`` with fewer than 2 points of it."""
    other: Part = "heel" if part == "face" else "face"
    of = parts.get(other, {})
    cam = model.cams[0]
    flashes = sorted(of.get(cam, {}))
    if len(flashes) < 2:
        return None
    second = _Model("ball_depth", (cam,), lenses, flashes, of, model.plane, settings, other)
    points = second.points(second.x0)
    if points is None:
        return None
    ts = [times_s[j] for j in flashes]
    speed = float(
        np.linalg.norm(_velocity(points, ts, _fit3(points, ts, settings.club_spacing_tolerance)))
    )
    return speed if math.isfinite(speed) else None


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


def epipolar_limit_px(settings: AnalysisSettings) -> float:
    """The epipolar gate of the stereo club points (px): the larger of
    ``club_epipolar_max_px`` and 4 sqrt(2) x ``club_point_sigma_px``."""
    return max(settings.club_epipolar_max_px, 4.0 * math.sqrt(2.0) * settings.club_point_sigma_px)


def _sizes(
    lenses: Lenses, image_sizes: Mapping[Camera, tuple[int, int]] | None
) -> dict[Camera, tuple[int, int]]:
    out: dict[Camera, tuple[int, int]] = {}
    for cam in CAMERAS:
        model = lenses.models.get(cam)
        if model is not None:
            out[cam] = (int(model.width_px), int(model.height_px))
    return out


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
    heads: Mapping[Camera, Sequence[ClubHead]] | None = None,
) -> ClubResult:
    """Step 6 (vision-design.md section 8.6): the club speed from the club images, the impact
    time and the differences to the microphone and the radar. ``heads``: the club heads of the
    cameras with a stream window. See the module text."""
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
    club_images: dict[Camera, int] = {}
    if association is not None and isinstance(association.club, Mapping):
        frame0 = _rest_frame(association) if isinstance(association.at_rest, Mapping) else None
        for cam in CAMERAS:
            club_images[cam] = sum(
                1
                for im in association.club.get(cam, ())
                if frame0 is None or im.obs.frame == frame0
            )
    base = replace(base, club_images=club_images)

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
    lenses = Lenses(camera_calibration, session_calibration, image_sizes)
    sizes = _sizes(lenses, image_sizes)
    before: Sequence[Flash | HeadFlash]
    # The points of a camera for the stereo positions and for the positions of one camera.
    xy: dict[Camera, dict[int, tuple[float, float]]]
    single: dict[Camera, dict[int, tuple[float, float]]]
    known = bool(heads)
    parts: dict[Part, dict[Camera, dict[int, tuple[float, float]]]] = {}
    part_of: dict[Camera, Part] = {}
    both: Part | None = None
    if heads:
        flashes_of, parts, found = _select_heads(
            association, heads, times["impact_us"], sizes, settings
        )
        before = flashes_of
        both = _best_part(parts, CAMERAS)
        xy = {} if both is None else dict(parts[both])
        single = {}
        for cam in CAMERAS:
            mine_part = _best_part(parts, (cam,))
            if mine_part is not None:
                single[cam] = parts[mine_part][cam]
                part_of[cam] = mine_part
        if not single:
            # A camera without a stream window: its club images go through steps 2 and 3.
            if not any(association.club.get(c) for c in CAMERAS if c not in heads):
                return fail("few_club_images", found)
            known = False
            others = {c: () if c in heads else im for c, im in association.club.items()}
            association = replace(association, club=others)
    if not known:
        numbered = _before_flashes(association, frame, times["impact_us"])
        if numbered is None:
            return fail("no_launch")
        before = numbered
        selection = _select(association, frame, numbered, times["impact_us"], sizes, settings)
        xy = single = {cam: dict(sel.points) for cam, sel in selection.items()}
        found = {cam: sel.candidates for cam, sel in selection.items()}
        if all(len(p) < 2 for p in xy.values()):
            if any(n >= 2 for n in found.values()):
                return fail("ambiguous", found)
            return fail("few_club_images", found)

    times_s = [f.t_us * 1e-6 for f in before]
    reason: ClubReason | None = None
    model: _Model | None = None
    flashes: list[int] = []

    # Stereo: only the flashes whose number is certain in the two cameras, consecutive, from
    # the latest one back.
    if lenses.stereo and len(xy.get("a", {})) >= 2 and len(xy.get("b", {})) >= 2:
        common = _run([j for j in xy["a"] if j in xy["b"]], known)
        cal = camera_calibration
        gate = epipolar_limit_px(settings)
        ok: list[int] = []
        for j in reversed(common):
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
                if not epi <= gate:
                    reason = reason or "epipolar"
                    break
            ok.append(j)
        if len(ok) >= 2 and common and ok[0] == common[-1]:
            flashes = sorted(ok)
            model = _Model("stereo", CAMERAS, lenses, flashes, xy, None, settings)

    # Ball depth: camera A if it has 2 certain club points or more, else camera B.
    if model is None:
        plane = _plane(at_rest, camera_calibration, session_calibration)
        for cam in CAMERAS:
            mine = _run(list(single.get(cam, {})), known)
            if len(mine) < 2:
                continue
            if cam in lenses.missing or cam not in lenses.poses:
                reason = reason or lenses.missing.get(cam, "no_pose")  # type: ignore[assignment]
                continue
            if plane is None:
                reason = reason or "non_finite"
                continue
            part = part_of.get(cam)
            trial = _Model("ball_depth", (cam,), lenses, mine, single, plane, settings, part)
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
        return fail(reason or "non_finite", found)

    used_xy = xy if model.method == "stereo" else single
    ts = [times_s[j] for j in flashes]
    points = model.points(model.x0)
    if points is None:
        return fail("non_finite", found)
    fit3 = _fit3(points, ts, settings.club_spacing_tolerance)

    def velocity(x: np.ndarray) -> np.ndarray | None:
        pts = model.points(x)
        return None if pts is None else _velocity(pts, ts, fit3)

    v = _velocity(points, ts, fit3)
    speed = float(np.linalg.norm(v))
    jac = _jacobian(velocity, model.x0, model.steps)
    if jac is None or not math.isfinite(speed) or speed <= 0.0:
        return fail("non_finite", found)
    cov_v = jac @ np.diag(model.sigmas**2) @ jac.T
    u = v / speed
    var = float(u @ cov_v @ u)
    scale = _scale_sigma(session_calibration, model.method)
    if scale is not None:
        var += (scale * speed) ** 2
    part = None
    warnings: list[str] = []
    positions_warnings: tuple[str, ...] = ()
    if known and heads:
        part = both if model.method == "stereo" else part_of[model.cams[0]]
        assert part is not None
        if model.method == "ball_depth":
            # The speed from the other part of the club shows the error of the depth.
            other = _other_speed(model, parts, part, lenses, times_s, settings)
            if other is not None:
                var += (other - speed) ** 2
                if abs(other - speed) > _PARTS_DIFFERENCE * speed:
                    warnings.append("parts_disagree")
        seen = [h for c in model.cams for h in heads[c]]
        warnings += _point_warnings(seen, part, before, flashes[-3 if fit3 else -2 :])
        positions_warnings = _point_warnings(seen, part, before, flashes)
    sigma = math.sqrt(max(var, 0.0))
    if not math.isfinite(sigma):
        return fail("non_finite", found)

    positions = []
    for i, j in enumerate(flashes):
        positions.append(
            ClubPosition(
                flash=int(_number(before[j])),
                t_us=float(before[j].t_us),
                image_points={cam: used_xy[cam][j] for cam in model.cams},
                p_unit_m=points[i],
                p_unit_cov=model.point_cov(i),
                method=model.method,  # type: ignore[arg-type]
            )
        )
    radar_club = _num(getattr(radar, "club_speed_mps", None))
    used = 3 if fit3 else 2
    if model.method == "stereo":
        where = "the two cameras"
    else:
        assert model.plane is not None
        orientation = (
            "the session calibration"
            if model.plane.source == "session_calibration"
            else "the nominal orientation"
        )
        where = (
            f"camera {model.cams[0].upper()}, on the plane of the target line through the ball "
            f"at rest from {orientation}"
        )
    return replace(
        base,
        club_speed_mps=speed,
        club_speed_sigma_mps=sigma,
        method=model.method,
        radar_club_difference=_ratio(speed, radar_club),
        camera=None if model.method == "stereo" else model.cams[0],
        v_unit_mps=v,
        positions=tuple(positions),
        images_before=found,
        reason=None,
        text=f"Club speed from the last {used} club points before the impact ({where})."
        + ("" if part is None else f" The points are on the {part} of the club.")
        + "".join(f" Warning: {WARNING_TEXT[w]}." for w in warnings),
        part=part,
        warnings=tuple(warnings),
        positions_cov=model.points_cov(),
        positions_warnings=positions_warnings,
    )


def club_part_notes(notes: Mapping[Camera, str], result: ClubResult) -> dict[Camera, str]:
    """``notes`` with the note of a speed from the heads of a stream window, for each camera that
    gave the speed: the part of the club, the uncertainty and the warnings."""
    out = dict(notes)
    if result.part is None or result.club_speed_sigma_mps is None:
        return out
    note = f"club: speed from the {result.part}, uncertainty {result.club_speed_sigma_mps:.1f} m/s"
    note = "; ".join([note, *(WARNING_TEXT[w] for w in result.warnings)])
    for cam in CAMERAS if result.camera is None else (result.camera,):
        out[cam] = f"{out[cam]}; {note}" if out.get(cam) else note
    return out


def club_differences(
    club: ClubResult, q: Quality, fit: BallFit | None, radar: RadarValues | None
) -> ClubResult:
    """The null rules of ``analysis.json`` after the quality step (shot record format, section
    12.7): ``radar_club_difference`` is ``None`` if the club speed has the status ``none``,
    ``radar_ball_difference`` if the ball speed has the status ``none``; ``impact_us`` and
    ``mic_difference_us`` are ``None`` if the launch time has the status ``none``. A radar
    value that is ``None`` gives ``None`` (the radar status ``none``). After a bounce on the mat
    (``BallFit.model``, issue #627) ``radar_ball_difference`` is ``None``: the radar can measure the
    ball before the bounce, the fit measures it after the bounce."""
    values = q.values
    club_none = values["club_speed_mps"].status == "none"
    ball_none = values["ball_speed_mps"].status == "none"
    radar_club = _num(getattr(radar, "club_speed_mps", None))
    radar_ball = _num(getattr(radar, "ball_speed_mps", None))
    launch_none = q.launch_status == "none"
    bounced = fit is not None and fit.model == "bounce"
    return replace(
        club,
        radar_club_difference=None
        if club_none or radar_club is None
        else club.radar_club_difference,
        radar_ball_difference=None
        if ball_none or radar_ball is None or bounced
        else club.radar_ball_difference,
        impact_us=None if launch_none else club.impact_us,
        impact_sigma_us=None if launch_none else club.impact_sigma_us,
        mic_difference_us=None if launch_none else club.mic_difference_us,
    )


__all__ = ["WARNING_TEXT", "club", "club_differences", "club_part_notes", "epipolar_limit_px"]
