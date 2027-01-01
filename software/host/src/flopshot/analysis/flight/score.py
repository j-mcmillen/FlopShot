"""How much each place of a picture looks like a ball image (issue #627).

``ScoreMap`` compares a small copy of the picture (``SCALE`` times smaller) with rings of all the
radii that a ball image can have. At the edge of a ball image the grey level decreases from the
inside to the outside. The score is the mean over the ring of the direction of that change: 1 is
a full, clean edge, 0 is no edge. It does not depend on the brightness, thus a dim ball image and
a bright one have the same score. The search uses it to examine many paths fast. It is not a
measurement of the centre: ``flight.measure`` does that.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from itertools import product

import cv2
import numpy as np

#: One element of the map is this number of pixels.
SCALE = 4
#: The half width (map elements) of the ring.
_RING_SIGMA = 0.8
#: A change of the grey level (levels for each map element) of this size counts half: the noise of
#: a dark picture gives no score.
_GRADIENT_HALF = 2.0
#: A place nearer to the edge of the map than this (elements) has no score.
_BORDER = 2
#: The steps (radius, row, column) from a place to those that ``peaks`` compares with it, the
#: nearest first. Not more than ``_BORDER`` rows and columns: each of them is in the map.
_BESIDE = sorted(
    (step for step in product(range(-2, 3), repeat=3) if any(step)),
    key=lambda step: sum(d * d for d in step),
)


@lru_cache(maxsize=16)
def _ring_spectra(radii: tuple[float, ...], shape: tuple[int, int]) -> tuple[np.ndarray, ...]:
    """The spectra of the rings (``cv2.dft``): the X part + i times the Y part of each ring."""
    h, w = shape
    y, x = np.arange(h), np.arange(w)
    xx, yy = np.meshgrid(np.where(x <= w // 2, x, x - w), np.where(y <= h // 2, y, y - h))
    d = np.hypot(xx, yy)
    safe = np.where(d > 0.0, d, 1.0)
    out = []
    for r in radii:
        ring = np.exp(-0.5 * ((d - r) / _RING_SIGMA) ** 2)
        ring[ring < 1e-6] = 0.0
        ring /= ring.sum()
        both = np.stack([ring * xx / safe, ring * yy / safe], axis=-1).astype(np.float32)
        out.append(cv2.dft(both))
    return tuple(out)


@dataclass(frozen=True, slots=True, eq=False)
class ScoreMap:
    """The scores of one picture: ``values`` (radii, rows, columns)."""

    values: np.ndarray
    #: The largest score near each place (one element to each side, one radius to each side).
    near: np.ndarray
    #: The radii (px of the picture).
    r_first: float
    r_step: float

    def look(self, xy: np.ndarray, r_px: np.ndarray) -> np.ndarray:
        """The largest score near the places ``xy`` (..., 2) for the radii ``r_px`` (...). NaN
        outside the map."""
        n, h, w = self.near.shape
        with np.errstate(invalid="ignore"):
            fx, fy = (xy[..., 0] + 0.5) / SCALE - 0.5, (xy[..., 1] + 0.5) / SCALE - 0.5
            ok = (
                (fx > _BORDER - 0.5)
                & (fx < w - _BORDER - 0.5)
                & (fy > _BORDER - 0.5)
                & (fy < h - _BORDER - 0.5)
            )
        x = np.rint(np.where(ok, fx, 0.0)).astype(np.intp)
        y = np.rint(np.where(ok, fy, 0.0)).astype(np.intp)
        k = np.rint((np.where(ok, r_px, self.r_first) - self.r_first) / self.r_step)
        k = np.clip(k, 0, n - 1).astype(np.intp)
        return np.where(ok, self.near[k, y, x], np.nan)

    def peaks(self, score_min: float, most: int) -> np.ndarray:
        """The places with the best scores: (n, 4) with x, y, r (px) and the score."""
        # The largest score of the places and the radii beside it. Two balls that overlap can have
        # one place that is good for a small radius, near the place of one of them.
        n, h, w = self.values.shape
        flat = self.values.ravel()
        at = np.flatnonzero(flat >= score_min)  # only a small part of the places
        ks, ys, xs = np.unravel_index(at, self.values.shape)
        keep = (xs >= _BORDER) & (ys >= _BORDER) & (xs < w - _BORDER) & (ys < h - _BORDER)
        at, ks = at[keep], ks[keep]
        score = flat[at]
        for dk, dy, dx in _BESIDE:
            # Each comparison removes places, thus the next one has less work.
            near = at + (dy * w + dx)
            k = ks + dk
            there = (k >= 0) & (k < n)
            keep = ~there | (score >= flat[np.where(there, near + dk * h * w, at)])
            at, ks, score = at[keep], ks[keep], score[keep]
        _, ys, xs = np.unravel_index(at, self.values.shape)
        order = np.argsort(-score, kind="stable")[:most]
        ks, xs, ys, score = ks[order], xs[order], ys[order], score[order]
        r = self.r_first + self.r_step * ks
        return np.stack(
            [(xs + 0.5) * SCALE - 0.5, (ys + 0.5) * SCALE - 0.5, r, score], axis=1
        ).astype(np.float64)


def score_map(image: np.ndarray, r_min_px: float, r_max_px: float) -> ScoreMap:
    """The scores of a picture for the radii from ``r_min_px`` to ``r_max_px``."""
    h, w = image.shape[0] // SCALE, image.shape[1] // SCALE
    small = cv2.resize(
        image[: h * SCALE, : w * SCALE], (w, h), interpolation=cv2.INTER_AREA
    ).astype(np.float32)
    gx = cv2.Sobel(small, cv2.CV_32F, 1, 0) / 8.0
    gy = cv2.Sobel(small, cv2.CV_32F, 0, 1) / 8.0
    size = np.hypot(gx, gy) + _GRADIENT_HALF
    lo, hi = max(3.0, np.floor(r_min_px / SCALE)), max(4.0, np.ceil(r_max_px / SCALE))
    radii = np.arange(lo, hi + 0.5, 1.0)
    # Zeros around the picture: the product of the spectra is a circular correlation.
    pad = int(hi) + 4
    shape = (cv2.getOptimalDFTSize(h + pad), cv2.getOptimalDFTSize(w + pad))
    field = np.zeros((*shape, 2), np.float32)
    field[:h, :w, 0] = gx / size
    field[:h, :w, 1] = gy / size
    spectrum = cv2.dft(field)
    flags = cv2.DFT_INVERSE | cv2.DFT_SCALE
    # The real part of the correlation of gx + i gy with kx + i ky is gx * kx + gy * ky.
    values = np.stack(
        [
            -cv2.dft(cv2.mulSpectrums(spectrum, ring, 0, conjB=True), flags=flags)[:h, :w, 0]
            for ring in _ring_spectra(tuple(radii.tolist()), shape)
        ]
    )
    flat = np.stack([cv2.dilate(v, np.ones((3, 3), np.uint8)) for v in values])
    near = flat.copy()
    np.maximum(near[1:], flat[:-1], out=near[1:])
    np.maximum(near[:-1], flat[1:], out=near[:-1])
    return ScoreMap(values, near, float(lo * SCALE), float(SCALE))
