"""A REFERENCE CENTRE ESTIMATOR FOR THE STUDY ONLY. It is not the first detector.

The first detector (task V4-T1, vision-design.md section 7.3) does not exist yet. The study
must give a centre error measured on rendered images (issue #74). Thus this module gives a
simple estimator that follows the steps of vision-design.md section 7.3 in a short form:

1. Background: the median of each 8th pixel of each 8th row.
2. Threshold: background + 40 grey levels, not below 30.
3. The region: the connected component (8-connected) of the threshold image that contains
   the pixel nearest to a given start point (the study gives the true centre: it measures the
   error of the centre, not the detection). Its centroid is the start of the radial lines.
4. Edge points: ``n_rays`` radial lines from the centroid. On each line, the samples
   (bicubic, 0.25 px steps) from 0.4 to 1.6 times the expected radius; the maximum of the
   negative gradient along the line with a parabola through three samples (sub-pixel). The
   point is kept if the gradient is 10 grey levels per pixel or more, and if the line does not
   cross the excluded sector (a sector of the image directions, for the seat of a fixture
   ball, calibration-fixture-spec.md section 14.2 step 3).
5. Circle fit: an algebraic fit (Taubin), then a geometric Gauss-Newton fit (10 iterations
   maximum) with a Huber weight (1 px) times the gradient of each point.

The result is the circle of the outline (``x``, ``y``, ``r``). The real detector must be
measured again on the same images (tasks V4-T1 and V4-T7): its centre error can be larger or
smaller than the centre error of this estimator.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

import cv2
import numpy as np

THRESHOLD_ABOVE_BG = 40.0
THRESHOLD_MIN = 30.0
GRADIENT_MIN = 10.0
HUBER_PX = 1.0
STEP_PX = 0.25


@dataclass(frozen=True, slots=True)
class CircleEstimate:
    x_px: float
    y_px: float
    r_px: float
    rms_px: float
    n_points: int
    ok: bool


class CentreEstimator(Protocol):
    """An estimator that replaces ``estimate_circle`` in the rendered steps of the study (issue
    #188: the first detector on the same images). The arguments are those of
    ``estimate_circle``, and also ``camera`` (``"a"`` or ``"b"``) and ``flashes`` (the number of
    flashes in the exposure of the frame). The same ``image`` object can come in more than one
    call (one call for each ball image of a frame)."""

    def __call__(
        self,
        image: np.ndarray,
        start_xy: tuple[float, float],
        r_expected_px: float,
        *,
        camera: str,
        flashes: int,
        n_rays: int = 64,
        exclude_dir_deg: float | None = None,
        exclude_half_deg: float = 60.0,
    ) -> CircleEstimate: ...


def background_level(image: np.ndarray) -> float:
    return float(np.median(image[::8, ::8]))


def taubin_circle(pts: np.ndarray) -> tuple[float, float, float]:
    """Algebraic circle fit of Taubin (1991): ``(x, y, r)``."""
    mx, my = float(pts[:, 0].mean()), float(pts[:, 1].mean())
    u = pts[:, 0] - mx
    v = pts[:, 1] - my
    z = u * u + v * v
    zm = float(z.mean())
    z0 = (z - zm) / (2.0 * math.sqrt(zm))
    m = np.stack([z0, u, v], axis=1)
    _, _, vt = np.linalg.svd(m, full_matrices=False)
    a = vt[2]
    a0 = a[0] / (2.0 * math.sqrt(zm))
    a3 = -zm * a0
    cx = -a[1] / (2.0 * a0)
    cy = -a[2] / (2.0 * a0)
    r = math.sqrt(a[1] ** 2 + a[2] ** 2 - 4.0 * a0 * a3) / (2.0 * abs(a0))
    return mx + cx, my + cy, r


def geometric_circle(
    pts: np.ndarray, weights: np.ndarray, start: tuple[float, float, float], iterations: int = 10
) -> tuple[float, float, float, float]:
    """Weighted geometric least squares (Gauss-Newton) with a Huber weight of 1 px."""
    cx, cy, r = start
    res = np.zeros(pts.shape[0])
    for _ in range(iterations):
        dx = pts[:, 0] - cx
        dy = pts[:, 1] - cy
        d = np.hypot(dx, dy)
        d = np.where(d < 1e-9, 1e-9, d)
        res = d - r
        hub = np.where(np.abs(res) <= HUBER_PX, 1.0, HUBER_PX / np.abs(res))
        w = weights * hub
        j = np.stack([-dx / d, -dy / d, -np.ones_like(d)], axis=1)
        jtw = j.T * w
        step = np.linalg.solve(jtw @ j, -(jtw @ res))
        cx, cy, r = cx + step[0], cy + step[1], r + step[2]
        if float(np.max(np.abs(step))) < 1e-6:
            break
    dx = pts[:, 0] - cx
    dy = pts[:, 1] - cy
    res = np.hypot(dx, dy) - r
    return cx, cy, r, float(np.sqrt(np.mean(res * res)))


def _sample(image: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Bicubic samples of the image at the points (x, y) (OpenCV ``remap``)."""
    mx = np.asarray(x, dtype=np.float32).reshape(1, -1)
    my = np.asarray(y, dtype=np.float32).reshape(1, -1)
    out = cv2.remap(image, mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return out.reshape(-1).astype(np.float64)


def estimate_circle(
    image: np.ndarray,
    start_xy: tuple[float, float],
    r_expected_px: float,
    *,
    n_rays: int = 64,
    exclude_dir_deg: float | None = None,
    exclude_half_deg: float = 60.0,
) -> CircleEstimate:
    """The circle of the ball image near ``start_xy`` (see the module text).

    ``exclude_dir_deg``: the image direction (degrees from +x toward +y) of the centre of a
    sector of ``2 * exclude_half_deg`` that gives no edge points (the seat of a fixture ball:
    the down direction of the scene in the image)."""
    img = image.astype(np.float32)
    bg = background_level(image)
    thr = max(bg + THRESHOLD_ABOVE_BG, THRESHOLD_MIN)
    mask = (image > thr).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, labels = cv2.connectedComponents(mask, connectivity=8)
    sx = int(round(start_xy[0]))
    sy = int(round(start_xy[1]))
    h, w = image.shape
    win = int(max(3, round(0.5 * r_expected_px)))
    y0, y1 = max(0, sy - win), min(h, sy + win + 1)
    x0, x1 = max(0, sx - win), min(w, sx + win + 1)
    sub = labels[y0:y1, x0:x1]
    cand = sub[sub > 0]
    fail = CircleEstimate(math.nan, math.nan, math.nan, math.nan, 0, False)
    if n <= 1 or cand.size == 0:
        return fail
    lab = int(np.bincount(cand).argmax())
    ys, xs = np.nonzero(labels == lab)
    cx0, cy0 = float(xs.mean()), float(ys.mean())
    angles = np.linspace(0.0, 2.0 * math.pi, n_rays, endpoint=False)
    s = np.arange(0.4 * r_expected_px, 1.6 * r_expected_px, STEP_PX)
    pts = []
    wts = []
    for a in angles:
        if exclude_dir_deg is not None:
            diff = (math.degrees(a) - exclude_dir_deg + 180.0) % 360.0 - 180.0
            if abs(diff) <= exclude_half_deg:
                continue
        ca, sa = math.cos(a), math.sin(a)
        prof = _sample(img, cx0 + s * ca, cy0 + s * sa)
        g = -np.gradient(prof, STEP_PX)
        i = int(np.argmax(g[1:-1])) + 1
        gm = g[i]
        if gm < GRADIENT_MIN:
            continue
        den = g[i - 1] - 2.0 * gm + g[i + 1]
        off = 0.5 * (g[i - 1] - g[i + 1]) / den if den < 0 else 0.0
        rr = s[i] + off * STEP_PX
        pts.append((cx0 + rr * ca, cy0 + rr * sa))
        wts.append(gm)
    if len(pts) < 16:
        return fail
    p = np.asarray(pts)
    wt = np.asarray(wts)
    wt = wt / wt.max()
    start = taubin_circle(p)
    x, y, r, rms = geometric_circle(p, wt, start)
    return CircleEstimate(float(x), float(y), float(r), rms, len(pts), True)
