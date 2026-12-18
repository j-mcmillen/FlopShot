"""Tee watcher: a ball with dark marks (issue #135), drawn scenes.

The ball finder (``flopshot.teewatch.finder``) fills the dark marks of a ball before the
largest disc: the holes of the bright region (a mark inside the ball image) and its narrow
dents (a mark on the edge of the ball image). Before this change, one dark dot near the centre
of the ball image made the largest disc too small, and the finder found no ball.

These tests: a marked ball gives the spot of the plain ball (centre and radius), also on a
tee, two marked balls that touch, a hand on a marked ball, the ball-gone check and the tee
zone preview; and objects that the filling could change into a disc stay refused (a square
or a bar with dark holes, a ring, a ring with a narrow gap). The rendered balls of the marking
study are in ``test_teewatch_marked_render.py``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import cv2
import numpy as np
import pytest
from tee_scenes import BALL_R, IN_ZONE, PERIOD_S, config, scene

from flopshot.teewatch import TeeWatcher, finder
from flopshot.teewatch.finder import Spot, fill_dents, fill_holes, find_spots
from flopshot.teewatch.hints import HINT_HAND

#: Dots (dx, dy, radius) in units of the ball radius: the dot pattern ``a1`` has 18 dots of
#: 3.5 mm and 6 dots of 5.5 mm on a ball of 42.67 mm (a dot radius of 0.08 R and 0.13 R).
#: ``CENTRE``: a large dot at the centre of the ball image (the largest bright disc is less
#: than half of the ball radius) and 4 more. ``EDGE``: dots that cut the edge of the image.
CENTRE: tuple[tuple[float, float, float], ...] = (
    (0.0, 0.0, 0.13),
    (0.45, -0.3, 0.08),
    (-0.5, 0.2, 0.08),
    (0.1, 0.55, 0.13),
    (-0.3, -0.5, 0.08),
)
EDGE: tuple[tuple[float, float, float], ...] = (
    (0.95, 0.1, 0.13),
    (-0.7, -0.68, 0.08),
    (-0.6, 0.78, 0.08),
    (0.2, -0.2, 0.13),
)
#: The mark albedo against the ball (black ink 0.08, and weaker inks).
ALBEDOS = (0.08, 0.3, 0.5)

#: Limits of a marked ball against the plain ball in the drawn scenes (the largest values of
#: these tests on the code of this change: 0.47 px and 2.4 %, both at R = 12 px).
CENTRE_LIMIT_PX = 0.6
RADIUS_LIMIT = 0.03  # fraction of the radius


def region(seed: int = 1, size: int = 300) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.normal(12.0, 3.0, (size, size))


def draw_ball(
    img: np.ndarray,
    cx: float,
    cy: float,
    r: float,
    level: float,
    dots: Sequence[tuple[float, float, float]] = (),
    albedo: float = 0.08,
    base: float = 12.0,
) -> None:
    """A disc of grey ``level`` (sub-pixel centre) with dark dots: a dot has the level
    ``base + albedo * (level - base)`` (the mark reflects ``albedo`` of the light)."""
    cv2.circle(img, (round(cx * 16), round(cy * 16)), round(r * 16), level, -1, cv2.LINE_AA, 4)
    dark = base + albedo * (level - base)
    for dx, dy, dr in dots:
        centre = (round((cx + dx * r) * 16), round((cy + dy * r) * 16))
        cv2.circle(img, centre, max(16, round(dr * r * 16)), dark, -1, cv2.LINE_AA, 4)


def u8(img: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


def one_spot(img: np.ndarray) -> Spot:
    found = find_spots(u8(img), 6.0, 60.0).spots
    assert len(found) == 1, found
    return found[0]


def assert_same_spot(marked: Spot, plain: Spot, r: float) -> None:
    assert math.dist((marked.x, marked.y), (plain.x, plain.y)) <= CENTRE_LIMIT_PX
    assert abs(marked.r - plain.r) <= RADIUS_LIMIT * r


# ---------------------------------------------------------------- one ball


@pytest.mark.parametrize("albedo", ALBEDOS)
@pytest.mark.parametrize("dots", [CENTRE, EDGE], ids=["centre", "edge"])
@pytest.mark.parametrize("r", [12, 18, 30, 40])
def test_a_marked_ball_on_a_tee_is_the_plain_ball(
    r: int, dots: tuple[tuple[float, float, float], ...], albedo: float
) -> None:
    def frame(marks: Sequence[tuple[float, float, float]]) -> np.ndarray:
        img = region()
        half = max(1, round(0.15 * r))
        cv2.rectangle(img, (150 - half, 140), (150 + half, 140 + round(2.5 * r)), 100, -1)
        draw_ball(img, 150.3, 139.8, r, 170.0, marks, albedo)
        return img

    plain = one_spot(frame(()))
    marked = one_spot(frame(dots))
    assert_same_spot(marked, plain, r)
    assert marked.extra <= 0.05 * math.pi * r * r  # the tee and the marks are not extra


def test_the_largest_bright_disc_of_the_marked_ball_is_small() -> None:
    """The fault of issue #135: the threshold region of the ball with the dots ``CENTRE`` has
    no disc of more than half the ball radius; the holes, filled, give it back."""
    img = region()
    draw_ball(img, 150.0, 150.0, 30.0, 170.0, CENTRE)
    comp = np.pad((u8(img) >= 42).astype(np.uint8), 1)
    dist = cv2.distanceTransform(comp, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    assert dist.max() < 0.5 * 30
    filled = cv2.distanceTransform(fill_holes(comp, 60.0), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    assert filled.max() >= 29


def test_a_dent_of_a_mark_on_the_edge_is_filled() -> None:
    img = region()
    draw_ball(img, 150.0, 150.0, 30.0, 170.0, ((0.95, 0.0, 0.13),))
    comp = np.pad((u8(img) >= 42).astype(np.uint8), 1)
    filled = fill_dents(comp)
    full = np.zeros_like(comp)
    cv2.circle(full, (151, 151), 30, 1, -1)
    # The dent at the right edge is filled, and nothing outside the ball is added.
    assert np.count_nonzero(full & ~comp.astype(bool)) > 30
    assert np.count_nonzero(full & ~filled.astype(bool)) < 15
    added = filled.astype(bool) & ~comp.astype(bool)
    assert np.count_nonzero(added & ~full.astype(bool)) <= 10


@pytest.mark.parametrize("r", [18, 30, 40])
def test_a_mark_where_the_tee_meets_the_ball(r: int) -> None:
    """A limit: a dot on the edge where the tee meets the ball is part of the long dent
    between the ball and the tee; it is not filled. The largest disc is a little smaller and
    the centre moves away from the dot (2.2 px at R = 40 px, 0.05 R). A larger dot on the
    lower half can lose the ball: see ``test_a_dot_on_the_lower_half_above_the_tee``."""

    def frame(marks: Sequence[tuple[float, float, float]]) -> np.ndarray:
        img = region()
        half = max(1, round(0.15 * r))
        cv2.rectangle(img, (150 - half, 140), (150 + half, 140 + round(2.5 * r)), 100, -1)
        draw_ball(img, 150.3, 139.8, r, 170.0, marks)
        return img

    plain = one_spot(frame(()))
    marked = one_spot(frame(((-0.2, 0.96, 0.08), (0.2, -0.2, 0.13))))
    assert math.dist((marked.x, marked.y), (plain.x, plain.y)) <= 0.07 * r
    assert abs(marked.r - plain.r) <= RADIUS_LIMIT * r


#: Finding 3 of review 2: the angles (degrees, 0 to the right, 90 down) of a dot of 0.13 R with
#: its centre at 0.95 R, on the lower half of a ball on a tee, at which the finder finds the
#: ball today (seed 1 of ``region``). The dent fill does not reach the outline between the
#: tangent lines of the tee (capture-app-design.md, 18.5): the ball is lost at the other
#: angles. A change of the dent fill or of the ring test changes these sets. Before the ring
#: test for a lit part that is narrower than high (issue #300): {40, 90}, {90} and {30, 90}.
#: This test states the behaviour of today, not a requirement: issue #301 (no correction now,
#: owner decision of 17 December 2026; a test with real marked balls on a real tee in the
#: milestone "Vision 12: real-shot tuning and acceptance").
LOWER_DOT_FOUND = {
    18: {40, 50, 70, 90, 110, 130},
    30: {40, 50, 60, 70, 80, 90, 100, 110, 120, 140, 150},
    40: {30, 40, 60, 70, 80, 90, 100, 110, 120, 130, 140, 150},
}


@pytest.mark.parametrize("r", sorted(LOWER_DOT_FOUND))
def test_a_dot_on_the_lower_half_above_the_tee(r: int) -> None:
    """The behaviour of today with a dot above the tee (``LOWER_DOT_FOUND``, issue #301)."""

    def found(angle: int, tee: bool) -> bool:
        img = region()
        if tee:
            half = max(1, round(0.15 * r))
            cv2.rectangle(img, (150 - half, 140), (150 + half, 140 + round(2.5 * r)), 100, -1)
        a = math.radians(angle)
        draw_ball(img, 150.3, 139.8, r, 170.0, ((0.95 * math.cos(a), 0.95 * math.sin(a), 0.13),))
        spots = find_spots(u8(img), 0.75 * r, 1.3 * r).spots
        return len(spots) == 1 and math.dist((spots[0].x, spots[0].y), (150.3, 139.8)) < 0.25 * r

    angles = range(30, 160, 10)
    assert {a for a in angles if found(a, tee=True)} == LOWER_DOT_FOUND[r]
    assert all(found(a, tee=False) for a in angles)  # without the tee: found


# ---------------------------------------------------------------- the work of the dent fill


def _count_searches(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Counts the hull searches of the dent fill (the calls of ``finder._fill_dents_of`` that
    search a hull: an outline of 4 points or more, with searches left)."""
    calls = [0]
    search = finder._fill_dents_of

    def counted(
        out: np.ndarray, pts: np.ndarray, dmax: float, level: int, budget: list[int]
    ) -> None:
        if len(pts) >= 4 and budget[0] > 0:
            calls[0] += 1
        search(out, pts, dmax, level, budget)

    monkeypatch.setattr(finder, "_fill_dents_of", counted)
    return calls


def _rough_squares(seed: int = 5) -> np.ndarray:
    """Ten bright squares of ball size with 30 small dark dots each (rough outlines; the
    scene of finding 2 of review 2)."""
    rng = np.random.default_rng(seed)
    img = region(seed)
    for k in range(10):
        x, y = 40 + 55 * (k % 5), 70 + 120 * (k // 5)
        cv2.rectangle(img, (x - 16, y - 16), (x + 16, y + 16), 150, -1)
        for _ in range(30):
            dot = (x + int(rng.integers(-16, 17)), y + int(rng.integers(-16, 17)))
            cv2.circle(img, dot, int(rng.integers(1, 4)), 8, -1)
    return u8(img)


def test_the_work_of_the_dent_fill_is_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    """Finding 2 of review 2: without a limit, the dent fill of these rough outlines takes
    many hull searches (and a frame took 10 to 15 times longer than before step 0)."""
    img = _rough_squares()
    limit = finder.TEE_DENT_MAX_CALLS
    calls = _count_searches(monkeypatch)
    assert find_spots(img, 13.5, 23.4).spots == ()
    assert 0 < calls[0] <= limit
    calls[0] = 0
    monkeypatch.setattr(finder, "TEE_DENT_MAX_CALLS", 100_000)
    monkeypatch.setattr(finder, "TEE_DENT_REGION_CALLS", 100_000)
    assert find_spots(img, 13.5, 23.4).spots == ()
    assert calls[0] > 3 * limit  # without the limit: 254 searches


@pytest.mark.parametrize("dots", [CENTRE, EDGE], ids=["centre", "edge"])
@pytest.mark.parametrize("r", [12, 18, 30, 40])
def test_a_marked_ball_on_a_tee_is_inside_the_limit(
    r: int, dots: tuple[tuple[float, float, float], ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A marked ball on a tee alone in the image gets the full dent fill: the same spot
    without the limit."""
    img = region()
    half = max(1, round(0.15 * r))
    cv2.rectangle(img, (150 - half, 140), (150 + half, 140 + round(2.5 * r)), 100, -1)
    draw_ball(img, 150.3, 139.8, r, 170.0, dots)
    limited = one_spot(img)
    monkeypatch.setattr(finder, "TEE_DENT_MAX_CALLS", 100_000)
    monkeypatch.setattr(finder, "TEE_DENT_REGION_CALLS", 100_000)
    calls = _count_searches(monkeypatch)
    assert one_spot(img) == limited
    assert calls[0] <= 28  # the largest of these scenes; the first 24 give the same spot


def test_a_hand_on_a_marked_ball_does_not_take_all_the_searches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Three thin fingers on the marked ball: the region of the hand and the ball is no ball,
    and its dent fill takes 40 searches; the ball is found in the part of step 7. With one
    limit for the whole image only (``TEE_DENT_REGION_CALLS`` as large as
    ``TEE_DENT_MAX_CALLS``), the part got no search and the ball was lost (the hand runs of
    review 2: 14 of 252 runs)."""
    img = scene([IN_ZONE], lit=True, seed=3).astype(np.float64)
    bx, by = IN_ZONE
    for k in range(3):
        a = math.radians(-60 + 25 * k)
        p0 = (round(bx + 10 * math.cos(a)), round(by + 10 * math.sin(a)))
        p1 = (round(bx + 90 * math.cos(a)), round(by + 90 * math.sin(a)))
        cv2.line(img, p0, p1, 130, 6)
    for dx, dy, dr in CENTRE:
        centre = (round(bx + dx * BALL_R), round(by + dy * BALL_R))
        if abs(img[centre[1], centre[0]] - 160.0) < 30:  # not under a finger
            sub = (round((bx + dx * BALL_R) * 16), round((by + dy * BALL_R) * 16))
            cv2.circle(img, sub, round(dr * BALL_R * 16), 4.0 + 0.08 * 156.0, -1, cv2.LINE_AA, 4)
    frame = u8(img)
    [spot] = find_spots(frame, 6.0, 60.0).spots
    assert math.dist((spot.x, spot.y), IN_ZONE) <= 2.0
    monkeypatch.setattr(finder, "TEE_DENT_REGION_CALLS", finder.TEE_DENT_MAX_CALLS)
    assert find_spots(frame, 6.0, 60.0).spots == ()


# ---------------------------------------------------------------- two balls, a hand


@pytest.mark.parametrize("albedo", ALBEDOS)
@pytest.mark.parametrize("r", [18, 30])
def test_two_marked_balls_that_touch_are_two_spots(r: int, albedo: float) -> None:
    def frame(dots_a: Sequence, dots_b: Sequence) -> np.ndarray:
        img = region(size=240)
        draw_ball(img, 120.0 - r, 120.0, r, 160.0, dots_a, albedo)
        draw_ball(img, 120.0 + r, 120.0, r, 160.0, dots_b, albedo)
        return img

    plain = sorted(find_spots(u8(frame((), ())), 6.0, 60.0).spots, key=lambda s: s.x)
    marked = sorted(find_spots(u8(frame(CENTRE, EDGE)), 6.0, 60.0).spots, key=lambda s: s.x)
    assert len(plain) == len(marked) == 2
    for m, p in zip(marked, plain, strict=True):
        assert math.dist((m.x, m.y), (p.x, p.y)) <= 1.5
        assert abs(m.r - p.r) <= RADIUS_LIMIT * r


def _marked_scene(
    lit: bool, seed: int, albedo: float = 0.08, fingers: int = 0, ball: bool = True
) -> np.ndarray:
    """A frame of ``tee_scenes`` with the ball at ``IN_ZONE`` and the dots ``CENTRE``, and
    ``fingers`` bright fingers on the ball (the scene of the review finding M3)."""
    img = scene([IN_ZONE] if ball else [], lit=lit, seed=seed).astype(np.float64)
    bx, by = IN_ZONE
    for k in range(fingers):
        a = math.radians(-60 + 25 * k)
        p0 = (round(bx + 17 * math.cos(a)), round(by + 17 * math.sin(a)))
        p1 = (round(bx + 90 * math.cos(a)), round(by + 90 * math.sin(a)))
        cv2.line(img, p0, p1, 10 + (120 if lit else 0), 10)
    if ball:
        level = 160.0 if lit else 14.0
        dark = 4.0 + albedo * (level - 4.0)
        for dx, dy, dr in CENTRE:
            centre = (round((bx + dx * BALL_R) * 16), round((by + dy * BALL_R) * 16))
            cv2.circle(img, centre, round(dr * BALL_R * 16), dark, -1, cv2.LINE_AA, 4)
    return u8(img)


def _feed(w: TeeWatcher, pairs: int, t0: float = 0.0, **scene_args: object) -> tuple[list, float]:
    """(unlit, lit) pairs to both cameras; the status states after each pair."""
    t, states = t0, []
    for i in range(pairs):
        for lit in (False, True):
            img = _marked_scene(lit, i, **scene_args)  # type: ignore[arg-type]
            for cam in "ab":
                w.feed(cam, t, img, lit)
            t += PERIOD_S
        states.append(w.status(t - PERIOD_S))
    return states, t


@pytest.mark.parametrize("albedo", ALBEDOS)
def test_a_marked_ball_on_the_tee_is_placed(albedo: float) -> None:
    w = TeeWatcher(config())
    states, _ = _feed(w, 30, albedo=albedo)
    last = states[-1]
    assert last.state == "placed"
    plain = TeeWatcher(config())
    t = 0.0
    for i in range(30):
        for lit in (False, True):
            for cam in "ab":
                plain.feed(cam, t, scene([IN_ZONE], lit=lit, seed=i), lit)
            t += PERIOD_S
    ref = plain.status(t - PERIOD_S)
    assert ref.state == "placed"
    for cam in "ab":
        m, p = last.views[cam].ball, ref.views[cam].ball
        assert m is not None and p is not None
        assert math.dist((m.x, m.y), (p.x, p.y)) <= CENTRE_LIMIT_PX
        assert abs(m.r - p.r) <= RADIUS_LIMIT * BALL_R


@pytest.mark.parametrize("fingers", [1, 2])
def test_a_hand_on_a_marked_ball_is_not_placed(fingers: int) -> None:
    w = TeeWatcher(config())
    states, _ = _feed(w, 25, fingers=fingers)
    assert all(s.state != "placed" for s in states)
    assert states[-1].state == "moving"
    assert states[-1].hint == HINT_HAND


# ---------------------------------------------------------------- the ball-gone check


def test_the_ball_gone_check_with_a_marked_ball() -> None:
    w = TeeWatcher(config())
    states, t = _feed(w, 11)
    before = states[-1]
    assert before.state == "placed"
    # The ball stays: "still_there".
    w.reset()
    _feed(w, 5, t + 3.0)
    assert w.gone(before).state == "still_there"
    # The ball left: "gone".
    w.reset()
    _feed(w, 5, t + 6.0, ball=False)
    assert w.gone(before).state == "gone"


# ---------------------------------------------------------------- objects that stay refused


def _holes(img: np.ndarray, x0: int, y0: int, x1: int, y1: int, r: float) -> None:
    """Dark holes of radius ``r`` on a grid in the box."""
    step = max(3 * r, 6)
    for y in np.arange(y0 + step / 2, y1, step):
        for x in np.arange(x0 + step / 2, x1, step):
            cv2.circle(img, (round(x * 16), round(y * 16)), round(r * 16), 14.0, -1, 16, 4)


@pytest.mark.parametrize("side", [24, 36, 50, 80])
@pytest.mark.parametrize("hole", [0.08, 0.13])
def test_a_square_with_dark_holes_is_not_a_ball(side: int, hole: float) -> None:
    img = region()
    x0, y0 = 150 - side // 2, 150 - side // 2
    cv2.rectangle(img, (x0, y0), (x0 + side, y0 + side), 170, -1)
    _holes(img, x0, y0, x0 + side, y0 + side, hole * side / 2)
    assert find_spots(u8(img), 6.0, 60.0).spots == ()


@pytest.mark.parametrize("width", [20, 30])
def test_a_bar_with_dark_holes_is_not_a_ball(width: int) -> None:
    img = region()
    cv2.rectangle(img, (60, 150 - width // 2), (240, 150 + width // 2), 170, -1)
    _holes(img, 60, 150 - width // 2, 240, 150 + width // 2, 0.13 * width / 2)
    assert find_spots(u8(img), 6.0, 60.0).spots == ()


def _ring(r: int, inner: float) -> np.ndarray:
    img = region()
    cv2.circle(img, (150, 150), r, 170, -1, cv2.LINE_AA)
    cv2.circle(img, (150, 150), round(inner * r), 12, -1, cv2.LINE_AA)
    return u8(img)


@pytest.mark.parametrize("inner", [0.4, 0.5, 0.7])
@pytest.mark.parametrize("r", [18, 30, 40])
def test_a_ring_is_not_a_ball(r: int, inner: float) -> None:
    """A ring (a roll of tape, a washer): its hole is not filled (more than
    ``TEE_HOLE_MAX_FRACTION`` of the area of the region)."""
    assert find_spots(_ring(r, inner), 6.0, 60.0).spots == ()


@pytest.mark.parametrize("r", [18, 30, 40])
def test_a_disc_with_a_small_hole_is_a_ball(r: int) -> None:
    """The limit of the rule: a hole of 0.2 R (4 % of the area) is filled, as a mark."""
    [spot] = find_spots(_ring(r, 0.2), 6.0, 60.0).spots
    assert spot.r == pytest.approx(r, abs=1.0)


@pytest.mark.parametrize("gap", [2, 4])
@pytest.mark.parametrize("inner", [0.5, 0.7])
def test_a_ring_with_a_narrow_gap_is_not_a_ball(inner: float, gap: int) -> None:
    """A ring with a narrow gap: its inside is a dent with a narrow mouth, but much deeper
    than a mark (``TEE_DENT_MAX_DEPTH``)."""
    img = region()
    r = 30
    cv2.circle(img, (150, 150), r, 170, -1, cv2.LINE_AA)
    cv2.circle(img, (150, 150), round(inner * r), 12, -1, cv2.LINE_AA)
    cv2.rectangle(img, (150, 150 - gap // 2), (150 + r + 2, 150 + (gap + 1) // 2), 12, -1)
    assert find_spots(u8(img), 6.0, 60.0).spots == ()
