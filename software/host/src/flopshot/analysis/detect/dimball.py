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

The uncertainty is the sum of the fit, of the model (``MODEL_*_FRACTION``; the largest part for a
full image), of the hidden part of the disc, of the part of the outline that does not agree and of
a large overlap with a different image.

The detector (classic.py, step 14) uses this step only for the frames of a stream window.

No I/O, no state. NumPy and OpenCV only.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

import cv2
import numpy as np

from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.detect import clublight, shading

# --- First values (vision-design.md section 7.3, step 14) ---------------------------------------

#: The black level of the camera (grey levels) and the power of the cosine (facts 1 and 2).
BLACK_DN = 7.0
LIGHT_POWER = 1.4
#: The largest sine of the angle between the light and the camera, seen from the ball. The strobe is
#: between the cameras (measured: 0.05 to 0.4). A larger value lets the model fit a bright strip.
LIGHT_TILT_MAX = 0.5
#: Part 1: the smoothing (px), the smallest gradient (grey levels for each pixel), the radius of the
#: edge relative to the radius of the ball, and the smallest part of the outline with edge pixels.
EDGE_SMOOTH_PX = 2.0
EDGE_MIN_GRADIENT = 0.6
#: Part 1: only the edge pixels where the mean of a square of this side (px at half size) has
#: this grey level: the dark background has none. (It saves time.)
AREA_PX = 21
AREA_MIN_DN = 3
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
#: Part 2: the robust weight (Huber, grey levels), the iterations of a run, the trials of one
#: iteration and the smallest relative decrease of the cost.
HUBER_DN = 2.0
ITERATIONS = 25
TRIALS = 6
COST_RTOL = 1e-3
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

_N = 6
#: The step of the numeric derivatives of the centre and of the radius (px).
_STEP_PX = 0.3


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


def light_of(pixels: np.ndarray) -> np.ndarray:
    """The light of background pixels (fact 1). A pixel of 0 has a light from 0 to ``BLACK_DN``:
    0 is used, and the values between 0 and 2 have a smooth change."""
    v = np.asarray(pixels, dtype=np.float64)
    return v + BLACK_DN * np.minimum(1.0, 0.5 * v)


@dataclass(frozen=True, slots=True, eq=False)
class _Sphere:
    """One ball image at the pixels of a fit: the part of each pixel inside the outline, and the
    normal of the surface."""

    cover: np.ndarray
    right: np.ndarray
    down: np.ndarray
    near: np.ndarray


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
        gx, gy = np.meshgrid(np.arange(x0, x1, dtype=float), np.arange(y0, y1, dtype=float))
        grey = image[y0:y1, x0:x1].astype(np.float64)
        # The distance to the nearest outline (negative inside a disc).
        gaps = np.stack([np.hypot(gx - x, gy - y) - r for x, y, r in starts])
        gap = gaps.min(axis=0)
        use = (gap < FIT_OUTSIDE_PX) & ((gx + gy) % FIT_STEP == 0)
        self.x, self.y, self.grey = gx[use], gy[use], grey[use]
        self.lens = lens
        #: The circle of the new image.
        self.start = starts[0]
        self.rays = np.stack(lens.rays(self.x, self.y), axis=1)
        self.background = np.zeros(self.x.size)
        weight = np.zeros(self.x.size)
        for (x, y, r), g in zip(starts, gaps, strict=True):
            ring = (gap > RING_IN_PX) & (g < RING_OUT_PX)
            if np.count_nonzero(ring) < 30:
                continue
            plane = _plane((gx[ring] - x) / r, (gy[ring] - y) / r, light_of(grey[ring]))
            u, v = (self.x - x) / r, (self.y - y) / r
            near = 1.0 / (0.01 + u * u + v * v)
            self.background += near * np.maximum(plane[0] + plane[1] * u + plane[2] * v, 0.0)
            weight += near
        self.background /= np.maximum(weight, 1e-9)
        #: A ball hides the background in the light of its own flash.
        self.hidden = self.background / max(1, flash_count)

    def sphere(self, p: np.ndarray) -> _Sphere:
        """The geometry of one ball image: its parameters 0 to 2."""
        axis = self.lens.direction(float(p[0]), float(p[1]))
        f = self.lens.f
        sin_r = math.sin(math.atan(max(float(p[2]), 1.0) / f))
        cos_b = self.rays @ axis
        sin2 = np.maximum(1.0 - cos_b * cos_b, 0.0)
        cover = np.clip((sin_r - np.sqrt(sin2)) * f + 0.5, 0.0, 1.0)
        # The point of the sphere (distance 1, radius ``sin_r``) on each ray, and its normal in the
        # directions across the axis (right, down) and toward the camera.
        t = cos_b - np.sqrt(np.maximum(sin_r * sin_r - sin2, 0.0))
        n = math.hypot(axis[0], axis[2])
        e1 = np.array([axis[2] / n, 0.0, -axis[0] / n])
        e2 = np.array([axis[1] * e1[2], axis[2] * e1[0] - axis[0] * e1[2], -axis[1] * e1[0]])
        return _Sphere(
            cover,
            t * (self.rays @ e1) / sin_r,
            t * (self.rays @ e2) / sin_r,
            (1.0 - t * cos_b) / sin_r,
        )

    def ball(self, s: _Sphere, p: np.ndarray) -> np.ndarray:
        """The light of one ball image (its parameters 3 to 5), minus the background it hides."""
        lx, ly = float(p[3]), float(p[4])
        toward = math.sqrt(max(1.0 - lx * lx - ly * ly, 0.01))
        cosine = np.maximum(lx * s.right + ly * s.down + toward * s.near, 0.0)
        return s.cover * (float(p[5]) * cosine**LIGHT_POWER - self.hidden)

    def by_light(self, s: _Sphere, p: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The derivatives of ``ball`` for the parameters 3 to 5."""
        lx, ly = float(p[3]), float(p[4])
        toward = math.sqrt(max(1.0 - lx * lx - ly * ly, 0.01))
        cosine = np.maximum(lx * s.right + ly * s.down + toward * s.near, 1e-6)
        shade = s.cover * cosine**LIGHT_POWER
        slope = float(p[5]) * LIGHT_POWER * shade / cosine
        return (
            slope * (s.right - lx / toward * s.near),
            slope * (s.down - ly / toward * s.near),
            shade,
        )

    def pixels(self, parts: Sequence[np.ndarray]) -> np.ndarray:
        light = np.maximum(self.background + sum(parts), 0.0)
        return np.clip(light - BLACK_DN, 0.0, 255.0)


def _noise(res: np.ndarray) -> float:
    """The robust standard deviation of residuals (``NOISE_PERCENTILE``)."""
    if res.size == 0:
        return math.inf
    return float(np.percentile(np.abs(res), NOISE_PERCENTILE)) / NOISE_NORMAL


def _plane(u: np.ndarray, v: np.ndarray, z: np.ndarray) -> np.ndarray:
    """A robust plane (level and two slopes) through the ring of the background."""
    a = np.column_stack([np.ones(u.size), u, v])
    w = np.ones(u.size)
    q = np.zeros(3)
    for _ in range(6):
        q = np.linalg.lstsq(a * w[:, None], z * w, rcond=None)[0]
        w = np.sqrt(np.minimum(1.0, 3.0 / np.maximum(np.abs(z - a @ q), 1e-6)))
    return q


def _minimise(
    prob: _Problem, p: np.ndarray, use: np.ndarray, *, move: bool = True
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One robust run (Levenberg-Marquardt) with the pixels ``use``: the parameters, the residuals
    of all the pixels and the inverse of the normal matrix. ``move`` false: the circles stay, only
    the light changes."""
    n = len(p)
    count = int(np.count_nonzero(use))
    spheres = [prob.sphere(q) for q in p]
    parts = [prob.ball(s, q) for s, q in zip(spheres, p, strict=True)]
    res = prob.pixels(parts) - prob.grey

    def cost(r: np.ndarray) -> float:
        a = np.abs(r[use])
        return float(np.where(a < HUBER_DN, 0.5 * a * a, HUBER_DN * (a - 0.5 * HUBER_DN)).sum())

    now, lam = cost(res), 1e-3
    matrix = np.eye(n * _N)
    for _ in range(ITERATIONS):
        jac = np.zeros((count, n * _N))
        value = res + prob.grey
        free = ((value > 0.0) & (value < 255.0))[use]
        for i in range(n):
            column = i * _N
            for k in range(3 if move else 0):
                q = p[i].copy()
                q[k] += _STEP_PX
                part = prob.ball(prob.sphere(q), q)
                jac[:, column + k] = free * (part - parts[i])[use] / _STEP_PX
            for k, d in enumerate(prob.by_light(spheres[i], p[i]), start=3):
                jac[:, column + k] = free * d[use]
        weight = np.minimum(1.0, HUBER_DN / np.maximum(np.abs(res[use]), 1e-9))
        matrix = (jac.T * weight) @ jac
        gradient = (jac.T * weight) @ res[use]
        scale = np.diag(np.diag(matrix) + 1e-6)
        better = None
        for _ in range(TRIALS):
            try:
                step = np.linalg.solve(matrix + lam * scale, gradient)
            except np.linalg.LinAlgError:
                lam *= 10.0
                continue
            if 0.5 * float(step @ gradient) < COST_RTOL * now:
                break  # the step cannot decrease the cost by more than the limit
            q = p - step.reshape(n, _N)
            if np.all(np.isfinite(q)) and np.all(q[:, 2] > 5.0):
                tilt = np.hypot(q[:, 3], q[:, 4])
                q[:, 3:5] /= np.maximum(1.0, tilt / LIGHT_TILT_MAX)[:, None]
                shapes = [prob.sphere(b) for b in q]
                trial = [prob.ball(s, b) for s, b in zip(shapes, q, strict=True)]
                got = prob.pixels(trial) - prob.grey
                c = cost(got)
                if c < now:
                    better = (q, shapes, trial, got, c)
                    break
            lam *= 10.0
        if better is None:
            break
        p, spheres, parts, res, c = better
        lam = max(0.1 * lam, 1e-7)
        done = now - c < COST_RTOL * now
        now = c
        if done:
            break
    return p, res, np.linalg.pinv(matrix)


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
        level = float(np.percentile(prob.grey[inner], 60))
        rows.append([*shading.start_sphere(lens, x, y, r), 0.0, 0.0, max(level, 5.0) + BLACK_DN])
    first = np.array(rows)
    everything = np.ones(prob.grey.size, dtype=bool)
    best = _fit_from(prob, first, everything)
    if best is None or best[0].share >= CLEAN_SHARE:
        return best
    p, res, _ = _minimise(prob, first, everything, move=False)
    start = np.abs(res) < np.maximum(START_AGREE_DN, START_AGREE_FRACTION * (res + prob.grey))
    if np.count_nonzero(start) < PIXELS_MIN:
        return best
    other = _fit_from(prob, p, start)
    if other is not None and _explained(other) > _explained(best):
        return other
    return best


def _explained(balls: Sequence[DimBall]) -> float:
    """The light that the ball images explain (grey levels x pixels)."""
    return sum(b.share * b.brightness * b.r * b.r for b in balls)


def _fit_from(prob: _Problem, p: np.ndarray, use: np.ndarray) -> list[DimBall] | None:
    """The runs of one way from the parameters ``p``; the first run uses the pixels ``use``."""
    p, res, inverse = _minimise(prob, p, use)
    level = float(p[0, 5]) - BLACK_DN
    inner = np.hypot(prob.x - prob.start[0], prob.y - prob.start[1]) < 0.8 * prob.start[2]
    if level < STOP_LEVEL_FRACTION * LEVEL_MIN_DN or _noise(res[inner]) > STOP_NOISE_LEVEL * level:
        return None
    agree = use
    for k in range(AGREE_RUNS + 1):
        lit = prob.grey > 0
        noise = 1.4826 * float(np.median(np.abs(res[lit]))) if lit.any() else 0.0
        agree = np.abs(res) < np.maximum(
            max(AGREE_MIN_DN, AGREE_NOISES * min(noise, AGREE_MIN_DN)),
            AGREE_LEVEL_FRACTION * (res + prob.grey),
        )
        if k == AGREE_RUNS or np.count_nonzero(agree) < PIXELS_MIN:
            break
        p, res, inverse = _minimise(prob, p, agree)
    out = []
    for i, q in enumerate(p):
        circle = shading.outline_circle(prob.lens, q)
        if circle is None:
            return None
        block = slice(i * _N, i * _N + 3)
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
    sphere = prob.sphere(q)
    own = np.maximum(prob.ball(sphere, q) + prob.hidden * sphere.cover - BLACK_DN, 0.0)
    # The share of the light, not of the pixels: the dark rim agrees with a dark background. The
    # pixels outside the frame are missing: the share is of the full disc.
    full = min(1.0, float(np.count_nonzero(disc)) * FIT_STEP / (math.pi * (r - 1.0) ** 2))
    share = full * float(own[agree & disc].sum()) / max(float(own[disc].sum()), 1e-9)
    # The sectors of the outline whose pixels agree inside it and outside it.
    bins = np.floor((np.arctan2(dy, dx) / (2.0 * math.pi) + 0.5) * SECTOR_BINS).astype(np.intp)
    bins %= SECTOR_BINS

    def part(ring: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        n = np.bincount(bins[ring], minlength=SECTOR_BINS)
        k = np.bincount(bins[ring & agree], minlength=SECTOR_BINS)
        return (k >= 0.7 * n) & (n > 0), k < 0.7 * n

    good_in, bad_in = part((d < r) & (d > r - SECTOR_RING_PX))
    good_out, bad_out = part((d >= r) & (d < r + 4.0))
    good, bad = good_in & good_out, bad_in | bad_out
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
    d = np.hypot(np.arange(x0, x1)[None, :] - x, np.arange(y0, y1)[:, None] - y)
    grey = image[y0:y1, x0:x1]
    inner, ring = grey[d < 0.6 * r], grey[(d > r + RING_IN_PX) & (d < reach)]
    if inner.size == 0 or ring.size == 0:
        return 0.0
    return float(np.percentile(inner, 70)) - float(np.percentile(ring, 30))


def _near(a: Sequence[float], b: Sequence[float], distance: float) -> bool:
    return math.hypot(a[0] - b[0], a[1] - b[1]) < distance


def start_circles(
    image: np.ndarray, r_min: float, r_max: float
) -> list[tuple[float, float, float]]:
    """Part 1: the circles for the fits (the radius of the ball, not of its edge), the one with the
    most votes first. The image at half size has less noise and is sufficient for a start."""
    small = cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    area = cv2.blur(small, (AREA_PX, AREA_PX)) >= AREA_MIN_DN
    edges = clublight.edge_pixels(
        small, area, min_gradient=2.0 * EDGE_MIN_GRADIENT, smooth_px=0.5 * EDGE_SMOOTH_PX
    )
    found = clublight.circle_candidates(
        edges, small.shape, 0.5 * EDGE_RADIUS_MIN_FRACTION * r_min, 0.5 * r_max
    )
    out = []
    for c in found:
        x, y = 2.0 * c.x + 0.5, 2.0 * c.y + 0.5
        r = min(max(2.0 * c.r / EDGE_RADIUS_FRACTION, r_min), r_max)
        if c.arc >= ARC_MIN and _contrast(image, x, y, r) >= START_CONTRAST_DN:
            out.append((x, y, r))
    return out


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

    def room() -> bool:
        return len(known) + len(balls) < limit

    def add(start: tuple[float, float, float]) -> bool:
        """Fit the start with the images that touch it. True if it is a new ball image."""
        if any(_near(start, (b.x, b.y), KNOWN_FRACTION * b.r) for b in balls):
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
    return _overlap([b for b in balls if like_a_ball(b)])
