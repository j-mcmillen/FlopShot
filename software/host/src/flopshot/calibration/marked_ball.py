"""The outline of a fixture ball that has marks, on a real picture (calibration-fixture-spec.md
section 14.2, steps 3 and 6; issue #535).

Why: ``analysis.detect.shading.refine_circle`` needs a grey level that is in proportion to the
light. The real cameras do not give that: they compress the bright levels much (their picture
control is not linear), and a mark, a dimple or a mirror image of the strobe is not in that model
either. Thus the fit refuses each real ball. This fit has the same sphere and the same camera
lens, and these differences:

- **The balls of one camera are fitted together.** They have the same strobe, lens and grey
  curve. A ball alone does not give these well: its error is approximately two times larger.
- **The grey curve is free.** The grey level is a smooth function of the light: a cubic spline of
  the cube root of the light (``KNOTS``). The fit finds it in the picture. Thus the fit does not
  need the settings of the camera, and the mean of frames with different light is no problem.
- **Marks get no weight.** The pixels that are far from the model (Tukey weight) are not used: a
  mark, a mirror image of the strobe, an object at the outline.
- **The end of the light is soft** (one parameter): the strobe is not one point.
- **The blur of the lens** is a parameter: with a free grey curve, the fit must know where the
  outline is in a blurred edge.

The fit does not tell its full uncertainty: a part of the error comes from the differences between
the model and a real ball. ``fixture_solver`` calculates the value that it states from
``centre_sigma_px``, with two numbers from synthetic balls with marks.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.detect import shading

#: The window of the fit: the pixels within ``r + WINDOW_OUT_PX`` of the start circle.
WINDOW_OUT_PX = 4.0
#: The part of the window that has ``SUB`` x ``SUB`` samples for each pixel and gets the blur: from
#: this far inside to this far outside the start circle (px).
RING_IN_PX = 8.0
RING_OUT_PX = 7.0
SUB = 2
#: The knots of the grey curve: the cube root of the light, relative to a surface that faces the
#: strobe. With 8 knots, the curve of a camera that compresses the bright levels much did not fit:
#: the centres of all the balls of a camera had a common error of up to 0.2 px. 14 knots are
#: sufficient, 20 are not better.
KNOTS = np.linspace(0.15, 1.1, 14)
#: The first curve (near that of the real cameras): ln(grey) = 5.3 + 0.45 l - 0.1 l^2, with
#: l = ln(light / 0.5).
_CURVE = (5.3, 0.45, -0.1)
#: The curve is smooth: the prior of the second differences of the knot values (grey levels, 1
#: sigma). It is weak, and mostly for the knots below the light of the background.
CURVE_BEND_DN = 20.0
#: The scale of the residuals is not below this (grey levels).
MIN_SCALE_DN = 2.5
#: The limits of the robust weights, in units of the scale: Huber first, then Tukey.
HUBER_CUT = 1.5
TUKEY_CUT = 3.0
#: The sectors of each ball for its uncertainty (``_sector_sigmas``).
SECTORS = 16
#: The limit of the iterations. A fit that reaches it has no result. Frequent: 10 to 40, up to
#: approximately 130 on synthetic balls with large marks.
ITERATIONS = 150
#: The brightest light of the used pixels is this percentile of their light.
TOP_PERCENTILE = 98.0
#: The outline of a ball for ``MarkedFit.dark_arc_deg``: the ring from this part of the radius to
#: this far outside the fitted circle (px), in sectors. A sector with too few pixels does not count.
OUTLINE_RING = 0.8
OUTLINE_RING_OUT_PX = 2.0
OUTLINE_SECTORS = 48
OUTLINE_SECTOR_PIXELS = 5
CONVERGED_PX = 5e-3
COST_RTOL = 1e-4
#: The parameters that the balls of one camera share: the position of the light (x and y, ball
#: radii), the blur, the soft end of the light, the light from all sides, the knots.
_KNOT0 = 5
_N_SHARED = _KNOT0 + KNOTS.size
_START = (0.9, 0.05, 0.0)
#: The parameters of each ball: the sphere (xc, yc, rc), the background (level, two slopes), the
#: logarithm of its brightness.
_N_BALL = 7
#: The prior of that logarithm (1 sigma): the balls have almost the same brightness.
GAIN_PRIOR = 0.05
#: The parameters that move the light on the picture (the order of ``_Window.light``), and the
#: steps of their numeric derivatives. The derivatives are calculated again if a parameter moved
#: by more than ``_RENEW`` steps.
_GEOMETRY = [_N_SHARED, _N_SHARED + 1, _N_SHARED + 2, 0, 1, 2, 3]
_RENEW = 5.0
_STEPS = (2e-2, 2e-2, 2e-2, 2e-2, 2e-2, 2e-2, 5e-3)
_BLUR_RANGE = (0.3, 4.0)
_SOFT_RANGE = (0.02, 1.0)
_LIGHT_MIN = 1e-4


@dataclass(frozen=True, slots=True)
class MarkedFit:
    """The result of ``fit_marked_balls`` for one ball. Image coordinates (px)."""

    x: float
    y: float
    r: float
    #: The direction of the light: its position in units of the distance of the ball.
    light: tuple[float, float]
    blur_px: float
    soft: float
    #: The robust scale of the residuals (grey levels), and the part of the pixels that the model
    #: explains (within ``TUKEY_CUT`` x the scale).
    scale_dn: float
    explained: float
    #: The longest arc of the outline (degrees) where more than half of the pixels are much darker
    #: than the model (``TUKEY_CUT``). A shadow on one side of the ball gives such an arc. A lit
    #: object at the outline does not: its pixels are brighter than the model.
    dark_arc_deg: float
    #: The grey levels of the model at the knots.
    curve: tuple[float, ...]
    #: The grey level of the curve at the brightest light that the pixels of the camera have
    #: (``TOP_PERCENTILE``; a saturated pixel is not used), and its increase from half of this light
    #: to this light, relative to that grey level.
    bright_dn: float
    curve_rise: float
    centre_sigma_px: float
    r_sigma_px: float
    iterations: int


def _spline_matrix(k: np.ndarray) -> np.ndarray:
    """The second derivatives of the natural cubic spline at the knots, from the knot values."""
    n = k.size
    h = np.diff(k)
    a, b = np.eye(n), np.zeros((n, n))
    for i in range(1, n - 1):
        a[i, i - 1 : i + 2] = h[i - 1], 2.0 * (h[i - 1] + h[i]), h[i]
        b[i, i - 1 : i + 2] = 6.0 / h[i - 1], -6.0 / h[i - 1] - 6.0 / h[i], 6.0 / h[i]
    return np.linalg.solve(a, b)


@dataclass(frozen=True, slots=True, eq=False)
class _State:
    """The model of one ball: the light and the cover (``_Window.light``), the background, the
    light of the ball in the pixel, and the light of the pixel."""

    lit: np.ndarray
    cover: np.ndarray
    level: np.ndarray
    ball: np.ndarray
    u: np.ndarray


def _scale(res: np.ndarray) -> float:
    """The robust scale of the residuals (grey levels)."""
    return max(MIN_SCALE_DN, 1.4826 * float(np.median(np.abs(res))))


def _limit(q: np.ndarray) -> None:
    """Put the parameters into their limits (in place)."""
    q[2] = min(max(q[2], _BLUR_RANGE[0]), _BLUR_RANGE[1])
    q[3] = min(max(q[3], _SOFT_RANGE[0]), _SOFT_RANGE[1])
    q[4] = max(q[4], 0.0)
    q[_N_SHARED + 3 :: _N_BALL] = np.maximum(q[_N_SHARED + 3 :: _N_BALL], _LIGHT_MIN)


_SPLINE = _spline_matrix(KNOTS)


def _curve_basis(u: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The derivatives of the grey level by the knot values (n, knots), and those of the same by
    the light."""
    root = np.cbrt(np.maximum(u, _LIGHT_MIN))
    c = np.clip(root, KNOTS[0], KNOTS[-1])
    i = np.clip(np.searchsorted(KNOTS, c) - 1, 0, KNOTS.size - 2)
    h = KNOTS[1] - KNOTS[0]
    a = (KNOTS[i + 1] - c) / h
    b = 1.0 - a
    row = np.arange(u.size)
    basis = ((a**3 - a) * h * h / 6.0)[:, None] * _SPLINE[i]
    basis += ((b**3 - b) * h * h / 6.0)[:, None] * _SPLINE[i + 1]
    basis[row, i] += a
    basis[row, i + 1] += b
    slope = (-(3.0 * a * a - 1.0) * h / 6.0)[:, None] * _SPLINE[i]
    slope += ((3.0 * b * b - 1.0) * h / 6.0)[:, None] * _SPLINE[i + 1]
    slope[row, i] -= 1.0 / h
    slope[row, i + 1] += 1.0 / h
    inside = (root > KNOTS[0]) & (root < KNOTS[-1])
    return basis, slope * (inside / (3.0 * root * root))[:, None]


def _curve(u: np.ndarray, knots: np.ndarray) -> np.ndarray:
    """The grey level of the light ``u`` (the same as ``_curve_basis(u)[0] @ knots``)."""
    c = np.clip(np.cbrt(np.maximum(u, _LIGHT_MIN)), KNOTS[0], KNOTS[-1])
    h = KNOTS[1] - KNOTS[0]
    i = np.clip(((c - KNOTS[0]) / h).astype(np.intp), 0, KNOTS.size - 2)
    b = (c - KNOTS[i]) / h
    a = 1.0 - b
    bend = _SPLINE @ knots * (h * h / 6.0)
    return a * knots[i] + b * knots[i + 1] + (a**3 - a) * bend[i] + (b**3 - b) * bend[i + 1]


class _Window:
    """The pixels of the fit and the rays of their samples."""

    def __init__(
        self,
        image: np.ndarray,
        x: float,
        y: float,
        r: float,
        use: np.ndarray,
        model: CameraModel,
    ) -> None:
        h, w = image.shape
        reach = r + RING_OUT_PX + 1.0
        x0, x1 = max(0, math.floor(x - reach)), min(w, math.ceil(x + reach) + 1)
        y0, y1 = max(0, math.floor(y - reach)), min(h, math.ceil(y + reach) + 1)
        self.lens = shading.Lens.of(model, image.shape)
        px, py = np.meshgrid(np.arange(x0, x1, dtype=float), np.arange(y0, y1, dtype=float))
        self.shape = px.shape
        rad = np.hypot(px - x, py - y)
        obs = image[y0:y1, x0:x1].astype(np.float64)
        self.x, self.y, self.r = x, y, r
        self.used = (rad <= r + WINDOW_OUT_PX) & use[y0:y1, x0:x1] & (obs < 254.5)
        self.obs = obs[self.used]
        self.rad = rad[self.used]
        self.u = ((px - x) / r)[self.used]
        self.v = ((py - y) / r)[self.used]
        self.inner = rad < r - RING_IN_PX
        row, col = np.nonzero(~self.inner & (rad <= r + RING_OUT_PX))
        off = (np.arange(SUB) + 0.5) / SUB - 0.5
        sx = (px[row, col][:, None, None] + off[None, None, :]).repeat(SUB, axis=1)
        sy = (py[row, col][:, None, None] + off[None, :, None]).repeat(SUB, axis=2)
        k = np.arange(SUB)
        width = self.shape[1] * SUB
        self.at = (
            (row[:, None, None] * SUB + k[None, :, None]) * width
            + col[:, None, None] * SUB
            + k[None, None, :]
        ).ravel()
        self.n_inner = int(self.inner.sum())
        self.rays = self.lens.rays(
            np.concatenate([px[self.inner], sx.ravel()]),
            np.concatenate([py[self.inner], sy.ravel()]),
        )

    def light(
        self, p: np.ndarray, ref: float, cover: np.ndarray | None = None
    ) -> tuple[np.ndarray, np.ndarray]:
        """The light of the ball in each used pixel, and the part of the pixel that is ball, for
        ``p``: the sphere (3), the position of the light x and y (ball radii), the blur and the
        soft end of the light. ``ref``: the distance from the light with the light 1. ``cover``: the
        second result, if it is known (it does not depend on the light)."""
        f = self.lens.f
        alpha = math.atan(max(float(p[2]), 1.0) / f)
        sin_a, cos_a = math.sin(alpha), math.cos(alpha)
        dist = 1.0 / sin_a
        cx, cy, cz = (float(v) for v in dist * self.lens.direction(float(p[0]), float(p[1])))
        dx, dy, dz = self.rays
        b = dx * cx + dy * cy + dz * cz
        delta = b * b - (dist * dist - 1.0)
        t = b - np.sqrt(np.maximum(delta, 0.0))
        nx, ny, nz = t * dx - cx, t * dy - cy, t * dz - cz
        tx = float(p[3]) - cx - nx
        ty = float(p[4]) - cy - ny
        tz = -cz - nz
        d2 = tx * tx + ty * ty + tz * tz
        cosine = (nx * tx + ny * ty + nz * tz) / np.sqrt(d2 * (1.0 - np.minimum(delta, 0.0)))
        soft = float(p[6])
        lit = 0.5 * (cosine + np.sqrt(cosine * cosine + soft * soft)) * (ref * ref) / d2
        n = self.n_inner
        ring = np.clip(0.5 + (b[n:] * sin_a - cos_a) / sin_a * f * SUB, 0.0, 1.0)
        blur = float(p[5])
        if cover is None:
            cover = self._pixels(np.ones(n), ring, blur)
        return self._pixels(lit[:n], lit[n:] * ring, blur), cover

    def _pixels(self, inside: np.ndarray, ring: np.ndarray, blur: float) -> np.ndarray:
        """The mean of the samples in each used pixel, with the blur."""
        h, w = self.shape
        coarse = np.zeros((h, w), dtype=np.float32)
        coarse[self.inner] = inside
        fine = np.repeat(np.repeat(coarse, SUB, axis=0), SUB, axis=1)
        fine.ravel()[self.at] = ring
        fine = cv2.GaussianBlur(fine, (0, 0), blur * SUB)
        mean = cv2.resize(fine, (w, h), interpolation=cv2.INTER_AREA)
        mean[self.inner] = inside
        return mean[self.used].astype(np.float64)


def fit_marked_balls(
    image: np.ndarray,
    circles: Sequence[tuple[float, float, float]],
    uses: Sequence[np.ndarray],
    camera_model: CameraModel,
) -> list[MarkedFit] | None:
    """Fit the spheres of the balls of one camera together, from their outline ``circles``.

    ``image``: 2-D grey levels. ``uses``: for each ball, a bool image of the pixels that the fit
    may use. None if the fit is not possible."""
    wins = [_Window(image, *c, use, camera_model) for c, use in zip(circles, uses, strict=True)]
    arounds = [w.rad > w.r + 0.5 * WINDOW_OUT_PX for w in wins]
    if not wins or any(
        w.obs.size < 20 * _N_BALL or int(a.sum()) < 20 for w, a in zip(wins, arounds, strict=True)
    ):
        return None
    n = _N_SHARED + _N_BALL * len(wins)
    #: The parameters of each ball: the places in the vector of all the parameters.
    at = [
        np.r_[0:_N_SHARED, _N_SHARED + _N_BALL * k : _N_SHARED + _N_BALL * (k + 1)]
        for k in range(len(wins))
    ]
    ln = 3.0 * np.log(KNOTS) - math.log(0.5)
    first = np.exp(_CURVE[0] + _CURVE[1] * ln + _CURVE[2] * ln * ln)
    grid = np.linspace(KNOTS[0], KNOTS[-1], 200) ** 3
    curve0 = _curve_basis(grid)[0] @ first
    p = np.zeros(n)
    p[2:_N_SHARED] = [*_START, *first]
    backgrounds = [float(np.median(w.obs[a])) for w, a in zip(wins, arounds, strict=True)]
    for w, i, background in zip(wins, at, backgrounds, strict=True):
        p[i[_N_SHARED : _N_SHARED + 3]] = shading.start_sphere(w.lens, w.x, w.y, w.r)
        p[i[_N_SHARED + 3]] = np.interp(background, curve0, grid)
    light_at = np.r_[0:4, *(i[_N_SHARED : _N_SHARED + 3] for i in at)]
    light_steps = np.r_[_STEPS[3:], _STEPS[:3] * len(wins)]
    ref = float(np.mean([w.lens.f / w.r for w in wins]))
    prior = np.zeros((n, n))
    bend = np.diff(np.eye(KNOTS.size), n=2, axis=0) * (MIN_SCALE_DN / CURVE_BEND_DN)
    prior[_KNOT0:_N_SHARED, _KNOT0:_N_SHARED] = bend.T @ bend
    gains = np.arange(_N_SHARED + 6, n, _N_BALL)
    prior[gains, gains] = (MIN_SCALE_DN / GAIN_PRIOR) ** 2

    def values(k: int, q: np.ndarray, state: _State | None = None) -> _State:
        """The model of the ball ``k`` (``state``: the light of the same geometry)."""
        w, v = wins[k], q[at[k]]
        lit, cover = w.light(v[_GEOMETRY], ref) if state is None else (state.lit, state.cover)
        g = v[_N_SHARED:]
        level = np.maximum(g[3] * (1.0 + g[4] * w.u + g[5] * w.v), _LIGHT_MIN)
        ball = math.exp(float(g[6])) * (lit + cover * v[4])
        return _State(lit, cover, level, ball, ball + (1.0 - cover) * level)

    def residuals(states: list[_State], q: np.ndarray) -> list[np.ndarray]:
        knots = q[_KNOT0:_N_SHARED]
        return [w.obs - _curve(s.u, knots) for w, s in zip(wins, states, strict=True)]

    def weights(res: np.ndarray, tukey: bool) -> np.ndarray:
        a = np.abs(res) / _scale(res)
        if tukey:
            return np.where(a < TUKEY_CUT, (1.0 - (a / TUKEY_CUT) ** 2) ** 2, 0.0)
        return np.minimum(1.0, HUBER_CUT / np.maximum(a, 1e-9))

    def cost_of(res: list[np.ndarray], wts: list[np.ndarray], q: np.ndarray) -> float:
        fit = sum(float(np.sum(w * r * r)) for w, r in zip(wts, res, strict=True))
        return fit + float(q @ prior @ q)

    def moves(k: int, q: np.ndarray, s: _State) -> np.ndarray:
        """The numeric derivatives of the light of the pixels by the geometry parameters."""
        w, v = wins[k], q[at[k]]
        gain = math.exp(float(v[_N_SHARED + 6]))
        out = np.empty((w.obs.size, len(_GEOMETRY)))
        for j, step in enumerate(_STEPS):
            moved = v[_GEOMETRY].copy()
            moved[j] += step
            # The cover changes only with the sphere and with the blur.
            lit, cover = w.light(moved, ref, None if j < 3 or j == 5 else s.cover)
            out[:, j] = (gain * (lit + cover * v[4]) + (1.0 - cover) * s.level - s.u) / step
        return out

    def jacobian(k: int, q: np.ndarray, s: _State, moved: np.ndarray) -> np.ndarray:
        w, g = wins[k], q[at[k]][_N_SHARED:]
        basis, slope = _curve_basis(s.u)
        rate = slope @ q[_KNOT0:_N_SHARED]
        jac = np.empty((w.obs.size, _N_SHARED + _N_BALL))
        jac[:, _GEOMETRY] = rate[:, None] * moved
        away = rate * (1.0 - s.cover)
        jac[:, 4] = rate * math.exp(float(g[6])) * s.cover
        jac[:, _KNOT0:_N_SHARED] = basis
        jac[:, _N_SHARED + 3] = away * s.level / g[3]
        jac[:, _N_SHARED + 4] = away * g[3] * w.u
        jac[:, _N_SHARED + 5] = away * g[3] * w.v
        jac[:, _N_SHARED + 6] = rate * s.ball
        return jac

    states = [values(k, p) for k in range(len(wins))]
    res = residuals(states, p)
    tukey, lam, count = False, 1e-3, 0
    moved: list[np.ndarray] = []
    moved_at = np.full(n, math.inf)
    for count in range(1, ITERATIONS + 1):  # noqa: B007 - used after the loop
        wts = [weights(r, tukey) for r in res]
        # The derivatives of the light change slowly: they are calculated again after a large step.
        if np.any(np.abs(p - moved_at)[light_at] > _RENEW * light_steps):
            moved = [moves(k, p, s) for k, s in enumerate(states)]
            moved_at = p.copy()
        jacs = [jacobian(k, p, s, m) for k, (s, m) in enumerate(zip(states, moved, strict=True))]
        normal = prior.copy()
        grad = -prior @ p
        for i, jac, w, r in zip(at, jacs, wts, res, strict=True):
            jw = jac * w[:, None]
            normal[np.ix_(i, i)] += jw.T @ jac
            grad[i] += jw.T @ r
        # A parameter at its limit that the step moves out of the limits stays.
        probe = p + 1e-9 * np.sign(grad)
        _limit(probe)
        held = (probe == p) & (grad != 0.0)
        normal[held, :] = normal[:, held] = 0.0
        normal[held, held] = 1.0
        grad[held] = 0.0
        cost = cost_of(res, wts, p)
        accepted = False
        for _ in range(8):
            try:
                q = p + np.linalg.solve(normal + lam * np.diag(np.diag(normal) + 1e-9), grad)
            except np.linalg.LinAlgError:
                return None
            _limit(q)
            radii = q[_N_SHARED + 2 :: _N_BALL]
            if np.all(np.isfinite(q)) and all(
                abs(rc - w.r) < 0.25 * w.r for rc, w in zip(radii, wins, strict=True)
            ):
                states_q = [values(k, q) for k in range(len(wins))]
                res_q = residuals(states_q, q)
                cost_q = cost_of(res_q, wts, q)
                if cost_q <= cost:
                    accepted = True
                    break
            lam *= 10.0
        done = not accepted
        if accepted:
            step = np.abs(q - p)[_N_SHARED:].reshape(-1, _N_BALL)[:, :3]
            done = float(np.max(step)) < CONVERGED_PX or cost - cost_q <= COST_RTOL * cost
            p, states, res = q, states_q, res_q
            lam = max(0.1 * lam, 1e-6)
        if done:
            if tukey:
                break
            tukey, lam = True, 1e-3
    else:
        # The limit of the iterations: this is not a minimum.
        return None
    try:
        sigmas = _sector_sigmas(wins, at, jacs, wts, res, normal)
    except np.linalg.LinAlgError:
        return None
    top = float(np.percentile(np.concatenate([s.u for s in states]), TOP_PERCENTILE))
    half, bright = _curve(np.array([0.5 * top, top]), p[_KNOT0:_N_SHARED])
    rise = float((bright - half) / bright) if bright > 0.0 else 0.0
    out: list[MarkedFit] = []
    for w, i, r, sigma in zip(wins, at, res, sigmas, strict=True):
        outline = shading.outline_circle(w.lens, p[i[_N_SHARED : _N_SHARED + 3]])
        if outline is None:
            return None
        scale = 1.4826 * float(np.median(np.abs(r)))
        cut = TUKEY_CUT * _scale(r)
        out.append(
            MarkedFit(
                *outline,
                light=(float(p[0]) / ref, float(p[1]) / ref),
                blur_px=float(p[2]),
                soft=float(p[3]),
                scale_dn=scale,
                explained=float(np.mean(np.abs(r) <= cut)),
                dark_arc_deg=_dark_arc_deg(w, outline, r < -cut),
                curve=tuple(float(v) for v in p[_KNOT0:_N_SHARED]),
                bright_dn=float(bright),
                curve_rise=rise,
                centre_sigma_px=float(math.hypot(sigma[0], sigma[1]) / math.sqrt(2.0)),
                r_sigma_px=float(sigma[2]),
                iterations=count,
            )
        )
    return out


def _dark_arc_deg(win: _Window, circle: tuple[float, float, float], dark: np.ndarray) -> float:
    """``MarkedFit.dark_arc_deg``. ``dark``: the pixels that are much darker than the model."""
    x, y, r = circle
    dx, dy = win.x + win.r * win.u - x, win.y + win.r * win.v - y
    rad = np.hypot(dx, dy)
    ring = (rad > OUTLINE_RING * r) & (rad < r + OUTLINE_RING_OUT_PX)
    turn = (np.arctan2(dy[ring], dx[ring]) + math.pi) / (2.0 * math.pi)
    sector = (turn * OUTLINE_SECTORS).astype(np.intp) % OUTLINE_SECTORS
    count = np.bincount(sector, minlength=OUTLINE_SECTORS)
    number = np.bincount(sector, weights=dark[ring], minlength=OUTLINE_SECTORS)
    missing = (count >= OUTLINE_SECTOR_PIXELS) & (number > 0.5 * count)
    longest = run = 0
    for m in np.r_[missing, missing]:
        run = run + 1 if m else 0
        longest = max(longest, run)
    return 360.0 / OUTLINE_SECTORS * min(longest, OUTLINE_SECTORS)


def _sector_sigmas(
    wins: Sequence[_Window],
    at: Sequence[np.ndarray],
    jacs: Sequence[np.ndarray],
    wts: Sequence[np.ndarray],
    res: Sequence[np.ndarray],
    normal: np.ndarray,
) -> list[np.ndarray]:
    """The standard uncertainty of the sphere (xc, yc, rc) of each ball, from a jackknife: one step
    of the fit without each of the ``SECTORS`` sectors of each ball.

    The residuals of the pixels are not independent (dimples, compression), thus the covariance of
    the fit is much too small."""
    n = normal.shape[0]
    eye = 1e-6 * np.eye(n)
    moves = []
    for win, i, jac, w, r in zip(wins, at, jacs, wts, res, strict=True):
        turn = (np.arctan2(win.v, win.u) + math.pi) / (2.0 * math.pi)
        sector = (turn * SECTORS).astype(np.intp) % SECTORS
        for k in np.unique(sector):
            part = sector == k
            jw = jac[part] * w[part, None]
            without = normal + eye
            without[np.ix_(i, i)] -= jw.T @ jac[part]
            grad = np.zeros(n)
            grad[i] = -jw.T @ r[part]
            moves.append(np.linalg.solve(without, grad))
    d = np.stack(moves)
    d -= d.mean(axis=0)
    sigma = np.sqrt(np.sum(d * d, axis=0) * (len(d) - 1) / len(d))
    return [sigma[i[_N_SHARED : _N_SHARED + 3]] for i in at]
