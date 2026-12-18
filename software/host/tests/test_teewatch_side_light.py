"""Tee watcher: a ball that is lit from one side, and the ring test (issue #300).

The side of the ball away from the strobe is dark. The lit part of the ball image is then
narrower than high: its largest disc is half of its width, and its two ends cross the inner
ring of the ring test (step 3 of ``flopshot.teewatch.finder``). In the synthetic scenes of
the marking study, camera B at 0.5 m (the strobe 38 degrees from the camera, seen from the
ball) gave both rings together 0.805 to 0.812 dark for the plain ball, against the limit 0.8.
The finder now also accepts a disc whose outer ring is dark, whose inner ring is half dark or
more, and whose inner ring has 3 lit arcs or fewer (``finder.TEE_RING_LONG_*``). These tests
draw such a ball (Lambert shading), and the objects that must stay refused: squares (also
with round or cut corners), a bar, an ellipse of 1.3, crescents, trapezoids, fingers on a ball.
Two tests state the behaviour of today, not a goal (review of pull request #311): the
ellipses of 1.2 and 1.25 that the second rule accepts, and a small side-lit ball (R = 18 px),
where the second rule has almost no margin.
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


# --- Shapes that are not round (review of pull request #311, finding 2) ---------------------
#
# Drawn shapes (level 12 + 170 on the mat of ``mat``, with and without a Gaussian blur of
# sigma 1 px), at the half sizes ``HALF_SIZES`` and the rotations ``TURNS``, searched with the
# radius range 6 px to 60 px (no measured ball radius, as the setup preview). The half size is
# the radius of the inscribed circle (for an ellipse or a capsule: the short half axis).

HALF_SIZES = (10, 14, 20, 30, 40, 50)
TURNS = (0, 20, 45, 70)


def _poly(pts: list[tuple[float, float]]) -> np.ndarray:
    m = np.zeros((SIZE, SIZE), np.uint8)
    cv2.fillPoly(m, [np.round(np.array(pts) * 16).astype(np.int32)], 1, cv2.LINE_8, shift=4)
    return m


def _turned(pts: list[tuple[float, float]], turn_deg: float) -> list[tuple[float, float]]:
    c, s = math.cos(math.radians(turn_deg)), math.sin(math.radians(turn_deg))
    return [(CX + x * c - y * s, CY + x * s + y * c) for x, y in pts]


def _rounded(mask: np.ndarray, c: float) -> np.ndarray:
    """``mask`` made larger by a disc of radius ``c`` (round corners)."""
    if c < 1:
        return mask
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * round(c) + 1,) * 2)
    return cv2.dilate(mask, k)


def _disc(cx: float, cy: float, r: float) -> np.ndarray:
    yy, xx = np.mgrid[0:SIZE, 0:SIZE]
    return ((xx - cx) ** 2 + (yy - cy) ** 2 <= r * r).astype(np.uint8)


def shape_mask(kind: str, s: float, turn: float, p: float) -> np.ndarray:
    """The mask of one drawn shape of half size ``s``, turned by ``turn`` degrees. ``p``: the
    corner radius as a part of ``s`` (``rsquare``), the length / width (``ellipse``), the
    offset of the second disc as a part of ``s`` (``crescent``), or the width of the base as a
    part of ``s`` (``trapezoid``, a club head or a shoe)."""
    if kind == "rsquare":
        c = p * s
        corners = [(x * (s - c), y * (s - c)) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        return _rounded(_poly(_turned(corners, turn)), c)
    if kind == "ellipse":
        m = np.zeros((SIZE, SIZE), np.uint8)
        cv2.ellipse(m, ((CX, CY), (2 * s * p, 2 * s), turn), 1, -1)
        return m
    if kind == "crescent":
        t = math.radians(turn)
        return _disc(CX, CY, s) & (1 - _disc(CX + p * s * math.cos(t), CY + p * s * math.sin(t), s))
    if kind == "trapezoid":
        pts = [(-s * p, -s), (s * p * 0.7, -s * 0.8), (s * p, s), (-s * p, s)]
        return _rounded(_poly(_turned(pts, turn)), 0.4 * s)
    raise ValueError(kind)


def shape_images(kind: str, p: float):
    """The images of one shape class: each half size, each rotation, without and with blur."""
    for s in HALF_SIZES:
        for turn in TURNS:
            m = shape_mask(kind, s, turn, p).astype(np.float64)
            for blur in (False, True):
                level = cv2.GaussianBlur(m, (0, 0), 1.0) if blur else m
                yield (s, turn, blur), u8(mat() + 170.0 * level)


@pytest.mark.parametrize(
    ("kind", "p"),
    [
        ("rsquare", 0.0),  # a square
        ("rsquare", 0.3),  # a square with corners rounded by 0.3 of the half side
        ("ellipse", 1.3),
        ("crescent", 0.3),
        ("crescent", 0.5),
        ("crescent", 0.7),
        ("trapezoid", 1.2),
        ("trapezoid", 1.5),
        ("trapezoid", 2.0),
    ],
)
def test_shapes_that_stay_refused(kind: str, p: float) -> None:
    """No image of these classes gives a spot (48 images each). Not in this list, because they
    are found in some images: a capsule of 1.3 (2 of 100 in the run of the review), a square
    with corners rounded by 0.5 of the half side (14 of these 48 images, the same before
    #300), and the ellipses of ``test_ellipses_of_1_2_and_1_25_today``."""
    found = [key for key, img in shape_images(kind, p) if find_spots(img, 6.0, 60.0).spots]
    assert found == []


#: The found count of 48 images (``shape_images``) for each aspect ratio, today. Before the
#: second rule of the ring test (issue #300) the counts were ``ELLIPSE_FOUND_BEFORE``.
ELLIPSE_FOUND = {1.2: 39, 1.25: 8}
ELLIPSE_FOUND_BEFORE = {1.2: 11, 1.25: 1}  # information only


@pytest.mark.parametrize("aspect", [1.2, 1.25])
def test_ellipses_of_1_2_and_1_25_today(aspect: float) -> None:
    """This test states the behaviour of today; it is not a goal. The second rule of the ring
    test (a ball lit from one side, ``finder.TEE_RING_LONG_*``) also accepts most ellipses of
    1.2 and some of 1.25: the side-lit ball of the synthetic scenes is itself an ellipse of
    approximately 1.16 (capture-app-design.md, 18.5). That is the cost of the rule. A lower
    count is better: if a change of the finder gives a lower count with the same side-lit
    balls, write the new count here."""
    images = shape_images("ellipse", aspect)
    found = sum(bool(find_spots(img, 6.0, 60.0).spots) for _, img in images)
    assert found == ELLIPSE_FOUND[aspect]


# --- A small ball lit from one side (review of pull request #311, finding 3) ----------------

#: Light directions of the small-radius test (``side_lit_ball``: 0 from the left, 90 from above).
DIRECTIONS = tuple(range(0, 360, 45))
#: The found count of the 8 directions for R = 18 px, today, for each light angle (degrees).
SMALL_FOUND = {38: 8, 40: 1, 42: 1, 45: 4}  # before #300 (the first rule only): 7, 0, 0, 0


def test_a_small_ball_lit_from_one_side_today() -> None:
    """R = 18 px: this test states the behaviour of today. The second rule has almost no
    margin at this radius: the inner ring of the disc is 0.47 to 0.53 dark at 40 to 45 degrees
    (the limit is 0.5), thus the count is not monotonic in the angle."""
    r = 18
    found = {
        alpha: sum(bool(spots(side_lit_ball(r, alpha, phi), r)) for phi in DIRECTIONS)
        for alpha in SMALL_FOUND
    }
    assert found == SMALL_FOUND
