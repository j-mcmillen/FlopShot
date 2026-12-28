"""The outline of a fixture ball that has marks, on a real picture (calibration-fixture-spec.md
section 14.2, step 3; issue #535).

Why: ``analysis.detect.shading.refine_circle`` needs a grey level that is in proportion to the
light. The real cameras do not give that: they compress the bright levels much (their picture
control is not linear), and a mark, a dimple or a mirror image of the strobe is not in that model
either. Thus the fit refuses each real ball. This fit has the same sphere and the same camera
lens, and these differences:

- **The grey curve is free.** The grey level is a smooth function of the light: a cubic spline of
  the logarithm of the light with ``KNOTS`` knots. The fit finds it for each ball. Thus the fit
  does not need the settings of the camera, and the mean of frames with different light is no
  problem.
- **Marks get no weight.** The pixels that are far from the model (Tukey weight) are not used: a
  mark, a mirror image of the strobe, an object at the outline.
- **The end of the light is soft** (one parameter): the strobe is not one point.
- **The blur of the lens** is a parameter: with a free grey curve, the fit must know where the
  outline is in a blurred edge.

The fit does not tell its true uncertainty: the errors come from the dimples and from the
differences between the model and a real ball, not from the noise. ``fixture_solver`` states a
value that was measured on synthetic balls with marks.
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
#: The knots of the grey curve: the light, relative to a surface that faces the strobe.
KNOTS = np.linspace(0.15, 1.1, 8)
#: The first curve: ln(grey) = 5.3 + 0.45 l - 0.1 l^2, l = ln(light / 0.5).
_CURVE = (5.3, 0.45, -0.1)
#: The curve is smooth: the prior of the second differences of the knot values (grey levels, 1
#: sigma). It is weak, and mostly for the knots below the light of the background.
CURVE_BEND_DN = 40.0
#: The scale of the residuals is not below this (grey levels).
MIN_SCALE_DN = 2.5
#: The limits of the robust weights, in units of the scale: Huber first, then Tukey.
HUBER_CUT = 1.5
TUKEY_CUT = 3.0
ITERATIONS = 40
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
GAIN_PRIOR = 0.05
#: The parameters that move the light on the picture (the order of ``_Window.light``), and the
#: steps of their numeric derivatives.
_GEOMETRY = [_N_SHARED, _N_SHARED + 1, _N_SHARED + 2, 0, 1, 2, 3]
_STEPS = (2e-2, 2e-2, 2e-2, 2e-2, 2e-2, 2e-2, 5e-3)
_BLUR_RANGE = (0.3, 4.0)
_SOFT_RANGE = (0.02, 1.0)
_LIGHT_MIN = 1e-4


@dataclass(frozen=True, slots=True)
class MarkedFit:
    """The result of ``fit_marked_ball``. Image coordinates (px)."""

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
    #: The grey levels of the model at the knots.
    curve: tuple[float, ...]
    background_dn: float
    centre_sigma_px: float
    r_sigma_px: float
    iterations: int

    @property
    def curve_rise(self) -> float:
        """The increase of the grey curve from 0.1 x the full light to the full light, relative to
        the grey level at the full light."""
        low, full = _curve_basis(np.array([0.1, 1.0]))[0] @ np.array(self.curve)
        return float((full - low) / full) if full > 0.0 else 0.0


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

    def light(self, p: np.ndarray, ref: float) -> tuple[np.ndarray, np.ndarray]:
        """The light of the ball in each used pixel, and the part of the pixel that is ball, for
        ``p``: the sphere (3), the position of the light x and y (ball radii), the blur and the
        soft end of the light. ``ref``: the distance from the light with the light 1."""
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
        cover = np.clip(0.5 + (b[n:] * sin_a - cos_a) / sin_a * f * SUB, 0.0, 1.0)
        h, w = self.shape
        out = []
        for inside, ring in ((lit[:n], lit[n:] * cover), (np.ones(n), cover)):
            coarse = np.zeros((h, w), dtype=np.float32)
            coarse[self.inner] = inside
            fine = np.repeat(np.repeat(coarse, SUB, axis=0), SUB, axis=1)
            fine.ravel()[self.at] = ring
            fine = cv2.GaussianBlur(fine, (0, 0), float(p[5]) * SUB)
            mean = cv2.resize(fine, (w, h), interpolation=cv2.INTER_AREA)
            mean[self.inner] = inside
            out.append(mean[self.used].astype(np.float64))
        return out[0], out[1]


def fit_marked_balls(
    image: np.ndarray,
    circles: Sequence[tuple[float, float, float]],
    uses: Sequence[np.ndarray],
    camera_model: CameraModel,
) -> list[MarkedFit] | None:
    """Fit the spheres of the balls of one camera together, from their outline ``circles``.

    ``image``: 2-D grey levels. ``uses``: for each ball, a bool image of the pixels that the fit
    may use. None if the fit is not possible."""
    wins = [
        _Window(image, *c, use, camera_model) for c, use in zip(circles, uses, strict=True)
    ]
    arounds = [w.rad > w.r + 0.5 * WINDOW_OUT_PX for w in wins]
    if not wins or any(
        w.obs.size < 20 * _N_BALL or int(a.sum()) < 20 for w, a in zip(wins, arounds, strict=True)
    ):
        return None
    n = _N_SHARED + _N_BALL * len(wins)
    #: The parameters of each ball: the places in the vector of all the parameters.
    at = [np.r_[0:_N_SHARED, _N_SHARED + _N_BALL * k : _N_SHARED + _N_BALL * (k + 1)] for k in range(len(wins))]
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
        return [w.obs - _curve_basis(s.u)[0] @ knots for w, s in zip(wins, states, strict=True)]

    def weights(res: np.ndarray, tukey: bool) -> np.ndarray:
        a = np.abs(res) / _scale(res)
        if tukey:
            return np.where(a < TUKEY_CUT, (1.0 - (a / TUKEY_CUT) ** 2) ** 2, 0.0)
        return np.minimum(1.0, HUBER_CUT / np.maximum(a, 1e-9))

    def cost_of(res: list[np.ndarray], wts: list[np.ndarray], q: np.ndarray) -> float:
        fit = sum(float(np.sum(w * r * r)) for w, r in zip(wts, res, strict=True))
        return fit + float(q @ prior @ q)

    def jacobian(k: int, q: np.ndarray, s: _State) -> np.ndarray:
        w, v = wins[k], q[at[k]]
        g = v[_N_SHARED:]
        basis, slope = _curve_basis(s.u)
        rate = slope @ q[_KNOT0:_N_SHARED]
        jac = np.empty((w.obs.size, _N_SHARED + _N_BALL))
        for j, step in zip(_GEOMETRY, _STEPS, strict=True):
            moved = v[_GEOMETRY].copy()
            moved[_GEOMETRY.index(j)] += step
            lit, cover = w.light(moved, ref)
            u = math.exp(float(g[6])) * (lit + cover * v[4]) + (1.0 - cover) * s.level
            jac[:, j] = rate * (u - s.u) / step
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
    for count in range(1, ITERATIONS + 1):
        wts = [weights(r, tukey) for r in res]
        jacs = [jacobian(k, p, s) for k, s in enumerate(states)]
        normal = prior.copy()
        grad = -prior @ p
        for i, jac, w, r in zip(at, jacs, wts, res, strict=True):
            jw = jac * w[:, None]
            normal[np.ix_(i, i)] += jw.T @ jac
            grad[i] += jw.T @ r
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
    out = []
    for w, i, r, background, sigma in zip(wins, at, res, backgrounds, _sector_sigmas(wins,at,jacs,wts,res,normal), strict=True):
        outline = shading.outline_circle(w.lens, p[i[_N_SHARED : _N_SHARED + 3]])
        if outline is None:
            return None
        scale = 1.4826 * float(np.median(np.abs(r)))
        out.append(
            MarkedFit(
                *outline,
                light=(float(p[0]) / ref, float(p[1]) / ref),
                blur_px=float(p[2]),
                soft=float(p[3]),
                scale_dn=scale,
                explained=float(np.mean(np.abs(r) <= TUKEY_CUT * _scale(r))),
                curve=tuple(float(v) for v in p[_KNOT0:_N_SHARED]),
                background_dn=background,
                centre_sigma_px=float(math.hypot(sigma[0], sigma[1]) / math.sqrt(2.0)),
                r_sigma_px=float(sigma[2]),
                iterations=count,
            )
        )
    return out


def _sector_sigmas(wins,at,jacs,wts,res,normal):
    d=[]; n=len(normal); eye=1e-6*np.eye(n)
    for w,i,jac,wt,r in zip(wins,at,jacs,wts,res):
        sector=np.floor((np.arctan2(w.v,w.u)+math.pi)/(2*math.pi)*16).astype(int)%16
        for k in np.unique(sector):
            a=sector==k; H=normal.copy(); jw=jac[a]*wt[a,None]; H[np.ix_(i,i)]-=jw.T@jac[a]; g=np.zeros(n); g[i]-=jw.T@r[a]
            d.append(np.linalg.solve(H+eye,g))
    d=np.array(d); s=np.sqrt(((d-d.mean(0))**2).sum(0)*(len(d)-1)/len(d))
    return [s[i[_N_SHARED:_N_SHARED+3]] for i in at]
