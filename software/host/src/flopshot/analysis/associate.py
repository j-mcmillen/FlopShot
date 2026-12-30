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
- Each hypothesis is scored with all the evidence: the images that it uses, the flashes without
  an image, and the ball observations that it does not use but that are on its path. The ball at
  rest, the impact time of the microphone, the tee zone and the session calibration give the
  launch time; the flashes before the launch are at rest.
- The two cameras are decided together: the launch time is the same, the images of one flash
  must pass the epipolar check, and the movements of the two cameras must agree in 3D.
- If an assignment with other flash numbers is almost as good, the step sets ``ambiguous``.
- In stream mode a camera has the flashes of a shot in more than one frame, and a flash can be
  between two exposures (issue #515). With ``flash_frames`` (the flash list of each frame) an
  image gets only a flash number of its own frame, and the step looks for no image of a flash
  that the camera did not expose. Without the lists, a camera is one frame with all the flashes.

Right-handed players only (vision-design.md section 13).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import product
from typing import TYPE_CHECKING

import numpy as np

from flopshot.analysis.calibration import CameraCalibration, CameraModel, SessionCalibration
from flopshot.analysis.default_lens import default_camera_model
from flopshot.analysis.frames import SHOT_FRAME, is_stream, shot_ball_flashes
from flopshot.analysis.geometry import (
    camera_pose,
    down_cam,
    epipolar_distance_px,
    rays_cam,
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
#: The number of the best line hypotheses of each camera for the joint search of the two
#: cameras, and of the best hypotheses with one moving image.
_HYPOTHESES_PER_CAMERA = 30
_SINGLE_HYPOTHESES_PER_CAMERA = 6
#: A missing image is explained by an other object if the two circles are nearer than the sum
#: of the radii plus this distance (px): the two images are one region for the detector.
_OVERLAP_GAP_PX = 2.0
#: A moving image overlaps the ball at rest if the ball moved less than this number of ball
#: radii since the launch (2: the two images touch; a little more for the gap of the regions).
_REST_OVERLAP_RADII = 2.2
#: The part of ``image_weight`` that a ball at rest loses if a frame after the launch shows an
#: object at its place too (issue #515): it can be a different round object. A larger part makes a
#: line better that takes the first image after the launch as the ball at rest.
_STAYS_PART = 0.5
#: The light of the ball at rest in two frames (``_same_ball_range``): the smallest part of the
#: brightness that half a flash changes, to compare the two counts. Below it (an image that is
#: almost fully saturated) the brightness does not tell a difference.
_REST_LIGHT_STEP_MIN = 0.02
#: The frame of all the images and flashes of a camera without flash lists (issue #515).
_ONE_FRAME = 0
#: The frame of a flash that the camera did not expose.
_NOT_EXPOSED = -1


# ---------------------------------------------------------------- the flashes (section 6.3)


def _number(value: object) -> float | None:
    """A finite number of a record, or None (a bool is not a number)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def _int_list(value: object) -> list[int] | None:
    """A list of flash times as int, or None if the value is not a list of finite numbers."""
    if not isinstance(value, list | tuple):
        return None
    out = []
    for v in value:
        num = _number(v)
        if num is None:
            return None
        out.append(int(num))
    return out


def _flash_width_us(record: ShotRecord) -> int:
    rec = record.controller_record if isinstance(record.controller_record, Mapping) else {}
    info = rec.get(FLASH_KEY)
    if isinstance(info, Mapping):
        width = _number(info.get("width_us"))
        if width is not None and width > 0.0:
            return int(width)
    settings = record.controller_settings if isinstance(record.controller_settings, Mapping) else {}
    width = _number(settings.get("flash_width_us"))
    if width is not None and width > 0.0:
        return int(width)
    log.warning(
        "record %s: no flash width in the record; the firmware default %d us is used",
        record.number,
        FLASH_WIDTH_DEFAULT_US,
    )
    return FLASH_WIDTH_DEFAULT_US


def _controller_flash_us(record: ShotRecord, frame: int) -> list[int] | None:
    """The flash times of a frame in the controller record, or None (not there, or not a list
    of numbers)."""
    rec = record.controller_record if isinstance(record.controller_record, Mapping) else {}
    lists = rec.get("frame_flash_us")
    if isinstance(lists, list | tuple) and 0 <= frame < len(lists):
        return _int_list(lists[frame])
    if frame == 0 and "flash_us" in rec:
        return _int_list(rec.get("flash_us"))
    return None


def _chosen_flash_us(record: ShotRecord, frame: int, lists: Mapping[str, list[int]]) -> list[int]:
    """The flash times of one frame (section 6.3 rules)."""
    a, b = lists.get("a"), lists.get("b")
    if a is None or b is None or a == b:
        return a if a is not None else (b or [])
    controller = _controller_flash_us(record, frame)
    if controller is not None:
        log.warning(
            "record %s frame %d: the flash times of camera A and camera B differ; the list of "
            "the controller record is used",
            record.number,
            frame,
        )
        return controller
    if not a or not b:
        cam = "B" if not a else "A"
        log.warning(
            "record %s frame %d: the flash times of camera A and camera B differ, one list is "
            "empty and the record has no controller list; the list of camera %s is used",
            record.number,
            frame,
            cam,
        )
        return a or b
    log.warning(
        "record %s frame %d: the flash times of camera A and camera B differ and the record has "
        "no controller list; the frame gets no flashes (the times are not known)",
        record.number,
        frame,
    )
    return []


def record_flashes(record: ShotRecord) -> tuple[Flash, ...]:
    """The flashes of all the frames of a shot record (vision-design.md section 6.3).

    - The list ``flash_us`` of the frame of camera A; if that frame is missing, of camera B.
    - If the two lists are not equal: the list of the controller record (``frame_flash_us``, or
      ``flash_us`` for frame 0), with a warning in the log. Without a controller list: the list
      that is not empty if one is empty, else no flashes for that frame (the times are not
      known), each with a warning.
    - A list that is not a list of numbers, or that does not increase, is not used (a warning;
      no exception: the analysis runs live).
    - The width comes from ``controller_record.flash.width_us``, else from
      ``settings.controller.flash_width_us``, else the firmware default.
    - The intervals can be different: the times of ``flash_us`` are used as they are.
    - A record with a stream window (issue #512): the ball flashes that are in a frame of a
      camera or more, all with the frame number ``frames.SHOT_FRAME`` and with their numbers
      in the controller record (``flopshot.analysis.frames``).
    """
    width = _flash_width_us(record)
    if is_stream(record):
        starts = [(f.flash, f.start_us) for f in shot_ball_flashes(record)]
        if any(b[1] <= a[1] for a, b in zip(starts, starts[1:], strict=False)):
            log.warning("record %s: the flash times do not increase; not used", record.number)
            return ()
        return tuple(Flash(SHOT_FRAME, n, t, t + width / 2.0, width) for n, t in starts)
    frames: dict[int, dict[str, list[int]]] = {}
    for cam in CAMERAS:
        cam_rec = record.cameras.get(cam)
        for fr in cam_rec.frames if cam_rec is not None else ():
            if fr.status != "ok":
                continue
            values = _int_list(fr.flash_us)
            if values is None:
                log.warning(
                    "record %s camera %s frame %s: flash_us is not a list of numbers; not used",
                    record.number,
                    cam,
                    fr.frame,
                )
                continue
            frames.setdefault(fr.frame, {})[cam] = values
    out: list[Flash] = []
    for frame in sorted(frames):
        chosen = _chosen_flash_us(record, frame, frames[frame])
        if any(b <= a for a, b in zip(chosen, chosen[1:], strict=False)):
            log.warning(
                "record %s frame %d: the flash times do not increase; the frame gets no flashes",
                record.number,
                frame,
            )
            chosen = []
        for k, start in enumerate(chosen):
            out.append(Flash(frame, k, int(start), int(start) + width / 2.0, width))
    return tuple(out)


def impact_from_microphone(record: ShotRecord, sound_delay_us: float | None) -> float | None:
    """The impact time (controller us) from the microphone: ``mic_us`` of the controller record
    minus the sound delay from the ball to the microphone (section 6.4, ``sound_delay_us``).
    ``None`` if one of them is not known, or if the sound delay is negative. A hint for the
    associate step (section 8.2 step 5)."""
    rec = record.controller_record if isinstance(record.controller_record, Mapping) else {}
    mic = _number(rec.get("mic_us"))
    delay = _number(sound_delay_us)
    if mic is None or delay is None or delay < 0.0:
        return None
    return mic - delay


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
    #: The covariance of ``p`` (m^2).
    cov: np.ndarray
    #: True if step 1 makes it a candidate for the ball at rest. An object that more than one
    #: frame shows before the launch of a line is one too (``_Frame.views_before``).
    rest_candidate: bool
    #: True if it is a candidate for the ball at rest because of its brightness: it gets the
    #: light of more than one flash, or it is at the same place in more than one frame, thus it
    #: is not a moving image.
    bright: bool = False
    #: The observation of this object in each frame that shows it, in the sequence of the
    #: frames. One entry (``_ONE_FRAME``) for a camera without flash lists.
    views: tuple[tuple[int, BallObservation], ...] = ()

    def in_frame(self, frame: int) -> bool:
        return any(f == frame for f, _ in self.views)

    def shares_frame(self, other: _Image) -> bool:
        """True if a frame shows the two objects: only then their light can overlap."""
        return any(other.in_frame(f) for f, _ in self.views)


def _images(
    balls: Sequence[BallObservation],
    model: CameraModel,
    rest: Sequence[tuple[bool, bool]],
    settings: AnalysisSettings,
    lists: bool = False,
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
        # A sigma that is not a finite number gets the floor (no NaN in the fit).
        c_sig = b.centre_sigma_px if math.isfinite(b.centre_sigma_px) else 0.0
        r_sig = b.r_sigma_px if math.isfinite(b.r_sigma_px) else 0.0
        s_c = max(c_sig, settings.centre_sigma_floor_px) / model.fx_px * dist
        s_d = dist * max(r_sig, settings.radius_sigma_floor_px) / b.r
        dd = np.outer(d[k], d[k])
        across = np.eye(3) - dd
        w = across / (s_c * s_c) + dd / (s_d * s_d)
        cov = across * (s_c * s_c) + dd * (s_d * s_d)
        candidate, bright = rest[k]
        views = _views(b, lists)
        # An object at the same place in two frames is never a moving image. If it is the ball at
        # rest depends on the launch: it can also be a round object that stays after it.
        still = len(views) > 1
        out.append(_Image(b, d[k], d[k] * dist, w, cov, candidate, bright or still, views))
    return out


def _frame_of(obs: BallObservation | ClubObservation, lists: bool) -> int:
    """The saved frame of an observation, or ``_ONE_FRAME`` without flash lists."""
    return obs.real_frame if lists else _ONE_FRAME


def _views(obs: BallObservation, lists: bool) -> tuple[tuple[int, BallObservation], ...]:
    if not lists:
        return ((_ONE_FRAME, obs),)
    return tuple(sorted(((o.real_frame, o) for o in (obs, *obs.other_frames)), key=lambda v: v[0]))


def _touches(a: BallObservation, b: BallObservation) -> bool:
    """True if the two circles overlap or touch (with the gap of the regions)."""
    return math.hypot(a.x - b.x, a.y - b.y) < a.r + b.r + _OVERLAP_GAP_PX


def _rest_candidates(
    balls: Sequence[BallObservation],
    zone: Circle | None,
    settings: AnalysisSettings,
    lists: bool = False,
) -> list[tuple[bool, bool]]:
    """Step 1: the candidates for the ball at rest: ``(candidate, bright)`` for each ball
    observation (``bright``: the condition of the brightness; a bright image is not a moving
    image).

    A merged observation (a ball image of a region with more than one ball image, section 7.3
    step 10) is a candidate: the ball at rest and the first image after the impact can be one
    region. Its brightness is the mean of its circle, and an other image that overlaps it adds
    light to it: then its brightness does not exclude it from the lines (it can be a moving
    image beside the ball at rest).

    In stream mode (``lists``: the camera has flash lists) the median is not the light of one
    flash (issue #562): the pattern is long, the light of the strobe falls along the path (a grey
    level of 24 near the tee and 5 at the edge of the view), and the first moving image can have
    2 times the median. Thus there an image is ``bright`` only if it has the ratio to each other
    image, also to the one with the most light. The first moving image is the nearest to the ball
    at rest: if one of the two has the light of more flashes, it is the ball at rest."""
    out = []
    for k, b in enumerate(balls):
        others = [o.brightness for j, o in enumerate(balls) if j != k]
        bright = bool(others) and b.brightness >= settings.rest_brightness_ratio * float(
            np.median(others)
        )
        candidate = bright
        if bright and lists:
            bright = b.brightness >= settings.rest_brightness_ratio * max(others)
        if bright and b.merged:
            bright = not any(
                j != k and f == g and _touches(u, v)
                for j, o in enumerate(balls)
                for f, u in _views(b, lists)
                for g, v in _views(o, lists)
            )
        saturated = b.saturated_fraction > settings.rest_saturated_fraction
        in_zone = zone is not None and math.hypot(b.x - zone.x, b.y - zone.y) <= zone.r
        out.append((candidate or saturated or in_zone or b.merged, bright))
    return out


def _reference(obs: Sequence[BallObservation]) -> BallObservation:
    """The first observation that is not merged (its brightness is its own), else the first."""
    return next((o for o in obs if not o.merged), obs[0])


# ---------------------------------------------------------------- step 3: the search


@dataclass(frozen=True, slots=True, eq=False)
class _Line:
    """A line of moving ball images: the images (indices) and their flash numbers (indices
    into the flashes of the frame), the fitted movement and its covariance, and the score of
    the line."""

    images: tuple[int, ...]
    flashes: tuple[int, ...]
    #: ``(p, v)``: the position (m) at the reference time and the velocity (m/s), camera frame.
    theta: np.ndarray
    #: The covariance of ``theta`` (6 x 6), from the weights of the images.
    cov: np.ndarray
    residual: float
    score: float
    speed_mps: float = 0.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "speed_mps", float(np.linalg.norm(self.theta[3:])))


def _direction_ok(a: BallObservation, b: BallObservation, settings: AnalysisSettings) -> bool:
    """Step 4: the movement in the image is within the angle of the expected direction (to the
    right, vision-frames.md section 12; ``y`` down, thus up is ``-dy``)."""
    dx, dy = b.x - a.x, b.y - a.y
    if dx <= 0.0:
        return False
    return abs(math.degrees(math.atan2(-dy, dx))) <= settings.direction_max_deg


def _trajectory(theta: np.ndarray, tau: float | np.ndarray, gdir: np.ndarray) -> np.ndarray:
    t = np.asarray(tau, dtype=np.float64)
    return theta[:3] + theta[3:] * t[..., None] + 0.5 * GRAVITY_MPS2 * (t * t)[..., None] * gdir


def _line_cov_at(cov: np.ndarray, tau: np.ndarray) -> np.ndarray:
    """The covariance (..., 3, 3) of the position of a line at the times ``tau``."""
    t = np.asarray(tau, dtype=np.float64)[..., None, None]
    return cov[:3, :3] + t * (cov[:3, 3:] + cov[3:, :3]) + t * t * cov[3:, 3:]


def _solve3_chi2_item(rx: float, ry: float, rz: float, sm: list[list[float]]) -> float | None:
    """Closed-form 3x3 ``r^T S^-1 r`` when ``S`` is well-conditioned, else ``None``."""
    a00, a01, a02 = sm[0]
    a10, a11, a12 = sm[1]
    a20, a21, a22 = sm[2]
    c00 = a11 * a22 - a12 * a21
    c01 = a12 * a20 - a10 * a22
    c02 = a10 * a21 - a11 * a20
    det = a00 * c00 + a01 * c01 + a02 * c02
    scale = abs(a00 * a11 * a22) + abs(a01 * a12 * a20) + abs(a02 * a10 * a21)
    if not math.isfinite(det) or abs(det) <= 1e-12 * max(scale, 1e-30):
        return None
    x0 = (rx * c00 + ry * (a02 * a21 - a01 * a22) + rz * (a01 * a12 - a02 * a11)) / det
    x1 = (rx * c01 + ry * (a00 * a22 - a02 * a20) + rz * (a02 * a10 - a00 * a12)) / det
    x2 = (rx * c02 + ry * (a01 * a20 - a00 * a21) + rz * (a00 * a11 - a01 * a10)) / det
    val = rx * x0 + ry * x1 + rz * x2
    return val if math.isfinite(val) else None


def _chi2(r: np.ndarray, s: np.ndarray) -> np.ndarray:
    """``r^T S^-1 r`` for stacks of 3-vectors and 3 x 3 matrices (the pseudo-inverse for a
    singular matrix of a degenerate observation: no exception)."""
    batch = r.shape[:-1]
    nb = math.prod(batch)
    if nb == 0:
        return np.empty(batch, dtype=np.float64)
    if nb == 1 and s.shape[:-2] in ((), batch):
        r0 = r.reshape(3).tolist()
        s0 = s.reshape(3, 3).tolist()
        val = _solve3_chi2_item(r0[0], r0[1], r0[2], s0)
        if val is not None:
            return np.full(batch, val, dtype=np.float64) if batch else np.float64(val)
    try:
        x = np.linalg.solve(s, r[..., None])[..., 0]
    except np.linalg.LinAlgError:
        s, r = np.broadcast_arrays(s, r[..., None])
        r = r[..., 0]
        ok = np.isfinite(s).all(axis=(-2, -1)) & np.isfinite(r).all(axis=-1)
        x = np.full(r.shape, np.inf)
        if np.any(ok):
            x[ok] = np.einsum("nij,nj->ni", np.linalg.pinv(s[ok]), r[ok])
        out = np.einsum("...i,...i->...", np.where(ok[..., None], r, 1.0), x)
        return np.where(ok, out, np.inf)
    return np.einsum("...i,...i->...", r, x)


def _search(
    imgs: Sequence[_Image],
    times_s: np.ndarray,
    gdir: np.ndarray,
    settings: AnalysisSettings,
    allowed: np.ndarray | None = None,
) -> tuple[list[_Line], bool]:
    """Step 3: the lines of 2 or more images with increasing flash numbers along the movement
    (``imgs`` are sorted by ``x``), with a fit of a straight 3D movement and the nominal gravity.

    A depth-first search. The normal equations are summed along the search; the chi-square of
    a new image is its distance from the prediction of the line, with the uncertainty of the
    line (the update of a recursive least-squares fit). The search does not continue a line:

    - if its chi-square is larger than ``line_residual_max^2 x (3 k - 6 + 3)`` (``k`` images);
    - with a gap of more than ``line_flash_gap_max`` flash numbers;
    - with an image after a skipped image that fits (the line that uses the skipped image is
      better; the scoring of step 5 also penalises it).

    A line can start after an image that fits an earlier flash: that image can be the ball at
    rest (the depth from the radius is weak, thus the ball at rest can fit as a moving image).

    A line that an other image continues (it fits the next flash) is not a result. Returns the
    lines and False if the search stopped at ``search_budget`` nodes.

    ``allowed`` (images x flashes): False for a flash that is not in the frame of the image
    (issue #515); ``None``: each image can have each flash.
    """
    n, nf = len(imgs), len(times_s)
    if n < 2 or nf < 2:
        return [], True
    if allowed is None:
        allowed = np.ones((n, nf), dtype=bool)
    tau = np.asarray(times_s, dtype=np.float64)
    grav = 0.5 * GRAVITY_MPS2 * tau * tau
    q = np.array([im.p for im in imgs])[:, None, :] - grav[None, :, None] * gdir[None, None, :]
    w_all = np.array([im.w for im in imgs])
    c_all = np.array([im.cov for im in imgs])
    gap_max = max(1, settings.line_flash_gap_max)
    r2 = settings.line_residual_max**2
    fit = settings.fit_chi2_max
    step_ok = np.zeros((n, n), dtype=bool)
    for a in range(n):
        for b in range(a + 1, n):
            if imgs[b].bright or imgs[a].bright:
                continue
            oa, ob = imgs[a].obs, imgs[b].obs
            ratio = ob.r / oa.r
            step_ok[a, b] = (
                ob.x > oa.x
                and 1.0 / settings.radius_ratio_max <= ratio <= settings.radius_ratio_max
            )
    out: list[_Line] = []
    state = {"nodes": 0, "complete": True}
    # The normal equations of each image at each flash, (n, nf, ...).
    t_ = tau[None, :, None, None]
    w_ = w_all[:, None]
    m_all = np.empty((n, nf, 6, 6))
    m_all[..., :3, :3] = w_
    m_all[..., :3, 3:] = t_ * w_
    m_all[..., 3:, :3] = t_ * w_
    m_all[..., 3:, 3:] = t_ * t_ * w_
    wq_all = np.einsum("nij,nfj->nfi", w_all, q)
    v_all = np.concatenate([wq_all, tau[None, :, None] * wq_all], axis=2)
    c_all_q = np.einsum("nfi,nfi->nf", q, wq_all)

    def normal(i: int, j: int) -> tuple[np.ndarray, np.ndarray, float]:
        return m_all[i, j], v_all[i, j], float(c_all_q[i, j])

    def visit(chosen: list[tuple[int, int]], m: np.ndarray, v: np.ndarray, c: float) -> None:
        state["nodes"] += 1
        if state["nodes"] > settings.search_budget:
            state["complete"] = False
            return
        k = len(chosen)
        i0, j0 = chosen[0]
        last_i, last_j = chosen[-1]
        try:
            cov = np.linalg.inv(m)
        except np.linalg.LinAlgError:
            return
        theta = cov @ v
        chi2 = max(c - float(v @ theta), 0.0)
        speed = float(np.linalg.norm(theta[3:]))
        if not settings.speed_min_mps <= speed <= settings.speed_max_mps:
            return
        if not _direction_ok(imgs[i0].obs, imgs[last_i].obs, settings):
            return
        cand_i = [a for a in range(last_i + 1, n) if step_ok[last_i, a]]
        cand_j = list(range(last_j + 1, min(nf, last_j + gap_max + 1)))
        children: list[tuple[int, int]] = []
        extended = False
        if cand_i and cand_j:
            ia = np.array(cand_i)
            jb = np.array(cand_j)
            pred = theta[:3] + theta[3:] * tau[jb][:, None]
            r = q[ia][:, jb] - pred[None, :, :]
            s = c_all[ia][:, None] + _line_cov_at(cov, tau[jb])[None]
            inc = _chi2(r, s)
            ok = allowed[ia][:, jb]
            fits = (inc <= fit) & ok
            extended = bool(np.any(fits))
            seen = np.cumsum(np.cumsum(fits, axis=0), axis=1) > 0
            limit = r2 * (max(3 * (k + 1) - 6, 0) + 3)
            for a in range(len(cand_i)):
                for b in range(len(cand_j)):
                    if not ok[a, b]:
                        continue
                    if a > 0 and b > 0 and seen[a - 1, b - 1]:
                        continue  # a skipped image fits: the longer line is better
                    if chi2 + float(inc[a, b]) <= limit:
                        children.append((cand_i[a], cand_j[b]))
        if not extended:
            residual = math.sqrt(chi2 / (3 * k - 6)) if k >= 3 else 0.0
            if residual <= settings.line_residual_max:
                out.append(
                    _Line(
                        tuple(i for i, _ in chosen),
                        tuple(j for _, j in chosen),
                        theta,
                        cov,
                        residual,
                        residual - settings.image_weight * k,
                    )
                )
        for i, j in children:
            mm, vv, cc = normal(i, j)
            visit([*chosen, (i, j)], m + mm, v + vv, c + cc)
            if not state["complete"]:
                return

    for i1 in range(n):
        if imgs[i1].bright:
            continue
        for j1 in range(nf - 1):
            if not allowed[i1, j1]:
                continue
            m1, v1, c1 = normal(i1, j1)
            for i2 in range(i1 + 1, n):
                if not step_ok[i1, i2]:
                    continue
                for j2 in range(j1 + 1, min(nf, j1 + gap_max + 1)):
                    if not allowed[i2, j2]:
                        continue
                    if _skips_a_fitting_image(
                        imgs, q, c_all, tau, (i1, j1), (i2, j2), step_ok, fit, allowed
                    ):
                        continue
                    m2, v2, c2 = normal(i2, j2)
                    visit([(i1, j1), (i2, j2)], m1 + m2, v1 + v2, c1 + c2)
                    if not state["complete"]:
                        return out, False
    return out, True


def _skips_a_fitting_image(
    imgs: Sequence[_Image],
    q: np.ndarray,
    c_all: np.ndarray,
    tau: np.ndarray,
    first: tuple[int, int],
    second: tuple[int, int],
    step_ok: np.ndarray,
    fit: float,
    allowed: np.ndarray,
) -> bool:
    """True if an image between two images fits a flash between their flashes (the line of two
    points is the interpolation of the two positions)."""
    (i1, j1), (i2, j2) = first, second
    if i2 - i1 < 2 or j2 - j1 < 2:
        return False
    mids = [a for a in range(i1 + 1, i2) if step_ok[i1, a] and step_ok[a, i2]]
    if not mids:
        return False
    ia = np.array(mids)
    for jm in range(j1 + 1, j2):
        lam = (tau[jm] - tau[j1]) / (tau[j2] - tau[j1])
        pred = q[i1, j1] + lam * (q[i2, j2] - q[i1, j1])
        s = c_all[ia] + (1.0 - lam) ** 2 * c_all[i1] + lam * lam * c_all[i2]
        if np.any((_chi2(q[ia, jm] - pred, s) <= fit) & allowed[ia, jm]):
            return True
    return False


# ---------------------------------------------------------------- step 5: one camera


@dataclass(frozen=True, slots=True, eq=False)
class _CameraHypothesis:
    """One assignment of one camera: a line, one moving image, or nothing; the ball at rest (or
    none); the launch time from the ball at rest; and the parts of the score."""

    camera: Camera
    line: _Line | None
    #: Image index to flash index (into the flashes of the frame).
    assignment: Mapping[int, int]
    #: The ball at rest (an image of ``_Frame.imgs``), or None.
    rest: _Image | None
    #: The launch time from the ball at rest of this camera (s from the reference time).
    launch_s: float | None
    #: The score without the parts that depend on the other camera.
    score: float
    #: The flashes before the first image that have no explanation if they are after the launch:
    #: their times (s).
    lead_unexplained_s: tuple[float, ...] = ()
    #: The first flash index (None without a moving image).
    first: int | None = None
    #: The number of unused ball observations on the path of the line (step 5).
    on_path: int = 0
    #: A window of the launch time from the hints of this camera (tee zone, session
    #: calibration), ``(lo, hi)`` in s, or None.
    window_s: tuple[float, float] | None = None
    #: True if a flash is at the limit of the count of the flashes at rest (step 5).
    count_open: bool = False
    #: True if the ball at rest fits as a moving image of a flash at the launch time too.
    rest_at_flash: bool = False


def _flashes_at_rest(
    rest: BallObservation,
    moving: Sequence[BallObservation],
    settings: AnalysisSettings,
    black: float = 0.0,
) -> tuple[int, int, int]:
    """Step 6: round(brightness of the ball at rest / brightness of the first moving image),
    and the range ``(lo, hi)`` of the count that the brightness permits. ``moving`` is in the
    sequence of the flashes. The first image is the nearest to the ball at rest: the light of
    the strobe falls along the path, so a median of all the images gives a ratio that is too
    large. Merged moving images are not used if there are others (an overlap adds light). The
    range is one value only if the ratio is near an integer (``rest_count_tolerance``) and the
    ball at rest is not saturated. A saturated ball at rest gives a lower limit only (``hi`` =
    -1): the count is then the ratio rounded up (less the tolerance), 2 or more if the first
    moving image is not saturated. ``black``: ``_Frame.black_dn``."""
    first = _reference(moving) if moving else None
    ratio = _light_ratio(rest, first, black) if first else math.nan
    if not math.isfinite(ratio):
        return 0, 0, -1
    k = round(ratio)
    if rest.saturated_fraction > settings.rest_saturated_limit:
        # The ratio is a lower limit. One flash does not saturate a moving image: if the first
        # one is not saturated, the ball at rest has 2 flashes or more (as in step 5).
        lo = max(math.floor(ratio), 1)
        if first.saturated_fraction <= settings.rest_saturated_limit:
            lo = max(lo, 2)
        return max(math.ceil(ratio - settings.rest_count_tolerance), lo), lo, -1
    if abs(ratio - k) <= settings.rest_count_tolerance:
        return k, k, k
    return k, math.floor(ratio), math.ceil(ratio)


def _light_ratio(a: BallObservation, b: BallObservation, black: float) -> float:
    """The light of ``a`` divided by the light of ``b`` (nan: ``b`` has no brightness)."""
    return (a.brightness + black) / (b.brightness + black) if b.brightness > 0.0 else math.nan


def _overlap_part(a: BallObservation, b: BallObservation) -> float:
    """The part of the area of circle ``a`` that circle ``b`` covers (0 to 1)."""
    d, r1, r2 = math.hypot(a.x - b.x, a.y - b.y), a.r, b.r
    if d >= r1 + r2:
        return 0.0
    if d <= abs(r1 - r2):
        return min(r1, r2) ** 2 / (r1 * r1)
    c1 = max(-1.0, min(1.0, (d * d + r1 * r1 - r2 * r2) / (2.0 * d * r1)))
    c2 = max(-1.0, min(1.0, (d * d + r2 * r2 - r1 * r1) / (2.0 * d * r2)))
    lens = (
        r1 * r1 * math.acos(c1)
        + r2 * r2 * math.acos(c2)
        - 0.5 * math.sqrt(max((-d + r1 + r2) * (d + r1 - r2) * (d - r1 + r2) * (d + r1 + r2), 0.0))
    )
    return lens / (math.pi * r1 * r1)


def _rest_count_range(
    rest: BallObservation,
    first: BallObservation,
    settings: AnalysisSettings,
    overlap: float = 0.0,
    black: float = 0.0,
) -> tuple[float, float]:
    """The range of the number of flashes at rest that the brightness permits (steps 5 and
    6): the brightness of the ball at rest / the brightness of the first moving image (the
    nearest one: the light of the strobe changes along the path), +-0.5. A saturated ball at
    rest gives a lower limit only. For a merged region the number includes the moving images in
    the region (step 5 adds them to the number of flashes before the launch). ``overlap``: the
    number of flashes of light that moving images found in the circle of the ball at rest add
    (the sum of their parts of its area); it is subtracted. In stream mode (``black``:
    ``_Frame.black_dn``, more than 0) only the lower limit gets it: the brightness of a dim ball
    image (section 7.3 step 14) does not contain the light of the other images."""
    ratio = _light_ratio(rest, first, black)
    if not math.isfinite(ratio):
        return 0.0, math.inf  # no brightness: no limit
    lo, hi = ratio - overlap - 0.5, ratio - (0.0 if black > 0.0 else overlap) + 0.5
    if rest.saturated_fraction > settings.rest_saturated_limit:
        hi = math.inf
        if (
            first.saturated_fraction <= settings.rest_saturated_limit
            and rest.saturated_fraction - overlap > settings.rest_saturated_limit
        ):
            # The light of one flash does not saturate a moving image: a saturated part that
            # the overlap with a moving image does not explain needs 2 flashes or more.
            lo = max(lo, 1.5)
    return lo, hi


def _same_ball_range(
    now: BallObservation, before: BallObservation, count: int, black: float = 0.0
) -> tuple[float, float]:
    """The range of the number of flashes at rest in a frame, from the light of the same ball at
    rest in an earlier frame (issue #515). The ball was at rest for all the ``count`` flashes of
    the earlier frame, because a later frame shows it at the same place. The same ball at the
    same place needs no comparison with a moving image, which has less light.

    A saturated pixel tells only that the light did not decrease below its limit. Thus the
    smallest change of the brightness for one flash more or less comes from the pixels that are
    not saturated, and the limits are at half that change."""
    if before.brightness <= 0.0 or now.brightness <= 0.0:
        return 0.0, math.inf
    ratio = _light_ratio(now, before, black)
    part = before.saturated_fraction
    if part <= 0.0 and now.saturated_fraction <= 0.0:
        return count * ratio - 0.5, count * ratio + 0.5
    level = max(before.brightness - 255.0 * part, 0.0)  # the light of the other pixels
    less = level / count / before.brightness / 2.0
    more = max(min(level / count, 255.0 * (1.0 - part) - level), 0.0) / before.brightness / 2.0
    lo = float(count) if less >= _REST_LIGHT_STEP_MIN and ratio > 1.0 - less else 0.0
    hi = math.inf
    if more >= _REST_LIGHT_STEP_MIN:
        if ratio < 1.0 + more:
            hi = float(count)
        else:
            lo = count + 1.0
    return lo, hi


def _launch_times(theta: np.ndarray, d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For each line of sight ``d`` (n, 3): the time (s) at which the movement (without
    gravity) is nearest to it, and that distance (m)."""
    n = d.shape[0]
    if n == 0:
        return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)
    px, py, pz = float(theta[0]), float(theta[1]), float(theta[2])
    vx, vy, vz = float(theta[3]), float(theta[4]), float(theta[5])
    if n <= 32:
        taus = np.empty(n, dtype=np.float64)
        misses = np.empty(n, dtype=np.float64)
        for idx, (dx, dy, dz) in enumerate(d.tolist()):
            pd = px * dx + py * dy + pz * dz
            vd = vx * dx + vy * dy + vz * dz
            ax, ay, az = px - pd * dx, py - pd * dy, pz - pd * dz
            bx, by, bz = vx - vd * dx, vy - vd * dy, vz - vd * dz
            bb = bx * bx + by * by + bz * bz
            t = -(ax * bx + ay * by + az * bz) / bb if bb > 0.0 else 0.0
            cx, cy, cz = ax + bx * t, ay + by * t, az + bz * t
            taus[idx] = t
            misses[idx] = math.sqrt(cx * cx + cy * cy + cz * cz)
        return taus, misses
    p, v = theta[:3], theta[3:]
    a = p[None, :] - (d @ p)[:, None] * d
    b = v[None, :] - (d @ v)[:, None] * d
    bb = b[:, 0] * b[:, 0] + b[:, 1] * b[:, 1] + b[:, 2] * b[:, 2]
    ab = a[:, 0] * b[:, 0] + a[:, 1] * b[:, 1] + a[:, 2] * b[:, 2]
    tau = -ab / np.where(bb > 0.0, bb, 1.0)
    tau = np.where(bb > 0.0, tau, 0.0)
    c = a + b * tau[:, None]
    miss = np.sqrt(c[:, 0] * c[:, 0] + c[:, 1] * c[:, 1] + c[:, 2] * c[:, 2])
    return tau, miss


def _nearest_times(theta: np.ndarray, d: np.ndarray, gdir: np.ndarray) -> np.ndarray:
    """For each line of sight ``d`` (n, 3), the time (s) at which the path with gravity is
    nearest to it (two steps of a linearisation of the path: the first is exact without
    gravity, the second corrects the gravity; over 20 ms the gravity moves the ball 2 mm)."""
    n = d.shape[0]
    if n == 0:
        return np.empty(0, dtype=np.float64)
    gx, gy, gz = float(gdir[0]), float(gdir[1]), float(gdir[2])
    px, py, pz = float(theta[0]), float(theta[1]), float(theta[2])
    vx0, vy0, vz0 = float(theta[3]), float(theta[4]), float(theta[5])
    if n <= 32:
        out = np.empty(n, dtype=np.float64)
        for idx, (dx, dy, dz) in enumerate(d.tolist()):
            tau_i = 0.0
            for _ in range(2):
                g_t = GRAVITY_MPS2 * tau_i
                g_half = 0.5 * g_t * tau_i
                pos_x = px + vx0 * tau_i + g_half * gx
                pos_y = py + vy0 * tau_i + g_half * gy
                pos_z = pz + vz0 * tau_i + g_half * gz
                vel_x = vx0 + g_t * gx
                vel_y = vy0 + g_t * gy
                vel_z = vz0 + g_t * gz
                p_d = pos_x * dx + pos_y * dy + pos_z * dz
                v_d = vel_x * dx + vel_y * dy + vel_z * dz
                pax, pay, paz = pos_x - p_d * dx, pos_y - p_d * dy, pos_z - p_d * dz
                vax, vay, vaz = vel_x - v_d * dx, vel_y - v_d * dy, vel_z - v_d * dz
                vv = vax * vax + vay * vay + vaz * vaz
                if vv > 0.0:
                    tau_i -= (pax * vax + pay * vay + paz * vaz) / vv
            out[idx] = tau_i
        return out
    dx, dy, dz = d[:, 0], d[:, 1], d[:, 2]
    tau = np.zeros(n, dtype=np.float64)
    for _ in range(2):
        g_t = GRAVITY_MPS2 * tau
        g_half = 0.5 * g_t * tau
        pos_x = px + vx0 * tau + g_half * gx
        pos_y = py + vy0 * tau + g_half * gy
        pos_z = pz + vz0 * tau + g_half * gz
        vel_x = vx0 + g_t * gx
        vel_y = vy0 + g_t * gy
        vel_z = vz0 + g_t * gz
        p_d = pos_x * dx + pos_y * dy + pos_z * dz
        v_d = vel_x * dx + vel_y * dy + vel_z * dz
        pax = pos_x - p_d * dx
        pay = pos_y - p_d * dy
        paz = pos_z - p_d * dz
        vax = vel_x - v_d * dx
        vay = vel_y - v_d * dy
        vaz = vel_z - v_d * dz
        vv = vax * vax + vay * vay + vaz * vaz
        pv = pax * vax + pay * vay + paz * vaz
        s = -pv / np.where(vv > 0.0, vv, 1.0)
        tau = tau + s
    return tau


@dataclass(frozen=True, slots=True, eq=False)
class _Frame:
    """What the evaluation of one camera in one frame needs."""

    camera: Camera
    model: CameraModel
    size: tuple[int, int]
    #: The candidates for the moving images and the ball at rest (merged observations too),
    #: sorted by ``x``.
    imgs: list[_Image]
    #: The ball observations that are not in ``imgs`` (beyond ``max_candidates``).
    others: tuple[BallObservation, ...]
    clubs: tuple[ClubObservation, ...]
    times_s: np.ndarray
    gdir: np.ndarray
    #: The tee zone of this camera (a hint), or None.
    zone: Circle | None = None
    #: The up direction (unit vector) and a point of the mat, in this camera frame, from the
    #: session calibration; or None.
    mat: tuple[np.ndarray, np.ndarray] | None = None
    lines: list[_Line] = field(default_factory=list)
    #: False if the search stopped at its budget.
    complete: bool = True
    #: Issue #515: the saved frame of each flash (``_NOT_EXPOSED``: the flash is in no frame of
    #: this camera). ``None``: no flash lists, all the flashes are in ``_ONE_FRAME``.
    flash_frame: np.ndarray | None = None
    #: Issue #562, only with flash lists: the times (s) of the club flashes of each saved frame.
    #: They light the ball at rest as the ball flashes do, but they have no flash number here.
    club_times_s: Mapping[int, np.ndarray] = field(default_factory=dict)
    #: The black level (grey levels) that the camera subtracts, to compare the light of two
    #: images (``AnalysisSettings.stream_black_dn``); 0 without flash lists.
    black_dn: float = 0.0
    #: The cached coordinates/covariances of ``imgs``: ``(n, 3)``, ``(n, 3)``, ``(n, 3, 3)``, bool.
    p_all: np.ndarray = field(init=False, repr=False)
    d_all: np.ndarray = field(init=False, repr=False)
    cov_all: np.ndarray = field(init=False, repr=False)
    bright_all: np.ndarray = field(init=False, repr=False)
    grav_times: np.ndarray = field(init=False, repr=False)
    #: Cached rest-place validity per image index keyed by placement thresholds.
    _rest_ok_cache: dict[tuple[float, float, float], tuple[bool, ...]] = field(
        init=False, repr=False, default_factory=dict
    )
    min_interval_s: float = field(init=False, repr=False)
    #: ``flash_frame`` with a value for a camera without flash lists too.
    frame_of: np.ndarray = field(init=False, repr=False)

    def frame_times(self, frame: int) -> np.ndarray:
        """The times (s) of all the flashes that light one saved frame, also the club flashes."""
        times = self.times_s[self.frame_of == frame]
        club = self.club_times_s.get(frame)
        return times if club is None else np.sort(np.concatenate([times, club]))

    def club_count(self, frame: int) -> int:
        """The number of the club flashes of one saved frame."""
        return len(self.club_times_s.get(frame, ()))

    def times_of(self, views: Sequence[tuple[int, BallObservation]]) -> np.ndarray:
        """The times (s) of all the flashes that light the frames of ``views``."""
        return np.sort(np.concatenate([self.frame_times(f) for f in {f for f, _ in views}]))

    def views_before(self, im: _Image, end_s: float) -> tuple[tuple[int, BallObservation], ...]:
        """The views of ``im`` up to the launch: the frames whose first flash is at ``end_s`` or
        before it, and always the first view. After the launch the ball is not at its place: an
        object that a later frame shows there is a different one (issue #515)."""
        if len(im.views) == 1:
            return im.views
        return im.views[:1] + tuple(
            (f, o) for f, o in im.views[1:] if float(self.frame_times(f)[0]) <= end_s
        )

    def exposed(self) -> np.ndarray:
        """For each flash: True if the camera exposed it."""
        return self.frame_of != _NOT_EXPOSED

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "frame_of",
            np.full(len(self.times_s), _ONE_FRAME)
            if self.flash_frame is None
            else self.flash_frame,
        )
        if self.imgs:
            object.__setattr__(self, "p_all", np.array([im.p for im in self.imgs]))
            object.__setattr__(self, "d_all", np.array([im.d for im in self.imgs]))
            object.__setattr__(self, "cov_all", np.array([im.cov for im in self.imgs]))
            object.__setattr__(
                self, "bright_all", np.array([im.bright for im in self.imgs], dtype=bool)
            )
        else:
            object.__setattr__(self, "p_all", np.empty((0, 3), dtype=np.float64))
            object.__setattr__(self, "d_all", np.empty((0, 3), dtype=np.float64))
            object.__setattr__(self, "cov_all", np.empty((0, 3, 3), dtype=np.float64))
            object.__setattr__(self, "bright_all", np.empty(0, dtype=bool))
        object.__setattr__(
            self,
            "grav_times",
            0.5 * GRAVITY_MPS2 * (self.times_s * self.times_s)[:, None] * self.gdir,
        )
        object.__setattr__(self, "min_interval_s", _min_interval(self.times_s))


#: The ball at rest of a line, its launch time (s) and True for ``launch-at-flash``.
type _Rest = tuple[_Image | None, float | None, bool]


def _choose_rest(frame: _Frame, line: _Line, settings: AnalysisSettings) -> list[_Rest]:
    """Step 1: the ball at rest of a line: an image that is not in the line, on the line
    before its first image (within ``rest_line_radii`` radii), not before the first flash, and
    with a radius near the radius of the first image. The candidates of step 1 first; then the
    one nearest to the start of the line. A merged observation can be the ball at rest (the
    ball at rest and the first image after the impact in one region). An observation that is
    not a candidate is not the ball at rest if a flash follows the launch after the ball moved
    a quarter of its diameter and before it moved one diameter (the two images would be one
    region). If the line passes it at the time of a flash (within 0.1 interval), it can be a
    moving image of that flash as well: it comes after the other observations, and the third
    value is True (``launch-at-flash``). Returns the image, the launch time (s) and that
    value: one entry, the best one.

    With flash lists, only the frames before the launch tell that an object is at rest. An object
    that a frame after the launch shows too is not the ball: it comes after the others. It is not
    left out: a round thing at the place of the ball (a tee) is one object with the ball. If one
    of the observations is in more than one frame, the result has all of them, the best one
    first: this sequence is not sure then, and ``_evaluate`` takes the one with the best score.

    With flash lists, an observation that has another one of the result behind it, in its first
    frame or in an earlier one, is not the ball at rest: the ball moves only forward, thus it is a
    moving image (issue #562: the first moving image of a ball that touches the mat after the
    launch is on the line of the later images, and the ball at rest is only near that line). An
    object that stays after the launch does not remove others."""
    times = frame.times_s
    first_tau = float(times[line.flashes[0]])
    gap = frame.min_interval_s
    # The ball at rest is lit by one flash or more: the launch is after the first flash of the
    # first frame that shows it (with a margin for the error of the fit).
    margin = 0.1 * gap if math.isfinite(gap) else 0.0
    touch = 2.0 * BALL_RADIUS_M / max(line.speed_mps, 1e-9)
    near_flash = 0.1 * gap if math.isfinite(gap) else 0.0
    r_first = frame.imgs[line.images[0]].obs.r
    tol = 0.25 * BALL_RADIUS_M / max(line.speed_mps, 1e-9)
    found: list[tuple[bool, bool, bool, bool, float, _Image]] = []
    used = set(line.images)
    cand_idx = [k for k in range(len(frame.imgs)) if k not in used]
    if not cand_idx:
        return [(None, None, False)]
    rest_key = (
        settings.rest_zone_margin_radii,
        settings.rest_height_min_m,
        settings.rest_height_max_m,
    )
    rest_ok = frame._rest_ok_cache.get(rest_key)
    if rest_ok is None:
        rest_ok = tuple(_rest_place_ok(im, frame, settings) for im in frame.imgs)
        frame._rest_ok_cache[rest_key] = rest_ok
    cand_idx = [k for k in cand_idx if rest_ok[k]]
    if not cand_idx:
        return [(None, None, False)]
    taus, misses = _launch_times(line.theta, frame.d_all[cand_idx])
    for k, tau, miss in zip(cand_idx, taus.tolist(), misses.tolist(), strict=True):
        im = frame.imgs[k]
        if miss > settings.rest_line_radii * BALL_RADIUS_M:
            continue
        views = frame.views_before(im, tau + tol)
        lit = frame.times_of(views)
        if not (len(lit) and float(lit[0]) - margin <= tau < first_tau):
            continue
        ratio = im.obs.r / r_first
        if not settings.rest_radius_ratio_min <= ratio <= settings.rest_radius_ratio_max:
            continue
        at_flash = False
        still = len(views) > 1
        if not (im.obs.merged or im.rest_candidate or still):
            dt = lit - tau
            if np.any((dt > 0.25 * touch) & (dt < touch)):
                continue
            # It fits as a moving image of that flash too: the ball at rest only after the
            # others, and the result is ``launch-at-flash``.
            at_flash = len(im.views) == 1 and bool(np.any(np.abs(dt) < near_flash))
        # An object at the same place in two frames before the launch is at rest: it comes first.
        gone = len(views) == len(im.views)
        found.append((gone, still, im.rest_candidate, not at_flash, tau, im))
    if not found:
        return [(None, None, False)]
    if frame.flash_frame is not None:
        found = [f for f in found if not any(g[0] and _behind(g[5], f[5]) for g in found)]
    found.sort(key=lambda f: f[:5], reverse=True)  # the first one of equal ones stays first
    if not any(len(f[5].views) > 1 for f in found):
        del found[1:]
    return [(f[5], f[4], not f[3]) for f in found]


def _behind(a: _Image, b: _Image) -> bool:
    """True if the image ``a`` is a quarter radius or more to the left of ``b`` (the ball moves to
    the right), and no later than ``b`` (the first frames that show them)."""
    return a.views[0][0] <= b.views[0][0] and a.obs.x < b.obs.x - 0.25 * b.obs.r


def _overlaps(x: float, y: float, r: float, o: BallObservation) -> bool:
    return math.hypot(x - o.x, y - o.y) < r + o.r + _OVERLAP_GAP_PX


def _explained(
    frame: _Frame,
    circle: np.ndarray,
    unused: Sequence[int],
    fits_here: np.ndarray,
    rest: _Image | None,
    settings: AnalysisSettings,
    saved: int = _ONE_FRAME,
) -> bool:
    """Step 5: a fact explains a missing image with the predicted circle ``(x, y, r)``.
    ``saved``: the saved frame of the flash; only the objects in that frame can hide the image.

    The facts: outside the image or near its edge; an overlap with the ball at rest, a merged
    region, an other ball observation or the box of a club head. An unused observation that
    fits the predicted position (``fits_here``) is not an explanation: it is the image, thus
    evidence against the line (penalised as an unused image on the path)."""
    x, y, r = float(circle[0]), float(circle[1]), float(circle[2])
    if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(r)):
        return True
    w, h = frame.size
    m = settings.edge_margin_radii * r
    if x < m - 0.5 or y < m - 0.5 or x > w - 0.5 - m or y > h - 0.5 - m:
        return True
    lists = frame.flash_frame is not None
    if rest is not None and rest.in_frame(saved) and _overlaps(x, y, r, rest.obs):
        return True
    for k, fits in zip(unused, fits_here, strict=True):
        im = frame.imgs[k]
        if not fits and im.in_frame(saved) and _overlaps(x, y, r, im.obs):
            return True
    for o in frame.others:
        if _frame_of(o, lists) == saved and _overlaps(x, y, r, o):
            return True
    for c in frame.clubs:
        if _frame_of(c, lists) != saved:
            continue
        if c.box_x_min - r <= x <= c.box_x_max + r and c.box_y_min - r <= y <= c.box_y_max + r:
            return True
    return False


def _hint_window(
    frame: _Frame, line: _Line, settings: AnalysisSettings
) -> tuple[float, float] | None:
    """A window of the launch time from the hints of this camera (step 5, without a ball at
    rest): the tee zone (the line passes the tee zone; the zone radius gives the width) and
    the session calibration (the height of the centre of the ball at rest above the mat is
    ``rest_height_min_m`` to ``rest_height_max_m``). The intersection, or None."""
    first_tau = float(frame.times_s[line.flashes[0]])
    lo, hi = -math.inf, math.inf
    speed = max(line.speed_mps, 1e-9)
    if frame.zone is not None:
        dx, dy, dz = rays_cam(frame.model, np.array([frame.zone.x]), np.array([frame.zone.y]))
        d = np.array([float(dx[0]), float(dy[0]), float(dz[0])])
        tau = float(_nearest_times(line.theta, d[None, :], frame.gdir)[0])
        depth = float(np.linalg.norm(_trajectory(line.theta, tau, frame.gdir)))
        half = (frame.zone.r / frame.model.fx_px * depth + BALL_RADIUS_M) / speed
        lo, hi = max(lo, tau - half), min(hi, tau + half)
    if frame.mat is not None:
        up, point = frame.mat
        # height(t) = up . (p0 + v t + g t^2 / 2 gdir - point): a quadratic in t.
        a2 = 0.5 * GRAVITY_MPS2 * float(up @ frame.gdir)
        a1 = float(up @ line.theta[3:])
        a0 = float(up @ (line.theta[:3] - point))
        times = []
        for h in (settings.rest_height_min_m, settings.rest_height_max_m):
            c0 = a0 - h
            if abs(a2) > 0.0:
                disc = a1 * a1 - 4.0 * a2 * c0
                if disc > 0.0:
                    sq = math.sqrt(disc)
                    two_a = 2.0 * a2
                    real = [(-a1 - sq) / two_a, (-a1 + sq) / two_a]
                elif disc == 0.0:
                    real = [-a1 / (2.0 * a2)]
                else:
                    real = []
            elif abs(a1) > 0.0:
                real = [-c0 / a1]
            else:
                real = []
            before = [t for t in real if t <= first_tau and a1 + 2.0 * a2 * t > 0.0]
            times.append(max(before) if before else None)
        t_lo, t_hi = times
        if t_lo is not None:
            lo = max(lo, t_lo)
        if t_hi is not None:
            hi = min(hi, t_hi)
    if not (math.isfinite(lo) or math.isfinite(hi)):
        return None
    if lo > hi:
        return None
    return lo, hi


def _path_chi2(
    p_u: np.ndarray,
    c_u: np.ndarray,
    d_u: np.ndarray,
    theta: np.ndarray,
    cov: np.ndarray,
    gdir: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Nearest times and chi-square against the path ``theta`` for the selected images."""
    tau = _nearest_times(theta, d_u, gdir)
    r = p_u - _trajectory(theta, tau, gdir)
    chi2 = _chi2(r, c_u + _line_cov_at(cov, tau))
    return tau, chi2


def _on_path(
    ims: Sequence[_Image],
    theta: np.ndarray,
    cov: np.ndarray,
    frame: _Frame,
    launch_s: float | None,
    settings: AnalysisSettings,
    *,
    indices: Sequence[int] | None = None,
) -> np.ndarray:
    """Step 5: for each image (not bright), True if it is on the path ``theta`` (in the frame
    of its camera) after the launch: its chi-square against the path at its nearest time,
    with the uncertainty of the path, is ``fit_chi2_max`` or less. Without a launch time: after
    the first flash minus half an interval."""
    if not ims:
        return np.zeros(0, dtype=bool)
    if indices is not None:
        idx = np.asarray(indices, dtype=np.intp)
        p_u = frame.p_all[idx]
        c_u = frame.cov_all[idx]
        d_u = frame.d_all[idx]
        bright = frame.bright_all[idx]
    else:
        p_u = np.array([im.p for im in ims])
        c_u = np.array([im.cov for im in ims])
        d_u = np.array([im.d for im in ims])
        bright = np.array([im.bright for im in ims])
    tau, chi2 = _path_chi2(p_u, c_u, d_u, theta, cov, frame.gdir)
    times = frame.times_s
    tau_lo = launch_s if launch_s is not None else float(times[0]) - 0.5 * _min_interval(times)
    return (chi2 <= settings.fit_chi2_max) & (tau >= tau_lo) & ~bright


def _rest_light(
    frame: _Frame, line: _Line, rest: _Image, launch: float, settings: AnalysisSettings
) -> tuple[float, bool]:
    """Step 5: the light of the ball at rest against the launch time, for each frame that shows
    it before the launch (without flash lists: one frame). Returns the penalty, and True if a
    flash is at the limit of the count of the flashes at rest.

    The flashes that lit the circle of the ball at rest: the flashes before the launch, and for
    a merged region also the flashes of the moving images in it (within 2.2 radii). The launch
    time from the line has an uncertainty: the time of a quarter radius of movement. A flash in
    that time can count or not. A moving image less than one radius from the ball at rest makes
    one almost round region: the detector can report it without ``merged``, thus it can count."""
    speed = max(line.speed_mps, 1e-9)
    tol = 0.25 * BALL_RADIUS_M / speed
    end = launch + _REST_OVERLAP_RADII * BALL_RADIUS_M / speed
    first_obs = _reference([frame.imgs[k].obs for k in line.images])
    views = frame.views_before(rest, launch + tol)
    # A frame after the launch shows an object at the place of the ball at rest: possible (a tee),
    # but weaker evidence for the ball at rest. One time, not for each flash. It can also be the
    # ball at rest, with a later launch: then the count of the flashes at rest is open.
    count_open = len(views) < len(rest.views)
    penalty = _STAYS_PART * settings.image_weight if count_open else 0.0
    known: tuple[BallObservation, int] | None = None
    for i, (saved, obs) in enumerate(views):
        # All the flashes that light the frame, also the club flashes (issue #562).
        times = frame.frame_times(saved)
        if i + 1 < len(views):
            # A later frame before the launch shows the ball at the same place: all these flashes
            # are at rest, and the light has no question.
            if not obs.merged:
                known = obs, len(times)
            continue
        # The moving images of the line that overlap the ball at rest: the detector found them
        # as separate circles (section 7.3 step 10). Their light in the circle of the ball at
        # rest is their part of its area.
        moving = [frame.imgs[k] for k in line.images]
        inside = [im.obs for im in moving if im.in_frame(saved) and _touches(obs, im.obs)]
        overlap = sum(_overlap_part(obs, o) for o in inside)
        if obs.merged and not inside:
            # One circle for the region: its light includes the moving images in it.
            k_lo = int(np.sum(times < end - tol))
            k_hi = int(np.sum(times < end + tol))
        elif inside:
            # Separate circles: the light of the images found is the overlap above. A flash
            # near the launch, or in the region without a circle of the line, can count.
            k_lo = int(np.sum(times < launch - tol))
            maybe = int(np.sum((times >= launch - tol) & (times < end + tol)))
            in_line = frame.times_s[[j for j in line.flashes if frame.frame_of[j] == saved]]
            k_hi = k_lo + maybe - int(np.sum((in_line >= launch - tol) & (in_line < end + tol)))
        else:
            k_lo = int(np.sum(times < launch - tol))
            k_hi = int(np.sum(times < launch + BALL_RADIUS_M / speed))
        lo, hi = _rest_count_range(obs, first_obs, settings, overlap, frame.black_dn)
        if known is not None and not obs.merged and not inside:
            lo, hi = _same_ball_range(obs, *known, frame.black_dn)
        diff = max(lo - k_hi, k_lo - hi, 0.0)
        penalty += settings.rest_count_penalty * math.ceil(diff - 1e-9)
        # A flash at the limit (the launch, or the edge of the region of the ball at rest): the
        # brightness cannot tell if it lit the ball at rest. Then flash numbers shifted by one
        # with one more missed image are almost as probable (step 5, the decision).
        count_open = count_open or k_hi > k_lo
    if frame.flash_frame is not None:
        # A later frame with a flash before the launch shows the ball at rest too. If the
        # detector did not find it there, it is a missed image.
        last = float(frame.frame_times(views[-1][0])[-1])
        for saved in sorted(set(frame.frame_of.tolist()) - {_NOT_EXPOSED}):
            times = frame.frame_times(saved)
            if float(times[0]) > last and not rest.in_frame(saved):
                if float(times[0]) < launch - tol and not _hidden_rest(frame, rest, saved):
                    penalty += settings.missing_image_penalty
                    break
                # The first flash of the frame is at the launch: the image can be a moving one.
                count_open = count_open or abs(float(times[0]) - launch) <= tol
    return penalty, count_open


def _hidden_rest(frame: _Frame, rest: _Image, saved: int) -> bool:
    """True if an object in the frame ``saved`` can hide the ball at rest."""
    o = rest.obs
    others = [im.obs for im in frame.imgs if im is not rest and im.in_frame(saved)]
    others += [b for b in frame.others if b.real_frame == saved]
    return any(_touches(o, b) for b in others) or any(
        c.real_frame == saved
        and c.box_x_min - o.r <= o.x <= c.box_x_max + o.r
        and c.box_y_min - o.r <= o.y <= c.box_y_max + o.r
        for c in frame.clubs
    )


def _evaluate(
    frame: _Frame,
    line: _Line,
    settings: AnalysisSettings,
    *,
    score_cutoff: float | None = None,
    choice: _Rest | None = None,
) -> _CameraHypothesis | None:
    """Step 5 for one line: the ball at rest, the missing images, the unused images on the
    path and the flashes at rest. If ``score_cutoff`` is given and the partial lower bound on
    the score strictly exceeds it, return ``None`` (the line cannot enter the top hypotheses).
    ``choice``: the ball at rest; ``None``: the one of ``_choose_rest`` with the best score."""
    if choice is None:
        choices = _choose_rest(frame, line, settings)
        if len(choices) > 1:
            scored = [
                _evaluate(frame, line, settings, score_cutoff=score_cutoff, choice=c)
                for c in choices
            ]
            return min((h for h in scored if h is not None), key=lambda h: h.score, default=None)
        choice = choices[0]
    rest, launch, rest_at_flash = choice
    times = frame.times_s
    nf = len(times)
    has_rest = rest is not None and launch is not None
    rest_bonus = settings.image_weight if has_rest else 0.0
    if score_cutoff is not None and line.score - rest_bonus > score_cutoff:
        return None
    in_line = set(line.images)
    unused = [k for k in range(len(frame.imgs)) if k not in in_line and frame.imgs[k] is not rest]
    on_path = 0
    if unused:
        ims = [frame.imgs[k] for k in unused]
        u_idx = np.asarray(unused, dtype=np.intp)
        p_u = frame.p_all[u_idx]
        c_u = frame.cov_all[u_idx]
        d_u = frame.d_all[u_idx]
        bright_u = frame.bright_all[u_idx]
        # ``unused`` and the images checked for being behind the launch are the exact same subset,
        # so evaluate nearest times and chi2 once for both checks.
        tau_u, chi2_u = _path_chi2(p_u, c_u, d_u, line.theta, line.cov, frame.gdir)
        fits_path = chi2_u <= settings.fit_chi2_max
        tau_lo = launch if has_rest else -math.inf
        on_path = int(np.sum(fits_path & (tau_u >= tau_lo) & ~bright_u))
        if has_rest:
            assert launch is not None
            # An other image on the path before the launch (also a bright image or a merged
            # region): the ball was at rest there, thus it can be the true ball at rest.
            speed = max(line.speed_mps, 1e-9)
            early = launch - BALL_RADIUS_M / speed
            # A merged circle of the region of the ball at rest, a quarter radius or more
            # behind it: the two circles cannot both be the ball at rest; this one can be the
            # true ball at rest and the chosen one the first image after the impact.
            region = np.array(
                [
                    any(
                        o.merged and rest.in_frame(f) and _touches(o, rest.obs) for f, o in im.views
                    )
                    for im in ims
                ],
                dtype=bool,
            )
            region &= tau_u < launch - 0.25 * BALL_RADIUS_M / speed
            # An object that a frame after the launch shows too is not the ball at rest.
            end = launch + 0.25 * BALL_RADIUS_M / speed
            stays = np.array([len(frame.views_before(im, end)) < len(im.views) for im in ims])
            on_path += int(np.sum(fits_path & ((tau_u < early) | region) & ~stays))
    score = line.score + settings.unused_on_path_penalty * on_path
    if score_cutoff is not None and score - rest_bonus > score_cutoff:
        return None
    assigned = set(line.flashes)
    exposed = frame.exposed()
    # A flash that the camera did not expose has no image: it is not a missed image.
    unassigned = [j for j in range(nf) if j not in assigned and exposed[j]]
    lead: list[float] = []
    first = line.flashes[0]
    if unassigned:
        ua = np.asarray(unassigned, dtype=np.intp)
        pos_u = line.theta[:3] + line.theta[3:] * times[ua][:, None] + frame.grav_times[ua]
        circles_u = sphere_circles(frame.model, pos_u, BALL_RADIUS_M)
        if unused:
            r = p_u[:, None, :] - pos_u[None, :, :]
            s = c_u[:, None] + _line_cov_at(line.cov, times[ua])[None]
            fits_u = _chi2(r, s) <= settings.fit_chi2_max
            if frame.flash_frame is not None:
                fits_u &= np.array(
                    [[frame.imgs[k].in_frame(int(frame.frame_of[j])) for j in ua] for k in unused]
                )
        else:
            fits_u = np.zeros((0, len(unassigned)), dtype=bool)
        for idx_j, j in enumerate(unassigned):
            explained = _explained(
                frame,
                circles_u[idx_j],
                unused,
                fits_u[:, idx_j],
                rest,
                settings,
                int(frame.frame_of[j]),
            )
            if j < first:
                if not explained:
                    lead.append(float(times[j]))
            elif not explained:
                score += settings.missing_image_penalty
                if score_cutoff is not None and score - rest_bonus > score_cutoff:
                    return None
    window = None
    if has_rest:
        assert rest is not None and launch is not None
        score -= settings.image_weight
        penalty, count_open = _rest_light(frame, line, rest, launch, settings)
        score += penalty
    else:
        window = _hint_window(frame, line, settings)
        count_open = False
    return _CameraHypothesis(
        frame.camera,
        line,
        dict(zip(line.images, line.flashes, strict=True)),
        rest,
        launch,
        score,
        tuple(lead),
        first,
        on_path,
        window,
        count_open,
        rest_at_flash,
    )


def _rest_height_ok(im: _Image, frame: _Frame, settings: AnalysisSettings) -> bool:
    """True without the session calibration, or if the height of the image above the mat is
    ``rest_height_min_m`` to ``rest_height_max_m`` within 3 sigma of its position."""
    if frame.mat is None:
        return True
    up, point = frame.mat
    h = float(up @ (im.p - point))
    sigma = math.sqrt(max(float(up @ im.cov @ up), 0.0))
    return settings.rest_height_min_m - 3 * sigma <= h <= settings.rest_height_max_m + 3 * sigma


def _rest_place_ok(im: _Image, frame: _Frame, settings: AnalysisSettings) -> bool:
    """Step 1: the place of a ball at rest, if the hints tell it. With a tee zone: the centre
    is in the zone, or less than ``rest_zone_margin_radii`` of its radius outside it. With the
    session calibration: the height above the mat permits a ball at rest
    (``_rest_height_ok``). A moving image some radii along the path, or a static object away
    from the tee, is then not the ball at rest."""
    zone = frame.zone
    if zone is not None:
        dist = math.hypot(im.obs.x - zone.x, im.obs.y - zone.y)
        if dist > zone.r + settings.rest_zone_margin_radii * im.obs.r:
            return False
    return _rest_height_ok(im, frame, settings)


def _single_hypotheses(frame: _Frame, settings: AnalysisSettings) -> list[_CameraHypothesis]:
    """Step 5: one moving image and a ball at rest before it (no line). The flash number comes
    from the ball at rest: at least 1 flash at rest, plus 1 for a merged region (the region has
    the ball at rest and the first image after the impact). The brightness of a ball at rest
    that is not merged and not saturated gives the number of flashes at rest (in each frame
    that shows it). Each other
    candidate image after the ball at rest adds ``unused_on_path_penalty`` (it can be a moving
    image that this hypothesis does not explain). Without a candidate of step 1 and without a
    tee zone, the first image (smallest ``x``) can be the ball at rest: with one flash at rest
    it has the brightness of a moving image. With the session calibration its height above the
    mat must permit a ball at rest."""
    nf = len(frame.times_s)
    rests = [
        im
        for im in frame.imgs
        if (im.rest_candidate or len(im.views) > 1) and _rest_place_ok(im, frame, settings)
    ]
    plain = [im for im in frame.imgs if not im.bright]
    if (
        not rests
        and frame.zone is None
        and len(plain) >= 2
        and _rest_height_ok(plain[0], frame, settings)
    ):
        rests = [plain[0]]
    out: list[_CameraHypothesis] = []
    for k, im in enumerate(frame.imgs):
        if im.bright:
            continue
        for rest in rests:
            if rest is im or not _direction_ok(rest.obs, im.obs, settings):
                continue
            ratio = rest.obs.r / im.obs.r
            if not settings.rest_radius_ratio_min <= ratio <= settings.rest_radius_ratio_max:
                continue
            # The other images after the ball at rest (moving images that this hypothesis does
            # not explain) or before it (the true ball at rest, then this one is a moving image).
            others = sum(
                1
                for o in frame.imgs
                if o is not im
                and o is not rest
                and (not o.bright or not _direction_ok(rest.obs, o.obs, settings))
                and (
                    _direction_ok(rest.obs, o.obs, settings)
                    or _direction_ok(o.obs, rest.obs, settings)
                )
            )
            base = -2.0 * settings.image_weight + settings.unused_on_path_penalty * others
            # A merged ball at rest: the first image after the impact is in its region; it is
            # this image only if the two touch.
            lit_min = 1
            if rest.obs.merged and not (rest.shares_frame(im) and _touches(rest.obs, im.obs)):
                lit_min = 2
            clean = not (rest.obs.merged or im.obs.merged) and im.obs.brightness > 0
            for j in range(1, nf):
                if not im.in_frame(int(frame.frame_of[j])):
                    continue
                before = frame.frame_of[:j]
                # Only the frames with a flash before this image can show the ball at rest.
                views = frame.views_before(rest, float(frame.times_s[j - 1]))
                seen = [f for f, _ in views]
                # The flashes before this image in the first frame of the ball at rest.
                n_club = frame.club_count(seen[0])
                if int(np.sum(before == seen[0])) + n_club < min(
                    lit_min, int(np.sum(frame.frame_of == seen[0])) + n_club
                ):
                    continue
                score = base
                if len(views) < len(rest.views):  # as in ``_rest_light``
                    score += _STAYS_PART * settings.image_weight
                for i, (saved, obs) in enumerate(views if clean else ()):
                    count = _light_ratio(obs, im.obs, frame.black_dn)
                    n_lit = int(np.sum(before == saved)) + frame.club_count(saved)
                    if count <= 0.0 or obs.merged:
                        continue
                    if i + 1 < len(views):  # all its flashes are at rest
                        diff = float(len(frame.frame_times(saved))) - n_lit
                    elif i and not views[i - 1][1].merged:
                        n_known = len(frame.frame_times(views[i - 1][0]))
                        lo, hi = _same_ball_range(obs, views[i - 1][1], n_known, frame.black_dn)
                        diff = max(lo - n_lit, n_lit - hi, 0.0)
                    elif obs.saturated_fraction > settings.rest_saturated_limit:
                        diff = max(count - 0.5 - n_lit, 0.0)
                    else:
                        diff = max(abs(count - n_lit) - 0.5, 0)
                    score += settings.rest_count_penalty * diff
                # A flash of a later frame before this image: no image of the ball at all.
                lost = (before > seen[-1]) if frame.flash_frame is not None else before < 0
                score += settings.rest_count_penalty * int(np.sum(lost))
                out.append(_CameraHypothesis(frame.camera, None, {k: j}, rest, None, score, (), j))
    out.sort(key=lambda h: h.score)
    return out[:_SINGLE_HYPOTHESES_PER_CAMERA]


def _camera_hypotheses(frame: _Frame, settings: AnalysisSettings) -> list[_CameraHypothesis]:
    """Step 5 for one camera: the best line hypotheses, the best hypotheses with one moving
    image, and the hypothesis without a moving image. After an incomplete search the result is
    ``ambiguous`` in all cases: then the step evaluates fewer lines (a limit of the time)."""
    n_max = settings.lines_evaluated_max if frame.complete else _HYPOTHESES_PER_CAMERA
    lines = sorted(frame.lines, key=lambda ln: ln.score)[:n_max]
    evaluated: list[_CameraHypothesis] = []
    for ln in lines:
        # The score of a hypothesis is at least the line score minus the ball at rest (the
        # other parts are penalties): the later lines cannot enter the best ones.
        cutoff: float | None = None
        if len(evaluated) >= _HYPOTHESES_PER_CAMERA:
            evaluated.sort(key=lambda h: h.score)
            del evaluated[_HYPOTHESES_PER_CAMERA:]
            cutoff = evaluated[-1].score
            if ln.score - settings.image_weight > cutoff:
                break
        hyp = _evaluate(frame, ln, settings, score_cutoff=cutoff)
        if hyp is not None:
            evaluated.append(hyp)
    evaluated.sort(key=lambda h: h.score)
    out = [_CameraHypothesis(frame.camera, None, {}, None, None, 0.0)]
    out.extend(evaluated[:_HYPOTHESES_PER_CAMERA])
    out.extend(_single_hypotheses(frame, settings))
    return out


# ---------------------------------------------------------------- steps 5 and 7: two cameras


@dataclass(frozen=True, slots=True, eq=False)
class _Joint:
    hyps: Mapping[Camera, _CameraHypothesis]
    frames: Mapping[Camera, _Frame]
    total: float
    #: The flash pairs (flash index to the image indices of camera A and B, and the distance).
    pairs: tuple[tuple[int, int, int, float], ...]
    #: The launch window of the decision (s), or None.
    window_s: tuple[float, float] | None = None
    #: The unused ball observations on the path of a line (both cameras, step 5 and 7).
    unexplained: int = 0

    def labels(self) -> dict[int, int]:
        """The flash index of each used observation (``-1`` for the ball at rest)."""
        out: dict[int, int] = {}
        for c, h in self.hyps.items():
            imgs = self.frames[c].imgs
            for k, j in h.assignment.items():
                out[id(imgs[k].obs)] = j
            if h.rest is not None:
                out[id(h.rest.obs)] = -1
        return out

    def consecutive(self) -> bool:
        for c, h in self.hyps.items():
            js = sorted(h.assignment.values())
            # Only the flashes that the camera exposed count.
            if js and int(np.sum(self.frames[c].exposed()[js[0] : js[-1] + 1])) != len(js):
                return False
        return True

    def first(self) -> int:
        return min((h.first for h in self.hyps.values() if h.first is not None), default=0)

    def speed_mps(self) -> float | None:
        for cam in CAMERAS:
            h = self.hyps.get(cam)
            if h is not None and h.line is not None:
                return h.line.speed_mps
        return None


def _to_unit(line: _Line, rot: np.ndarray, t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    big = np.zeros((6, 6))
    big[:3, :3] = rot
    big[3:, 3:] = rot
    theta = big @ line.theta
    theta[:3] += t
    return theta, big @ line.cov @ big.T


def _motion_chi2(
    a: _CameraHypothesis,
    b: _CameraHypothesis,
    frames: Mapping[Camera, _Frame],
    calibration: CameraCalibration,
    cache: dict[int, tuple[np.ndarray, np.ndarray]],
) -> float | None:
    """Step 7: the chi-square of the difference of the movements of the two cameras (unit
    frame): two lines (position and velocity), or a line and one image (the position of the
    image against the line at the time of its flash). None if it cannot be tested. ``cache``
    keeps the lines of camera B in the unit frame."""
    rot = np.asarray(calibration.R_unit_cam_b, dtype=np.float64)
    t = np.asarray(calibration.t_unit_cam_b, dtype=np.float64)
    times = frames["a"].times_s
    if a.line is not None and b.line is not None:
        if id(b) not in cache:
            cache[id(b)] = _to_unit(b.line, rot, t)
        tb, cb = cache[id(b)]
        diff = a.line.theta - tb
        try:
            return float(diff @ np.linalg.solve(a.line.cov + cb, diff))
        except np.linalg.LinAlgError:
            return None
    if a.line is not None and b.assignment and b.line is None:
        k, j = next(iter(b.assignment.items()))
        im = frames["b"].imgs[k]
        p = rot @ im.p + t
        cov = rot @ im.cov @ rot.T
        tau = times[j]
        r = p - _trajectory(a.line.theta, tau, frames["a"].gdir)
        return float(_chi2(r, cov + _line_cov_at(a.line.cov, tau)))
    if b.line is not None and a.assignment and a.line is None:
        k, j = next(iter(a.assignment.items()))
        im = frames["a"].imgs[k]
        p = rot.T @ (im.p - t)
        cov = rot.T @ im.cov @ rot
        tau = times[j]
        r = p - _trajectory(b.line.theta, tau, frames["b"].gdir)
        return float(_chi2(r, cov + _line_cov_at(b.line.cov, tau)))
    return None


def _cross_on_path(
    hx: _CameraHypothesis,
    x: Camera,
    frame_y: _Frame,
    calibration: CameraCalibration,
    settings: AnalysisSettings,
) -> np.ndarray:
    """For each image of the other camera ``frame_y``: True if it is on the path of the line of
    ``hx`` (camera ``x``), turned into the frame of the other camera."""
    assert hx.line is not None
    rot = np.asarray(calibration.R_unit_cam_b, dtype=np.float64)
    t = np.asarray(calibration.t_unit_cam_b, dtype=np.float64)
    if x == "a":
        m, off = rot.T, -(rot.T @ t)
    else:
        m, off = rot, t
    big = np.zeros((6, 6))
    big[:3, :3] = m
    big[3:, 3:] = m
    theta = big @ hx.line.theta
    theta[:3] += off
    cov = big @ hx.line.cov @ big.T
    return _on_path(
        frame_y.imgs,
        theta,
        cov,
        frame_y,
        hx.launch_s,
        settings,
        indices=range(len(frame_y.imgs)),
    )


def _joint(
    frames: Mapping[Camera, _Frame],
    hyps: Mapping[Camera, list[_CameraHypothesis]],
    epipolar: np.ndarray | None,
    impact_window_s: tuple[float, float] | None,
    settings: AnalysisSettings,
    calibration: CameraCalibration | None = None,
) -> list[_Joint]:
    """Steps 5 and 7 for the two cameras together.

    The launch time: from the ball at rest of a camera; else a window from the hints (the tee
    zone and the session calibration of each camera, the impact time of the microphone). The
    launch times of the two cameras must agree, and a launch from the ball at rest must be in
    the window of the microphone. The first image must be after the launch; each flash after
    the launch and before the first image needs an image or an explanation. The images of one
    flash must pass the epipolar check, and the movements of the two cameras must agree."""
    cams = [c for c in CAMERAS if c in hyps]
    times = next(iter(frames.values())).times_s
    half = 0.5 * _min_interval(times)
    out: list[_Joint] = []
    unit_b: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    rest_pairs: dict[tuple[int, int], float] = {}
    cross: dict[int, np.ndarray] = {}

    def lower(combo: tuple[_CameraHypothesis, ...]) -> float:
        # The only negative parts of the joint score are the pairs (and the pair of the balls
        # at rest): a lower limit of the total.
        n_pairs = min(len(h.assignment) for h in combo) + 1 if len(combo) == 2 else 0
        return sum(h.score for h in combo) - settings.pair_bonus * n_pairs

    best_total = math.inf
    for combo in sorted(product(*(hyps[c] for c in cams)), key=lower):
        if lower(combo) > best_total + settings.ambiguity_score + settings.missing_image_penalty:
            break  # no later combination can be the best or almost as good
        chosen = dict(zip(cams, combo, strict=True))
        total = sum(h.score for h in combo)
        unexplained = sum(h.on_path for h in combo)
        launches = [h.launch_s for h in combo if h.launch_s is not None]
        if len(launches) == 2 and abs(launches[0] - launches[1]) > half:
            total += settings.pair_fail_penalty
        window: tuple[float, float] | None = None
        if launches:
            window = (launches[0], launches[0])
            if impact_window_s is not None and not (
                impact_window_s[0] <= launches[0] <= impact_window_s[1]
            ):
                total += settings.pair_fail_penalty
        else:
            lo, hi = -math.inf, math.inf
            for w in [h.window_s for h in combo if h.window_s is not None] + (
                [impact_window_s] if impact_window_s is not None else []
            ):
                lo, hi = max(lo, w[0]), min(hi, w[1])
            if lo > hi:
                total += settings.pair_fail_penalty
            elif math.isfinite(lo) or math.isfinite(hi):
                window = (lo, hi)
        first_missing = False
        for h in combo:
            if h.first is None:
                continue
            w = (h.launch_s, h.launch_s) if h.launch_s is not None else window
            if w is None:
                continue
            lo, hi = w
            if float(times[h.first]) <= lo:
                total += settings.pair_fail_penalty
            if h.line is None:
                continue
            # An image soon after the launch overlaps the ball at rest (found or not): one
            # region, thus no separate image.
            near = _REST_OVERLAP_RADII * BALL_RADIUS_M / max(h.line.speed_mps, 1e-9)
            late = sorted(t for t in h.lead_unexplained_s if t > hi + near)
            if late and not any(lo < float(t) < late[0] for t in times):
                # The first flash after the launch: the club head (section 5) or a bright
                # region near the ball at rest can hide its image. Counted once for the
                # two cameras (one cause).
                late = late[1:]
                first_missing = True
            total += settings.missing_image_penalty * len(late)
        if first_missing:
            total += settings.first_missing_penalty
        pairs: list[tuple[int, int, int, float]] = []
        if epipolar is not None and calibration is not None and len(cams) == 2:
            ha, hb = chosen["a"], chosen["b"]
            if ha.rest is not None and hb.rest is not None:
                # The ball at rest is a pair too: it counts like the pair of a moving image.
                key = (id(ha.rest), id(hb.rest))
                if key not in rest_pairs:
                    rest_pairs[key] = float(
                        epipolar_distance_px(calibration, ha.rest.d, hb.rest.d)[0, 0]
                    )
                e = rest_pairs[key]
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
            chi2 = _motion_chi2(ha, hb, frames, calibration, unit_b)
            if chi2 is not None and not chi2 <= settings.motion_chi2_max:
                total += settings.motion_fail_penalty
            # The images of the other camera that the decision does not use but that are on
            # the path of a line: evidence against the line (as in one camera, step 5).
            for x, y in (("a", "b"), ("b", "a")):
                hx, hy = chosen[x], chosen[y]
                if hx.line is None:
                    continue
                if id(hx) not in cross:
                    cross[id(hx)] = _cross_on_path(hx, x, frames[y], calibration, settings)
                imgs_y = frames[y].imgs
                n_cross = sum(
                    1
                    for k, on in enumerate(cross[id(hx)])
                    if on and k not in hy.assignment and imgs_y[k] is not hy.rest
                )
                total += settings.unused_on_path_penalty * n_cross
                unexplained += n_cross
        out.append(_Joint(chosen, frames, total, tuple(sorted(pairs)), window, unexplained))
        best_total = min(best_total, total)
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
    joints: list[_Joint],
    radar_ball_speed_mps: float | None,
    radar_ball_speed_sigma_mps: float | None,
    settings: AnalysisSettings,
) -> tuple[_Joint, bool, list[_Joint]]:
    """Step 5: the best joint assignment. If an assignment with other flash numbers is almost
    equally good (a difference of ``ambiguity_score`` or less), ``ambiguous``. Then the radar
    ball speed (with its uncertainty) removes the assignments that are too slow: the side radar
    measures a part of the speed, thus its value is a lower limit only. Of the rest, the best
    score, then consecutive flash numbers, then the later flash numbers (without a launch time
    the last image is most probably of the last flash).

    The third part: the rival assignments that the selected one does not use (all of them,
    also the ones that the radar removed; section 8.8, issue #231)."""
    best = joints[0]
    margin = settings.ambiguity_score
    if any(h.count_open for h in best.hyps.values()):
        # A flash at the limit of the flashes at rest: an assignment with one more missed
        # image is almost as probable.
        margin += settings.missing_image_penalty
    near = [j for j in joints if j.total <= best.total + margin]
    rivals = [j for j in near[1:] if _conflict(best, j)]
    if not rivals:
        return best, False, []
    group = [best, *rivals]
    every = list(group)
    radar = _number(radar_ball_speed_mps)
    sigma = _number(radar_ball_speed_sigma_mps)
    if radar is not None and sigma is not None and radar > 0.0 and sigma > 0.0:
        floor = radar - settings.radar_sigma_factor * sigma
        fast = [j for j in group if (j.speed_mps() or 0.0) >= floor]
        if fast:
            group = fast

    def key(j: _Joint) -> tuple[float, bool, int]:
        # With a ball at rest: the fewest flashes at rest that explain its light (a saturated
        # ball at rest gives a lower limit only). Without: the later flash
        # numbers (the last image is most probably of the last flash).
        # Equal scores within 0.001 (the rounding of the sums) are equal.
        rest = any(h.rest is not None for h in j.hyps.values())
        return round(j.total, 3), not j.consecutive(), j.first() if rest else -j.first()

    chosen = min(group, key=key)
    return chosen, True, [j for j in every if j is not chosen and _conflict(chosen, j)]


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


def club_images(
    clubs: Sequence[ClubObservation],
    flashes: Sequence[Flash],
    flash_frames: Mapping[int, Collection[int]] | None = None,
) -> tuple[ClubImage, ...]:
    """Step 8 for the images of one camera. With ``flash_frames`` (the flash numbers of each
    saved frame, issue #515), each saved frame alone with its own flashes."""
    if flash_frames is None:
        return _club_images(clubs, flashes)
    out: list[ClubImage] = []
    for saved in sorted({c.real_frame for c in clubs}):
        own = flash_frames.get(saved, ())
        out.extend(
            _club_images(
                [c for c in clubs if c.real_frame == saved], [f for f in flashes if f.flash in own]
            )
        )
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
            models[cam] = default_camera_model(cam, w, h)
            calibrated = False
    return models, calibrated


def _mats(
    session: SessionCalibration | None, calibration: CameraCalibration | None
) -> dict[Camera, tuple[np.ndarray, np.ndarray]]:
    """The up direction and the reference point of the fixture (on the mat) in each camera
    frame, from the session calibration (section 6.6: column 3 of ``R_unit_fixture`` is the
    level). Only with a session calibration of the status ``ok`` or ``warning`` (never
    ``fail``), and a camera calibration."""
    if session is None or calibration is None or session.status == "fail":
        return {}
    up = np.asarray(session.R_unit_fixture, dtype=np.float64)[:, 2]
    point = np.asarray(session.t_unit_fixture, dtype=np.float64)
    out = {}
    for cam in CAMERAS:
        rot = camera_pose(calibration, cam)
        t = np.zeros(3) if cam == "a" else np.asarray(calibration.t_unit_cam_b, dtype=np.float64)
        out[cam] = (rot.T @ up, rot.T @ (point - t))
    return out


def _flash_frame(flashes: Sequence[Flash], own: Mapping[int, Collection[int]]) -> np.ndarray:
    """The saved frame of each flash (``_NOT_EXPOSED``: none) from the flash lists."""
    frame_of = {n: saved for saved, numbers in own.items() for n in numbers}
    return np.array([frame_of.get(f.flash, _NOT_EXPOSED) for f in flashes], dtype=np.intp)


def _search_exposed(
    imgs: Sequence[_Image],
    times_s: np.ndarray,
    gdir: np.ndarray,
    settings: AnalysisSettings,
    flash_frame: np.ndarray,
) -> tuple[list[_Line], bool]:
    """``_search`` with only the flashes that the camera exposed (thus the gap of
    ``line_flash_gap_max`` counts these only), each image with the flashes of its frame."""
    index = np.flatnonzero(flash_frame != _NOT_EXPOSED)
    allowed = np.array(
        [[im.in_frame(int(flash_frame[j])) for j in index] for im in imgs], dtype=bool
    ).reshape(len(imgs), len(index))
    lines, complete = _search(imgs, times_s[index], gdir, settings, allowed)
    return [replace(ln, flashes=tuple(int(index[j]) for j in ln.flashes)) for ln in lines], complete


def _moved(
    chosen: Mapping[Camera, _CameraHypothesis], frames: Mapping[Camera, _Frame], j: int
) -> bool:
    """True if in a camera the image of flash ``j`` is a separate circle whose centre is a
    quarter radius or more from the centre of the ball at rest (detector 1.2.0, section 7.3
    step 10): the ball moved before that flash, thus the flash did not light the ball at
    rest."""
    for cam, h in chosen.items():
        if h.rest is None:
            continue
        for k, jj in h.assignment.items():
            obs = frames[cam].imgs[k].obs
            rest = h.rest.obs
            if jj == j and math.hypot(obs.x - rest.x, obs.y - rest.y) >= 0.25 * rest.r:
                return True
    return False


def _rest_count(
    frame: _Frame, h: _CameraHypothesis, uncertain: bool, settings: AnalysisSettings
) -> tuple[int, tuple[int, int], bool, int]:
    """Step 6 for one camera: the number of flashes at rest, its range, True if the count is
    independent of the flash numbers, and the largest count if the flashes that this camera did
    not expose are at rest too (issue #515; without flash lists: the end of the range).
    ``uncertain``: the association is ambiguous.

    With flash lists, the count is the flashes of the shot before the last frame that shows the
    ball at rest (they are all at rest), plus the count from the light in that frame."""
    assert h.rest is not None
    lists = frame.flash_frame is not None
    times_s = frame.times_s
    saved, obs = h.rest.views[0]
    known: tuple[BallObservation, int] | None = None
    for f, o in h.rest.views[1:]:
        # A round object that stays at that place after the launch is not evidence.
        if h.launch_s is None or float(frame.frame_times(f)[0]) < h.launch_s:
            known = None if obs.merged else (obs, len(frame.frame_times(saved)))
            saved, obs = f, o
    index = np.flatnonzero(frame.frame_of == saved)
    in_frame = [k for k, j in h.assignment.items() if frame.frame_of[j] == saved]

    n_club = frame.club_count(saved)

    def shot_count(k: int) -> int:
        """The ball flashes of the shot up to the flash ``k`` (from 1) of this frame. The club
        flashes of the frame come first; if only they lit the ball at rest: the ball flashes
        before this frame (issue #562)."""
        if not lists:
            return k
        k = max(k, 1) - n_club
        return int(index[0]) if k < 1 else int(index[min(k, len(index)) - 1]) + 1

    floor = shot_count(1) if lists else 0
    k_max = max(shot_count(n_club + len(index) - len(in_frame)), floor)
    k_lo = k_hi = None
    independent = False
    if obs.merged and h.launch_s is not None:
        # The region has a moving image too: the count from the launch time. The launch time
        # comes from the line, thus from the flash numbers.
        k_rest = int(np.sum(times_s < h.launch_s))
    elif obs.merged:
        # One moving image: the first image after the impact is in the region of the ball at
        # rest, or it is this image if the two touch. The count comes from the flash numbers.
        k_rest = min(h.assignment.values(), default=1) - 1
        if any(_touches(obs, frame.imgs[k].obs) for k in in_frame):
            k_rest += 1
    else:
        seq = sorted(h.assignment, key=lambda k: h.assignment[k])
        k_rest, k_lo, k_hi = _flashes_at_rest(
            obs, [frame.imgs[k].obs for k in seq], settings, frame.black_dn
        )
        # The brightness does not use the flash numbers (only the sequence of the images).
        # ``(0, -1)``: no usable brightness ratio, thus no evidence.
        independent = (k_lo, k_hi) != (0, -1)
        if known is not None and not any(_touches(obs, frame.imgs[k].obs) for k in in_frame):
            r_lo, r_hi = _same_ball_range(obs, *known, frame.black_dn)
            if (r_lo, r_hi) != (0.0, math.inf):
                independent = True
                k_lo = max(math.ceil(r_lo), 1)
                k_hi = -1 if r_hi == math.inf else max(math.floor(r_hi), k_lo)
                k_rest = max(k_rest, k_lo) if k_hi < 0 else min(max(k_rest, k_lo), k_hi)
        k_rest, k_lo = shot_count(k_rest), shot_count(k_lo)
        k_hi = k_max if k_hi < 0 else shot_count(k_hi)
    count = int(min(max(k_rest, floor), k_max))
    if k_lo is None and uncertain:
        # The count comes from the flash numbers or the launch time, and the flag says that
        # they can be wrong: one flash more or less is possible.
        k_lo, k_hi = k_rest - 1, k_rest + 1
    lo = count if k_lo is None else int(min(max(k_lo, floor), k_max))
    hi = count if k_hi is None else int(min(max(k_hi, floor), k_max))
    lo, hi = min(lo, count), max(hi, count)
    open_hi = hi
    if lists and hi <= index[-1]:
        # The camera did not expose the flashes between this one and its next one in the frame.
        open_hi = int(index[index >= hi][0])
    elif lists and not in_frame:
        # All the flashes of the frame can be at rest: then also the flashes up to the next one
        # that the camera exposed, and more if an object there can hide the ball at rest.
        later = np.flatnonzero(frame.exposed() & (np.arange(len(times_s)) > index[-1]))
        open_hi = int(later[0]) if len(later) else len(times_s)
        if len(later) and _hidden_rest(frame, h.rest, int(frame.frame_of[later[0]])):
            nxt = np.flatnonzero(frame.frame_of == frame.frame_of[later[0]])
            labelled = [j for j in h.assignment.values() if j in nxt]
            open_hi = min(labelled) if labelled else int(nxt[-1]) + 1
    return count, (lo, hi), independent, max(open_hi, hi)


def _close_open_counts(
    counts: dict[Camera, int],
    ranges: dict[Camera, tuple[int, int]],
    independent: dict[Camera, bool],
    open_hi: Mapping[Camera, int],
) -> None:
    """Step 6: a camera that did not expose a flash after the last one at rest cannot tell if
    that flash is at rest too (issue #515). If the other camera gives a count in the open range,
    its count is used, else the range gets the open end (of two open ends the smaller one)."""
    is_open = {cam: hi for cam, hi in open_hi.items() if hi > ranges[cam][1]}
    for cam, other in (("a", "b"), ("b", "a")):
        if cam not in is_open:
            continue
        lo, hi = ranges[cam][0], is_open[cam]
        closed = other in ranges and other not in is_open
        if closed and lo <= ranges[other][0] and ranges[other][1] <= hi:
            counts[cam], ranges[cam] = counts[other], ranges[other]
            independent[cam] = independent[other]
        else:
            ranges[cam] = (lo, max(min(is_open.values()), ranges[cam][1]))


@dataclass(frozen=True, slots=True)
class _Part:
    """The images of one frame of one joint assignment: the ball at rest and the moving images
    of each camera, and the pairs."""

    rest: Mapping[Camera, BallImage | None]
    moving: Mapping[Camera, tuple[BallImage, ...]]
    pairs: tuple[StereoPair, ...]


def _part(joint: _Joint, frames: Mapping[Camera, _Frame], frame_flashes: Sequence[Flash]) -> _Part:
    """The images of one frame of ``joint`` (as the selected assignment gives them)."""
    rest: dict[Camera, BallImage | None] = {}
    moving: dict[Camera, tuple[BallImage, ...]] = {}
    images: dict[Camera, dict[int, BallImage]] = {}
    for cam in CAMERAS:
        h = joint.hyps[cam]
        fr = frames[cam]
        images[cam] = {}
        for k, j in sorted(h.assignment.items(), key=lambda kv: kv[1]):
            f = frame_flashes[j]
            images[cam][k] = BallImage(fr.imgs[k].obs, False, f.flash, f.t_us)
        moving[cam] = tuple(images[cam].values())
        rest[cam] = None if h.rest is None else BallImage(h.rest.obs, True, None, None)
    pairs = tuple(
        StereoPair(
            frame_flashes[j].frame,
            frame_flashes[j].flash,
            frame_flashes[j].t_us,
            images["a"][ka],
            images["b"][kb],
            e,
        )
        for j, ka, kb, e in joint.pairs
    )
    return _Part(rest, moving, pairs)


def _assemble(
    parts: Sequence[_Part],
) -> tuple[dict[Camera, BallImage | None], dict[Camera, tuple[BallImage, ...]], tuple]:
    """The ball at rest (the first frame that has one), the moving images and the pairs of all
    the frames, as ``associate`` gives them."""
    rest: dict[Camera, BallImage | None] = {c: None for c in CAMERAS}
    moving: dict[Camera, list[BallImage]] = {c: [] for c in CAMERAS}
    pairs: list[StereoPair] = []
    for p in parts:
        for cam in CAMERAS:
            if rest[cam] is None and p.rest[cam] is not None:
                rest[cam] = p.rest[cam]
            moving[cam].extend(p.moving[cam])
        pairs.extend(p.pairs)
    return (
        rest,
        {c: tuple(sorted(moving[c], key=lambda i: i.t_us or 0.0)) for c in CAMERAS},
        tuple(pairs),
    )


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
    radar_ball_speed_sigma_mps: float | None = None,
    session_calibration: SessionCalibration | None = None,
    flash_frames: Mapping[Camera, Mapping[int, Collection[int]]] | None = None,
    club_flash_us: Mapping[Camera, Mapping[int, Sequence[float]]] | None = None,
) -> Association:
    """Step 2 of the analysis (vision-design.md section 8.2).

    - ``detections``: all the ``FrameDetections`` of the record (step 1).
    - ``flashes``: the flashes of the record (section 6.3, ``record_flashes``).
    - ``camera_calibration``: for the lines of sight and the pairs (step 7). ``None``, or a
      calibration of an other image size: the default lens (section 11.4) and no pairs.
    - ``tee_zones``: the tee zones of the tee watcher (a hint for the ball at rest and, without
      a ball at rest, for the launch time).
    - ``radar_ball_speed_mps`` and ``radar_ball_speed_sigma_mps``: the radar ball speed and its
      standard uncertainty (a hint for step 5). The step uses the radar speed only with its
      uncertainty, and only as a lower limit of the ball speed among assignments that are
      almost equally good; it never clears ``ambiguous``.
    - ``impact_us``: the impact time from the microphone (``mic_us`` of the controller record
      minus the sound delay; ``impact_from_microphone``), or ``None``. The step always uses it:
      without a ball at rest it gives the window of the launch time; with a ball at rest it
      checks the launch time. Launch = impact + ``contact_half_us``, window
      +-2 ``impact_sigma_us``.
    - ``image_sizes``: the size ``(width, height)`` of the frames of each camera (for the
      default lens and the edge of the image). Default: 1280 x 800.
    - ``session_calibration``: without a ball at rest, the height of the path above the mat
      gives a window of the launch time (with a camera calibration of the frame size only).
    - ``flash_frames``: the flash lists of a stream window (issue #515,
      ``frames.image_flashes``): for each camera, the numbers of the flashes in the exposure of
      each saved frame (``BallObservation.real_frame``). An image gets only a flash number of
      its frame, and a flash in no frame has no image in that camera. A camera that is not in
      it: no lists, each image can have each flash.
    - ``club_flash_us``: for the cameras of ``flash_frames``, the times (controller us) of the club
      flashes in the exposure of each saved frame (issue #562). They light the ball at rest too.

    Each frame (camera trigger) is associated alone with its own flashes. A stream window is
    one frame here (``frames.join_ball_frames``).
    """
    settings = settings or AnalysisSettings()
    zones = dict(tee_zones or {})
    sizes = {c: (IMAGE_WIDTH_PX, IMAGE_HEIGHT_PX) for c in CAMERAS}
    sizes.update(dict(image_sizes or {}))
    models, calibrated = _models(camera_calibration, sizes)
    cal = camera_calibration if calibrated else None
    gdirs = {c: down_cam(cal, c) for c in CAMERAS}
    mats = _mats(session_calibration, cal)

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
    rest_ranges: dict[Camera, tuple[int, int]] = {}
    # Issue #415: for each camera that gave a count, True if the count does not use the flash
    # numbers of the moving images (``Association.flashes_at_rest_independent``).
    rest_independent: dict[Camera, bool] = {}
    ambiguous = False
    reasons: list[str] = []
    # The images of each frame for the rival associations (issue #231).
    parts: list[_Part] = []
    rival_parts: list[tuple[int, _Part]] = []
    rivals_complete = True
    lists = {c: v for c, v in (flash_frames or {}).items() if v is not None}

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
            # Merged observations too (detector 1.2.0 gives one for each ball image of a
            # merged region, with a larger uncertainty): they can be moving images.
            usable = sorted(good, key=lambda b: -b.confidence)[: settings.max_candidates]
            usable.sort(key=lambda b: (b.x, b.y))
            own = lists.get(cam)
            flash_frame = None if own is None else _flash_frame(frame_flashes, own)
            club_us = {} if own is None else (club_flash_us or {}).get(cam) or {}
            rest = _rest_candidates(usable, zones.get(cam), settings, own is not None)
            imgs = _images(usable, models[cam], rest, settings, own is not None)
            others = tuple(b for b in balls if all(b is not u for u in usable))
            if flash_frame is None:
                lines, complete = _search(imgs, times_s, gdirs[cam], settings)
            else:
                lines, complete = _search_exposed(imgs, times_s, gdirs[cam], settings, flash_frame)
            # Step 5 evaluates the best lines only: with more lines the search is incomplete.
            complete = complete and len(lines) <= settings.lines_evaluated_max
            fr = _Frame(
                cam,
                models[cam],
                sizes[cam],
                imgs,
                others,
                clubs,
                times_s,
                gdirs[cam],
                zones.get(cam),
                mats.get(cam),
                lines,
                complete,
                flash_frame,
                {n: (np.array(sorted(t)) - t0) * 1e-6 for n, t in club_us.items() if len(t)},
                0.0 if own is None else settings.stream_black_dn,
            )
            frames[cam] = fr
            club[cam].extend(club_images(clubs, frame_flashes, own))
        hyps = {c: _camera_hypotheses(frames[c], settings) for c in CAMERAS}
        epipolar = None
        if cal is not None and frames["a"].imgs and frames["b"].imgs:
            epipolar = epipolar_distance_px(cal, frames["a"].d_all, frames["b"].d_all)
        impact_window = None
        impact = _number(impact_us)
        if impact is not None:
            launch = (impact + settings.contact_half_us - t0) * 1e-6
            width = 2.0 * settings.impact_sigma_us * 1e-6
            impact_window = (launch - width, launch + width)
        joints = _joint(frames, hyps, epipolar, impact_window, settings, cal)
        best, rival, others = _select(
            joints, radar_ball_speed_mps, radar_ball_speed_sigma_mps, settings
        )
        why: list[str] = ["rival"] if rival else []
        parts.append(_part(best, frames, frame_flashes))
        if len(others) > settings.rival_check_max:
            rivals_complete = False
        else:
            rival_parts.extend((len(parts) - 1, _part(j, frames, frame_flashes)) for j in others)
        chosen = best.hyps
        has_line = any(h.line is not None for h in chosen.values())
        has_label = any(h.assignment for h in chosen.values())
        if has_label and not has_line:
            # One moving image in each camera: no speed, thus the missing images cannot be
            # predicted. The number from the ball at rest is given with the flag.
            why.append("no-line")
        if has_label and best.window_s is None:
            # No ball at rest and no hint of the launch time: nothing fixes the first flash
            # number (an image can also be the ball at rest lit by one flash, and the detector
            # can miss the ball at rest). Section 8.2 step 5.
            why.append("no-launch")
        if has_label and best.window_s is not None and best.window_s[0] == best.window_s[1]:
            # The launch at the time of a flash: the image of that flash is in the region of
            # the ball at rest, and the step cannot tell if that flash lit the ball at rest or
            # a moving image (section 8.2, cases that fail).
            launch = best.window_s[0]
            near = 0.1 * _min_interval(times_s)
            flash_near = [j for j, t in enumerate(times_s) if abs(float(t) - launch) < near]
            labelled = {j for h in chosen.values() for j in h.assignment.values()}
            at_flash = any(h.rest_at_flash for h in chosen.values())
            if at_flash or any(j in labelled and not _moved(chosen, frames, j) for j in flash_near):
                why.append("launch-at-flash")
        if has_label and impact_window is not None:
            lo_i, hi_i = impact_window
            if any(
                h.launch_s is not None and not lo_i <= h.launch_s <= hi_i for h in chosen.values()
            ):
                # The launch time of the ball at rest is outside the window of the microphone:
                # the ball at rest (or the impact time) is not right.
                why.append("hint-conflict")
        has_rest = any(h.rest is not None for h in chosen.values())
        if has_label and not has_rest and best.window_s is not None:
            # No ball at rest: a labelled image whose flash is in the window of the hints can
            # be the ball at rest lit by that flash (one flash at rest: it has the brightness
            # of a moving image).
            labelled = {j for h in chosen.values() for j in h.assignment.values()}
            if any(float(times_s[j]) <= best.window_s[1] for j in labelled):
                why.append("launch-at-flash")
        if best.unexplained:
            why.append("unused-on-path")  # the evidence is not consistent
        if has_label and not all(frames[c].complete for c in CAMERAS):
            why.append("search-limit")  # the search stopped at its budget
        reasons.extend(r for r in why if r not in reasons)
        ambiguous = ambiguous or bool(why)
        images: dict[Camera, dict[int, BallImage]] = {}
        open_hi: dict[Camera, int] = {}
        for cam in CAMERAS:
            h = chosen[cam]
            fr = frames[cam]
            images[cam] = {}
            for k, j in sorted(h.assignment.items(), key=lambda kv: kv[1]):
                f = frame_flashes[j]
                img = BallImage(fr.imgs[k].obs, False, f.flash, f.t_us)
                images[cam][k] = img
                moving[cam].append(img)
                used.add(id(fr.imgs[k].obs))
            if h.rest is not None and at_rest[cam] is None:
                at_rest[cam] = BallImage(h.rest.obs, True, None, None)
                used.add(id(h.rest.obs))
                rest_counts[cam], rest_ranges[cam], rest_independent[cam], open_hi[cam] = (
                    _rest_count(fr, h, bool(why), settings)
                )
        _close_open_counts(rest_counts, rest_ranges, rest_independent, open_hi)
        if not rest_counts and best.window_s is not None:
            lo, hi = best.window_s
            if not np.any((times_s >= lo) & (times_s <= hi)):
                k = int(np.sum(times_s < lo))
                n_max = len(frame_flashes) - max(len(h.assignment) for h in chosen.values())
                rest_counts["a"] = k
                # The window of the hints comes from the line and thus from the flash numbers
                # (the tee zone, the session calibration), or from the microphone, which the
                # fit examines as its own evidence.
                rest_independent["a"] = False
                rest_ranges["a"] = (max(k - 1, 0), max(min(k + 1, n_max), k)) if why else (k, k)
        for j, ka, kb, e in best.pairs:
            f = frame_flashes[j]
            pairs.append(StereoPair(f.frame, f.flash, f.t_us, images["a"][ka], images["b"][kb], e))

    rejected = tuple(
        b
        for d in sorted(detections, key=lambda d: (d.frame, d.camera))
        for b in d.balls
        if id(b) not in used
    )
    count = rest_counts.get("a", rest_counts.get("b"))
    # The range covers the two cameras: if they do not agree, the count is not exact.
    count_range = (
        (min(r[0] for r in rest_ranges.values()), max(r[1] for r in rest_ranges.values()))
        if rest_ranges
        else None
    )
    rivals: list[Association] = []
    if rivals_complete:
        for index, part in rival_parts:
            alt = [part if i == index else p for i, p in enumerate(parts)]
            r_rest, r_moving, r_pairs = _assemble(alt)
            rivals.append(
                Association(
                    flashes=all_flashes,
                    at_rest=r_rest,
                    flashes_at_rest=None,
                    moving=r_moving,
                    pairs=r_pairs,
                    club={c: () for c in CAMERAS},
                    rejected=(),
                    ambiguous=True,
                    reasons=("rival",),
                    flashes_at_rest_independent=False,
                )
            )
    return Association(
        flashes=all_flashes,
        at_rest=at_rest,
        flashes_at_rest=count,
        flashes_at_rest_range=count_range,
        flashes_at_rest_independent=bool(rest_independent) and all(rest_independent.values()),
        moving={c: tuple(sorted(moving[c], key=lambda i: i.t_us or 0.0)) for c in CAMERAS},
        pairs=tuple(pairs),
        club={c: tuple(club[c]) for c in CAMERAS},
        rejected=rejected,
        ambiguous=ambiguous,
        reasons=tuple(reasons),
        rivals=tuple(rivals),
        rivals_complete=rivals_complete,
    )
