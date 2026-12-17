"""Tee watcher: a ball that is lit from one side, and the ring test (issue #300).

The side of the ball away from the strobe is dark. The lit part of the ball image is then
narrower than high: its largest disc is half of its width, and its two ends cross the inner
ring of the ring test (step 3 of ``flopshot.teewatch.finder``). In the synthetic scenes of
the marking study, camera B at 0.5 m (the strobe 38 degrees from the camera, seen from the
ball) gave both rings together 0.805 to 0.812 dark for the plain ball, against the limit 0.8.
The finder now also accepts a disc whose outer ring is dark, whose inner ring is half dark or
more, and whose inner ring has 3 lit arcs or fewer (``finder.TEE_RING_LONG_*``). These tests
draw such a ball (Lambert shading), and the objects that must stay refused: squares (also
with round or cut corners), a bar, an ellipse of 1.3, fingers on a ball.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
import pytest

from flopshot.teewatch import finder
from flopshot.teewatch.finder import Ring, find_spots, lit_arcs, ring_passes

SIZE = 300
CX = CY = 150


def mat(seed: int = 1) -> np.ndarray:
    return np.random.default_rng(seed).normal(12.0, 3.0, (SIZE, SIZE))


def side_lit_ball(r: float, alpha_deg: float, phi_deg: float, peak: float = 230.0) -> np.ndarray:
    """A ball of radius ``r`` at (CX, CY) with Lambert shading: the light comes from
    ``alpha_deg`` away from the camera, from the image direction ``phi_deg`` (0: from the
    left, 90: from above)."""
    a, p = math.radians(alpha_deg), math.radians(phi_deg)
    light = (-math.sin(a) * math.cos(p), -math.sin(a) * math.sin(p), math.cos(a))
    yy, xx = np.mgrid[0:SIZE, 0:SIZE].astype(np.float64)
    u, v = (xx - CX) / r, (yy - CY) / r
    rho2 = u * u + v * v
    nz = np.sqrt(np.clip(1.0 - rho2, 0.0, None))
    shade = np.clip(u * light[0] + v * light[1] + nz * light[2], 0.0, None) * (rho2 <= 1.0)
    return mat() + peak * shade


def u8(img: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


def spots(img: np.ndarray, r: float) -> list:
    return list(find_spots(u8(img), 0.6 * r, 1.4 * r).spots)


def test_lit_arcs() -> None:
    lit = np.zeros(64, bool)
    assert lit_arcs(lit) == 0
    assert lit_arcs(~lit) == 1
    lit[[0, 1, 2, 62, 63]] = True  # one arc over the end of the sequence
    assert lit_arcs(lit) == 1
    lit[30:34] = True
    assert lit_arcs(lit) == 2
    lit[36] = True  # a gap of 2 samples does not separate two arcs
    assert lit_arcs(lit) == 2
    lit[40] = True  # a gap of 3 samples does
    assert lit_arcs(lit) == 3


def test_the_rule_for_a_lit_part_that_is_narrower_than_high() -> None:
    two = np.zeros(64, bool)
    two[[10, 11, 12, 42, 43, 44]] = True
    four = np.zeros(64, bool)
    four[[0, 1, 16, 17, 32, 33, 48, 49]] = True
    assert not ring_passes(Ring(0.6, 0.95, two), 11.0)  # a small disc: only the first rule
    assert ring_passes(Ring(0.6, 0.95, two), 30.0)
    assert not ring_passes(Ring(0.6, 0.95, four), 30.0)  # the corners of a square
    assert not ring_passes(Ring(0.6, 0.9, two), 30.0)  # the outer ring is not dark
    assert not ring_passes(Ring(0.45, 0.95, two), 30.0)  # the inner ring is not half dark
    assert ring_passes(Ring(0.7, 0.9, four), 30.0)  # both together 0.8: the first rule


@pytest.mark.parametrize(
    ("r", "alpha", "phi"),
    [(40, 42, 0), (40, 42, 30), (40, 42, 90), (50, 45, 0), (50, 45, 90)],
)
def test_a_ball_lit_from_one_side_is_a_ball(
    r: int, alpha: float, phi: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    img = side_lit_ball(r, alpha, phi)
    [spot] = spots(img, r)
    # The centre of the lit part, not of the ball: it is towards the light, by less than
    # 0.25 r (the match limit of the marking study).
    p = math.radians(phi)
    towards = -((spot.x - CX) * math.cos(p) + (spot.y - CY) * math.sin(p))
    assert 0.0 <= towards <= 0.25 * r
    # Both rings together are below the first limit: only the second rule finds this ball.
    monkeypatch.setattr(finder, "TEE_RING_LONG_OUTER", 2.0)
    assert spots(img, r) == []


@pytest.mark.parametrize("r", [18, 30, 40, 50])
@pytest.mark.parametrize(
    ("kind", "c", "angle"),
    [
        ("round", 0.3, 0),
        ("round", 0.3, 30),
        ("round", 0.4, 0),
        ("cut", 0.2, 0),
        ("cut", 0.2, 30),
        ("cut", 0.3, 0),
    ],
)
def test_squares_with_round_or_cut_corners_are_not_balls(
    r: int, kind: str, c: float, angle: float
) -> None:
    """The outer ring of these squares can be dark; their inner ring has 4 lit arcs. (With
    corners cut or rounded more, a square becomes round: a square with corners rounded by
    0.4 of its half side and turned by 30 degrees passed the ring test also before.)"""
    img = mat()
    a, k = r, c * r
    if kind == "round":
        rr = round(k)
        cv2.rectangle(img, (CX - a + rr, CY - a), (CX + a - rr, CY + a), 180, -1)
        cv2.rectangle(img, (CX - a, CY - a + rr), (CX + a, CY + a - rr), 180, -1)
        for sx in (-1, 1):
            for sy in (-1, 1):
                cv2.circle(img, (CX + sx * (a - rr), CY + sy * (a - rr)), rr, 180, -1)
    else:
        pts = [
            (CX - a + k, CY - a), (CX + a - k, CY - a), (CX + a, CY - a + k), (CX + a, CY + a - k),
            (CX + a - k, CY + a), (CX - a + k, CY + a), (CX - a, CY + a - k), (CX - a, CY - a + k),
        ]  # fmt: skip
        cv2.fillPoly(img, [np.round(np.array(pts)).astype(np.int32)], 180)
    if angle:
        turn = cv2.getRotationMatrix2D((CX, CY), angle, 1.0)
        img = cv2.warpAffine(img, turn, (SIZE, SIZE), borderValue=12)
    assert spots(img, r) == []


@pytest.mark.parametrize("r", [18, 30, 40, 50])
def test_an_ellipse_of_1_3_and_a_short_bar_are_not_balls(r: int) -> None:
    img = mat()
    cv2.ellipse(img, (CX, CY), (round(1.3 * r), r), 0, 0, 360, 180, -1)
    assert spots(img, r) == []
    img = mat()
    cv2.rectangle(
        img, (CX - round(1.3 * r), CY - r // 2), (CX + round(1.3 * r), CY + r // 2), 180, -1
    )
    assert spots(img, r) == []


@pytest.mark.parametrize("r", [30, 50])
def test_fingers_on_a_ball_lit_from_one_side_are_not_a_ball(r: int) -> None:
    """Two fingers from above on the ball: they cross the outer ring."""
    img = side_lit_ball(r, 40, 0)
    for k in range(2):
        t = math.radians(-70 + 30 * k)
        p0 = (round(CX + 0.5 * r * math.cos(t)), round(CY + 0.5 * r * math.sin(t)))
        p1 = (round(CX + 4 * r * math.cos(t)), round(CY + 4 * r * math.sin(t)))
        cv2.line(img, p0, p1, 150, max(4, round(0.5 * r)))
    assert spots(img, r) == []
