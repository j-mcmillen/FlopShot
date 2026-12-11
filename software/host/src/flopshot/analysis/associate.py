"""Step 2 of the analysis: associate (vision-design.md section 8.2). Task V4-T2 (issue #84).

The step gives each ball image its flash number, finds the ball before the impact (the ball at
rest) in each camera, pairs the images of one flash in the two cameras, and gives the club head
images their flash numbers. It is a pure function: arguments in, ``Association`` out. It does
not read files and it does not use a clock (section 12.1).

``record_flashes`` makes the flashes of section 6.3 from a shot record (the controller times in
``flash_us``). ``associate`` is the step. Section 8.2 gives the method; the main points:

- A line of moving ball images is a set of 2 or more ball images with increasing flash numbers,
  from left to right in the image (right-handed player, vision-frames.md section 12). The test
  of a line is a fit of a straight 3D movement with the nominal gravity to the lines of sight of
  the images (``geometry.sphere_from_circles``), with the depth from the radius as a weak
  part. Thus the test is correct also for cameras that are turned toward each other, where the
  spaces in the image are not in proportion to the times (perspective).
- The ball at rest gives the launch time: the time at which the fitted movement passes it. The
  flashes before the launch are at rest; each flash after the launch must have an image, or a
  fact must explain the missing image (outside the image or near its edge, an overlap with an
  other object, the club head). The brightness of the ball at rest gives the number of flashes
  at rest (step 6).
- The two cameras are decided together: the launch time is the same for the two cameras, and
  the images of one flash must pass the epipolar check (step 7).

Right-handed players only (vision-design.md section 13).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import product
from typing import TYPE_CHECKING

import numpy as np

from flopshot.analysis.calibration import CameraCalibration, CameraModel
from flopshot.analysis.geometry import (
    down_cam,
    epipolar_distance_px,
    nominal_camera_model,
    sphere_circles,
    sphere_from_circles,
)
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    BALL_RADIUS_M,
    CAMERAS,
    GRAVITY_MPS2,
    IMAGE_HEIGHT_PX,
    IMAGE_WIDTH_PX,
    Association,
    BallImage,
    BallObservation,
    Camera,
    Circle,
    ClubImage,
    ClubObservation,
    Flash,
    FrameDetections,
    StereoPair,
)
from flopshot.storage.fields import FLASH_KEY

if TYPE_CHECKING:
    from flopshot.storage.model import ShotRecord

log = logging.getLogger(__name__)

#: The firmware default of the flash width (us), for a record without the width (section 6.3).
FLASH_WIDTH_DEFAULT_US = 12
#: The number of the best hypotheses of each camera for the joint search of the two cameras.
_HYPOTHESES_PER_CAMERA = 40
#: A missing image is explained by an other object if the two circles are nearer than the sum
#: of the radii plus this distance (px): the two images are one region for the detector.
_OVERLAP_GAP_PX = 2.0
#: A moving image overlaps the ball at rest if the ball moved less than this number of ball
#: radii since the launch (2: the two images touch; a little more for the gap of the regions).
_REST_OVERLAP_RADII = 2.2


# ---------------------------------------------------------------- the flashes (section 6.3)


def _flash_width_us(record: ShotRecord) -> int:
    rec = record.controller_record or {}
    info = rec.get(FLASH_KEY)
    if isinstance(info, Mapping) and isinstance(info.get("width_us"), int | float):
        return int(info["width_us"])
    settings = record.controller_settings or {}
    if isinstance(settings.get("flash_width_us"), int | float):
        return int(settings["flash_width_us"])
    log.warning(
        "record %s: no flash width in the record; the firmware default %d us is used",
        record.number,
        FLASH_WIDTH_DEFAULT_US,
    )
    return FLASH_WIDTH_DEFAULT_US


def _controller_flash_us(record: ShotRecord, frame: int) -> list[int] | None:
    rec = record.controller_record or {}
    lists = rec.get("frame_flash_us")
    if isinstance(lists, list) and frame < len(lists) and isinstance(lists[frame], list):
        return [int(v) for v in lists[frame]]
    if frame == 0 and isinstance(rec.get("flash_us"), list):
        return [int(v) for v in rec["flash_us"]]
    return None


def record_flashes(record: ShotRecord) -> tuple[Flash, ...]:
    """The flashes of all the frames of a shot record (vision-design.md section 6.3).

    The list ``flash_us`` of the frame of camera A; if that frame is missing, of camera B. If
    the two lists are not equal, the list of the controller record (``frame_flash_us``, or
    ``flash_us`` for frame 0), with a warning in the log. The width comes from
    ``controller_record.flash.width_us``, else from ``settings.controller.flash_width_us``.
    The intervals can be different: the times of ``flash_us`` are used as they are.
    """
    width = _flash_width_us(record)
    frames: dict[int, dict[str, list[int]]] = {}
    for cam in CAMERAS:
        cam_rec = record.cameras.get(cam)
        for fr in cam_rec.frames if cam_rec is not None else ():
            if fr.status == "ok":
                frames.setdefault(fr.frame, {})[cam] = list(fr.flash_us)
    out: list[Flash] = []
    for frame in sorted(frames):
        lists = frames[frame]
        chosen = lists.get("a", lists.get("b", []))
        if "a" in lists and "b" in lists and lists["a"] != lists["b"]:
            controller = _controller_flash_us(record, frame)
            log.warning(
                "record %s frame %d: the flash times of camera A and camera B differ; the "
                "list of the controller record is used",
                record.number,
                frame,
            )
            if controller is not None:
                chosen = controller
        for k, start in enumerate(chosen):
            out.append(Flash(frame, k, int(start), int(start) + width / 2.0, width))
    return tuple(out)


def impact_from_microphone(record: ShotRecord, sound_delay_us: float | None) -> float | None:
    """The impact time (controller us) from the microphone: ``mic_us`` of the controller record
    minus the sound delay from the ball to the microphone (section 6.4, ``sound_delay_us``).
    ``None`` if one of them is not known. A hint for the associate step (section 8.2 step 5)."""
    mic = (record.controller_record or {}).get("mic_us")
    if sound_delay_us is None or not isinstance(mic, int | float) or isinstance(mic, bool):
        return None
    if not math.isfinite(float(sound_delay_us)):
        return None
    return float(mic) - float(sound_delay_us)


# ---------------------------------------------------------------- the geometry of one image


@dataclass(frozen=True, slots=True, eq=False)
class _Image:
    """One ball observation with its line of sight and its 3D position from the radius (in its
    camera frame), and the inverse covariance of that position."""

    obs: BallObservation
    #: The unit line of sight to the centre of the ball (camera frame).
    d: np.ndarray
    #: The position of the centre from the radius (camera frame, m).
    p: np.ndarray
    #: The inverse covariance of ``p`` (1/m^2): precise across the line of sight, weak along it.
    w: np.ndarray
    #: True if step 1 makes it a candidate for the ball at rest.
    rest_candidate: bool
    #: True if it is a candidate for the ball at rest because of its brightness: it gets the
    #: light of more than one flash, thus it is not a moving image.
    bright: bool = False


def _images(
    balls: Sequence[BallObservation],
    model: CameraModel,
    rest: Sequence[tuple[bool, bool]],
    settings: AnalysisSettings,
) -> list[_Image]:
    if not balls:
        return []
    x = np.array([b.x for b in balls])
    y = np.array([b.y for b in balls])
    r = np.array([b.r for b in balls])
    d, alpha = sphere_from_circles(model, x, y, r)
    out = []
    for k, b in enumerate(balls):
        dist = BALL_RADIUS_M / math.sin(float(alpha[k]))
        s_c = max(b.centre_sigma_px, settings.centre_sigma_floor_px) / model.fx_px * dist
        s_d = dist * max(b.r_sigma_px, settings.radius_sigma_floor_px) / b.r
        dd = np.outer(d[k], d[k])
        w = (np.eye(3) - dd) / (s_c * s_c) + dd / (s_d * s_d)
        candidate, bright = rest[k]
        out.append(_Image(b, d[k], d[k] * dist, w, candidate, bright))
    return out


def _rest_candidates(
    balls: Sequence[BallObservation], zone: Circle | None, settings: AnalysisSettings
) -> list[tuple[bool, bool]]:
    """Step 1: the candidates for the ball at rest: ``(candidate, bright)`` for each ball
    observation (``bright``: the condition of the brightness)."""
    out = []
    for k, b in enumerate(balls):
        others = [o.brightness for j, o in enumerate(balls) if j != k]
        bright = bool(others) and b.brightness >= settings.rest_brightness_ratio * float(
            np.median(others)
        )
        saturated = b.saturated_fraction > settings.rest_saturated_fraction
        in_zone = zone is not None and math.hypot(b.x - zone.x, b.y - zone.y) <= zone.r
        out.append((bright or saturated or in_zone, bright))
    return out


# ---------------------------------------------------------------- step 3: the search


@dataclass(frozen=True, slots=True, eq=False)
class _Line:
    """A line of moving ball images: the images (indices) and their flash numbers (indices
    into the flashes of the frame), the fitted movement and the score of the line."""

    images: tuple[int, ...]
    flashes: tuple[int, ...]
    #: ``(p, v)``: the position (m) at the reference time and the velocity (m/s), camera frame.
    theta: np.ndarray
    residual: float
    score: float

    @property
    def speed_mps(self) -> float:
        return float(np.linalg.norm(self.theta[3:]))


def _direction_ok(a: BallObservation, b: BallObservation, settings: AnalysisSettings) -> bool:
    """Step 4: the movement in the image is within the angle of the expected direction (to the
    right, vision-frames.md section 12; ``y`` down, thus up is ``-dy``)."""
    dx, dy = b.x - a.x, b.y - a.y
    if dx <= 0.0:
        return False
    return abs(math.degrees(math.atan2(-dy, dx))) <= settings.direction_max_deg


def _search(
    imgs: Sequence[_Image],
    times_s: np.ndarray,
    gdir: np.ndarray,
    settings: AnalysisSettings,
) -> list[_Line]:
    """Step 3: all lines of 2 or more images with increasing flash numbers along the movement
    (``imgs`` are sorted by ``x``), with a fit of a straight 3D movement and the nominal
    gravity. The normal equations of each image and flash are summed along the search."""
    n, nf = len(imgs), len(times_s)
    if n < 2 or nf < 2:
        return []
    mats = np.zeros((n, nf, 6, 6))
    vecs = np.zeros((n, nf, 6))
    consts = np.zeros((n, nf))
    for i, im in enumerate(imgs):
        for j, tau in enumerate(times_s):
            p = im.p - 0.5 * GRAVITY_MPS2 * tau * tau * gdir
            wp = im.w @ p
            mats[i, j, :3, :3] = im.w
            mats[i, j, :3, 3:] = tau * im.w
            mats[i, j, 3:, :3] = tau * im.w
            mats[i, j, 3:, 3:] = tau * tau * im.w
            vecs[i, j, :3] = wp
            vecs[i, j, 3:] = tau * wp
            consts[i, j] = p @ wp
    longest = min(n, nf)
    bound = settings.line_residual_max**2 * max(3 * longest - 6, 1)
    out: list[_Line] = []

    def visit(chosen: list[tuple[int, int]], m: np.ndarray, v: np.ndarray, c: float) -> None:
        k = len(chosen)
        if k >= 2:
            try:
                theta = np.linalg.solve(m, v)
            except np.linalg.LinAlgError:
                return
            chi2 = max(c - float(v @ theta), 0.0)
            if chi2 > bound:
                return
            speed = float(np.linalg.norm(theta[3:]))
            if not settings.speed_min_mps <= speed <= settings.speed_max_mps:
                return
            if not _direction_ok(imgs[chosen[0][0]].obs, imgs[chosen[-1][0]].obs, settings):
                return
            residual = math.sqrt(chi2 / (3 * k - 6)) if k >= 3 else 0.0
            if residual <= settings.line_residual_max:
                out.append(
                    _Line(
                        tuple(i for i, _ in chosen),
                        tuple(j for _, j in chosen),
                        theta,
                        residual,
                        residual - settings.image_weight * k,
                    )
                )
        last_i, last_j = chosen[-1] if chosen else (-1, -1)
        for i in range(last_i + 1, n):
            if imgs[i].bright:
                continue
            if chosen:
                prev = imgs[last_i].obs
                ratio = imgs[i].obs.r / prev.r
                if not 1.0 / settings.radius_ratio_max <= ratio <= settings.radius_ratio_max:
                    continue
                if imgs[i].obs.x <= prev.x:
                    continue
            for j in range(last_j + 1, nf):
                visit(chosen + [(i, j)], m + mats[i, j], v + vecs[i, j], c + consts[i, j])

    visit([], np.zeros((6, 6)), np.zeros(6), 0.0)
    return out


# ---------------------------------------------------------------- step 5: one camera


@dataclass(frozen=True, slots=True, eq=False)
class _CameraHypothesis:
    """One assignment of one camera: a line (or no line), the ball at rest (or none), the
    launch time from the ball at rest, and the parts of the score."""

    camera: Camera
    line: _Line | None
    #: Image index to flash index (into the flashes of the frame).
    assignment: Mapping[int, int]
    #: The ball at rest (an image of ``_Frame.imgs`` or of ``_Frame.merged``), or None.
    rest: _Image | None
    #: The launch time from the ball at rest of this camera (s from the reference time).
    launch_s: float | None
    #: The score without the parts that depend on the other camera.
    score: float
    #: The flashes before the first image that have no explanation if they are after the launch:
    #: their times (s).
    lead_unexplained_s: tuple[float, ...] = ()
    #: The first flash index of the line (None without a line).
    first: int | None = None


def _flashes_at_rest(rest: BallObservation, moving: Sequence[BallObservation]) -> int:
    """Step 6: round(brightness of the ball at rest / median brightness of the moving
    images)."""
    median = float(np.median([o.brightness for o in moving])) if moving else 0.0
    if median <= 0.0:
        return 0
    return round(rest.brightness / median)


def _rest_count_range(
    rest: BallObservation, first: BallObservation, settings: AnalysisSettings
) -> tuple[float, float]:
    """The range of the number of flashes at rest that the brightness permits (steps 5 and
    6): the brightness of the ball at rest / the brightness of the first moving image (the
    nearest one: the light of the strobe changes along the path), +-0.5. A saturated ball at
    rest gives a lower limit only. A merged region also has a part of the first image after
    the impact: up to one flash less."""
    if first.brightness <= 0.0:
        return 0.0, math.inf
    ratio = rest.brightness / first.brightness
    lo, hi = ratio - 0.5, ratio + 0.5
    if rest.merged:
        lo -= 1.0
    if rest.saturated_fraction > settings.rest_saturated_limit:
        hi = math.inf
    return lo, hi


def _trajectory(theta: np.ndarray, tau: float, gdir: np.ndarray) -> np.ndarray:
    return theta[:3] + theta[3:] * tau + 0.5 * GRAVITY_MPS2 * tau * tau * gdir


def _launch_s(theta: np.ndarray, d: np.ndarray) -> tuple[float, float]:
    """The time (s) at which the movement (without gravity) is nearest to the line of sight
    ``d``, and that distance (m)."""
    a = np.cross(theta[:3], d)
    b = np.cross(theta[3:], d)
    bb = float(b @ b)
    tau = -float(a @ b) / bb if bb > 0.0 else 0.0
    return tau, float(np.linalg.norm(a + b * tau))


@dataclass(frozen=True, slots=True, eq=False)
class _Frame:
    """What the evaluation of one camera in one frame needs."""

    camera: Camera
    model: CameraModel
    size: tuple[int, int]
    #: The candidates for the moving images (not merged), sorted by ``x``.
    imgs: list[_Image]
    #: The merged observations: candidates for the ball at rest only (the ball at rest and the
    #: first image after the impact can be one region).
    merged: list[_Image]
    #: The ball observations that are not in ``imgs`` (merged, or beyond ``max_candidates``).
    others: tuple[BallObservation, ...]
    clubs: tuple[ClubObservation, ...]
    times_s: np.ndarray
    gdir: np.ndarray
    lines: list[_Line] = field(default_factory=list)


def _explained(
    frame: _Frame, circle: np.ndarray, used: set[int], settings: AnalysisSettings
) -> bool:
    """Step 5: a fact explains a missing image with the predicted circle ``(x, y, r)``."""
    x, y, r = (float(v) for v in circle)
    if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(r)):
        return True
    w, h = frame.size
    m = settings.edge_margin_radii * r
    if x < m - 0.5 or y < m - 0.5 or x > w - 0.5 - m or y > h - 0.5 - m:
        return True
    near = [frame.imgs[k].obs for k in range(len(frame.imgs)) if k not in used]
    for o in (*near, *frame.others):
        if math.hypot(x - o.x, y - o.y) < r + o.r + _OVERLAP_GAP_PX:
            return True
    for c in frame.clubs:
        if c.box_x_min - r <= x <= c.box_x_max + r and c.box_y_min - r <= y <= c.box_y_max + r:
            return True
    return False


def _choose_rest(
    frame: _Frame, line: _Line, settings: AnalysisSettings
) -> tuple[_Image | None, float | None]:
    """Step 1: the ball at rest of a line: an image that is not in the line, on the line
    before its first image (within ``rest_line_radii`` radii), not before the first flash, and
    with a radius near the radius of the first image. The candidates of step 1 first; then the
    one nearest to the start of the line. A merged observation can be the ball at rest (the
    ball at rest and the first image after the impact in one region). An observation that is
    not merged is not the ball at rest if the line passes it at the time of a flash (it is a
    moving image; also if a flash comes at the launch time), or if a flash follows the launch
    after the ball moved a quarter of its diameter and before it moved one diameter (the two
    images would be one region). Returns the image and the launch time (s)."""
    times = frame.times_s
    first_tau = float(times[line.flashes[0]])
    gap = _min_interval(times)
    # The ball at rest is lit by one flash or more: the launch is after the first flash (with a
    # margin for the error of the fit).
    earliest = float(times[0]) - (0.1 * gap if math.isfinite(gap) else 0.0)
    touch = 2.0 * BALL_RADIUS_M / max(line.speed_mps, 1e-9)
    near_flash = 0.1 * gap if math.isfinite(gap) else 0.0
    r_first = frame.imgs[line.images[0]].obs.r
    best: tuple[bool, float, _Image] | None = None
    used = {id(frame.imgs[k]) for k in line.images}
    for im in (*frame.imgs, *frame.merged):
        if id(im) in used:
            continue
        tau, miss = _launch_s(line.theta, im.d)
        if miss > settings.rest_line_radii * BALL_RADIUS_M:
            continue
        if not earliest <= tau < first_tau:
            continue
        ratio = im.obs.r / r_first
        if not settings.rest_radius_ratio_min <= ratio <= settings.rest_radius_ratio_max:
            continue
        if not (im.obs.merged or im.rest_candidate):
            dt = times - tau
            if np.any((dt > 0.25 * touch) & (dt < touch)):
                continue
            if np.any(np.abs(dt) < near_flash):
                continue  # it fits as a moving image of that flash: not the ball at rest
        key = (im.rest_candidate, tau, im)
        if best is None or key[:2] > best[:2]:
            best = key
    if best is None:
        return None, None
    return best[2], best[1]


def _camera_hypotheses(frame: _Frame, settings: AnalysisSettings) -> list[_CameraHypothesis]:
    """Step 5 for one camera: each line with the ball at rest, the missing images and the
    flashes at rest. The best hypotheses, and the hypothesis without a line."""
    out = [_CameraHypothesis(frame.camera, None, {}, None, None, 0.0)]
    nf = len(frame.times_s)
    for line in sorted(frame.lines, key=lambda ln: ln.score):
        rest, launch = _choose_rest(frame, line, settings)
        used = set(line.images)
        score = line.score
        lead: list[float] = []
        assigned = set(line.flashes)
        for j in range(nf):
            if j in assigned:
                continue
            tau = float(frame.times_s[j])
            circle = sphere_circles(
                frame.model, _trajectory(line.theta, tau, frame.gdir), BALL_RADIUS_M
            )[0]
            explained = _explained(frame, circle, used, settings)
            if j < line.flashes[0]:
                if not explained:
                    lead.append(tau)
            elif not explained:
                score += settings.missing_image_penalty
        if rest is not None and launch is not None:
            score -= settings.image_weight
            k_geom = int(np.sum(frame.times_s < launch))
            lo, hi = _rest_count_range(rest.obs, frame.imgs[line.images[0]].obs, settings)
            diff = max(lo - k_geom, k_geom - hi, 0.0)
            score += settings.rest_count_penalty * math.ceil(diff - 1e-9)
        out.append(
            _CameraHypothesis(
                frame.camera,
                line,
                dict(zip(line.images, line.flashes, strict=True)),
                rest,
                launch,
                score,
                tuple(lead),
                line.flashes[0],
            )
        )
        if len(out) > _HYPOTHESES_PER_CAMERA:
            break
    return out


# ---------------------------------------------------------------- steps 5 and 7: two cameras


@dataclass(frozen=True, slots=True, eq=False)
class _Joint:
    hyps: Mapping[Camera, _CameraHypothesis]
    total: float
    #: The flash pairs (flash index to the image indices of camera A and B, and the distance).
    pairs: tuple[tuple[int, int, int, float], ...]

    def labels(self) -> dict[tuple[Camera, int], int]:
        return {(c, k): j for c, h in self.hyps.items() for k, j in h.assignment.items()}

    def consecutive(self) -> bool:
        for h in self.hyps.values():
            js = sorted(h.assignment.values())
            if js and js[-1] - js[0] != len(js) - 1:
                return False
        return True

    def speed_mps(self) -> float | None:
        for cam in CAMERAS:
            h = self.hyps.get(cam)
            if h is not None and h.line is not None:
                return h.line.speed_mps
        return None


def _joint(
    frames: Mapping[Camera, _Frame],
    hyps: Mapping[Camera, list[_CameraHypothesis]],
    epipolar: np.ndarray | None,
    impact_s: float | None,
    settings: AnalysisSettings,
    rest_calibration: CameraCalibration | None = None,
) -> list[_Joint]:
    """Steps 5 and 7 for the two cameras together. The launch time is the same in the two
    cameras: from the ball at rest of the camera, else from the ball at rest of the other
    camera, else from the impact time of the hint (``impact_s``). Each flash after the launch
    and before the first image needs an image or an explanation; the first image must be after
    the launch; the launch times of the two cameras must agree; the images of one flash must
    pass the epipolar check."""
    cams = [c for c in CAMERAS if c in hyps]
    times = next(iter(frames.values())).times_s
    out: list[_Joint] = []
    for combo in product(*(hyps[c] for c in cams)):
        chosen = dict(zip(cams, combo, strict=True))
        total = sum(h.score for h in combo)
        launches = [h.launch_s for h in combo if h.launch_s is not None]
        half = 0.5 * _min_interval(times)
        if len(launches) == 2 and abs(launches[0] - launches[1]) > half:
            total += settings.pair_fail_penalty
        if impact_s is not None:
            total += settings.pair_fail_penalty * sum(abs(t - impact_s) > half for t in launches)
        shared = launches[0] if launches else impact_s
        first_missing = False
        for h in combo:
            launch = h.launch_s if h.launch_s is not None else shared
            if launch is None or h.line is None:
                continue
            # An image soon after the launch overlaps the ball at rest (found or not): one
            # region, thus no separate image.
            near = _REST_OVERLAP_RADII * BALL_RADIUS_M / max(h.line.speed_mps, 1e-9)
            late = sorted(t for t in h.lead_unexplained_s if t > launch + near)
            if late and not any(launch < float(t) < late[0] for t in times):
                # The first flash after the launch: the club head (section 5) or a bright
                # region near the ball at rest can hide its image. Counted once for the
                # two cameras (one cause).
                late = late[1:]
                first_missing = True
            total += settings.missing_image_penalty * len(late)
            if float(times[h.line.flashes[0]]) <= launch:
                total += settings.pair_fail_penalty
        if first_missing:
            total += settings.first_missing_penalty
        firsts = [h.first for h in combo if h.first is not None]
        if shared is None and firsts and min(firsts) > 0:
            total += settings.missing_rest_penalty
        pairs: list[tuple[int, int, int, float]] = []
        if epipolar is not None and len(cams) == 2:
            ha, hb = chosen["a"], chosen["b"]
            if rest_calibration is not None and ha.rest is not None and hb.rest is not None:
                # The ball at rest is a pair too: it counts like the pair of a moving image.
                e = float(epipolar_distance_px(rest_calibration, ha.rest.d, hb.rest.d)[0, 0])
                if e <= settings.epipolar_max_px:
                    total -= settings.pair_bonus
                else:
                    total += settings.pair_fail_penalty
            by_flash_b = {j: k for k, j in hb.assignment.items()}
            for ka, j in ha.assignment.items():
                kb = by_flash_b.get(j)
                if kb is None:
                    continue
                e = float(epipolar[ka, kb])
                if e <= settings.epipolar_max_px:
                    total -= settings.pair_bonus
                    pairs.append((j, ka, kb, e))
                else:
                    total += settings.pair_fail_penalty
        out.append(_Joint(chosen, total, tuple(sorted(pairs))))
    out.sort(key=lambda jt: jt.total)
    return out


def _min_interval(times_s: np.ndarray) -> float:
    if len(times_s) < 2:
        return math.inf
    return float(np.min(np.diff(times_s)))


def _conflict(a: _Joint, b: _Joint) -> bool:
    la, lb = a.labels(), b.labels()
    return any(la[k] != lb[k] for k in la.keys() & lb.keys())


def _select(
    joints: list[_Joint], radar_ball_speed_mps: float | None, settings: AnalysisSettings
) -> tuple[_Joint, bool]:
    """Step 5: the best joint assignment. If an assignment with other flash numbers is almost
    equally good, ``ambiguous``; then the assignment nearest to the radar ball speed, else the
    assignment with consecutive flash numbers."""
    best = joints[0]
    near = [j for j in joints if j.total < best.total + settings.ambiguity_score]
    rivals = [j for j in near[1:] if _conflict(best, j)]
    if not rivals:
        return best, False
    group = [best, *rivals]
    if radar_ball_speed_mps is not None and radar_ball_speed_mps > 0.0:

        def off(j: _Joint) -> float:
            s = j.speed_mps()
            return math.inf if s is None else abs(s - radar_ball_speed_mps)

        return min(group, key=lambda j: (off(j), j.total)), True
    return min(group, key=lambda j: (not j.consecutive(), j.total)), True


# ---------------------------------------------------------------- step 8: the club


def _club_images(
    clubs: Sequence[ClubObservation], flashes: Sequence[Flash]
) -> tuple[ClubImage, ...]:
    """Step 8: the last club image (along the movement) gets the last flash, the one before it
    the flash before, and so on. Club images whose boxes overlap get no flash number."""
    order = sorted(clubs, key=lambda c: c.x)
    out = []
    n, nf = len(order), len(flashes)
    for k, c in enumerate(order):
        overlap = any(
            o is not c
            and c.box_x_min <= o.box_x_max
            and o.box_x_min <= c.box_x_max
            and c.box_y_min <= o.box_y_max
            and o.box_y_min <= c.box_y_max
            for o in order
        )
        j = nf - (n - k)
        if overlap or j < 0:
            out.append(ClubImage(c, None, None))
        else:
            out.append(ClubImage(c, flashes[j].flash, flashes[j].t_us))
    return tuple(out)


# ---------------------------------------------------------------- the step


def _models(
    calibration: CameraCalibration | None, sizes: Mapping[Camera, tuple[int, int]]
) -> tuple[dict[Camera, CameraModel], bool]:
    """The lens of each camera, and True if the camera calibration applies to the two cameras
    (the image size of the calibration is the size of the frames, section 6.5)."""
    models: dict[Camera, CameraModel] = {}
    calibrated = calibration is not None
    for cam in CAMERAS:
        w, h = sizes[cam]
        m = calibration.cameras.get(cam) if calibration is not None else None
        if m is not None and (m.width_px, m.height_px) == (w, h):
            models[cam] = m
        else:
            models[cam] = nominal_camera_model(w, h)
            calibrated = False
    return models, calibrated


def associate(
    detections: Sequence[FrameDetections],
    flashes: Sequence[Flash],
    camera_calibration: CameraCalibration | None = None,
    *,
    tee_zones: Mapping[Camera, Circle] | None = None,
    radar_ball_speed_mps: float | None = None,
    impact_us: float | None = None,
    image_sizes: Mapping[Camera, tuple[int, int]] | None = None,
    settings: AnalysisSettings | None = None,
) -> Association:
    """Step 2 of the analysis (vision-design.md section 8.2).

    - ``detections``: all the ``FrameDetections`` of the record (step 1).
    - ``flashes``: the flashes of the record (section 6.3, ``record_flashes``).
    - ``camera_calibration``: for the lines of sight and the pairs (step 7). ``None``, or a
      calibration of an other image size: the nominal lens (section 11.4) and no pairs.
    - ``tee_zones``: the tee zones of the tee watcher (a hint for the ball at rest).
    - ``radar_ball_speed_mps``: the radar ball speed (a hint for step 5), or ``None``.
    - ``impact_us``: the impact time from the microphone (``mic_us`` of the controller record
      minus the sound delay; ``impact_from_microphone``), a hint for step 5, or ``None``. The
      step uses it only if no camera finds the ball at rest.
    - ``image_sizes``: the size ``(width, height)`` of the frames of each camera (for the
      nominal lens and the edge of the image). Default: 1280 x 800.

    Each frame (camera trigger) is associated alone with its own flashes.
    """
    settings = settings or AnalysisSettings()
    zones = dict(tee_zones or {})
    sizes = {c: (IMAGE_WIDTH_PX, IMAGE_HEIGHT_PX) for c in CAMERAS}
    sizes.update(dict(image_sizes or {}))
    models, calibrated = _models(camera_calibration, sizes)
    gdirs = {c: down_cam(camera_calibration if calibrated else None, c) for c in CAMERAS}

    all_flashes = tuple(sorted(flashes, key=lambda f: (f.frame, f.flash)))
    by_frame: dict[int, list[Flash]] = {}
    for f in all_flashes:
        by_frame.setdefault(f.frame, []).append(f)
    dets: dict[tuple[Camera, int], FrameDetections] = {(d.camera, d.frame): d for d in detections}

    at_rest: dict[Camera, BallImage | None] = {c: None for c in CAMERAS}
    moving: dict[Camera, list[BallImage]] = {c: [] for c in CAMERAS}
    club: dict[Camera, list[ClubImage]] = {c: [] for c in CAMERAS}
    pairs: list[StereoPair] = []
    used: set[int] = set()
    rest_counts: dict[Camera, int] = {}
    ambiguous = False

    for frame_no in sorted({f for _, f in dets} | set(by_frame)):
        frame_flashes = by_frame.get(frame_no, [])
        if not frame_flashes:
            continue
        t0 = frame_flashes[0].t_us
        times_s = np.array([(f.t_us - t0) * 1e-6 for f in frame_flashes])
        frames: dict[Camera, _Frame] = {}
        for cam in CAMERAS:
            det = dets.get((cam, frame_no))
            balls = det.balls if det is not None and det.status == "ok" else ()
            clubs = det.clubs if det is not None and det.status == "ok" else ()
            good = [b for b in balls if b.r > 0.0 and math.isfinite(b.x + b.y + b.r)]
            usable = [b for b in good if not b.merged]
            usable = sorted(usable, key=lambda b: -b.confidence)[: settings.max_candidates]
            usable.sort(key=lambda b: (b.x, b.y))
            merged = [b for b in good if b.merged]
            rest = _rest_candidates([*usable, *merged], zones.get(cam), settings)
            imgs = _images(usable, models[cam], rest[: len(usable)], settings)
            merged_imgs = _images(merged, models[cam], rest[len(usable) :], settings)
            others = tuple(b for b in balls if all(b is not u for u in usable))
            fr = _Frame(
                cam,
                models[cam],
                sizes[cam],
                imgs,
                merged_imgs,
                others,
                clubs,
                times_s,
                gdirs[cam],
            )
            fr.lines.extend(_search(imgs, times_s, gdirs[cam], settings))
            frames[cam] = fr
            club[cam].extend(_club_images(clubs, frame_flashes))
        hyps = {c: _camera_hypotheses(frames[c], settings) for c in CAMERAS}
        epipolar = None
        if calibrated and camera_calibration is not None and frames["a"].imgs and frames["b"].imgs:
            epipolar = epipolar_distance_px(
                camera_calibration,
                np.array([im.d for im in frames["a"].imgs]),
                np.array([im.d for im in frames["b"].imgs]),
            )
        impact_s = None if impact_us is None else (float(impact_us) - t0) * 1e-6
        joints = _joint(
            frames, hyps, epipolar, impact_s, settings, camera_calibration if calibrated else None
        )
        best, amb = _select(joints, radar_ball_speed_mps, settings)
        lines = [h for h in best.hyps.values() if h.line is not None]
        if lines and impact_s is None and all(h.rest is None for h in best.hyps.values()):
            # No ball at rest and no impact time: nothing fixes the first flash number (an
            # image can also be the ball at rest lit by one flash). Section 8.2 step 5.
            amb = True
        ambiguous = ambiguous or amb
        images: dict[Camera, dict[int, BallImage]] = {}
        for cam in CAMERAS:
            h = best.hyps[cam]
            fr = frames[cam]
            images[cam] = {}
            for k, j in sorted(h.assignment.items(), key=lambda kv: kv[1]):
                f = frame_flashes[j]
                img = BallImage(fr.imgs[k].obs, False, f.flash, f.t_us)
                images[cam][k] = img
                moving[cam].append(img)
                used.add(id(fr.imgs[k].obs))
            if h.rest is not None and at_rest[cam] is None:
                obs = h.rest.obs
                at_rest[cam] = BallImage(obs, True, None, None)
                used.add(id(obs))
                n_moving = len(h.assignment)
                if obs.merged and h.launch_s is not None:
                    # The region has a moving image too: the count from the launch time.
                    k_rest = int(np.sum(times_s < h.launch_s))
                else:
                    k_rest = _flashes_at_rest(obs, [fr.imgs[k].obs for k in h.assignment])
                rest_counts[cam] = int(min(max(k_rest, 0), len(frame_flashes) - n_moving))
        for j, ka, kb, e in best.pairs:
            f = frame_flashes[j]
            pairs.append(StereoPair(f.frame, f.flash, f.t_us, images["a"][ka], images["b"][kb], e))

    rejected = tuple(
        b
        for d in sorted(detections, key=lambda d: (d.frame, d.camera))
        for b in d.balls
        if id(b) not in used
    )
    return Association(
        flashes=all_flashes,
        at_rest=at_rest,
        flashes_at_rest=rest_counts.get("a", rest_counts.get("b")),
        moving={c: tuple(sorted(moving[c], key=lambda i: i.t_us or 0.0)) for c in CAMERAS},
        pairs=tuple(pairs),
        club={c: tuple(club[c]) for c in CAMERAS},
        rejected=rejected,
        ambiguous=ambiguous,
    )
