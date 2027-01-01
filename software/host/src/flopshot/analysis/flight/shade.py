"""Where the edge of a ball image is, for the light of the strobe (issue #627).

``measure`` takes the edge at the steepest decrease of the grey level. The strobe is a small lamp
at a known position, and the ball scatters its light evenly to all directions (Lambert). On the
side away from the lamp the ball becomes dark before its outline, thus the steepest place is inside
the outline: without a correction, each centre moves toward the lamp (vision-design.md section
9.12).

At the outline, the normal of the ball ``n`` is perpendicular to the line of sight. With the
direction to the lamp ``l`` and the direction to the camera ``c``, the light beside the outline is

    I(rho) = rho (n . l) + sqrt(1 - rho^2) (c . l)     (0 if negative; rho: the part of the radius)

and the picture is this profile after a blur. The steepest place thus depends on two numbers only:
``(n . l) / (c . l)`` and the blur as a part of the radius. ``_table`` calculates it one time for a
grid of these two numbers. ``edge_offsets`` interpolates in the table.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np

from flopshot.analysis.settings import AnalysisSettings

#: The blur of the edge (px, standard deviation): the blur of ``measure.blurred`` (1.2 px), the
#: lens and the size of a pixel.
EDGE_BLUR_PX = 1.3
#: The grid of the table: the largest ratio of the light, its steps, and the blur (part of the
#: radius).
_RATIO_MAX, _RATIOS = 0.9, 91
_BLUR_MIN, _BLUR_MAX, _BLURS = 0.01, 0.12, 23
#: The radius of the ball / the distance of the lamp: the light is stronger at the near side.
_NEAR = 0.035


def lamp_position(t_unit_cam_b: np.ndarray, settings: AnalysisSettings) -> np.ndarray:
    """The centre of the emitters in the unit frame (m), from the centre of the baseline and
    ``settings.flight_lamp_m``: toward camera A, down, and behind the optical centres."""
    b = np.asarray(t_unit_cam_b, dtype=np.float64)
    length = float(np.linalg.norm(b))
    toward_b = b / length if length > 0.0 else np.array([1.0, 0.0, 0.0])
    down = np.array([0.0, 1.0, 0.0]) - toward_b[1] * toward_b
    down /= np.linalg.norm(down)
    ahead = np.cross(toward_b, down)
    to_a, below, behind = settings.flight_lamp_m
    return 0.5 * b - to_a * toward_b + below * down - behind * ahead


@lru_cache(maxsize=1)
def _table() -> np.ndarray:
    """The steepest place less 1 (part of the radius), for each ratio and each blur."""
    step = 0.0025
    rho = np.arange(0.3, 1.0 + 6.0 * _BLUR_MAX, step)
    deep = np.sqrt(np.maximum(1.0 - rho * rho, 0.0))
    ratio = np.linspace(-_RATIO_MAX, _RATIO_MAX, _RATIOS)[:, None]
    light = np.maximum(rho * ratio + deep, 0.0) / (1.0 - _NEAR * deep) ** 3
    light = np.where(rho <= 1.0, light, 0.0)
    out = np.empty((_RATIOS, _BLURS))
    inner = np.arange(rho.size)[(rho > 0.6) & (rho < 1.0 + 3.0 * _BLUR_MAX)]
    for j, blur in enumerate(np.linspace(_BLUR_MIN, _BLUR_MAX, _BLURS)):
        # The decrease after the blur: the profile and the derivative of the Gaussian.
        d = rho[inner, None] - rho[None, :]
        weight = d / blur**2 * np.exp(-0.5 * (d / blur) ** 2)
        # Outside the grid on the bright side the light stays as at its first point.
        weight[:, 0] += np.exp(-0.5 * (d[:, 0] / blur) ** 2) / step
        fall = light @ weight.T
        k = np.clip(np.argmax(fall, axis=1), 1, inner.size - 2)
        rows = np.arange(_RATIOS)
        left, best, right = fall[rows, k - 1], fall[rows, k], fall[rows, k + 1]
        part = 0.5 * (left - right) / np.minimum(left - 2.0 * best + right, -1e-12)
        out[:, j] = rho[inner[k]] + step * np.clip(part, -0.5, 0.5) - 1.0
    return out


def edge_offsets(ratio: np.ndarray, radius_px: np.ndarray | float) -> np.ndarray:
    """The distance (px) of the steepest place from the outline, for each line: negative inside.
    ``ratio``: (n . l) / (c . l) at the outline. ``radius_px``: one value, or an array that agrees
    with ``ratio`` (one value for each ball image: (n, 1) for (n, lines))."""
    table = _table()
    u = (np.clip(ratio, -_RATIO_MAX, _RATIO_MAX) + _RATIO_MAX) * (_RATIOS - 1) / (2.0 * _RATIO_MAX)
    blur = np.clip(EDGE_BLUR_PX / np.asarray(radius_px, dtype=np.float64), _BLUR_MIN, _BLUR_MAX)
    w = (blur - _BLUR_MIN) * (_BLURS - 1) / (_BLUR_MAX - _BLUR_MIN)
    j = np.minimum(w.astype(np.intp), _BLURS - 2)
    right = w - j
    left = 1.0 - right
    i = np.minimum(u.astype(np.intp), _RATIOS - 2)
    f = u - i
    low = table[i, j] * left + table[i, j + 1] * right
    high = table[i + 1, j] * left + table[i + 1, j + 1] * right
    return radius_px * (low * (1.0 - f) + high * f)
