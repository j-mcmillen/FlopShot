"""The common least-squares solution of the camera calibration (issue #679;
software/docs/calibration.md section 2, steps 4 and 5).

One calculation has all the unknown values at the same time: the lens of each camera, the
position of camera B, the pose of the board in each picture, and the shape of the board. The
calculation before issue #679 found the two lenses first, each from its own pictures, and then
the position of camera B with fixed lenses. An error of a lens was then an error of the position
of camera B. In the common solution the pairs also measure the lenses.

**The wrong corners.** A glare, a finger or a fault of the print moves single corners by some
pixels; the other corners of the picture are correct. Thus each corner has a robust (Cauchy)
weight ``1 / (1 + (e / c)^2)`` (``e``: its error, ``c`` = ``ROBUST_PX``): a wrong corner has
almost no effect, and the picture stays in the calculation.

**The shape of the board** (``BoardShape``): a height ``c1 u^2 + c2 v^2 + c3 u v`` (a smooth bend)
and, for the shape ``"corners"``, the offset of each corner in the plane of the board. The
offsets have a prior of ``OFFSET_PRIOR`` times the square side, and they contain no movement, no
turn and no common scale: the poses give the first two, and the scale comes only from the board
numbers. A corner with a fault of the print does not count for this rule (``anchor``), else one
fault of 1 mm changes the scale by approximately 0.05 %.

The method: Levenberg-Marquardt with the derivatives of the OpenCV lens model, and the poses
removed from the linear system (Schur complement). No random numbers.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

import cv2
import numpy as np

from flopshot.calibration.board import BoardSpec
from flopshot.rotation import skew

#: The distance ``c`` (px) of the robust weight: an error of this size has half of the weight. The
#: detection error is 0.1 px to 0.15 px in x and in y: a correct corner keeps its weight.
ROBUST_PX = 0.4
#: The detection error (px, in x and in y) that gives the weight of the prior against the corners.
DETECTION_PX = 0.15
#: The prior of the offset of a corner in the plane of the board, as a part of the square side:
#: 0.1 mm for a square of 24 mm (the usual error of a 3D print).
OFFSET_PRIOR = 0.1 / 24.0
#: A corner with an offset of more than this part of the square side has a fault of the print
#: (0.3 mm for a square of 24 mm): it does not count for the scale.
ANCHOR_LIMIT = 0.3 / 24.0
#: The values of a lens in the calculation: fx, fy, cx, cy, k1, k2, p1, p2, k3.
LENS_VALUES = 9


def shape_basis(spec: BoardSpec) -> np.ndarray:
    """The functions of the bend at each corner, shape (N, 3): ``u^2``, ``v^2``, ``u v`` (``u``,
    ``v`` from -1 to 1 over the squares). A constant and the linear terms are not in it: a pose of
    the board gives them."""
    pts = spec.corner_points_m()
    w, h = spec.size_m
    u = (pts[:, 0] - w / 2.0) / (w / 2.0)
    v = (pts[:, 1] - h / 2.0) / (h / 2.0)
    return np.stack([u * u, v * v, u * v], axis=1)


def _plane_basis(spec: BoardSpec, anchor: np.ndarray) -> np.ndarray:
    """The possible offsets (x, y) of the corners, shape (N, 2, M): an orthonormal basis of all
    the offsets without a movement, a turn and a common scale of the corners ``anchor``."""
    pts = spec.corner_points_m()[:, :2]
    c = pts - pts[anchor].mean(axis=0)
    n = pts.shape[0]
    modes = np.zeros((n, 2, 4))
    modes[:, 0, 0] = modes[:, 1, 1] = 1.0
    modes[:, :, 2] = np.column_stack([-c[:, 1], c[:, 0]]) / spec.square_m
    modes[:, :, 3] = c / spec.square_m
    modes[~anchor] = 0.0
    q, _ = np.linalg.qr(modes.reshape(2 * n, 4), mode="complete")
    return q[:, 4:].reshape(n, 2, 2 * n - 4)


@dataclass(frozen=True, slots=True, eq=False)
class BoardShape:
    """The shape of the board: ``bend`` (the 3 coefficients, m) and ``offsets`` (x and y of each
    corner, m). ``anchor``: the corners that give the scale (module text)."""

    bend: np.ndarray
    offsets: np.ndarray
    anchor: np.ndarray

    @classmethod
    def flat(cls, spec: BoardSpec) -> BoardShape:
        n = spec.corners_count
        return cls(np.zeros(3), np.zeros((n, 2)), np.ones(n, dtype=bool))

    def points(self, spec: BoardSpec) -> np.ndarray:
        """The corners of the board with this shape (m), shape (N, 3)."""
        pts = spec.corner_points_m().copy()
        pts[:, :2] += self.offsets
        pts[:, 2] = shape_basis(spec) @ self.bend
        return pts


@dataclass(frozen=True, slots=True, eq=False)
class View:
    """The corners of one picture of one camera, and the first pose of the board in it."""

    name: str
    camera: str
    ids: np.ndarray
    px: np.ndarray
    rvec: np.ndarray
    tvec: np.ndarray


@dataclass(frozen=True, slots=True, eq=False)
class Solution:
    """The result. ``lenses``: the 9 values of each camera; ``sigma``: their standard deviations.
    ``r_ba``, ``t_ba``: ``p_cam_b = r_ba @ p_cam_a + t_ba``, or None without pairs. ``poses``: the
    pose ``(R, t)`` of the board in the frame of its camera, for each view. ``errors``: the
    reprojection errors (x, y) of each view (px)."""

    lenses: dict[str, np.ndarray]
    sigma: dict[str, np.ndarray]
    r_ba: np.ndarray | None
    t_ba: np.ndarray | None
    shape: BoardShape
    bend_cov: np.ndarray
    poses: list[tuple[np.ndarray, np.ndarray]]
    errors: list[np.ndarray]


def _rotation(w: np.ndarray) -> np.ndarray:
    return cv2.Rodrigues(np.asarray(w, dtype=np.float64).reshape(3, 1))[0]


def project(lens: np.ndarray, p: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The image points of ``p`` (camera frame, (N, 3)) with the OpenCV lens model of 5
    coefficients, and the derivatives for the 9 lens values (N, 2, 9) and for ``p`` (N, 2, 3)."""
    fx, fy, cx, cy, k1, k2, p1, p2, k3 = lens
    z = p[:, 2]
    x, y = p[:, 0] / z, p[:, 1] / z
    xx, yy, xy = x * x, y * y, x * y
    r2 = xx + yy
    radial = 1.0 + r2 * (k1 + r2 * (k2 + r2 * k3))
    slope = 2.0 * (k1 + r2 * (2.0 * k2 + 3.0 * k3 * r2))  # d radial / d r2, times 2
    xd = x * radial + 2.0 * p1 * xy + p2 * (r2 + 2.0 * xx)
    yd = y * radial + p1 * (r2 + 2.0 * yy) + 2.0 * p2 * xy
    px = np.column_stack([fx * xd + cx, fy * yd + cy])
    d_lens = np.zeros((p.shape[0], 2, LENS_VALUES))
    d_lens[:, 0, 0], d_lens[:, 1, 1] = xd, yd
    d_lens[:, 0, 2] = d_lens[:, 1, 3] = 1.0
    terms = (
        (x * r2, y * r2),
        (x * r2 * r2, y * r2 * r2),
        (2.0 * xy, r2 + 2.0 * yy),
        (r2 + 2.0 * xx, 2.0 * xy),
        (x * r2**3, y * r2**3),
    )
    for j, (tx, ty) in enumerate(terms):
        d_lens[:, 0, 4 + j], d_lens[:, 1, 4 + j] = fx * tx, fy * ty
    cross = xy * slope + 2.0 * p1 * x + 2.0 * p2 * y
    d_x = np.column_stack([fx * (radial + xx * slope + 2.0 * p1 * y + 6.0 * p2 * x), fy * cross])
    d_y = np.column_stack([fx * cross, fy * (radial + yy * slope + 6.0 * p1 * y + 2.0 * p2 * x)])
    d_p = np.stack([d_x, d_y, -(d_x * x[:, None] + d_y * y[:, None])], axis=2) / z[:, None, None]
    return px, d_lens, d_p


@dataclass(slots=True, eq=False)
class _State:
    lenses: dict[str, np.ndarray]
    r_ba: np.ndarray
    t_ba: np.ndarray
    rot: np.ndarray  # (bodies, 3, 3)
    pos: np.ndarray  # (bodies, 3)
    bend: np.ndarray
    plane: np.ndarray  # the coefficients of the basis of the offsets


class _Problem:
    """The equations. The common unknowns: 9 values for each of camera A and B, 6 of the position
    of camera B, 3 of the bend, and the coefficients of the offsets. The unknowns of a body (one
    position of the board): its turn and its movement."""

    def __init__(
        self,
        spec: BoardSpec,
        views: Sequence[View],
        *,
        joined: bool,
        fixed_k3: bool,
        shape_model: str,
        anchor: np.ndarray,
    ) -> None:
        self.spec, self.views, self.joined = spec, list(views), joined
        self.board = spec.corner_points_m()
        self.bend_basis = shape_basis(spec)
        self.offsets = shape_model == "corners"
        n = spec.corners_count
        self.plane_basis = _plane_basis(spec, anchor) if self.offsets else np.zeros((n, 2, 0))
        #: The weight of the squares of the offsets (px^2 / m^2).
        self.prior = (DETECTION_PX / (OFFSET_PRIOR * spec.square_m)) ** 2
        keys = [v.name if joined else (v.name, v.camera) for v in self.views]
        self.body_of = {k: i for i, k in enumerate(dict.fromkeys(keys))}
        self.view_body = np.array([self.body_of[k] for k in keys])
        self.cams: dict[str, dict[str, np.ndarray]] = {}
        for cam in ("a", "b"):
            idx = [i for i, v in enumerate(self.views) if v.camera == cam]
            if not idx:
                continue
            counts = [self.views[i].ids.size for i in idx]
            self.cams[cam] = {
                "ids": np.concatenate([self.views[i].ids for i in idx]),
                "px": np.concatenate([self.views[i].px for i in idx]),
                "body": np.repeat(self.view_body[idx], counts),
                # The views one after the other: the first corner and the body of each.
                "first": np.concatenate([[0], np.cumsum(counts)[:-1]]).astype(np.int64),
                "bodies": self.view_body[idx],
            }
        self.size = 24 + 3 + self.plane_basis.shape[2]
        free = np.ones(self.size, dtype=bool)
        for k, cam in enumerate(("a", "b")):
            if cam not in self.cams:
                free[9 * k : 9 * k + 9] = False
            elif fixed_k3:
                free[9 * k + 8] = False
        if not joined:
            free[18:24] = False
        if shape_model == "flat":
            free[24:27] = False
        self.free = np.nonzero(free)[0]

    def points(self, s: _State) -> np.ndarray:
        pts = self.board.copy()
        if self.offsets:
            pts[:, :2] += self.plane_basis @ s.plane
        pts[:, 2] = self.bend_basis @ s.bend
        return pts

    def _camera_points(self, s: _State, cam: str, pts: np.ndarray):
        c = self.cams[cam]
        turned = np.einsum("nij,nj->ni", s.rot[c["body"]], pts[c["ids"]])
        p = turned + s.pos[c["body"]]
        moved = cam == "b" and self.joined
        return turned, p, (p @ s.r_ba.T + s.t_ba if moved else p), moved

    def cost(self, s: _State) -> float:
        pts = self.points(s)
        total = float(s.plane @ s.plane) * self.prior
        for cam, c in self.cams.items():
            p = self._camera_points(s, cam, pts)[2]
            if not np.all(p[:, 2] > 1e-3):  # a board behind the camera: not a solution
                return math.inf
            e = project(s.lenses[cam], p)[0] - c["px"]
            total += ROBUST_PX**2 * float(np.log1p((e * e).sum(axis=1) / ROBUST_PX**2).sum())
        return total

    def equations(self, s: _State):
        """The normal equations: common part, poses (bodies, 6, 6), mixed (common, bodies, 6),
        and the two gradients; then the sum of the weighted squares and of the weights."""
        n_corners, bodies = self.board.shape[0], len(self.body_of)
        pts = self.points(s)
        common = np.zeros((24, 24))
        corner = np.zeros((n_corners, 3, 3))
        common_corner = np.zeros((24, n_corners, 3))
        pose = np.zeros((bodies, 6, 6))
        common_pose = np.zeros((24, bodies, 6))
        corner_pose = np.zeros((n_corners, 3, bodies, 6))
        g_common, g_corner, g_pose = np.zeros(24), np.zeros((n_corners, 3)), np.zeros((bodies, 6))
        squares = weights = 0.0
        for cam, c in self.cams.items():
            ids, body = c["ids"], c["body"]
            turned, p, p_cam, moved = self._camera_points(s, cam, pts)
            px, d_lens, d_p = project(s.lenses[cam], p_cam)
            e = px - c["px"]
            w = 1.0 / (1.0 + (e * e).sum(axis=1) / ROBUST_PX**2)
            squares += float((w * (e * e).sum(axis=1)).sum())
            weights += float(w.sum())
            root = np.sqrt(w)[:, None, None]
            jc = np.zeros((ids.size, 2, 24))
            k = 0 if cam == "a" else 9
            jc[:, :, k : k + 9] = d_lens
            d_unit = d_p
            if moved:
                jc[:, :, 18:21] = np.cross((p @ s.r_ba.T)[:, None, :], d_p)
                jc[:, :, 21:24] = d_p
                d_unit = d_p @ s.r_ba
            jp = np.concatenate([np.cross(turned[:, None, :], d_unit), d_unit], axis=2) * root
            jk = np.einsum("nij,njk->nik", d_unit, s.rot[body]) * root
            jc *= root
            e = e * root[:, :, 0]
            flat = jc.reshape(-1, 24)
            common += flat.T @ flat
            g_common += flat.T @ e.ravel()
            jct, jpt, jkt = (j.transpose(0, 2, 1) for j in (jc, jp, jk))
            err = e[:, :, None]
            # A body is one time in the views of a camera, and a corner one time in a view.
            first, of = c["first"], c["bodies"]
            pose[of] += np.add.reduceat(jpt @ jp, first)
            g_pose[of] += np.add.reduceat((jpt @ err)[:, :, 0], first)
            common_pose[:, of] += np.add.reduceat(jct @ jp, first).transpose(1, 0, 2)
            corner_pose[ids, :, body] += jkt @ jp
            # The sum over the views for each corner: x, y, z against the corner, the common
            # unknowns and the error.
            each = np.zeros((n_corners, bodies, 3, 28))
            each[ids, body] = np.concatenate([jkt @ jk, jkt @ jc, jkt @ err], axis=2)
            total = each.sum(axis=1)
            corner += total[:, :, :3]
            common_corner += total[:, :, 3:27].transpose(2, 0, 1)
            g_corner += total[:, :, 27]
        # From the corners (x, y, z of each) to the shape coefficients.
        m = self.plane_basis.shape[2]
        basis = np.zeros((n_corners, 3, 3 + m))
        basis[:, 2, :3] = self.bend_basis
        basis[:, :2, 3:] = self.plane_basis
        flat_basis = basis.reshape(3 * n_corners, 3 + m)
        big = np.zeros((self.size, self.size))
        big[:24, :24] = common
        big[:24, 24:] = common_corner.reshape(24, -1) @ flat_basis
        big[24:, :24] = big[:24, 24:].T
        big[24:, 24:] = flat_basis.T @ np.einsum("nij,njk->nik", corner, basis).reshape(-1, 3 + m)
        prior = np.arange(27, self.size)
        big[prior, prior] += self.prior
        grad = np.concatenate([g_common, flat_basis.T @ g_corner.ravel()])
        grad[27:] += s.plane * self.prior
        mixed = np.concatenate(
            [
                common_pose.reshape(24, -1),
                flat_basis.T @ corner_pose.reshape(3 * n_corners, -1),
            ]
        )
        f = self.free
        return big[np.ix_(f, f)], pose, mixed[f], grad[f], g_pose, squares, weights

    def move(self, s: _State, d_common: np.ndarray, d_pose: np.ndarray) -> _State:
        d = np.zeros(self.size)
        d[self.free] = d_common
        turn = np.stack([_rotation(w) for w in d_pose[:, :3]])
        return _State(
            {c: v + d[9 * k : 9 * k + 9] for k, c in enumerate("ab") for v in [s.lenses[c]]},
            _rotation(d[18:21]) @ s.r_ba,
            s.t_ba + d[21:24],
            turn @ s.rot,
            s.pos + d_pose[:, 3:],
            s.bend + d[24:27],
            s.plane + d[27:],
        )


def _reduced(big, pose, mixed, grad, g_pose, damping):
    """The linear system without the poses: matrix, right side, and the values for the poses."""
    k = np.arange(6)
    a = pose.copy()
    a[:, k, k] *= 1.0 + damping
    inverse = np.linalg.inv(a)
    n = big.shape[0]
    half = np.einsum("gbi,bij->gbj", mixed.reshape(n, -1, 6), inverse).reshape(n, -1)
    matrix = big - half @ mixed.T
    matrix[np.arange(n), np.arange(n)] += damping * np.diag(big)
    return matrix, grad - half @ g_pose.ravel(), inverse


def _minimise(
    problem: _Problem, s: _State, tolerance: float, iterations: int = 60
) -> tuple[_State, tuple]:
    cost = problem.cost(s)
    if not math.isfinite(cost):
        raise np.linalg.LinAlgError("the board is behind a camera in the first values")
    damping = 1e-5
    eq = problem.equations(s)
    for _ in range(iterations):
        big, pose, mixed, grad, g_pose, _sq, _w = eq
        scale = np.sqrt(np.diag(big))
        scale[scale == 0] = 1.0
        better = None
        while damping < 1e8:
            matrix, right, inverse = _reduced(big, pose, mixed, grad, g_pose, damping)
            step = -np.linalg.solve(matrix / np.outer(scale, scale), right / scale) / scale
            back = g_pose + (mixed.T @ step).reshape(-1, 6)
            trial = problem.move(s, step, -np.einsum("bij,bj->bi", inverse, back))
            new = problem.cost(trial)
            if new <= cost:
                better = trial
                break
            damping *= 10.0
        if better is None:
            break
        gain, cost, s = cost - new, new, better
        damping = max(damping / 10.0, 1e-12)
        eq = problem.equations(s)
        if gain <= tolerance * cost:
            break
    return s, eq


def _first_position(views: Sequence[View]) -> tuple[np.ndarray, np.ndarray]:
    """The first value of ``p_cam_b = R p_cam_a + t``: the median over the pairs."""
    by_name: dict[str, dict[str, View]] = {}
    for v in views:
        by_name.setdefault(v.name, {})[v.camera] = v
    turns, moves = [], []
    for pair in by_name.values():
        if len(pair) == 2:
            r_a, r_b = _rotation(pair["a"].rvec), _rotation(pair["b"].rvec)
            r = r_b @ r_a.T
            turns.append(r)
            moves.append(pair["b"].tvec - r @ pair["a"].tvec)
    # The rotation nearest to the element-wise median of the matrices.
    u, _, vt = np.linalg.svd(np.median(np.array(turns), axis=0))
    r = u @ np.diag([1.0, 1.0, np.linalg.det(u @ vt)]) @ vt
    return r, np.median(np.array(moves), axis=0)


def solve_bundle(
    spec: BoardSpec,
    views: Sequence[View],
    lenses: Mapping[str, np.ndarray],
    *,
    joined: bool,
    fixed_k3: bool = False,
    shape_model: str = "corners",
    start: Solution | None = None,
    tolerance: float = 1e-10,
) -> Solution:
    """The common solution (module text) of ``views`` from the first lenses ``lenses``.

    ``joined``: the pictures of the same name in camera A and B are pairs, and the position of
    camera B is an unknown. Else each camera has its own poses (the shape of the board stays
    common). ``start``: a solution with more pictures, for a faster calculation (the jackknife): its
    values are the first values, and its ``anchor`` is used. Raises ``numpy.linalg.LinAlgError``
    if the pictures do not give a solution.
    """
    shape = BoardShape.flat(spec) if start is None else start.shape
    if start is not None:
        lenses = start.lenses
    r_ba, t_ba = np.eye(3), np.zeros(3)
    if joined:
        if start is not None and start.r_ba is not None and start.t_ba is not None:
            r_ba, t_ba = start.r_ba, start.t_ba
        else:
            r_ba, t_ba = _first_position(views)

    def problem_with(anchor: np.ndarray) -> _Problem:
        return _Problem(
            spec,
            views,
            joined=joined,
            fixed_k3=fixed_k3,
            shape_model=shape_model,
            anchor=anchor,
        )

    problem = problem_with(shape.anchor)
    bodies = len(problem.body_of)
    rot, pos = np.zeros((bodies, 3, 3)), np.zeros((bodies, 3))
    filled = np.zeros(bodies, dtype=bool)
    for v, b in sorted(zip(views, problem.view_body, strict=True), key=lambda x: x[0].camera):
        if filled[b]:
            continue
        r, t = _rotation(v.rvec), np.asarray(v.tvec, dtype=np.float64)
        if joined and v.camera == "b":
            r, t = r_ba.T @ r, r_ba.T @ (t - t_ba)
        rot[b], pos[b], filled[b] = r, t, True
    state = _State(
        {c: np.asarray(lenses.get(c, np.zeros(9)), dtype=np.float64).copy() for c in "ab"},
        r_ba,
        t_ba,
        rot,
        pos,
        shape.bend.copy(),
        np.einsum("nij,ni->j", problem.plane_basis, shape.offsets),
    )
    first = 1e-5 if start is None and shape_model == "corners" else tolerance
    state, eq = _minimise(problem, state, first)
    if start is None and shape_model == "corners":
        # Again without the corners that have a fault of the print in the rule of the scale.
        size = np.linalg.norm(problem.plane_basis @ state.plane, axis=1)
        good = size <= ANCHOR_LIMIT * spec.square_m
        if 2 * np.count_nonzero(good) > good.size and not good.all():
            shape = replace(shape, anchor=good)
            old = problem.plane_basis @ state.plane
            problem = problem_with(good)
            state.plane = np.einsum("nij,ni->j", problem.plane_basis, old)
        state, eq = _minimise(problem, state, tolerance)

    matrix = _reduced(*eq[:5], 0.0)[0]
    scale = np.sqrt(np.diag(eq[0]))
    scale[scale == 0] = 1.0
    try:
        inverse = np.linalg.inv(matrix / np.outer(scale, scale)) / np.outer(scale, scale)
    except np.linalg.LinAlgError:
        inverse = np.full_like(matrix, math.nan)
    unknowns = problem.free.size - problem.plane_basis.shape[2] + 6 * bodies
    variance = eq[5] / max(1.0, 2.0 * eq[6] - unknowns)
    full = np.zeros((problem.size, problem.size))
    full[np.ix_(problem.free, problem.free)] = inverse * variance
    deviation = np.sqrt(np.maximum(np.diag(full), 0.0))

    pts = problem.points(state)
    poses, errors = [], []
    for v, b in zip(views, problem.view_body, strict=True):
        r, t = state.rot[b], state.pos[b]
        if joined and v.camera == "b":
            r, t = state.r_ba @ r, state.r_ba @ t + state.t_ba
        poses.append((r, t))
        errors.append(project(state.lenses[v.camera], pts[v.ids] @ r.T + t)[0] - v.px)
    return Solution(
        {c: state.lenses[c] for c in problem.cams},
        {c: deviation[9 * "ab".index(c) :][:9] for c in problem.cams},
        state.r_ba if joined else None,
        state.t_ba if joined else None,
        BoardShape(state.bend, problem.plane_basis @ state.plane, shape.anchor),
        full[24:27, 24:27],
        poses,
        errors,
    )


def epipolar_matrix(r_ba: np.ndarray, t_ba: np.ndarray) -> np.ndarray:
    """``E`` with ``b^T E a = 0`` for the normalised points of a corner in camera A and B."""
    return skew(t_ba) @ r_ba
