"""Dim images of a moving ball in stream mode (vision-design.md section 7.3, step 14; issue #562).

Why: in stream mode one 12 us flash gives one image of a moving ball. On the real cameras its grey
level is 13 to 40, on a background of 0 to 2. The region stage (background + 40) does not see it,
and its outline has a gradient of 1 to 3 grey levels for each pixel. Lower limits in steps 2 to 6
find half of the images, and their circles are up to 25 % too small (see fact 2).

Facts that this step uses (measured on the real cameras, 29 December 2026, issue #562):

1. The camera subtracts a black level: ``pixel = light - BLACK_DN``, not below 0. Comparison of the
   same ball at rest with the light of 1 flash and of 2 flashes, for the grey levels below
   approximately 45. Thus a pixel of 0 can have light, and the outline of a dim ball is not visible.
2. The light of a real ball at 850 nm falls faster to its outline than Lambert light: the cosine to
   the power ``LIGHT_POWER``. With facts 1 and 2 the largest gradient is at approximately 0.87 of
   the radius, and the visible disc of a ball that is lit from one side moves toward the light by up
   to 10 px. The model below gives the radius that the distance from the two cameras gives, with an
   error of 1.5 px (camera A) and 2.0 px (camera B) (standard deviation, 34 images each).
3. The light adds. Images that overlap are the sum of their light.

Method:

1. Edge pixels and circles as in step 13 (``clublight.edge_pixels``, ``clublight.
   circle_candidates``: each edge pixel votes for the centres on its line toward the bright side),
   with a small limit of the gradient, in the image at half size (``start_circles``).
2. For each circle, the most votes first: a least-squares fit of the model (a lit sphere through
   the lens of the camera, facts 1 to 3) to the grey levels, together with the ball images that
   touch it (``fit_balls``). The last runs use only the pixels that agree with the model: a club
   head beside the ball does not move the circle, and one in front of the ball moves it less.
3. The gates (``passes``): the radius, the level, the noise, the part of the light of the disc and
   the part of the outline that agree. When all the images of the frame are known, a smaller limit
   of the noise (``like_a_ball``) removes objects that are round but not a sphere.
4. The second search (``find_hidden``, issue #694), only if the frame then has fewer ball images
   than flashes. The first run of a fit in part 2 uses all the pixels, or those that agree with the
   light of all of them. If a dark club head hides a half of the ball, or if the light of a second
   image that is not known is in the disc, this light is wrong. Here the start is the light that
   the largest number of the pixels have in common (``common_light``).

The uncertainty is the sum of the fit, of the model (``MODEL_*_FRACTION``; the largest part for a
full image), of the hidden part of the disc, of the part of the outline that does not agree and of
a large overlap with a different image.

The detector (classic.py, step 14) uses this step only for the frames of a stream window.

The time (issue #587): the fit and the circle through the edge pixels are in ``dimfit.py`` and exist
as compiled kernels with the same bits. The search uses only the part of the frame with light.

No I/O, no state. NumPy and OpenCV only.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

import cv2
import numpy as np

from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.detect import clublight, dimfit, shading
from flopshot.analysis.detect.dimfit import BLACK_DN

# --- First values (vision-design.md section 7.3, step 14) ---------------------------------------

#: Part 1: the smoothing (px), the smallest gradient (grey levels for each pixel), the radius of the
#: edge relative to the radius of the ball, and the smallest part of the outline with edge pixels.
EDGE_SMOOTH_PX = 2.0
EDGE_MIN_GRADIENT = 0.6
#: Part 1: only the edge pixels where the mean of a square of this side (px at half size) has
#: this grey level: the dark background has none. (It saves time.)
AREA_PX = 21
AREA_MIN_DN = 3
#: Part 1: the pixels around that area that the search uses (px at half size), more than the largest
#: radius: the edge pixels outside the area, the step of the radius and the smoothing of the votes.
AREA_REACH_PX = 24
EDGE_RADIUS_FRACTION = 0.87
EDGE_RADIUS_MIN_FRACTION = 0.75
ARC_MIN = 0.2
#: Part 1: a circle nearer than this part of the radius to a known ball image is the same image.
KNOWN_FRACTION = 0.35
#: Part 1: the smallest difference between the grey level inside a circle and around it. A circle of
#: the texture of the mat has none; this test only saves the time of its fit.
START_CONTRAST_DN = 4.0
#: Part 2: the pixels of the fit: each ``STEP``-th pixel of a diagonal grid to this distance outside
#: the circle (px), and the ring of the background outside that (px).
FIT_STEP = 5
FIT_OUTSIDE_PX = 6.0
RING_IN_PX = 6.0
RING_OUT_PX = 18.0
PIXELS_MIN = 60
#: Part 2: the pixels that agree with the circle of the edge pixels at the start of the second way:
#: a residual below the first value (grey levels) or below the second value x the grey level.
START_AGREE_DN = 5.0
START_AGREE_FRACTION = 0.35
#: Part 2: the runs with only the pixels that agree, and their limit: this many times the noise, not
#: below the smallest value (grey levels) and not below this part of the grey level of the model.
AGREE_RUNS = 2
AGREE_NOISES = 3.0
AGREE_MIN_DN = 2.5
AGREE_LEVEL_FRACTION = 0.1
#: Part 2: a result of the first way with this share of its light or more gets no second way.
CLEAN_SHARE = 0.95
#: Part 2: a fit stops after its first run if the level is below this part of ``LEVEL_MIN_DN``, or
#: if the noise of the disc is more than this part of the level. (It saves time: such a circle does
#: not pass the gates.)
STOP_LEVEL_FRACTION = 0.7
STOP_NOISE_LEVEL = 0.35
#: Part 3: the smallest grey level at the centre of the ball, the smallest part of the disc and of
#: the sectors of the outline that agree, the angle bins and the ring inside the outline (px).
LEVEL_MIN_DN = 10.0
#: Part 3: the largest noise of the disc relative to the grey level at the centre: for a level below
#: ``BRIGHT_LEVEL_DN``, and for the other levels. Measured: ball images 0.02 to 0.10 (0.16 for a
#: ball that the club head half hides), a flat object with holes 0.12 to 0.15 at a level of 9, the
#: texture of the mat 0.2 or more.
NOISE_LEVEL_MAX = 0.115
NOISE_LEVEL_MAX_BRIGHT = 0.17
BRIGHT_LEVEL_DN = 20.0
#: The gate at the end (``like_a_ball``) for the same noise: the first value for a full disc, and
#: the second value x the hidden part of the disc more. A ball that nothing hides agrees with the
#: model of a sphere: 0.02 to 0.06. Beside a club head the noise is larger, 0.06 to 0.10, but then
#: a part of the disc does not agree. A shoe, a leg or a club head has 0.08 to 0.14 with a full
#: disc (review of pull request #570: without this gate 231 of 480 such synthetic objects gave a
#: ball image). Not in ``passes``: of two images that overlap, the fit of the first one alone does
#: not agree well, and the fit of the two does.
FINAL_NOISE_LEVEL_MAX = 0.06
FINAL_NOISE_LEVEL_HIDDEN = 0.12
#: The noise of the disc is this percentile of the absolute residuals divided by its value for a
#: normal distribution: a club head that hides a third of the ball does not change it much.
NOISE_PERCENTILE = 35.0
NOISE_NORMAL = 0.4538
SHARE_MIN = 0.4
SECTORS_MIN = 0.25
SECTOR_BINS = 48
SECTOR_RING_PX = 10.0
#: The angle bins of ``DimBall.beyond``: its ring is thin, thus a bin is larger.
BEYOND_BINS = 24
#: The uncertainty of the model (relative to the radius), and the factor of the uncertainty of the
#: fit: the noise of a compressed image is the same for the pixels of a block.
MODEL_CENTRE_FRACTION = 0.02
MODEL_RADIUS_FRACTION = 0.035
FIT_SIGMA_FACTOR = 4.0
#: The parts of the uncertainty (relative to the radius) for the hidden part of the disc
#: (1 - ``DimBall.share``) and for the part of the outline that does not agree
#: (``DimBall.against``: an object in front of the ball, or two images that the fit took as one).
#: From synthetic images with a known centre: with a hidden width of 0.30 of the diameter the
#: centre is wrong by 7 px, with 0.45 by 18 px, and between two images at a distance of 0.3 radii
#: by 6 px (review of pull request #570: the uncertainty was up to 5 times too small).
HIDDEN_CENTRE_FRACTION = 0.6
HIDDEN_RADIUS_FRACTION = 0.2
AGAINST_CENTRE_FRACTION = 0.2
AGAINST_RADIUS_FRACTION = 0.15
#: Two images of one frame that overlap much (``_overlap``), relative to the radius.
SAME_FRACTION = 0.6
OVERLAP_FRACTION = 0.1
#: The second search (part 4). The radius of a ball that flies away from the cameras: this part of
#: the smallest radius of the context. The places of the start circles: two circles nearer than this
#: part of the radius are one place.
FAR_RADIUS_FRACTION = 0.85
PLACE_FRACTION = 0.2
#: Part 4: the disc of the pixels that give the light of a start circle (relative to the radius),
#: the width of the window of the light (the largest light / the smallest one), the smallest part
#: of these pixels in the window, and the smallest light (grey levels, with the black level).
LIGHT_DISC_FRACTION = 0.85
LIGHT_WINDOW = 1.25
LIGHT_PART_MIN = 0.25
#: Part 4: the first pixels of the fit: a residual below this part of the grey level of the model.
LIGHT_AGREE_FRACTION = 0.15
#: Part 4, the gates: the largest move of the circle from its start (relative to the radius), and
#: the smallest part of the sectors.
MOVE_FRACTION_MAX = 0.2
SECTORS_MIN_HIDDEN = 0.35
#: Part 4: the largest noise of an image with this level or more (grey levels) whose outline agrees
#: on this part or more: a shoe or a leg is not round on all sides. An ellipsoid with a level of 20
#: has a noise of 0.078.
ROUND_LEVEL_MIN_DN = 25.0
ROUND_SECTORS_MIN = 0.85
ROUND_NOISE_LEVEL_MAX = 0.072
#: Part 4: the largest radius relative to the largest one of the context: a ball that flies away is
#: not much larger than the ball at rest (1 / 1.3 = 0.77 of the largest radius).
NEAR_RADIUS_FRACTION = 0.85
#: Part 4: the largest part of the outline where the object continues outside it (``beyond``),
#: at the end of the search: a leg continues on one side or more.
BEYOND_MAX = 0.21
#: Part 4: an image with a radius below the range of the context is far away: nothing hides much of
#: it, and its level is not more than this (grey levels).
FAR_SHARE_MIN = 0.8
FAR_LEVEL_MAX_DN = 20.0


@dataclass(frozen=True, slots=True)
class DimBall:
    """A ball image of this step. Image coordinates (px)."""

    x: float
    y: float
    r: float
    centre_sigma_px: float
    r_sigma_px: float
    #: The mean grey level of the ball image inside its circle, without the light of other images.
    brightness: float
    #: The grey level at the point of the ball with the most light.
    level: float
    #: The part of the disc, and the part of the outline, that agree with the model (0 to 1).
    share: float
    sectors: float
    #: The robust standard deviation of the residuals of the disc (grey levels).
    noise_dn: float
    #: The part of the outline where the pixels do not agree with the model (0 to 1). A sector
    #: without a pixel of the fit is not in ``sectors`` and not in this part.
    against: float = 0.0
    #: The part of the outline where the object continues outside it: the pixels there are brighter
    #: than the model (0 to 1). Only the second search (part 4) uses it.
    beyond: float = 0.0


def light_of(pixels: np.ndarray) -> np.ndarray:
    """The light of background pixels (fact 1). A pixel of 0 has a light from 0 to ``BLACK_DN``:
    0 is used, and the values between 0 and 2 have a smooth change."""
    v = np.asarray(pixels, dtype=np.float64)
    return v + BLACK_DN * np.minimum(1.0, 0.5 * v)


class _Problem:
    """The pixels of one fit and the model of ``n`` ball images."""

    def __init__(
        self,
        image: np.ndarray,
        lens: shading.Lens,
        starts: Sequence[tuple[float, float, float]],
        flash_count: int,
    ) -> None:
        h, w = image.shape
        reach = RING_OUT_PX + 1.0
        x0 = max(0, math.floor(min(x - r for x, _, r in starts) - reach))
        x1 = min(w, math.ceil(max(x + r for x, _, r in starts) + reach) + 1)
        y0 = max(0, math.floor(min(y - r for _, y, r in starts) - reach))
        y1 = min(h, math.ceil(max(y + r for _, y, r in starts) + reach) + 1)
        # The distance to the nearest outline (negative inside a disc).
        gaps = []
        for x, y, r in starts:
            dx, dy = np.arange(x0, x1) - x, np.arange(y0, y1) - y
            gaps.append(np.sqrt((dx * dx)[None, :] + (dy * dy)[:, None]) - r)
        gap = gaps[0] if len(gaps) == 1 else np.min(gaps, axis=0)
        # The pixels with a sum of the coordinates that is a multiple of ``FIT_STEP``.
        use = np.zeros(gap.shape, dtype=bool)
        for k in range(FIT_STEP):
            use[k::FIT_STEP, -(x0 + y0 + k) % FIT_STEP :: FIT_STEP] = True
        use &= gap < FIT_OUTSIDE_PX
        rows, columns = np.nonzero(use)
        if len(gaps) > 1:
            # The pixels of one ball image one after the other: the kernel skips the blocks of
            # pixels outside a ball image.
            order = np.argsort(np.argmin([g[use] for g in gaps], axis=0), kind="stable")
            rows, columns = rows[order], columns[order]
        self.x, self.y = columns + float(x0), rows + float(y0)
        window = image[y0:y1, x0:x1]
        self.grey = window[rows, columns].astype(np.float64)
        self.lens = lens
        #: The circle of the new image.
        self.start = starts[0]
        background = np.zeros(self.x.size)
        weight = np.zeros(self.x.size)
        for (x, y, r), g in zip(starts, gaps, strict=True):
            ring = (gap > RING_IN_PX) & (g < RING_OUT_PX)
            rows, columns = np.nonzero(ring)
            if rows.size < 30:
                continue
            u, v = (columns + (x0 - x)) / r, (rows + (y0 - y)) / r
            plane = _plane(u, v, light_of(window[ring]))
            u, v = (self.x - x) / r, (self.y - y) / r
            near = 1.0 / (0.01 + u * u + v * v)
            background += near * np.maximum(plane[0] + plane[1] * u + plane[2] * v, 0.0)
            weight += near
        background /= np.maximum(weight, 1e-9)
        m = lens.model
        self.pixels = dimfit.FitPixels(
            *lens.rays(self.x, self.y),
            self.grey,
            background,
            # A ball hides the background in the light of its own flash.
            background / max(1, flash_count),
            (m.fx_px, m.fy_px, m.cx_px, m.cy_px),
        )


def _between(low: float, high: float, part: float) -> float:
    """The value between two neighbours in a sorted sequence, as ``numpy.percentile`` gives it."""
    step = high - low
    return high - step * (1.0 - part) if part >= 0.5 else low + step * part


def _percentile(values: np.ndarray, percent: float) -> float:
    """``numpy.percentile`` of one or more finite values (the same bits, in much less time)."""
    place = (values.size - 1) * (percent / 100.0)
    k = min(math.floor(place), values.size - 2)
    if k < 0:
        return float(values[0])
    sorted_there = np.partition(values, (k, k + 1))
    return _between(float(sorted_there[k]), float(sorted_there[k + 1]), place - k)


def _noise(res: np.ndarray) -> float:
    """The robust standard deviation of residuals (``NOISE_PERCENTILE``)."""
    if res.size == 0:
        return math.inf
    return _percentile(np.abs(res), NOISE_PERCENTILE) / NOISE_NORMAL


def _plane(u: np.ndarray, v: np.ndarray, z: np.ndarray) -> np.ndarray:
    """A robust plane (level and two slopes) through the ring of the background."""
    a = np.stack([np.ones(u.size), u, v])
    w = np.ones(u.size)
    q = np.zeros(3)
    for _ in range(6):
        weighted = a * w
        q = np.linalg.solve(weighted @ a.T, weighted @ z)
        new = np.minimum(1.0, 3.0 / np.maximum(np.abs(z - q @ a), 1e-6))
        if np.array_equal(new, w):
            break  # the next plane is the same one
        w = new
    return q


def fit_balls(
    image: np.ndarray,
    starts: Sequence[tuple[float, float, float]],
    flash_count: int,
    camera_model: CameraModel | None,
) -> list[DimBall] | None:
    """Part 2: the fit of the ball images that start at the circles ``starts`` (true radius), in
    the same sequence; ``None`` if there is no result.

    Two ways. The first run of the first way uses all the pixels: it finds two images from a start
    between them. The first run of the second way uses only the pixels that agree with the circle of
    the edge pixels: a club head that hides a part of the ball does not move it. The result is the
    one whose ball images explain more light."""
    lens = shading.Lens.of(camera_model, image.shape)
    prob = _Problem(image, lens, starts, flash_count)
    if prob.grey.size < PIXELS_MIN:
        return None
    rows = []
    for x, y, r in starts:
        inner = np.hypot(prob.x - x, prob.y - y) < 0.6 * r
        if np.count_nonzero(inner) < 20:
            return None
        level = _percentile(prob.grey[inner], 60.0)
        rows.append([*shading.start_sphere(lens, x, y, r), 0.0, 0.0, max(level, 5.0) + BLACK_DN])
    first = np.array(rows)
    if not np.all(np.abs(first) < dimfit.PARAMETER_MAX):
        return None
    everything = np.ones(prob.grey.size, dtype=bool)
    best = _fit_from(prob, first, everything)
    if best is None or best[0].share >= CLEAN_SHARE:
        return best
    p, res, _ = dimfit.minimise(prob.pixels, first, everything, move=False)
    start = np.abs(res) < np.maximum(START_AGREE_DN, START_AGREE_FRACTION * (res + prob.grey))
    if np.count_nonzero(start) < PIXELS_MIN:
        return best
    other = _fit_from(prob, p, start)
    if other is not None and _explained(other) > _explained(best):
        return other
    return best


def common_light(prob: _Problem, circle: tuple[float, float, float]) -> tuple[float, float]:
    """Part 4: the light of the ball image in the circle, if a part of the disc is hidden or has the
    light of a second image: the light that the largest number of its pixels have in common, with
    the light from the camera. And the part of the pixels that have it (0 to 1)."""
    x, y, r = circle
    q = np.array([*shading.start_sphere(prob.lens, x, y, r), 0.0, 0.0, 1.0])
    if not np.all(np.abs(q) < dimfit.PARAMETER_MAX):
        return 0.0, 0.0
    shade = dimfit.sphere_part(prob.pixels, q).shade
    use = np.hypot(prob.x - x, prob.y - y) < LIGHT_DISC_FRACTION * r
    use &= shade > 0.2
    n = int(np.count_nonzero(use))
    if n < PIXELS_MIN:
        return 0.0, 0.0
    light = prob.grey[use] + BLACK_DN - (prob.pixels.background - prob.pixels.hidden)[use]
    light = np.sort(np.where(prob.grey[use] > 0, light, 0.0) / shade[use])
    last = np.searchsorted(light, LIGHT_WINDOW * light, side="right")
    count = np.where(light >= LEVEL_MIN_DN, last - np.arange(n), 0)
    k = int(np.argmax(count))
    return float(np.median(light[k : max(int(last[k]), k + 1)])), float(count[k]) / n


def fit_hidden(
    image: np.ndarray,
    starts: Sequence[tuple[float, float, float]],
    flash_count: int,
    camera_model: CameraModel | None,
) -> list[DimBall] | None:
    """Part 4: the fit of ``fit_balls`` from the pixels that have the same light: a club head that
    hides a part of the ball, and the light of an image that is not known, are not in the first run.
    The circles of ``starts`` stay for the first light."""
    lens = shading.Lens.of(camera_model, image.shape)
    prob = _Problem(image, lens, starts, flash_count)
    if prob.grey.size < PIXELS_MIN:
        return None
    rows = []
    for circle in starts:
        light, part = common_light(prob, circle)
        if part < LIGHT_PART_MIN and not rows:
            return None
        rows.append([*shading.start_sphere(lens, *circle), 0.0, 0.0, max(light, BLACK_DN + 5.0)])
    p = np.array(rows)
    if not np.all(np.abs(p) < dimfit.PARAMETER_MAX):
        return None
    res = dimfit._residuals(prob.pixels, [dimfit.sphere_part(prob.pixels, q) for q in p])
    for _ in range(2):
        use = np.abs(res) < np.maximum(AGREE_MIN_DN, LIGHT_AGREE_FRACTION * (res + prob.grey))
        if np.count_nonzero(use) < PIXELS_MIN:
            return None
        p, res, _ = dimfit.minimise(prob.pixels, p, use, move=False)
    use = np.abs(res) < np.maximum(AGREE_MIN_DN, LIGHT_AGREE_FRACTION * (res + prob.grey))
    return _fit_from(prob, p, use) if np.count_nonzero(use) >= PIXELS_MIN else None


def _explained(balls: Sequence[DimBall]) -> float:
    """The light that the ball images explain (grey levels x pixels)."""
    return sum(b.share * b.brightness * b.r * b.r for b in balls)


def _fit_from(prob: _Problem, p: np.ndarray, use: np.ndarray) -> list[DimBall] | None:
    """The runs of one way from the parameters ``p``; the first run uses the pixels ``use``."""
    p, res, normal = dimfit.minimise(prob.pixels, p, use)
    level = float(p[0, 5]) - BLACK_DN
    inner = np.hypot(prob.x - prob.start[0], prob.y - prob.start[1]) < 0.8 * prob.start[2]
    if level < STOP_LEVEL_FRACTION * LEVEL_MIN_DN or _noise(res[inner]) > STOP_NOISE_LEVEL * level:
        return None
    agree = use
    for k in range(AGREE_RUNS + 1):
        lit = prob.grey > 0
        noise = 1.4826 * _percentile(np.abs(res[lit]), 50.0) if lit.any() else 0.0
        agree = np.abs(res) < np.maximum(
            max(AGREE_MIN_DN, AGREE_NOISES * min(noise, AGREE_MIN_DN)),
            AGREE_LEVEL_FRACTION * (res + prob.grey),
        )
        if k == AGREE_RUNS or np.count_nonzero(agree) < PIXELS_MIN:
            break
        p, res, normal = dimfit.minimise(prob.pixels, p, agree)
    inverse = np.linalg.pinv(normal)
    out = []
    for i, q in enumerate(p):
        circle = shading.outline_circle(prob.lens, q)
        if circle is None:
            return None
        block = slice(i * dimfit.PARAMETERS, i * dimfit.PARAMETERS + 3)
        got = _describe(prob, circle, q, res, agree, inverse[block, block])
        if got is None:
            return None
        out.append(got)
    return out


def _describe(
    prob: _Problem,
    circle: tuple[float, float, float],
    q: np.ndarray,
    res: np.ndarray,
    agree: np.ndarray,
    inverse: np.ndarray,
) -> DimBall | None:
    x, y, r = circle
    if not (math.isfinite(x + y + r) and r > 0.0):
        return None
    dx, dy = prob.x - x, prob.y - y
    d = np.hypot(dx, dy)
    disc = d < r - 1.0
    if np.count_nonzero(disc) < PIXELS_MIN:
        return None
    own = np.maximum(float(q[5]) * dimfit.sphere_part(prob.pixels, q).shade - BLACK_DN, 0.0)
    # The share of the light, not of the pixels: the dark rim agrees with a dark background. The
    # pixels outside the frame are missing: the share is of the full disc.
    full = min(1.0, float(np.count_nonzero(disc)) * FIT_STEP / (math.pi * (r - 1.0) ** 2))
    share = full * float(own[agree & disc].sum()) / max(float(own[disc].sum()), 1e-9)
    # The sectors of the outline whose pixels agree inside it and outside it.
    outline = (d > r - SECTOR_RING_PX) & (d < r + 4.0)
    turn = np.arctan2(dy[outline], dx[outline]) / (2.0 * math.pi) + 0.5
    bins = np.floor(turn * SECTOR_BINS).astype(np.intp) % SECTOR_BINS
    agrees, inside = agree[outline], d[outline] < r

    def part(ring: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        n = np.bincount(bins[ring], minlength=SECTOR_BINS)
        k = np.bincount(bins[ring & agrees], minlength=SECTOR_BINS)
        return (k >= 0.7 * n) & (n > 0), k < 0.7 * n

    good_in, bad_in = part(inside)
    good_out, bad_out = part(~inside)
    good, bad = good_in & good_out, bad_in | bad_out
    outer = (d > r + 1.0) & (d < r + FIT_OUTSIDE_PX)
    turn = np.arctan2(dy[outer], dx[outer]) / (2.0 * math.pi) + 0.5
    sector = np.floor(turn * BEYOND_BINS).astype(np.intp) % BEYOND_BINS
    brighter = np.bincount(sector[~agree[outer] & (res[outer] < 0.0)], minlength=BEYOND_BINS)
    beyond = brighter >= 0.5 * np.maximum(np.bincount(sector, minlength=BEYOND_BINS), 1)
    noise = _noise(res[disc])
    var = FIT_SIGMA_FACTOR**2 * max(noise, 0.3) ** 2 * inverse
    against = float(np.count_nonzero(bad)) / SECTOR_BINS
    hidden = max(0.0, 1.0 - share) * r
    centre = math.sqrt(max(float(np.linalg.eigvalsh(var[:2, :2])[-1]), 0.0))
    return DimBall(
        x=x,
        y=y,
        r=r,
        centre_sigma_px=math.hypot(
            centre,
            MODEL_CENTRE_FRACTION * r,
            HIDDEN_CENTRE_FRACTION * hidden,
            AGAINST_CENTRE_FRACTION * against * r,
        ),
        r_sigma_px=math.hypot(
            math.sqrt(max(float(var[2, 2]), 0.0)),
            MODEL_RADIUS_FRACTION * r,
            HIDDEN_RADIUS_FRACTION * hidden,
            AGAINST_RADIUS_FRACTION * against * r,
        ),
        brightness=float(own[disc].mean()),
        level=float(q[5]) - BLACK_DN,
        share=min(1.0, share),
        sectors=float(np.count_nonzero(good)) / SECTOR_BINS,
        noise_dn=noise,
        against=against,
        beyond=float(np.count_nonzero(beyond)) / BEYOND_BINS,
    )


def passes(ball: DimBall, r_min: float, r_max: float) -> bool:
    """Part 3: the gates."""
    noise = NOISE_LEVEL_MAX_BRIGHT if ball.level >= BRIGHT_LEVEL_DN else NOISE_LEVEL_MAX
    return (
        r_min <= ball.r <= r_max
        and ball.level >= LEVEL_MIN_DN
        and ball.noise_dn <= noise * ball.level
        and ball.share >= SHARE_MIN
        and ball.sectors >= SECTORS_MIN
        and ball.centre_sigma_px < KNOWN_FRACTION * ball.r
    )


def like_a_ball(ball: DimBall) -> bool:
    """Part 3, the gate at the end: the disc has the light of a sphere. A smooth object with a round
    side (a shoe, a leg, a club head) passes ``passes``, but its light does not agree well."""
    noise = FINAL_NOISE_LEVEL_MAX + FINAL_NOISE_LEVEL_HIDDEN * (1.0 - ball.share)
    return ball.noise_dn <= noise * ball.level


def _overlap(balls: list[DimBall]) -> list[DimBall]:
    """The balls that overlap much: the fit moves light from one to the other. Of two images nearer
    than ``SAME_FRACTION`` x the radius only the brighter one stays; the images nearer than one
    radius get the part ``OVERLAP_FRACTION`` of the uncertainty."""
    out = []
    for i, b in enumerate(balls):
        near = [(math.hypot(o.x - b.x, o.y - b.y) / b.r, o) for k, o in enumerate(balls) if k != i]
        if any(d < SAME_FRACTION and o.level > b.level for d, o in near):
            continue
        part = max([OVERLAP_FRACTION * b.r * (1.0 - d) for d, _ in near if d < 1.0], default=0.0)
        out.append(
            replace(
                b,
                centre_sigma_px=math.hypot(b.centre_sigma_px, part),
                r_sigma_px=math.hypot(b.r_sigma_px, part),
            )
        )
    return out


def _contrast(image: np.ndarray, x: float, y: float, r: float) -> float:
    """The grey level (upper part) inside a circle minus the level (lower part) around it."""
    reach = r + RING_OUT_PX
    x0, x1 = max(0, math.floor(x - reach)), min(image.shape[1], math.ceil(x + reach) + 1)
    y0, y1 = max(0, math.floor(y - reach)), min(image.shape[0], math.ceil(y + reach) + 1)
    dx, dy = np.arange(x0, x1) - x, np.arange(y0, y1) - y
    d2 = (dx * dx)[None, :] + (dy * dy)[:, None]
    grey = image[y0:y1, x0:x1]
    inner = np.bincount(grey[d2 < (0.6 * r) ** 2], minlength=256)
    ring = np.bincount(grey[(d2 > (r + RING_IN_PX) ** 2) & (d2 < reach * reach)], minlength=256)
    if not inner.any() or not ring.any():
        return 0.0
    return _grey_percentile(inner, 70.0) - _grey_percentile(ring, 30.0)


def _grey_percentile(counts: np.ndarray, percent: float) -> float:
    """``numpy.percentile`` of pixels, from the number of the pixels with each grey level."""
    below = np.cumsum(counts)
    place = (int(below[-1]) - 1) * (percent / 100.0)
    k = math.floor(place)
    low, high = np.searchsorted(below, (k, min(k + 1, int(below[-1]) - 1)), side="right")
    return _between(float(low), float(high), place - k)


def _near(a: Sequence[float], b: Sequence[float], distance: float) -> bool:
    return math.hypot(a[0] - b[0], a[1] - b[1]) < distance


def _edge_circle(
    edges: clublight.EdgePixels, x: float, y: float, r: float
) -> clublight.Candidate | None:
    got = dimfit.edge_circle(edges, x, y, r)
    return None if got is None else clublight.Candidate(*got)


def start_circles(
    image: np.ndarray, r_min: float, r_max: float
) -> list[tuple[float, float, float]]:
    """Part 1: the circles for the fits (the radius of the ball, not of its edge), the one with the
    most votes first. The image at half size has less noise and is sufficient for a start. (The
    circles without contrast are still there: ``find_dim_balls`` removes them.)"""
    small = cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    area = cv2.blur(small, (AREA_PX, AREA_PX)) >= AREA_MIN_DN
    rows, columns = np.flatnonzero(area.any(axis=1)), np.flatnonzero(area.any(axis=0))
    if rows.size == 0:
        return []
    # Only the part of the image that can have an edge pixel or a centre. It starts at a cell of
    # the votes.
    cell = round(clublight.VOTE_CELL_PX)
    reach = math.ceil(0.5 * r_max) + AREA_REACH_PX
    x0, y0 = (max(0, int(v[0]) - reach) // cell * cell for v in (columns, rows))
    part = (slice(y0, int(rows[-1]) + reach + 1), slice(x0, int(columns[-1]) + reach + 1))
    small, area = small[part], area[part]
    edges = clublight.edge_pixels(
        small, area, min_gradient=2.0 * EDGE_MIN_GRADIENT, smooth_px=0.5 * EDGE_SMOOTH_PX
    )
    found = clublight.circle_candidates(
        edges, small.shape, 0.5 * EDGE_RADIUS_MIN_FRACTION * r_min, 0.5 * r_max, _edge_circle
    )
    out = []
    for c in found:
        x, y = 2.0 * (c.x + x0) + 0.5, 2.0 * (c.y + y0) + 0.5
        r = min(max(2.0 * c.r / EDGE_RADIUS_FRACTION, r_min), r_max)
        if c.arc >= ARC_MIN:
            out.append((x, y, r))
    return out


def passes_hidden(
    ball: DimBall, start: tuple[float, float, float], r_min: float, r_max: float
) -> bool:
    """Part 4, the gates. ``r_min``: of the context."""
    if not passes(ball, FAR_RADIUS_FRACTION * r_min, NEAR_RADIUS_FRACTION * r_max):
        return False
    if ball.r < r_min and (ball.share < FAR_SHARE_MIN or ball.level > FAR_LEVEL_MAX_DN):
        return False
    around = (
        ball.level >= ROUND_LEVEL_MIN_DN
        and ball.sectors >= ROUND_SECTORS_MIN
        and ball.noise_dn <= ROUND_NOISE_LEVEL_MAX * ball.level
    )
    return (
        (around or like_a_ball(ball))
        and ball.sectors >= SECTORS_MIN_HIDDEN
        and _near(start, (ball.x, ball.y), MOVE_FRACTION_MAX * start[2])
    )


def find_hidden(
    image: np.ndarray,
    r_min: float,
    r_max: float,
    flash_count: int,
    camera_model: CameraModel | None,
    known: Sequence[tuple[float, float, float]],
    balls: Sequence[DimBall],
) -> list[DimBall]:
    """Part 4, the second search, for a frame with fewer ball images than flashes: ``balls`` and
    the images that the first search does not find. These are a ball that a club head hides in part,
    two images that touch (the fit of one of them alone does not agree, thus the other one was never
    known), and a ball that flies away (``FAR_RADIUS_FRACTION``).

    An accepted image that continues outside its circle (``beyond``) stays in the search, because
    its neighbour is possibly not known yet. It is not in the result and it uses no flash."""
    out = list(balls)
    first = len(balls)
    room = max(1, flash_count) - len(known) - first
    #: For each image of ``out``: its circles, the last one is the one of ``out``, each with the
    #: other new images (their index) that were in the same fit.
    circles_of: list[list[tuple[DimBall, frozenset[int]]]] = [[(b, frozenset())] for b in balls]
    places: list[tuple[float, float, float]] = []
    smallest = FAR_RADIUS_FRACTION * r_min
    for c in start_circles(image, r_min, r_max):
        if (
            all(not _near(c, k, PLACE_FRACTION * k[2]) for k in places)
            and _contrast(image, *c) >= START_CONTRAST_DN
        ):
            places.append(c)

    def good() -> list[int]:
        """The new images that pass the gate ``BEYOND_MAX``, not more than the free flashes."""
        return [k for k in range(first, len(out)) if out[k].beyond <= BEYOND_MAX][:room]

    def result() -> list[DimBall]:
        """The images of the first search and the good new ones. A fit with an image that is not in
        the result does not count for its neighbour: that one gets its circle from before."""
        kept = good()
        got = []
        for k in (*range(first), *kept):
            usable = [b for b, others in circles_of[k] if others <= set(kept)]
            if k >= first:
                usable = [b for b in usable if b.beyond <= BEYOND_MAX]
            got.append(usable[-1] if usable else out[k])
        return got

    def store(k: int, ball: DimBall, others: Sequence[int]) -> None:
        circles_of[k].append((ball, frozenset(i for i in others if i >= first and i != k)))
        out[k] = ball

    def fit_group(k: int) -> None:
        """The image ``k`` continues outside its circle. Fit it again with all the images of its
        group: also with the neighbours of its neighbours, which were not in its fit. The group
        counts only if each new image in it then passes all the gates."""
        group = [k]
        for i in group:
            group += [
                j
                for j, b in enumerate(out)
                if j not in group and _near((b.x, b.y), (out[i].x, out[i].y), b.r + out[i].r)
            ]
        if len(group) < 3:
            return
        starts = [(out[i].x, out[i].y, out[i].r) for i in group]
        old = [q for q in known if any(_near(c, q, c[2] + q[2]) for c in starts)]
        fit = fit_hidden(image, [*starts, *old], flash_count, camera_model)
        if fit is None:
            return
        new = dict(zip(group, fit, strict=False))
        for i, start in zip(group, starts, strict=True):
            if i < first:
                if not passes(new[i], smallest, r_max):
                    return
            elif (
                not passes_hidden(new[i], start, r_min, r_max)
                or new[i].beyond > BEYOND_MAX
                or any(_near((new[i].x, new[i].y), q, KNOWN_FRACTION * q[2]) for q in known)
            ):
                return
        if len(_overlap([new.get(i, b) for i, b in enumerate(out)])) < len(out):
            return
        for i in group:
            if i >= first or like_a_ball(new[i]):
                store(i, new[i], group)

    tried: set[tuple[int, int]] = set()
    again = True
    while again:
        again = False
        for i, start in enumerate(places):
            if len(good()) >= room:
                return result()
            circles = [(b.x, b.y, b.r) for b in out]
            if any(_near(start, k, KNOWN_FRACTION * k[2]) for k in (*circles, *known)):
                continue
            touch = [k for k, c in enumerate(circles) if _near(start, c, start[2] + c[2])]
            old = [k for k in known if _near(start, k, start[2] + k[2])]
            if (i, len(out) if touch else 0) in tried:
                continue
            tried.add((i, len(out) if touch else 0))
            fit = fit_hidden(
                image, [start, *(circles[k] for k in touch), *old], flash_count, camera_model
            )
            if fit is None:
                continue
            new = fit[0]
            if (
                not passes_hidden(new, start, r_min, r_max)
                or not all(passes(b, smallest, r_max) for b in fit[1 : 1 + len(touch)])
                or any(_near((new.x, new.y), k, KNOWN_FRACTION * k[2]) for k in known)
            ):
                continue
            # The common fit is better for the neighbour too, if it is still like a ball.
            better = {
                k: b for k, b in zip(touch, fit[1 : 1 + len(touch)], strict=True) if like_a_ball(b)
            }
            after = [*(better.get(k, b) for k, b in enumerate(out)), new]
            if len(_overlap(after)) < len(after):  # the new image would replace a known one
                continue
            group = [*touch, len(out)]
            out.append(new)
            circles_of.append([(new, frozenset(k for k in touch if k >= first))])
            for k, b in better.items():
                store(k, b, group)
            again = True
    for k in range(first, len(out)):
        if out[k].beyond > BEYOND_MAX and len(good()) < room:
            fit_group(k)
    return result()


def find_dim_balls(
    image: np.ndarray,
    r_min: float,
    r_max: float,
    flash_count: int,
    camera_model: CameraModel | None,
    known: Sequence[tuple[float, float, float]] = (),
) -> list[DimBall]:
    """The dim ball images of a frame that are not in ``known`` (the circles that the detector has).

    ``flash_count``: all the flashes of the frame, also the club flashes. A frame has at most one
    ball image for each flash, thus the search stops there."""
    starts = [
        c
        for c in start_circles(image, r_min, r_max)
        if not any(_near(c, k, KNOWN_FRACTION * k[2]) for k in known)
    ]
    limit = max(1, flash_count)
    balls: list[DimBall] = []
    failed: list[tuple[tuple[float, float, float], int]] = []
    flat: set[tuple[float, float, float]] = set()

    def room() -> bool:
        return len(known) + len(balls) < limit

    def add(start: tuple[float, float, float]) -> bool:
        """Fit the start with the images that touch it. True if it is a new ball image."""
        if any(_near(start, (b.x, b.y), KNOWN_FRACTION * b.r) for b in balls):
            return False
        if start in flat or _contrast(image, *start) < START_CONTRAST_DN:
            flat.add(start)
            return False
        touch = [k for k, b in enumerate(balls) if _near(start, (b.x, b.y), start[2] + b.r)]
        old = [k for k in known if _near(start, k, start[2] + k[2])]
        circles = [start, *((balls[k].x, balls[k].y, balls[k].r) for k in touch), *old]
        fit = fit_balls(image, circles, flash_count, camera_model)
        if fit is None:
            return False
        new = fit[: 1 + len(touch)]
        others = [(b.x, b.y, b.r) for k, b in enumerate(balls) if k not in touch] + list(known)
        others += [(b.x, b.y, b.r) for b in new[1:]]
        if not all(passes(b, r_min, r_max) for b in new):
            return False
        if any(_near((new[0].x, new[0].y), o, KNOWN_FRACTION * o[2]) for o in others):
            return False
        for k, b in zip(touch, new[1:], strict=True):
            balls[k] = b
        balls.append(new[0])
        return True

    for start in starts:
        if room() and not add(start):
            failed.append((start, len(balls)))
    # A circle that fails alone can pass when the image that touches it is known.
    for start, before in failed:
        if room() and any(_near(start, (b.x, b.y), start[2] + b.r) for b in balls[before:]):
            add(start)
    balls = [b for b in balls if like_a_ball(b)]
    if room():
        balls = find_hidden(image, r_min, r_max, flash_count, camera_model, known, balls)
    return _overlap(balls)
