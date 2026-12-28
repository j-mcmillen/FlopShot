"""The club head images of a stream window: the comparison of the lit frames of a shot with each
other (issue #514; vision-design.md section 8.6.1).

In stream mode only the strobe lights the scene, thus the frame from before the swing is dark and
its subtraction removes nothing. The club moves between two lit frames, the scene does not. This
module compares each lit frame of one camera with all its other lit frames:

1. **The grey scale of two frames** (``transfer``). The frames hold different numbers of flashes
   and the grey curve of the camera is not linear. Thus the scale is a table: for each grey level
   of the other frame, the median grey level of this frame at the same pixels. The number of the
   flashes gives the start value (``FLASH_GREY``) for the levels with too few pixels.
2. **The moving light** (``moving_light``). The expected image is the largest value of all the
   other frames after step 1, each with a maximum filter (the legs and the shoes move by some
   pixels). The difference has only light that no other frame has at this place: the club and the
   ball in flight.
3. **The glints** (``glints``). The club gives narrow bright lines: the shaft with the hosel, and
   the edge of the face. A ball image is a large disc. A top-hat filter removes it, also below a
   glint. Each connected part is a candidate of the type ``"shaft"`` (a narrow line, not far from
   vertical) or ``"face"``.
4. **The track** (``_track``). The candidates of all the frames get the flash times of their
   frames. The best sequence with a speed that changes slowly is the club. This gives the flash of
   each image, also with four club images in one frame, and it removes each light that does not
   move as a club. Fewer than ``TRACK_MIN`` images give no track, and thus no club head: a false
   club head is worse than no club head. The marks of a ball in flight are also narrow light that
   moves, and also the narrow place where two images of a ball overlap: a track with almost all its
   images on ball images is not the club (``_club_track``, ``_on_disc``). The track moved by one
   flash is examined too: a missing glint can make the two equal (``_uncertain``).
5. **The heads** (``find_club_heads``): the two tracks together give one ``ClubHead`` for each
   flash. A head that goes backward along the path is removed (``_forward``).

``record_club_heads`` does this for the cameras of a record, and ``with_club_heads`` puts the heads
into the detections in place of the club boxes of the detector: that detector looks at one frame,
and each bright object of the scene can get a box (issue #514).

No state between the calls.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

import cv2
import numpy as np

from flopshot.analysis.frames import frame_image, is_stream, lit_frames
from flopshot.analysis.types import CAMERAS, Camera, ClubImage, ClubObservation, FrameDetections
from flopshot.storage.model import ShotRecord

# --- First values (measured on 6 real shots of one session, 1280 x 800, issue #514). The lengths
# are relative to ``r``, the radius of a ball image. -------------------------------------------

#: The grey level of an object after 1, 2, 3 ... flashes, relative to 1 flash (issue #513).
FLASH_GREY = (1.0, 1.65, 2.06, 2.35, 2.55)
#: Step 1: the images are read at each n-th pixel of each n-th row, and a grey level with fewer
#: pixels than this has no median.
TRANSFER_STEP = 2
TRANSFER_PIXELS = 30
#: Step 2: the size of the maximum filter.
STILL_RADII = 0.16
#: Step 3: the size of the top-hat filter, the smallest grey level of a glint, and the smallest
#: area (px at ``r`` = 57 px, scaled with ``r`` squared).
TOPHAT_RADII = 0.47
GLINT_GREY = 14
GLINT_AREA_RADII2 = 0.0077
#: Step 3: a part with a peak of this grey level or more is divided: its bright core (this part
#: of the peak or more) is a face, the rest can be a shaft that touches it.
CORE_PEAK = 100
CORE_PART = 0.4
#: Step 3: a shaft: length, width and the angle from vertical (degrees). A shaft with its hosel
#: is wider: then the width relative to the length and the angle count.
SHAFT_LENGTH_RADII = 0.28
SHAFT_WIDTH_RADII = 0.115
SHAFT_WIDTH_PART = 0.17
HOSEL_WIDTH_PART = 0.4
SHAFT_ANGLE_MAX = 50.0
#: Step 3: a shaft of this length has its hosel in the image: its lower end is the heel.
HOSEL_LENGTH_RADII = 1.2
#: Step 3: a face: length and area.
FACE_LENGTH_RADII = 0.5
FACE_AREA_RADII2 = 0.021
#: Step 3: the most candidates of one type in one frame (the largest ones stay).
CANDIDATES_MAX = 12
#: Step 4: the speed in the image (radii in 1 ms; 1 radius is 21.35 mm at the ball: 2 m/s to
#: 60 m/s), its largest relative change (a constant part and a part for each ms between the
#: middles of two intervals), the position error, and the slope of the path in the image.
SPEED_RADII_MS = (0.094, 2.8)
SPEED_CHANGE = (0.1, 0.04)
JITTER_RADII = 0.14
SLOPE_MAX = 0.8
#: Step 4: the cost of a flash without an image, and the smallest number of images of a track.
MISS_COST = 0.5
TRACK_MIN = 3
#: Step 4: if a run of images can move by one flash and the score of the track becomes lower by
#: less than this, the flashes of the run are not certain.
SHIFT_SCORE = 1.0
#: Step 4: a track with this part of its images (or more) on ball images is the marks of the ball.
#: Measured: 0.57 or less for the club (6 real shots), 1.0 for the marks (1 synthetic shot).
ON_BALL_PART = 0.8
#: Step 4: a glint is on a ball image if a disc of this radius with moving light at each point
#: contains it (``_on_disc``).
DISC_RADII = 0.75
#: Step 5: a flash without a candidate gets a position from the track if its frame has this many
#: glint pixels (relative to ``r`` squared) near the position, not farther than this time from
#: an image of the track (ms).
FILL_PIXELS_RADII2 = 0.012
FILL_MS = 2.6
#: Step 5: the face is not farther from the shaft than this.
FACE_SHAFT_RADII = 4.0
#: Step 5: the largest error of the place of the face relative to the shaft, and the longest time
#: (ms) from a flash with the two to a flash that gets its face from this place.
OFFSET_ERROR_RADII = 0.6
OFFSET_MS = 5.5
#: Step 5: the largest error of the height of a heel relative to the other heels.
HEEL_ERROR_RADII = 0.3
#: The confidence of a head with its own candidate, and of a head with a position from the track.
CONFIDENCE_SEEN = 0.6
CONFIDENCE_TRACK = 0.35
#: The largest confidence of a head whose flash is not certain.
CONFIDENCE_SHIFT = 0.35

Part = Literal["face", "heel"]


FlashKind = Literal["club", "ball"]


@dataclass(frozen=True, slots=True)
class HeadFlash:
    """One flash of a lit frame: ``number`` is its index in ``controller_record.club_flash_us``
    or ``controller_record.flash_us``, ``t_us`` the time of its image (controller us)."""

    kind: FlashKind
    number: int
    t_us: float


@dataclass(frozen=True, slots=True)
class LitFrame:
    """One lit frame of a camera with its flashes (club and ball)."""

    frame: int
    image: np.ndarray
    flashes: tuple[HeadFlash, ...]


@dataclass(frozen=True, slots=True)
class ClubHead:
    """The image of the club head of one flash."""

    camera: Camera
    #: The number of the saved frame.
    frame: int
    flash: HeadFlash
    #: The centre of the head and its box (px). The box is an estimate: only the edges of the
    #: head give light.
    x: float
    y: float
    box: tuple[float, float, float, float]
    confidence: float
    #: Points that are the same point of the club in each image that has them (px): ``"face"``,
    #: the centre of the bright edge of the face; ``"heel"``, the lower end of the hosel. The
    #: speed comes from one of them. The centre of the head is not the same point in each image.
    parts: Mapping[Part, tuple[float, float]]
    #: False: the images of this frame can also belong to the flashes one earlier or one later
    #: (``_uncertain``). The place in the image is correct, the time is possibly not.
    flash_certain: bool = True

    def observation(self, frame: int) -> ClubObservation:
        x0, y0, x1, y1 = self.box
        return ClubObservation(
            self.camera,
            frame,
            self.x,
            self.y,
            x0,
            y0,
            x1,
            y1,
            self.confidence,
            None if self.frame == frame else self.frame,
        )


# ---------------------------------------------------------------- steps 1 and 2


def flash_grey(count: int) -> float:
    """The grey level after ``count`` flashes, relative to 1 flash. Above 5 flashes: the last
    measured step continues."""
    n = max(1, count)
    if n <= len(FLASH_GREY):
        return FLASH_GREY[n - 1]
    a, b = FLASH_GREY[-2:]
    return b * (n / len(FLASH_GREY)) ** (math.log(b / a) / math.log(5 / 4))


def transfer(image: np.ndarray, other: np.ndarray, start: float) -> np.ndarray:
    """Step 1: the grey level of ``image`` (uint8, 256 values) for each grey level of ``other``.
    ``start``: the scale from the numbers of the flashes."""
    s = TRANSFER_STEP
    pair = [other[::s, ::s].copy(), image[::s, ::s].copy()]
    hist = cv2.calcHist(pair, [0, 1], None, [256, 256], [0, 256, 0, 256]).cumsum(axis=1)
    total = hist[:, -1]
    median = (hist < 0.5 * total[:, None]).sum(axis=1).astype(np.float64)
    known = total >= TRANSFER_PIXELS
    grey = np.arange(256, dtype=np.float64)
    if not known.any():
        table = grey * start
    else:
        top = int(np.flatnonzero(known).max())
        table = np.interp(grey, grey[known], median[known])
        table[top + 1 :] = np.maximum(table[top], grey[top + 1 :] * start)
    return np.clip(np.maximum.accumulate(table), 0, 255).round().astype(np.uint8)


def moving_light(frames: Sequence[LitFrame], r: float) -> list[np.ndarray]:
    """Steps 1 and 2: for each frame, the light that no other frame has at this place (uint8)."""
    size = max(3, int(round(STILL_RADII * r)) | 1)
    wide = [cv2.dilate(f.image, np.ones((size, size), np.uint8)) for f in frames]
    out = []
    for i, f in enumerate(frames):
        still = np.zeros(f.image.shape, dtype=np.uint8)
        for j, g in enumerate(frames):
            if i != j:
                start = flash_grey(len(f.flashes)) / flash_grey(len(g.flashes))
                table = transfer(f.image, g.image, start)
                still = cv2.max(still, cv2.LUT(wide[j], table))
        out.append(cv2.subtract(f.image, still))
    return out


# ---------------------------------------------------------------- step 3


@dataclass(frozen=True, slots=True)
class _Glint:
    x: float
    y: float
    box: tuple[float, float, float, float]
    area: float
    length: float
    width: float
    #: Degrees from vertical; positive: the lower end is on the right side.
    angle: float
    #: The lower end.
    low: tuple[float, float]


def _glint(xs: np.ndarray, ys: np.ndarray) -> _Glint:
    x, y = float(xs.mean()), float(ys.mean())
    dx, dy = xs - x, ys - y
    a, b, c = float((dx * dx).mean()), float((dx * dy).mean()), float((dy * dy).mean())
    mean, spread = 0.5 * (a + c), math.hypot(0.5 * (a - c), b)
    # The direction (sin, cos) of the longer axis from the y axis.
    angle = 0.5 * math.degrees(math.atan2(2.0 * b, c - a))
    lowest = ys >= ys.max() - 3
    return _Glint(
        x,
        y,
        (
            float(xs.min()) - 0.5,
            float(ys.min()) - 0.5,
            float(xs.max()) + 0.5,
            float(ys.max()) + 0.5,
        ),
        float(xs.size),
        4.0 * math.sqrt(mean + spread),
        4.0 * math.sqrt(max(mean - spread, 0.0)),
        angle,
        (float(xs[lowest].mean()), float(ys[lowest].mean())),
    )


def _parts(mask: np.ndarray, area_min: float) -> list[tuple[np.ndarray, np.ndarray]]:
    """The pixels (x, y) of each connected part of ``mask`` with ``area_min`` px or more."""
    left, top, width, height = cv2.boundingRect(mask)
    if width == 0:
        return []
    mask = mask[top : top + height, left : left + width]
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out = []
    for k in np.flatnonzero(stats[:, cv2.CC_STAT_AREA] >= area_min):
        if k > 0:
            x, y, w, h = (int(v) for v in stats[k][:4])
            ys, xs = np.nonzero(labels[y : y + h, x : x + w] == k)
            out.append((xs + x + left, ys + y + top))
    return out


def glint_image(image: np.ndarray, moving: np.ndarray, r: float) -> np.ndarray:
    """Step 3: the narrow bright parts of the moving light (uint8)."""
    out = np.zeros(image.shape, dtype=np.uint8)
    d = max(3, int(round(TOPHAT_RADII * r)) | 1)
    # Only around the parts that are large enough (the mat has many small bright points).
    _, _, stats, _ = cv2.connectedComponentsWithStats((moving >= GLINT_GREY).astype(np.uint8))
    large = stats[1:][stats[1:, cv2.CC_STAT_AREA] >= GLINT_AREA_RADII2 * r * r]
    if not large.size:
        return out
    x, y = (int(v) for v in large[:, :2].min(axis=0))
    w, h = (int(v) for v in (large[:, :2] + large[:, 2:4]).max(axis=0) - (x, y))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d))
    height, width = image.shape
    x0, y0, x1, y1 = max(0, x - d), max(0, y - d), min(width, x + w + d), min(height, y + h + d)
    part = (slice(y0, y1), slice(x0, x1))
    out[part] = cv2.min(cv2.morphologyEx(image[part], cv2.MORPH_TOPHAT, kernel), moving[part])
    return out


def glints(light: np.ndarray, r: float) -> tuple[list[_Glint], list[_Glint]]:
    """Step 3: the shaft candidates and the face candidates of one frame."""
    shafts: list[_Glint] = []
    faces: list[_Glint] = []
    area_min = GLINT_AREA_RADII2 * r * r

    def narrow(g: _Glint) -> bool:
        return (
            g.width <= SHAFT_WIDTH_RADII * r
            or (g.width <= SHAFT_WIDTH_PART * g.length and g.angle < -5.0)
            or (g.width <= HOSEL_WIDTH_PART * g.length and -SHAFT_ANGLE_MAX <= g.angle < -20.0)
        )

    def is_face(g: _Glint) -> bool:
        return g.length >= FACE_LENGTH_RADII * r and g.area >= FACE_AREA_RADII2 * r * r

    def sort(g: _Glint) -> None:
        if narrow(g):
            if g.length >= SHAFT_LENGTH_RADII * r and abs(g.angle) <= SHAFT_ANGLE_MAX:
                shafts.append(g)
        elif is_face(g):
            faces.append(g)

    for xs, ys in _parts((light >= GLINT_GREY).astype(np.uint8), area_min):
        values = light[ys, xs]
        peak = float(values.max())
        # The bright edge of a face, possibly with the shaft of an other flash that touches it.
        x0, y0 = int(xs.min()), int(ys.min())
        whole = np.zeros((int(ys.max()) - y0 + 1, int(xs.max()) - x0 + 1), dtype=np.uint8)
        cores = []
        if peak >= CORE_PEAK:
            bright = values >= CORE_PART * peak
            whole[ys[bright] - y0, xs[bright] - x0] = 1
            cores = _parts(whole, area_min)
        core = max(cores, key=lambda p: p[0].size, default=None)
        glint = None if core is None else _glint(core[0] + x0, core[1] + y0)
        if core is None or glint is None or narrow(glint) or not is_face(glint):
            sort(_glint(xs, ys))
            continue
        faces.append(glint)
        whole[ys - y0, xs - x0] = 1
        near = np.zeros_like(whole)
        near[core[1], core[0]] = 1
        size = max(3, int(round(0.2 * r)) | 1)
        near = cv2.dilate(near, np.ones((size, size), np.uint8))
        for px, py in _parts(whole & (1 - near), area_min):
            sort(_glint(px + x0, py + y0))
    shafts = _with_hosel(shafts, r)
    top = CANDIDATES_MAX
    return (
        sorted(shafts, key=lambda g: -g.area)[:top],
        sorted(faces, key=lambda g: -g.area)[:top],
    )


def _with_hosel(shafts: list[_Glint], r: float) -> list[_Glint]:
    """The shafts with their hosels: the dark ring between them can divide the line. The two
    parts lean to the same side, and the hosel starts at the lower end of the shaft."""
    out = sorted(shafts, key=lambda g: g.y)
    i = 0
    while i < len(out):
        up = out[i]
        for low in out[i + 1 :]:
            gap = low.box[1] - up.box[3]
            if (
                up.angle < -10.0
                and low.angle < -10.0
                and -0.25 * r <= gap <= 0.3 * r
                and abs(low.box[2] - up.low[0]) <= 0.25 * r
            ):
                n = up.area + low.area
                joined = _Glint(
                    (up.x * up.area + low.x * low.area) / n,
                    (up.y * up.area + low.y * low.area) / n,
                    (
                        min(up.box[0], low.box[0]),
                        min(up.box[1], low.box[1]),
                        max(up.box[2], low.box[2]),
                        max(up.box[3], low.box[3]),
                    ),
                    n,
                    up.length + low.length,
                    max(up.width, low.width),
                    up.angle,
                    low.low,
                )
                out.remove(low)
                out[i] = joined
                break
        else:
            i += 1
    return out


# ---------------------------------------------------------------- step 4


@dataclass(frozen=True, slots=True)
class _Node:
    flash: int
    t_ms: float
    glint: _Glint


def _track(
    candidates: Sequence[Sequence[_Glint]],
    flashes: Sequence[tuple[int, float]],
    r: float,
    width: int,
) -> dict[int, _Glint]:
    """Step 4: the best sequence of candidates. ``candidates``: for each lit frame. ``flashes``:
    the index of the lit frame and the time (ms) of each flash, in the sequence of the time.
    Gives the candidate of each flash that has one; empty without a track."""
    nodes = [_Node(k, t, g) for k, (i, t) in enumerate(flashes) for g in candidates[i]]
    return _sequence(nodes, flashes, r, width)[1]


def _sequence(
    nodes: Sequence[_Node], flashes: Sequence[tuple[int, float]], r: float, width: int
) -> tuple[float, dict[int, _Glint]]:
    """The best sequence of ``nodes`` (in the sequence of the time) with its score: 1 for each
    image, minus the costs. ``-inf`` and empty without a track."""
    if len(nodes) < TRACK_MIN:
        return -math.inf, {}
    t = np.array([n.t_ms for n in nodes])
    x = np.array([n.glint.x for n in nodes])
    y = np.array([n.glint.y for n in nodes])
    flash = np.array([n.flash for n in nodes])
    all_t = np.array([v for _, v in flashes])
    jitter = JITTER_RADII * r

    def outside(j: int, speed: float, before: bool) -> float:
        """The cost of the flashes before (after) an end of the track, inside the image."""
        k = nodes[j].flash
        at = all_t[:k] if before else all_t[k + 1 :]
        place = x[j] + speed * (at - t[j])
        return MISS_COST * float(np.count_nonzero((place > 0.5 * r) & (place < width - 0.5 * r)))

    # An edge is a pair of nodes (i, j). ``into[j]``: the edges that end at j, with their speed,
    # the best score of a sequence that ends with the edge, its length and the edge before it.
    into: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
    best: tuple[float, int, int] | None = None
    for j in range(len(nodes)):
        before = np.flatnonzero(t[:j] < t[j] - 1e-6)
        dt, dx, dy = t[j] - t[before], x[j] - x[before], y[j] - y[before]
        ok = (
            (dx >= SPEED_RADII_MS[0] * r * dt)
            & (dx <= SPEED_RADII_MS[1] * r * dt)
            & (np.abs(dy) <= SLOPE_MAX * dx + jitter)
        )
        before = before[ok]
        speed = dx[ok] / dt[ok]
        score = np.empty(before.size)
        count = np.full(before.size, 2)
        prev = np.full(before.size, -1)
        for e, i in enumerate(before):
            missed = MISS_COST * (flash[j] - flash[i] - 1)
            value = 2.0 - missed - outside(int(i), float(speed[e]), True)
            _, speeds, scores, counts, _ = into[i]
            if speeds.size:
                step = np.minimum(t[j] - t[i], t[i] - t[into[i][0]])
                relative = SPEED_CHANGE[0] + SPEED_CHANGE[1] * 0.5 * (t[j] - t[into[i][0]])
                limit = relative * np.minimum(speeds, speed[e]) + 2.0 * jitter / step
                change = np.abs(speeds - speed[e]) / limit
                values = np.where(change <= 1.0, scores + 1.0 - missed - 0.5 * change**2, -np.inf)
                k = int(np.argmax(values))
                if values[k] > value:
                    value, prev[e], count[e] = float(values[k]), k, counts[k] + 1
            score[e] = value
            if count[e] >= TRACK_MIN:
                end = value - outside(j, float(speed[e]), False)
                if best is None or end > best[0]:
                    best = (end, j, e)
        into.append((before, speed, score, count, prev))
    if best is None or best[0] < 0.5 * TRACK_MIN:
        return -math.inf, {}
    total, j, e = best
    found = {nodes[j].flash: nodes[j].glint}
    while e >= 0:
        before, _, _, _, prev = into[j]
        i = int(before[e])
        found[nodes[i].flash] = nodes[i].glint
        j, e = i, int(prev[e])
    return total, dict(sorted(found.items()))


def _uncertain(
    track: Mapping[int, _Glint], flashes: Sequence[tuple[int, float]], r: float, width: int
) -> set[int]:
    """The flashes of the images whose flash is not certain. A run of images in frames with more
    than one flash can also be the run one flash earlier or later: a missing glint at one end of
    the run makes the two almost equal. Each run (the images of one frame, of the first frames or
    of the last frames) is moved by one flash, the other images stay. If the score of this track
    is not lower by ``SHIFT_SCORE`` or more, the flashes of the run are not certain. A track with
    too few images for a score (``_one_club`` removed some) is not certain."""
    score = _sequence([_Node(k, flashes[k][1], g) for k, g in track.items()], flashes, r, width)[0]
    of_frame = [i for i, _ in flashes]
    used = sorted({of_frame[k] for k in track if of_frame.count(of_frame[k]) > 1})
    if not math.isfinite(score):
        return {k for k in track if of_frame[k] in used}
    out: set[int] = set()
    for a in range(len(used)):
        for b in range(a, len(used)):
            if a not in (0, b) and b != len(used) - 1:
                continue
            run = {k for k in track if of_frame[k] in used[a : b + 1]}
            for step in (-1, 1):
                # An image cannot have a flash that is not in its frame: it is left out.
                moved = {
                    k + step: track[k]
                    for k in run
                    if 0 <= k + step < len(flashes) and of_frame[k + step] == of_frame[k]
                }
                nodes = {k: g for k, g in track.items() if k not in run} | moved
                other, found = _sequence(
                    [_Node(k, flashes[k][1], nodes[k]) for k in sorted(nodes)], flashes, r, width
                )
                kept = sum(k in found for k in moved)
                if 2 * kept >= len(run) and score - other < SHIFT_SCORE:
                    out |= run
    return out


def _on_disc(moving: np.ndarray, found: Sequence[_Glint], r: float) -> list[bool]:
    """For each glint, if it is on a large disc of moving light: a ball image in flight. No ball
    detector is necessary. Between two ball images that overlap by a small part, a narrow bright
    line is on the two discs. The club gives no light as wide as a ball."""
    if not found:
        return []
    s = 4  # a smaller image is sufficient for a disc
    height, width = (n // s for n in moving.shape)
    small = cv2.resize(moving, (width, height), interpolation=cv2.INTER_AREA)
    light = cv2.copyMakeBorder(
        (small >= GLINT_GREY).astype(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT
    )
    radius = DISC_RADII * r / s
    centres = cv2.distanceTransform(light, cv2.DIST_L2, 5) >= radius
    if not centres.any():
        return [False] * len(found)
    near = cv2.distanceTransform((~centres).astype(np.uint8), cv2.DIST_L2, 5) <= radius
    return [
        bool(near[min(int(g.y) // s, height - 1) + 1, min(int(g.x) // s, width - 1) + 1])
        for g in found
    ]


def _forward(heads: Sequence[ClubHead]) -> list[ClubHead]:
    """The heads without those that go backward along the path (+x): the sequence with the
    largest sum of the confidences in which each head is farther than the head before it."""
    best: list[tuple[float, int]] = []
    for j, h in enumerate(heads):
        before = [(best[i][0], i) for i in range(j) if heads[i].x < h.x]
        total, i = max(before, default=(0.0, -1))
        best.append((total + h.confidence, i))
    out: list[ClubHead] = []
    j = max(range(len(best)), key=lambda q: best[q][0], default=-1)
    while j >= 0:
        out.append(heads[j])
        j = best[j][1]
    return out[::-1]


def _club_track(
    candidates: Sequence[Sequence[_Glint]],
    on_ball: Sequence[Sequence[bool]],
    flashes: Sequence[tuple[int, float]],
    r: float,
    width: int,
) -> dict[int, _Glint]:
    """Step 4 without the marks of a ball. ``on_ball``: for each candidate, if it is on a ball
    image. The club is slower than the ball, thus only some of its images are in front of a ball
    image of an other flash. A track with ``ON_BALL_PART`` or more on ball images is the ball: the
    search starts again without the candidates on the ball images."""
    track = _track(candidates, flashes, r, width)
    marks = {
        id(g)
        for gs, flags in zip(candidates, on_ball, strict=True)
        for g, flag in zip(gs, flags, strict=True)
        if flag
    }
    if sum(id(g) in marks for g in track.values()) < ON_BALL_PART * max(1, len(track)):
        return track
    free = [[g for g in gs if id(g) not in marks] for gs in candidates]
    return _track(free, flashes, r, width)


# ---------------------------------------------------------------- step 5


def _place(known: Mapping[int, tuple[float, float]], times: Sequence[float], k: int) -> np.ndarray:
    """The position at flash ``k`` on the line through the two nearest known flashes."""
    a, b = sorted(known, key=lambda q: abs(times[q] - times[k]))[:2]
    pa, pb = np.array(known[a]), np.array(known[b])
    return pa + (pb - pa) * (times[k] - times[a]) / (times[b] - times[a])


def _fill(
    known: Mapping[int, tuple[float, float]],
    flashes: Sequence[tuple[int, float]],
    lights: Sequence[np.ndarray],
    r: float,
) -> dict[int, tuple[float, float]]:
    """The positions of the flashes that have no candidate of their own but light at the place
    that the track gives (for example two glints that touch)."""
    if len(known) < 2:
        return {}
    times = [t for _, t in flashes]
    out: dict[int, tuple[float, float]] = {}
    for k, (i, t) in enumerate(flashes):
        if k in known or min(abs(times[q] - t) for q in known) > FILL_MS:
            continue
        x, y = _place(known, times, k)
        light = lights[i]
        half = 0.4 * r
        x0, y0 = max(0, int(x - half)), max(0, int(y - half))
        if x + half <= 0 or y + half <= 0:
            continue
        near = light[y0 : int(y + half) + 1, x0 : int(x + half) + 1]
        if np.count_nonzero(near >= GLINT_GREY) >= FILL_PIXELS_RADII2 * r * r:
            out[k] = (float(x), float(y))
    return out


def _trend(known: Mapping[int, float], times: Sequence[float], k: int, degree: int = 2) -> float:
    """The value at flash ``k`` from a parabola, or from a line (``degree`` 1, or 3 flashes)."""
    t = np.array([times[q] for q in known])
    n = min(degree, len(t) - 2)
    return float(np.polyval(np.polyfit(t, list(known.values()), n), times[k]))


def _one_club(
    shaft: dict[int, _Glint], face: dict[int, _Glint], times: Sequence[float], r: float
) -> tuple[dict[int, _Glint], dict[int, _Glint]]:
    """The two tracks without the parts that are not one club. The face is near the shaft, and
    its place relative to the shaft changes slowly. A face that does not agree with the others is
    removed. If the faces are not near the shafts, only the longer track stays."""
    both = [k for k in shaft if k in face]
    far = [
        k
        for k in both
        if abs(face[k].x - shaft[k].x) > FACE_SHAFT_RADII * r or face[k].y < shaft[k].box[1]
    ]
    if 2 * len(far) > len(both):
        return (shaft, {}) if len(shaft) >= len(face) else ({}, face)
    for k in far:
        del face[k]
    while True:
        dx = {k: face[k].x - shaft[k].x for k in shaft if k in face}
        k = _outlier(dx, times, OFFSET_ERROR_RADII * r) if len(dx) >= 5 else None
        if k is None:
            return shaft, face
        del face[k]


def _outlier(known: Mapping[int, float], times: Sequence[float], limit: float) -> int | None:
    """The flash whose value is the farthest from the trend of the others, if it is farther than
    ``limit``. The first and the last flash are not examined: their trend is an extrapolation."""
    rest = {
        k: abs(v - _trend({q: w for q, w in known.items() if q != k}, times, k))
        for k, v in list(known.items())[1:-1]
    }
    worst = max(rest, key=lambda q: rest[q])
    return worst if rest[worst] > limit else None


def _heels(shaft: Mapping[int, _Glint], times: Sequence[float], r: float) -> dict[int, _Glint]:
    """The shafts with their hosel in the image. A shaft whose lower end is not at the height that
    the heels immediately before and after it give has no hosel in its glint."""
    out = {k: g for k, g in shaft.items() if g.length >= HOSEL_LENGTH_RADII * r}
    while True:
        keys = list(out)
        error: dict[int, float] = {}
        for a, k, b in zip(keys, keys[1:], keys[2:], strict=False):
            if times[k] - times[a] <= OFFSET_MS and times[b] - times[k] <= OFFSET_MS:
                part = (times[k] - times[a]) / (times[b] - times[a])
                height = out[a].low[1] + part * (out[b].low[1] - out[a].low[1])
                error[k] = abs(out[k].low[1] - height)
        worst = max(error, key=lambda q: error[q], default=None)
        if worst is None or error[worst] <= HEEL_ERROR_RADII * r:
            return out
        del out[worst]


def find_club_heads(
    camera: Camera,
    frames: Sequence[LitFrame],
    r: float,
    balls: Mapping[int, Sequence[tuple[float, float, float]]] | None = None,
) -> tuple[ClubHead, ...]:
    """The club head of each flash of the lit frames of one camera, in the sequence of the time.

    ``frames``: the lit frames with their flashes, in the sequence of the time, all of one size.
    ``r``: the radius of a ball image (px). ``balls``: the ball circles (x, y, r) that the detector
    found, by the number of the frame. Empty with fewer than 2 frames (nothing to compare)
    or without a track of the club."""
    if len(frames) < 2 or not (math.isfinite(r) and r > 1.0):
        return ()
    if len({f.image.shape for f in frames}) != 1:
        return ()
    moving = moving_light(frames, r)
    lights = [glint_image(f.image, m, r) for f, m in zip(frames, moving, strict=True)]
    found = [glints(light, r) for light in lights]
    height, width = frames[0].image.shape
    stamps = sorted(
        ((q, i) for i, f in enumerate(frames) for q in f.flashes), key=lambda p: p[0].t_us
    )
    if not stamps:
        return ()
    flashes = [(i, (q.t_us - stamps[0][0].t_us) * 1e-3) for q, i in stamps]
    times = [t for _, t in flashes]
    circles = [(balls or {}).get(f.frame, ()) for f in frames]

    def track(candidates: Sequence[Sequence[_Glint]]) -> dict[int, _Glint]:
        on_ball = [
            [
                disc or any(math.hypot(g.x - x, g.y - y) < br for x, y, br in of)
                for g, disc in zip(gs, _on_disc(m, gs, r), strict=True)
            ]
            for m, gs, of in zip(moving, candidates, circles, strict=True)
        ]
        return _club_track(candidates, on_ball, flashes, r, width)

    shaft = track([s for s, _ in found])
    face = track([f for _, f in found])
    if shaft and face:
        shaft, face = _one_club(shaft, face, times, r)
    doubt = {flashes[k][0] for t in (shaft, face) for k in _uncertain(t, flashes, r, width)}
    heels = {k: g.low for k, g in _heels(shaft, times, r).items()}
    face_fill = _fill({k: (g.x, g.y) for k, g in face.items()}, flashes, lights, r)
    heel_fill = _fill(heels, flashes, lights, r)
    both = sorted(set(shaft) & set(face))
    heads = []
    for k, (i, t) in enumerate(flashes):
        parts: dict[Part, tuple[float, float]] = {}
        line, edge = shaft.get(k), face.get(k)
        heel = heels.get(k)
        if heel is not None:
            parts["heel"] = heel
        confidence = CONFIDENCE_SEEN
        certain = i not in doubt
        half = 0.5 * r
        if edge is not None:
            parts["face"] = (edge.x, edge.y)
            box = list(edge.box)
            if heel is not None:
                box = [
                    min(box[0], heel[0]),
                    min(box[1], heel[1]),
                    max(box[2], heel[0]),
                    max(box[3], heel[1]),
                ]
        elif heel is not None:
            box = [heel[0] - half, heel[1] - half, heel[0] + half, heel[1] + half]
        else:
            place = face_fill.get(k) or heel_fill.get(k)
            near = min((abs(times[q] - t) for q in both), default=math.inf) <= OFFSET_MS
            if place is None and line is not None and len(both) >= 3 and near:
                dx = _trend({q: face[q].x - shaft[q].x for q in both}, times, k)
                dy = _trend({q: face[q].y - shaft[q].y for q in both}, times, k, 1)
                place = (line.x + dx, line.y + dy)
            if place is None:
                continue
            confidence = CONFIDENCE_TRACK
            certain = not doubt  # its place comes from the images of other frames too
            box = [place[0] - half, place[1] - half, place[0] + half, place[1] + half]
        x, y = 0.5 * (box[0] + box[2]), 0.5 * (box[1] + box[3])
        if not (0.0 <= x <= width - 1 and 0.0 <= y <= height - 1):
            continue
        box = [
            max(-0.5, box[0]),
            max(-0.5, box[1]),
            min(width - 0.5, box[2]),
            min(height - 0.5, box[3]),
        ]
        heads.append(
            ClubHead(
                camera,
                frames[i].frame,
                stamps[k][0],
                x,
                y,
                (box[0], box[1], box[2], box[3]),
                confidence if certain else min(confidence, CONFIDENCE_SHIFT),
                parts,
                certain,
            )
        )
    return tuple(_forward(heads))


# ---------------------------------------------------------------- the record


def record_club_heads(
    record: ShotRecord,
    record_dir: Path | None,
    radius_px: Mapping[Camera, float],
    width_us: float,
    detections: Sequence[FrameDetections] = (),
) -> dict[Camera, tuple[ClubHead, ...]]:
    """The club heads of each camera with a stream window (an entry for each such camera, empty
    without a club). ``radius_px``: the radius of a ball image. ``width_us``: the flash width.
    ``detections``: the ball images of the detector."""

    def one(camera: Camera) -> tuple[ClubHead, ...]:
        frames = []
        for f in lit_frames(record, camera):
            image = frame_image(f, record_dir)
            if image is None:
                continue
            flashes = [
                HeadFlash("club", q.flash, q.start_us + width_us / 2) for q in f.club_flashes
            ]
            flashes += [
                HeadFlash("ball", q.flash, q.start_us + width_us / 2) for q in f.ball_flashes
            ]
            flashes.sort(key=lambda q: q.t_us)
            frames.append(LitFrame(f.frame, image, tuple(flashes)))
        balls = {
            d.frame: [(b.x, b.y, b.r) for b in d.balls] for d in detections if d.camera == camera
        }
        return find_club_heads(camera, frames, radius_px.get(camera, 0.0), balls)

    cameras = [c for c in CAMERAS if is_stream(record, c)]
    if not cameras:
        return {}
    with ThreadPoolExecutor(max_workers=len(cameras)) as pool:
        return dict(zip(cameras, pool.map(one, cameras), strict=True))


def with_club_heads(
    detections: Sequence[FrameDetections], heads: Mapping[Camera, Sequence[ClubHead]]
) -> list[FrameDetections]:
    """The detections with the club heads in place of the club boxes of the detector, for the
    cameras of ``heads``. The boxes that can hide a ball image (``occluders``) do not change."""
    out = []
    for d in detections:
        mine = heads.get(d.camera)
        if mine is not None:
            clubs = tuple(h.observation(d.frame) for h in mine if h.frame == d.frame)
            hide = d.clubs if d.occluders is None else d.occluders
            d = replace(d, clubs=clubs, occluders=hide)
        out.append(d)
    return out


def club_images(heads: Sequence[ClubHead], frame: int) -> tuple[ClubImage, ...]:
    """The club images of the association. A club flash has no number in ``Flash.flash``."""
    return tuple(
        ClubImage(
            h.observation(frame), h.flash.number if h.flash.kind == "ball" else None, h.flash.t_us
        )
        for h in heads
    )


__all__ = [
    "ClubHead",
    "HeadFlash",
    "LitFrame",
    "club_images",
    "find_club_heads",
    "flash_grey",
    "glint_image",
    "glints",
    "moving_light",
    "record_club_heads",
    "transfer",
    "with_club_heads",
]
