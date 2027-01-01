"""The centres of ball images near the places that a path predicts (issue #627).

``measure`` reads the picture along ``OUTLINE_POINTS`` lines from the inside to the outside of the
predicted outline. On each line it keeps the places where the grey level decreases most (up to
``_EDGES`` places, not only one): the edge of the ball is one of them, and the others are the club,
another ball image or the background. The outline can move (two unknowns) and grow (one unknown
with a limit). A start grid of moves finds the move that puts the largest number of lines on an
edge, then a robust least-squares fit gives the centre.

Thus a ball image that the club covers in part, or that overlaps another one, still gives a
centre: the lines that see the ball are sufficient. The covariance tells the direction that the
visible arc does not fix.

``measure`` gets all the ball images of one round of the fit: the same operations for all of them
at the same time need much less time than one image after the other (issue #418). The images do not
change each other.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from flopshot.analysis.flight.optics import OUTLINE_POINTS, View
from flopshot.analysis.flight.shade import edge_offsets
from flopshot.analysis.settings import AnalysisSettings

#: The largest number of edges on one line.
_EDGES = 4
#: The distance between two samples on a line (px).
_STEP = 0.5
#: The blur of the picture before the samples (px): the noise and the grain of the JPEG blocks.
_BLUR = 1.2
#: The size of the error of an edge that counts half in the robust fit (px).
_SCALE_PX = 0.8
_ITERATIONS = 8
#: The step of the start grid (px).
_GRID_PX = 2.0
#: The distance of a line without an edge (px).
_NO_EDGE = 1e6
#: The largest number of starts of the fit of one ball image.
_STARTS = 3


@dataclass(frozen=True, slots=True, eq=False)
class Look:
    """One ball image to measure: near the image of a ball at ``p_unit``."""

    #: ``blurred`` of the picture.
    soft: np.ndarray
    view: View
    p_unit: np.ndarray
    #: The move of the full picture (camera B, ``path.shown``).
    down_px: float = 0.0
    #: The expected difference of the radius from the predicted one, and how certain it is.
    grow_px: float = 0.0
    grow_sigma_px: float = 1.5


@dataclass(frozen=True, slots=True, eq=False)
class Centre:
    """The measured centre of one ball image."""

    #: The measured move of the outline from the predicted place (px).
    move: np.ndarray
    #: The covariance of the move (px^2), without a minimum.
    cov: np.ndarray
    #: The measured radius less the predicted radius (px), and its standard uncertainty.
    grow: float
    grow_sigma: float
    #: The part of the lines whose edge is on the measured outline (0 to 1), and of these lines
    #: the RMS distance of the edge (px).
    seen: float
    rms: float


def blurred(image: np.ndarray) -> np.ndarray:
    """The picture for ``measure``."""
    return cv2.GaussianBlur(image.astype(np.float32), (0, 0), _BLUR)


@lru_cache(maxsize=16)
def _start_grid(reach_px: float) -> tuple[np.ndarray, np.ndarray, list[list[bool]]]:
    """The moves of the start grid (n, 2), what each of them costs (n,), and for each pair of them
    if they are beside each other. Do not change the arrays."""
    steps = np.arange(0.0, reach_px + 1e-9, _GRID_PX)
    steps = np.concatenate([-steps[:0:-1], steps])
    gx, gy = np.meshgrid(steps, steps)
    keep = np.hypot(gx, gy) <= reach_px + 1e-9
    moves = np.stack([gx[keep], gy[keep]], axis=1)
    cost = 2.0 * (np.hypot(moves[:, 0], moves[:, 1]) / max(reach_px, 1.0)) ** 2
    between = moves[:, None, :] - moves[None, :, :]
    beside = np.hypot(between[..., 0], between[..., 1]) <= 2.1 * _GRID_PX
    return moves, cost, beside.tolist()


def _ranges(half: np.ndarray, more: float) -> tuple[np.ndarray, np.ndarray]:
    """``np.arange(-half, half + more, _STEP)`` for each of ``half`` (n,), in one array (n, most):
    the shorter ones repeat their last value. And their lengths (n,)."""
    rows = [np.arange(-h, h + more, _STEP) for h in half.tolist()]
    size = np.array([len(r) for r in rows])
    out = np.empty((len(rows), int(size.max())))
    for to, row in zip(out, rows, strict=True):
        to[: len(row)] = row
        to[len(row) :] = row[-1]
    return out, size


def _edges(
    softs: Sequence[np.ndarray],
    expected: np.ndarray,
    normals: np.ndarray,
    reach: np.ndarray,
    noise: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The edges of each line of each ball image: their distance from the expected place (px, NaN:
    no edge) and their strength (grey levels for each px), both (images, lines, ``_EDGES``), and
    the lines that are fully in the picture (images, lines)."""
    offsets, size = _ranges(reach + 2.0 * _STEP, 1e-9)
    x = expected[..., 0, None] + offsets[:, None, :] * normals[..., 0, None]
    y = expected[..., 1, None] + offsets[:, None, :] * normals[..., 1, None]
    w = np.array([s.shape[1] - 2.0 for s in softs])[:, None, None]
    h = np.array([s.shape[0] - 2.0 for s in softs])[:, None, None]
    inside = np.all((x >= 1.0) & (x <= w) & (y >= 1.0) & (y <= h), axis=2)
    x, y = x.astype(np.float32), y.astype(np.float32)
    lines = np.empty(x.shape)
    for to, soft, mx, my, n in zip(lines, softs, x, y, size.tolist(), strict=True):
        # Without the repeated places: the last bits of a sample depend on the size of the map.
        to[:, :n] = cv2.remap(
            soft, mx[:, :n], my[:, :n], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        )
        to[:, n:] = 0.0
    fall = (lines[..., :-2] - lines[..., 2:]) / (2.0 * _STEP)  # positive: darker to the outside
    mid = fall[..., 1:-1]
    top = (mid >= fall[..., :-2]) & (mid > fall[..., 2:]) & (mid > noise) & inside[..., None]
    top &= np.arange(mid.shape[2]) < (size - 4)[:, None, None]
    strength = np.where(top, mid, 0.0)
    order = np.argsort(-strength, axis=2, kind="stable")[..., :_EDGES]
    images, rows = np.ogrid[: len(softs), : expected.shape[1]]
    images, rows = images[..., None], rows[..., None]
    best = strength[images, rows, order]
    left, right = fall[images, rows, order], fall[images, rows, order + 2]
    bend = left - 2.0 * best + right
    with np.errstate(divide="ignore", invalid="ignore"):
        part = np.where(bend < -1e-9, 0.5 * (left - right) / bend, 0.0)
    place = offsets[images[..., 0], order.reshape(len(softs), -1) + 2].reshape(order.shape)
    place = place + _STEP * np.clip(part, -0.5, 0.5)
    return np.where(best > 0.0, place, np.nan), best, inside


def _usual(strength: np.ndarray, found: np.ndarray) -> np.ndarray:
    """The median of the strengths that were found, for each row. Each row has one or more."""
    ordered = np.sort(np.where(found, strength, np.inf), axis=1)
    n = np.count_nonzero(found, axis=1)
    rows = np.arange(len(n))
    return 0.5 * (ordered[rows, (n - 1) // 2] + ordered[rows, n // 2])


def measure(
    looks: Sequence[Look], settings: AnalysisSettings, *, reach_px: float
) -> list[Centre | None]:
    """The centre of each ball image, or ``None``. ``reach_px``: the largest move."""
    out: list[Centre | None] = [None] * len(looks)
    if not looks:
        return out
    n = len(looks)
    visible = np.zeros(n, dtype=bool)
    expected = np.empty((n, OUTLINE_POINTS, 2))
    normals = np.empty((n, OUTLINE_POINTS, 2))
    for view in {id(x.view): x.view for x in looks}.values():
        mine = np.array([i for i, x in enumerate(looks) if x.view is view])
        p = np.array([looks[i].p_unit for i in mine], dtype=np.float64)
        down = np.zeros((len(mine), 2))
        down[:, 1] = [looks[i].down_px for i in mine]
        edge, ratio = view.lit_outline(p)
        edge = edge + down[:, None, :]
        centre = view.project_each(p) + down
        # Before ``edge_offsets``, which cannot use NaN: a ball image without a place has no
        # measurement, and the other ones of the round are measured.
        fine = np.all(np.isfinite(edge), axis=(1, 2)) & np.all(np.isfinite(centre), axis=1)
        mine, p, edge, centre = mine[fine], p[fine], edge[fine], centre[fine]
        visible[mine] = True
        normal = edge - centre[:, None, :]
        normal /= np.linalg.norm(normal, axis=2, keepdims=True)
        normals[mine], expected[mine] = normal, edge
        if ratio is not None:
            # The steepest decrease of the light is not at the outline (``shade``): on each line,
            # the distance of an edge counts from the place where the edge of this ball is.
            offset = edge_offsets(ratio[fine], view.radius(p)[:, None])
            expected[mine] = edge + offset[..., None] * normal
    # ``index``: the number in ``looks`` of each ball image that remains.
    index = np.nonzero(visible)[0]
    if not len(index):
        return out
    normals = normals[index]
    grow = np.array([looks[i].grow_px for i in index], dtype=np.float64)
    sigma = np.array([looks[i].grow_sigma_px for i in index], dtype=np.float64)
    limit = 2.5 * sigma
    place, strength, inside = _edges(
        [looks[i].soft for i in index],
        expected[index],
        normals,
        reach_px + np.abs(grow) + limit,
        settings.flight_edge_min_dn,
    )
    least = settings.flight_lines_min
    found = np.isfinite(place)
    ok = np.count_nonzero(found[..., 0], axis=1) >= max(least, 1)
    if not ok.any():
        return out
    if not ok.all():
        index, normals, grow, sigma, limit = (v[ok] for v in (index, normals, grow, sigma, limit))
        place, strength, inside, found = (v[ok] for v in (place, strength, inside, found))
    # An edge that is much weaker than the usual edge of its ball image is noise.
    usual = _usual(strength[..., 0], found[..., 0])
    found &= strength >= (settings.flight_edge_part * usual)[:, None, None]
    place = np.where(found, place, _NO_EDGE)

    a = np.concatenate([normals, np.ones((len(index), OUTLINE_POINTS, 1))], axis=2)
    starts = _starts(place, normals, grow, sigma, limit, reach_px)
    z = np.empty((len(index), 3))
    miss = np.empty((len(index), OUTLINE_POINTS))
    near_px = settings.flight_edge_near_px
    sizes = np.array([len(x) for x in starts])
    for size in np.unique(sizes):
        # Together only with the same number of starts: a product of matrices then has the same
        # bits as for one ball image.
        part = np.nonzero(sizes == size)[0]
        ends = _fitted(
            place[part], a[part], np.array([starts[i] for i in part]), grow[part], sigma[part]
        )
        away = np.abs(place[part][:, None] - (ends @ a[part].transpose(0, 2, 1))[..., None])
        away = away.min(axis=3)  # (images, starts, lines)
        k = np.argmax(np.maximum(0.0, 1.0 - (away / near_px) ** 2).sum(axis=2), axis=1)
        rows = np.arange(len(part))
        z[part], miss[part] = ends[rows, k], away[rows, k]
    good = miss < near_px
    count = np.count_nonzero(good, axis=1)
    # ``math.hypot``: the last bit of ``np.hypot`` is frequently another one.
    far = np.array([math.hypot(x, y) for x, y in z[:, :2].tolist()])
    ok = (count >= max(least, 1)) & (far <= reach_px + 1.0) & (np.abs(z[:, 2] - grow) <= limit)
    rms = np.zeros(len(index))
    info = np.tile(np.eye(3), (len(index), 1, 1))
    for i in np.nonzero(ok)[0]:
        lines = a[i][good[i]]
        rms[i] = np.sqrt(np.mean(miss[i][good[i]] ** 2))
        # The edges of adjacent lines are not independent: one shade or one mark moves some of them.
        noise = max(rms[i], settings.flight_edge_sigma_px) ** 2 * settings.flight_edge_correlation
        info[i] = lines.T @ lines / noise
    # One value after the other: for some values, the square of a Python number (``pow``) and the
    # square of an array (a product) differ in the last bit.
    info[:, 2, 2] += [1.0 / q**2 for q in sigma.tolist()]
    cov = np.linalg.inv(info + 1e-9 * np.eye(3))
    widest = np.sqrt(np.linalg.eigvalsh(cov[:, :2, :2])[:, -1])
    ok &= ~(widest > settings.flight_centre_sigma_max_px)
    seen = count / np.maximum(np.count_nonzero(inside, axis=1), 1)
    for i in np.nonzero(ok)[0]:
        out[index[i]] = Centre(
            z[i, :2],
            cov[i, :2, :2],
            float(z[i, 2]),
            float(np.sqrt(cov[i, 2, 2])),
            float(seen[i]),
            float(rms[i]),
        )
    return out


def _starts(
    place: np.ndarray,
    normals: np.ndarray,
    grow: np.ndarray,
    sigma: np.ndarray,
    limit: np.ndarray,
    reach_px: float,
) -> list[list[tuple[float, float, float]]]:
    """The starts of the fit of each ball image (the move and the growth) with the largest number
    of lines on an edge: 1 to ``_STARTS``."""
    moves, cost, beside = _start_grid(reach_px)
    n = len(place)
    grows = grow[:, None] + sigma[:, None] * np.array([-1.5, 0.0, 1.5])
    # The votes of each line for each distance of its edge, in steps of ``_STEP``.
    far = reach_px + np.abs(grow) + limit + 2.0
    at, _ = _ranges(far, _STEP)
    # Each second line is sufficient for the start.
    half = place[:, ::2]
    away = np.abs(half[:, :, 0, None] - at[:, None, :])
    for edge in range(1, half.shape[2]):
        np.minimum(away, np.abs(half[:, :, edge, None] - at[:, None, :]), out=away)
    profile = np.maximum(0.0, 1.0 - (away / (1.5 * _GRID_PX)) ** 2)  # (images, lines, distances)
    shift = moves @ normals[:, ::2].transpose(0, 2, 1)  # (images, moves, lines)
    want = shift[:, :, None, :] + grows[:, None, :, None]  # (images, moves, grows, lines)
    k = np.rint((want + far[:, None, None, None]) / _STEP).astype(np.intp)
    lines = profile.shape[0] * profile.shape[1]
    k += (np.arange(lines) * profile.shape[2]).reshape(n, 1, 1, -1)
    votes = 2.0 * profile.ravel()[k].sum(axis=-1)
    votes -= (0.5 * ((grows - grow[:, None]) / sigma[:, None]) ** 2)[:, None, :]
    votes -= cost[:, None]
    votes = votes.reshape(n, -1)
    order = np.argsort(-votes, axis=1, kind="stable")[:, :60]
    places, sizes = moves.tolist(), grows.tolist()
    out = []
    for image, flats in enumerate(order.tolist()):
        # The best starts that are not beside each other.
        taken: list[tuple[int, int]] = []
        for flat in flats:
            i, g = divmod(flat, grows.shape[1])
            if not any(g == h and beside[i][j] for j, h in taken):
                taken.append((i, g))
                if len(taken) == _STARTS:
                    break
        out.append([(*places[i], sizes[image][g]) for i, g in taken])
    return out


def _fitted(
    place: np.ndarray,
    a: np.ndarray,
    z: np.ndarray,
    grow: np.ndarray,
    sigma: np.ndarray,
) -> np.ndarray:
    """The starts ``z`` (images, starts, 3) after the robust fit of the lines ``a`` (images,
    lines, 3) to the edges ``place``. The iterations of a ball image stop when all its starts
    stop."""
    prior = np.zeros((len(z), 1, 3, 3))
    prior[..., 0, 0] = prior[..., 1, 1] = 1e-3
    # One value after the other, as in ``measure``: the square of an array has other last bits.
    prior[:, 0, 2, 2] = [(_SCALE_PX / q) ** 2 for q in sigma.tolist()]
    run = np.arange(len(z))  # the ball images whose fit did not stop
    for k in range(_ITERATIONS):
        scale = _SCALE_PX * (2.0 if k < 2 else 1.0)
        here, lines = z[run], a[run]
        miss = place[run][:, None] - (here @ lines.transpose(0, 2, 1))[..., None]
        size = np.abs(miss)
        pick = size.argmin(axis=3)[..., None]
        near = np.take_along_axis(miss, pick, axis=3)[..., 0]  # (images, starts, lines)
        weight = np.where(np.abs(near) < 1e5, 1.0 / (1.0 + (near / scale) ** 2) ** 2, 0.0)
        rhs = (weight * near) @ lines
        rhs[..., 2] += prior[run, :, 2, 2] * (grow[run, None] - here[..., 2])
        normal = np.einsum("msl,mli,mlj->msij", weight, lines, lines, optimize=False) + prior[run]
        step = np.linalg.solve(normal, rhs[..., None])[..., 0]
        z[run] = here + step
        if k >= 2:
            run = run[~(np.abs(step).max(axis=(1, 2)) < 0.005)]
            if not len(run):
                break
    return z
