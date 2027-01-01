"""The centre of one ball image near a place that a path predicts (issue #627).

``measure`` reads the picture along ``OUTLINE_POINTS`` lines from the inside to the outside of the
predicted outline. On each line it keeps the places where the grey level decreases most (up to
``_EDGES`` places, not only one): the edge of the ball is one of them, and the others are the club,
another ball image or the background. The outline can move (two unknowns) and grow (one unknown
with a limit). A start grid of moves finds the move that puts the largest number of lines on an
edge, then a robust least-squares fit gives the centre.

Thus a ball image that the club covers in part, or that overlaps another one, still gives a
centre: the lines that see the ball are sufficient. The covariance tells the direction that the
visible arc does not fix.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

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


def _edges(
    soft: np.ndarray, expected: np.ndarray, normals: np.ndarray, reach: float, noise: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The edges of each line: their distance from the expected place (px, NaN: no edge) and
    their strength (grey levels for each px), both (lines, ``_EDGES``), and the lines that are fully
    in the picture."""
    h, w = soft.shape
    offsets = np.arange(-reach - 2.0 * _STEP, reach + 2.0 * _STEP + 1e-9, _STEP)
    at = expected[:, None, :] + offsets[None, :, None] * normals[:, None, :]
    inside = np.all((at >= 1.0) & (at <= np.array([w - 2.0, h - 2.0])), axis=(1, 2))
    lines = cv2.remap(
        soft,
        at[..., 0].astype(np.float32),
        at[..., 1].astype(np.float32),
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    ).astype(np.float64)
    fall = (lines[:, :-2] - lines[:, 2:]) / (2.0 * _STEP)  # positive: darker to the outside
    mid = fall[:, 1:-1]
    top = (mid >= fall[:, :-2]) & (mid > fall[:, 2:]) & (mid > noise) & inside[:, None]
    strength = np.where(top, mid, 0.0)
    order = np.argsort(-strength, axis=1, kind="stable")[:, :_EDGES]
    rows = np.arange(len(expected))[:, None]
    best = strength[rows, order]
    left, right = fall[rows, order], fall[rows, order + 2]
    bend = left - 2.0 * best + right
    with np.errstate(divide="ignore", invalid="ignore"):
        part = np.where(bend < -1e-9, 0.5 * (left - right) / bend, 0.0)
    place = offsets[2:-2][order] + _STEP * np.clip(part, -0.5, 0.5)
    return np.where(best > 0.0, place, np.nan), best, inside


def measure(
    soft: np.ndarray,
    view: View,
    p_unit: np.ndarray,
    settings: AnalysisSettings,
    *,
    reach_px: float,
    down_px: float = 0.0,
    grow_px: float = 0.0,
    grow_sigma_px: float = 1.5,
) -> Centre | None:
    """The centre of the ball image near the image of a ball at ``p_unit``, or ``None``.

    ``soft``: ``blurred`` of the picture. ``reach_px``: the largest move. ``down_px``: the
    move of the full picture (camera B, ``path.shown``). ``grow_px`` and
    ``grow_sigma_px``: the expected difference of the radius from the predicted one, and how
    certain it is."""
    down = np.array([0.0, down_px])
    outline, ratio = view.lit_outline(p_unit)
    outline = outline + down
    centre = view.project(p_unit) + down
    if not (np.all(np.isfinite(outline)) and np.all(np.isfinite(centre))):
        return None
    normals = outline - centre
    normals /= np.linalg.norm(normals, axis=1, keepdims=True)
    limit = 2.5 * grow_sigma_px
    # The steepest decrease of the light is not at the outline (``shade``): on each line, the
    # distance of an edge counts from the place where the edge of a ball at ``p_unit`` is.
    expected = outline
    if ratio is not None:
        expected = outline + edge_offsets(ratio, float(view.radius(p_unit)))[:, None] * normals
    place, strength, inside = _edges(
        soft,
        expected,
        normals,
        reach_px + abs(grow_px) + limit,
        settings.flight_edge_min_dn,
    )
    least = settings.flight_lines_min
    found = np.isfinite(place)
    if np.count_nonzero(found[:, 0]) < least:
        return None
    # An edge that is much weaker than the usual edge of this ball image is noise.
    usual = float(np.median(strength[found[:, 0], 0]))
    found &= strength >= settings.flight_edge_part * usual
    place = np.where(found, place, 1e6)

    # The start: the move and the growth with the largest number of lines on an edge.
    steps = np.arange(0.0, reach_px + 1e-9, _GRID_PX)
    steps = np.concatenate([-steps[:0:-1], steps])
    gx, gy = np.meshgrid(steps, steps)
    keep = np.hypot(gx, gy) <= reach_px + 1e-9
    moves = np.stack([gx[keep], gy[keep]], axis=1)
    grows = grow_px + grow_sigma_px * np.array([-1.5, 0.0, 1.5])
    # The votes of each line for each distance of its edge, in steps of ``_STEP``.
    far = reach_px + abs(grow_px) + limit + 2.0
    at = np.arange(-far, far + _STEP, _STEP)
    # Each second line is sufficient for the start.
    away = np.abs(place[::2, :, None] - at).min(axis=1)
    profile = np.maximum(0.0, 1.0 - (away / (1.5 * _GRID_PX)) ** 2)  # (lines, distances)
    want = (moves @ normals[::2].T)[:, None, :] + grows[None, :, None]  # (moves, grows, lines)
    k = np.rint((want + far) / _STEP).astype(np.intp)
    votes = 2.0 * profile[np.arange(OUTLINE_POINTS // 2), k].sum(axis=-1)
    votes -= 0.5 * ((grows - grow_px) / grow_sigma_px)[None, :] ** 2
    votes -= 2.0 * (np.hypot(moves[:, 0], moves[:, 1]) / max(reach_px, 1.0))[:, None] ** 2

    a = np.concatenate([normals, np.ones((OUTLINE_POINTS, 1))], axis=1)
    prior = np.diag([1e-3, 1e-3, (_SCALE_PX / grow_sigma_px) ** 2])
    order = np.argsort(-votes, axis=None, kind="stable")
    starts = _apart(order, votes.shape, moves)
    z = np.array([[*moves[i], grows[k]] for i, k in starts])  # (starts, 3)
    for k in range(_ITERATIONS):
        scale = _SCALE_PX * (2.0 if k < 2 else 1.0)
        miss = place - (z @ a.T)[..., None]  # (starts, lines, edges)
        pick = np.abs(miss).argmin(axis=2)[..., None]
        near = np.take_along_axis(miss, pick, axis=2)[..., 0]
        weight = np.where(np.abs(near) < 1e5, 1.0 / (1.0 + (near / scale) ** 2) ** 2, 0.0)
        rhs = (weight * near) @ a
        rhs[:, 2] += prior[2, 2] * (grow_px - z[:, 2])
        normal = np.einsum("sl,li,lj->sij", weight, a, a, optimize=False) + prior
        step = np.linalg.solve(normal, rhs[..., None])[..., 0]
        z = z + step
        if k >= 2 and float(np.abs(step).max()) < 0.005:
            break
    away = np.abs(place - (z @ a.T)[..., None]).min(axis=2)  # (starts, lines)
    limit_px = settings.flight_edge_near_px
    k = int(np.argmax(np.maximum(0.0, 1.0 - (away / limit_px) ** 2).sum(axis=1)))
    z, miss = z[k], away[k]
    good = miss < limit_px
    n = int(np.count_nonzero(good))
    if n < least or math.hypot(z[0], z[1]) > reach_px + 1.0 or abs(z[2] - grow_px) > limit:
        return None
    rms = float(np.sqrt(np.mean(miss[good] ** 2)))
    # The edges of adjacent lines are not independent: one shade or one mark moves some of them.
    noise = max(rms, settings.flight_edge_sigma_px) ** 2 * settings.flight_edge_correlation
    info = a[good].T @ a[good] / noise
    info[2, 2] += 1.0 / grow_sigma_px**2
    cov = np.linalg.inv(info + 1e-9 * np.eye(3))
    if math.sqrt(float(np.linalg.eigvalsh(cov[:2, :2])[-1])) > settings.flight_centre_sigma_max_px:
        return None
    seen = n / max(int(np.count_nonzero(inside)), 1)
    return Centre(z[:2], cov[:2, :2], float(z[2]), math.sqrt(float(cov[2, 2])), seen, rms)


def _apart(order: np.ndarray, shape: tuple[int, int], moves: np.ndarray) -> list[tuple[int, int]]:
    """The best 3 starts that are not beside each other."""
    out: list[tuple[int, int]] = []
    for flat in order[:60]:
        i, k = divmod(int(flat), shape[1])
        if all(np.hypot(*(moves[i] - moves[j])) > 2.1 * _GRID_PX or k != g for j, g in out):
            out.append((i, k))
            if len(out) == 3:
                break
    return out
