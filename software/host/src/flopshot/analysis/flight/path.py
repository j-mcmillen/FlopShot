"""The least-squares fit of one path of the ball to the measured centres (issue #627).

Two models:

- ``Straight``: the ball leaves the rest position at the launch time and flies free. The start
  can be some millimetres from the ball at rest: the club pushes the ball before it is free.
- ``Free``: a free flight without a relation to the ball at rest, for the path after a bounce.

The two have the same extra unknowns: the position of the ball at rest, the vertical move of the
picture of camera B (the cameras can move a little after their calibration; the ball at rest and
each stereo pair show it), and the relative difference between the measured and the real size of
the ball images (the edge of a dim ball image is not at the edge of the ball).

The residuals are divided by their standard uncertainties, and large ones count less (Huber).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np

from flopshot.analysis.flight.optics import View
from flopshot.analysis.settings import AnalysisSettings

_ITERATIONS = 25
_HUBER = 2.0
#: The steps of the numerical derivatives: m, m/s, s, px, relative.
_D_POS, _D_VEL, _D_TIME, _D_PX, _D_PART = 1e-6, 1e-4, 1e-7, 1e-3, 1e-5


@dataclass(frozen=True, slots=True, eq=False)
class Seen:
    """One measured ball image: the point of the picture that the centre of the ball must have."""

    camera: str
    #: s after the time 0 of the fit. ``None``: the ball at rest.
    t: float | None
    xy: np.ndarray
    cov: np.ndarray
    #: The measured radius (px, the radius of ``View.radius``) and its uncertainty.
    r: float
    r_sigma: float


@dataclass(frozen=True, slots=True, eq=False)
class Prior:
    """What is known before the fit."""

    gravity: np.ndarray
    #: The rest position from the session calibration, for a ball that one camera sees (or
    #: ``None``), and its covariance.
    rest: np.ndarray | None = None
    rest_cov: np.ndarray | None = None
    #: A direction across the path (unit vector) and the standard uncertainty of the angle of the
    #: path from the target line in that direction (rad). ``None``: not used.
    across: np.ndarray | None = None
    along: np.ndarray | None = None
    across_sigma: float = 0.2


@dataclass(frozen=True, slots=True, eq=False)
class Path:
    """A path: ``start`` + ``v`` (t - ``t0``) + g (t - ``t0``)^2 / 2."""

    straight: bool
    t0: float
    start: np.ndarray
    v: np.ndarray
    rest: np.ndarray
    #: The move of the pictures of camera B (px, down).
    down_px: float
    #: The relative size difference of the ball images.
    grow: float
    gravity: np.ndarray
    #: The covariance of (start, v, t0, rest, down_px, grow): 12 x 12. ``None`` before the fit.
    cov: np.ndarray | None = None
    chi2: float = 0.0
    dof: int = 0

    def at(self, t: np.ndarray | float) -> np.ndarray:
        d = np.asarray(t, dtype=np.float64)[..., None] - self.t0
        return self.start + self.v * d + 0.5 * self.gravity * d * d

    def speed_at(self, t: float) -> np.ndarray:
        return self.v + self.gravity * (t - self.t0)

    def moved(self, t: float) -> Path:
        """The same path with another reference time (only a ``Free`` path)."""
        d = t - self.t0
        jac = np.eye(12)
        jac[:3, 3:6] = d * np.eye(3)
        cov = None if self.cov is None else jac @ self.cov @ jac.T
        return replace(self, t0=t, start=self.at(t), v=self.speed_at(t), cov=cov)


def shown(view: View, p_unit: np.ndarray, down_px: float, *, each: bool = False) -> np.ndarray:
    """The image points of ``p_unit``, with the move of the pictures of camera B. ``each``: with
    ``View.project_each``."""
    xy = view.project_each(p_unit) if each else view.project(p_unit)
    if view.camera == "b":
        xy = xy + np.array([0.0, down_px])
    return xy


# The unknowns: start offset or start (3), v (3), t0 (1), rest (3), down (1), grow (1).
_STEPS = np.array([_D_POS] * 3 + [_D_VEL] * 3 + [_D_TIME] + [_D_POS] * 3 + [_D_PX, _D_PART])


class _Problem:
    def __init__(
        self,
        views: dict[str, View],
        seen: Sequence[Seen],
        prior: Prior,
        straight: bool,
        settings: AnalysisSettings,
    ) -> None:
        self.prior, self.straight = prior, straight
        self.settings = settings
        self.groups = []
        n = 0
        fixed = []
        floor = settings.flight_centre_sigma_px**2 * np.eye(2)
        for cam, view in views.items():
            # The images of the moving ball, then those of the ball at rest.
            flying = [s for s in seen if s.camera == cam and s.t is not None]
            still = [s for s in seen if s.camera == cam and s.t is None]
            mine = flying + still
            if not mine:
                continue
            covs = np.array([s.cov for s in mine])
            self.groups.append(
                (
                    view,
                    len(flying),
                    np.array([s.t for s in flying], dtype=np.float64),
                    np.array([s.xy for s in mine]),
                    np.linalg.cholesky(np.linalg.inv(covs + floor)).transpose(0, 2, 1),
                    np.array([s.r for s in flying]),
                    np.array(
                        [math.hypot(s.r_sigma, settings.flight_radius_sigma_px) for s in flying]
                    ),
                )
            )
            fixed += [False] * len(flying) + [True] * len(still)
            n += len(mine)
        self.images = n
        self.have_rest = any(s.t is None for s in seen) or prior.rest is not None
        #: True for each row of the ball at rest: a full weight, because a path that does not
        #: begin at the ball at rest is not a launch.
        self.fixed = np.array(fixed)
        self.rest_root = None
        if prior.rest_cov is not None:
            self.rest_root = np.linalg.cholesky(np.linalg.inv(prior.rest_cov)).T

    def of_images(self, x: np.ndarray) -> np.ndarray:
        """The residuals of the images (K, n, 3: centre and radius) for K sets of the unknowns
        ``x`` (K, 12)."""
        images = np.empty((len(x), self.images, 3))
        g = self.prior.gravity
        start = x[:, :3] + x[:, 7:10] if self.straight else x[:, :3]
        first = 0
        for view, flying, t, xy, roots, r, r_sigma in self.groups:
            p = np.empty((len(x), len(xy), 3))
            d = (t[None, :] - x[:, 6:7])[..., None]
            p[:, :flying] = start[:, None, :] + x[:, None, 3:6] * d + 0.5 * g * d * d
            p[:, flying:] = x[:, None, 7:10]
            q = np.empty_like(p)
            for part in (slice(0, flying), slice(flying, None)):
                q[:, part] = view.to_cam(p[:, part])
            e = view.image(q) - xy
            if view.camera == "b":
                e[..., 1] += x[:, 10:11]
            out = images[:, first : first + len(xy)]
            first += len(xy)
            out[..., 0] = roots[:, 0, 0] * e[..., 0] + roots[:, 0, 1] * e[..., 1]
            out[..., 1] = roots[:, 1, 1] * e[..., 1]
            out[:, :flying, 2] = (view.radius(p[:, :flying]) * (1.0 + x[:, 11:12]) - r) / r_sigma
            # The light of some flashes makes the ball at rest larger: its size is another one.
            out[:, flying:, 2] = 0.0
        return np.nan_to_num(images, nan=1e3)

    def of_prior(self, x: np.ndarray) -> np.ndarray:
        """The residuals of the prior (K, m) for K sets of the unknowns ``x`` (K, 12)."""
        s, g = self.settings, self.prior.gravity
        pr = [
            x[:, 10:11] / s.flight_down_sigma_px,
            (x[:, 11:12] - s.flight_grow) / s.flight_grow_sigma,
        ]
        if self.straight:
            pr.append(x[:, :3] / s.flight_launch_sigma_m)
        elif self.have_rest:
            # A bounce changes the horizontal direction only a little: the flight after it goes
            # away from the ball at rest.
            v, up = x[:, 3:6], g / max(float(np.linalg.norm(g)), 1e-9)
            n = np.cross(v, up)
            n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
            off = ((x[:, :3] - x[:, 7:10]) * n).sum(axis=1, keepdims=True)
            pr.append(off / s.flight_bounce_side_m)
        if self.prior.rest is not None and self.rest_root is not None:
            pr.append((x[:, 7:10] - self.prior.rest) @ self.rest_root.T)
        if self.prior.across is not None and self.prior.along is not None:
            v = x[:, 3:6]
            ahead = np.abs(v @ self.prior.along) + 1e-6
            angle = np.arctan2(v @ self.prior.across, ahead)
            pr.append(angle[:, None] / self.prior.across_sigma)
        return np.concatenate(pr, axis=1)


def _weights(images: np.ndarray, fixed: np.ndarray) -> np.ndarray:
    """The Huber weights: one for the centre and one for the radius of each image."""
    c = np.hypot(images[:, 0], images[:, 1])
    s = np.abs(images[:, 2])
    w = np.ones_like(images)
    w[:, :2] = (_HUBER / np.maximum(c, _HUBER))[:, None]
    w[:, 2] = _HUBER / np.maximum(s, _HUBER)
    w[fixed] = 1.0
    return w


def _cost(images: np.ndarray, prior: np.ndarray, fixed: np.ndarray) -> float:
    total = float(prior @ prior) + float((images[fixed] ** 2).sum())
    images = images[~fixed]
    for e in (np.hypot(images[:, 0], images[:, 1]), np.abs(images[:, 2])):
        total += float(np.where(e <= _HUBER, e * e, _HUBER * (2.0 * e - _HUBER)).sum())
    return total


def solve(
    views: dict[str, View],
    seen: Sequence[Seen],
    first: Path,
    prior: Prior,
    settings: AnalysisSettings,
) -> Path | None:
    """The path that agrees best with ``seen``, from the start ``first``. ``None``: not defined."""
    problem = _Problem(views, seen, prior, first.straight, settings)
    free = np.ones(12, dtype=bool)
    start = first.start - first.rest if first.straight else first.start
    if not first.straight:
        free[6] = False  # the reference time of a free path is a constant
    have_rest = problem.have_rest
    if not have_rest:
        if first.straight:
            return None
        free[7:10] = False
    x = np.concatenate([start, first.v, [first.t0], first.rest, [first.down_px, first.grow]])
    index = np.nonzero(free)[0]
    turns = np.diag(_STEPS)[index]
    # The residuals at ``x``, and with one of the unknowns changed for the derivatives.
    made = problem.of_images(np.concatenate([x[None], x + turns]))
    images, ims = made[0], made[1:]
    (pr,) = problem.of_prior(x[None])
    cost = _cost(images, pr, problem.fixed)
    lam = 1e-3
    normal = np.eye(len(index))
    for _ in range(_ITERATIONS):
        w = np.sqrt(_weights(images, problem.fixed))
        base = np.concatenate([(w * images).ravel(), pr])
        if not len(ims):
            ims = problem.of_images(x + turns)
        ps = problem.of_prior(x + turns)
        rows = np.concatenate([(w * ims).reshape(len(index), -1), ps], axis=1)
        jac = ((rows - base) / _STEPS[index, None]).T
        normal = jac.T @ jac
        grad = jac.T @ base
        done = False
        for attempt in range(8):
            try:
                step = np.linalg.solve(normal + lam * np.diag(np.diag(normal) + 1e-12), -grad)
            except np.linalg.LinAlgError:
                return None
            y = x.copy()
            y[index] += step
            # Almost always the first step is good: then the derivatives there are the next work,
            # and one call for the two needs less time than two calls.
            sets = np.concatenate([y[None], y + turns]) if attempt == 0 else y[None]
            made = problem.of_images(sets)
            im, ims = made[0], made[1:]
            (p,) = problem.of_prior(y[None])
            new = _cost(im, p, problem.fixed)
            if new <= cost:
                done = cost - new < 1e-6 * (1.0 + cost)
                x, images, pr, cost = y, im, p, new
                lam = max(lam * 0.1, 1e-9)
                break
            lam *= 10.0
        else:
            done = True
        if done:
            break
    d = np.sqrt(np.maximum(np.diag(normal), 1e-300))
    scaled = normal / np.outer(d, d)
    if not np.all(np.isfinite(scaled)) or np.linalg.cond(scaled) > 1e13:
        return None
    cov = np.zeros((12, 12))
    cov[np.ix_(index, index)] = np.linalg.inv(scaled) / np.outer(d, d)
    # The unknowns of the model: images (2 for each centre), without those of the prior.
    centres = int(images.shape[0])
    dof = max(2 * centres - (9 if have_rest else 6) - (1 if first.straight else 0) - 1, 1)
    w = _weights(images, problem.fixed)
    chi2 = float((w[:, :2] * images[:, :2] ** 2).sum())
    if first.straight:
        # From the offset to the start position: start = offset + rest.
        jac = np.eye(12)
        jac[:3, 7:10] = np.eye(3)
        cov = jac @ cov @ jac.T
        begin = x[:3] + x[7:10]
    else:
        begin = x[:3]
    return Path(
        first.straight,
        float(x[6]),
        begin,
        x[3:6].copy(),
        x[7:10].copy(),
        float(x[10]),
        float(x[11]),
        prior.gravity,
        cov,
        chi2,
        dof,
    )
