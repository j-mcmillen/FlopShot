"""Tee watcher detector: regression tests of the third app review (final check findings F1,
F2 and F4; the reviewer's scenes of final/exp/d_crash.py, d_keep.py and d_stem_scan.py)."""

from __future__ import annotations

import math
from collections.abc import Iterable

import cv2
import numpy as np
import pytest

from flopshot.teewatch import TeeWatchConfig, TeeWatcher, TeeZone
from flopshot.teewatch.finder import TEE_STEM_MAX_LENGTH, extra_area, find_spots

W, H = 640, 400
ZONE = TeeZone(320, 200, 40)
BALL = (322.0, 198.0)
R = 18


def _base(level: float = 20.0) -> np.ndarray:
    return np.full((H, W), level)


def _ball(img: np.ndarray, at: tuple[float, float] = BALL, level: float = 160.0) -> None:
    cv2.circle(img, (round(at[0] * 16), round(at[1] * 16)), R * 16, level, -1, cv2.LINE_AA, 4)


def _fin(img: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """``img`` with camera noise (sigma 2), as 8-bit grey. In place (fewer large temporary
    arrays); the result is the same as ``clip(rint(img + noise))``."""
    noisy = rng.normal(0.0, 2.0, img.shape)
    noisy += img
    np.rint(noisy, out=noisy)
    np.clip(noisy, 0, 255, out=noisy)
    return noisy.astype(np.uint8)


def _stream(frames: Iterable[np.ndarray], seed: int = 1) -> list[str]:
    """Stream frames (20 Hz) of camera A with the reference radius 18 px: the states."""
    rng = np.random.default_rng(seed)
    w = TeeWatcher(TeeWatchConfig(zones={"a": ZONE}, ball_r_ref_px={"a": 18.0}, lit=False))
    states = []
    for i, img in enumerate(frames):
        w.feed("a", i * 0.05, _fin(img, rng), None)
        states.append(w.status(i * 0.05).state)
    return states


# ---------------------------------------------------------------- F1: the finder


@pytest.mark.parametrize(
    ("lo", "hi"), [(13.5, 23.4), (6.0, 60.0)], ids=["reference 18", "no reference"]
)
def test_f1_a_disc_at_the_edge_of_the_radius_range_does_not_raise(lo: float, hi: float) -> None:
    """F1: ``_region_spots`` peeled the region of the caller; the retry at half level then
    took a percentile of no pixels (IndexError) for a disc just outside the radius range."""
    for r in [*np.arange(lo - 2.0, lo + 0.6, 0.25), *np.arange(hi - 0.5, hi + 3.1, 0.25)]:
        for seed in range(3):
            img = _base()
            cv2.circle(img, (322 * 16, 198 * 16), round(r * 16), 160.0, -1, cv2.LINE_AA, 4)
            find_spots(_fin(img, np.random.default_rng(seed))[100:300, 220:420], lo, hi)


def test_f1_the_finder_does_not_change_the_region_that_it_retries() -> None:
    """The retry at half level uses the whole region (a ball with dimmer specks around it):
    the ball is found."""
    img = _base()
    rng = np.random.default_rng(3)
    specks = (rng.random((H, W)) < 0.05).astype(np.float64)
    img += cv2.dilate(specks, np.ones((3, 3))) * 60.0
    _ball(img)
    found = find_spots(_fin(img, np.random.default_rng(1))[100:300, 220:420], 13.5, 23.4)
    assert len(found.spots) == 1 and found.spots[0].r == pytest.approx(R, abs=1.5)


# ---------------------------------------------------------------- F2: the keep rule


def _hand(img: np.ndarray, level: float) -> None:
    c = (round(BALL[0]) + 10, round(BALL[1]) - 25)
    cv2.ellipse(img, c, (70, 55), 0, 0, 360, level, -1)
    cv2.rectangle(img, (c[0] - 30, 0), (c[0] + 30, c[1]), level, -1)


@pytest.mark.parametrize("fraction", [0.4, 0.55, 0.65, 0.8, 1.0])
def test_f2_a_hand_over_the_tee_ends_placed(fraction: float) -> None:
    """F2: a hand over the placed ball, then the ball goes with the hand and the hand stays.
    The keep rule held "placed" while the hand kept the ball image bright; now it needs a
    part of the ring around the ball dark."""
    level = 20.0 + 140.0 * fraction

    def frame(i: int) -> np.ndarray:
        img = _base()
        if i < 50:  # 2.5 s: the ball alone
            _ball(img)
        elif i < 60:  # 0.5 s: the hand over the ball
            _ball(img)
            _hand(img, level)
            _ball(img, level=max(160.0, level))
        elif i < 140:  # the ball is in the hand; the hand stays over the tee
            _hand(img, level)
        return img

    states = _stream(frame(i) for i in range(140))
    assert states[45] == "placed"
    assert "placed" not in states[62:], states


# The club at address and the takeaway: tests/test_teewatch_fix2.py (they must still pass).


# ---------------------------------------------------------------- F4: the stem rule


def _stem(img: np.ndarray, width: float, length: float, tilt: float = 0.0) -> None:
    """A bright vertical bar from the ball centre down: ``width`` and ``length`` in px."""
    half = width / 2.0
    dx = math.tan(math.radians(tilt)) * length
    x, y = BALL
    pts = np.array(
        [[x - half, y], [x + half, y], [x + half + dx, y + length], [x - half + dx, y + length]]
    )
    cv2.fillPoly(img, [np.rint(pts * 16).astype(np.int32)], 110.0, cv2.LINE_AA, 4)


@pytest.mark.parametrize("width", [0.6, 0.8, 1.0])
@pytest.mark.parametrize("tilt", [0, 15, 30])
def test_f4_a_still_finger_below_the_ball_is_not_a_tee(width: float, tilt: int) -> None:
    """F4: one still finger (0.65 R to 1.0 R wide) below the ball was traced as a tee stem:
    "placed"."""

    def frame() -> np.ndarray:
        img = _base()
        _stem(img, width * R, 90.0, tilt)
        _ball(img)
        return img

    assert "placed" not in _stream(frame() for _ in range(40))


@pytest.mark.parametrize(
    "rects",
    [[(-15, 10, -4, 90), (4, 10, 15, 90)], [(-8, 10, 8, 60), (-50, 60, 50, 120)]],
    ids=["two fingers", "finger and palm"],
)
def test_f4_fingers_from_below_are_not_a_tee(rects: list[tuple[int, int, int, int]]) -> None:
    def frame() -> np.ndarray:
        img = _base()
        bx, by = round(BALL[0]), round(BALL[1])
        for x0, y0, x1, y1 in rects:
            cv2.rectangle(img, (bx + x0, by + y0), (bx + x1, by + y1), 110.0, -1)
        _ball(img)
        return img

    assert "placed" not in _stream(frame() for _ in range(40))


@pytest.mark.parametrize("width", [0.3, 0.5, 0.7, 0.9])
@pytest.mark.parametrize(("length", "level"), [(30, 140.0), (45, 110.0), (60, 90.0)])
def test_f4_a_tee_is_still_placed(width: float, length: int, level: float) -> None:
    """The reviewer's tee scan (d_stem_scan.py): tees 0.3 R to 0.9 R wide, 30 to 60 px from
    the ball centre (up to 2.3 R below the ball)."""

    def frame() -> np.ndarray:
        img = _base()
        half = width * R / 2.0
        x, y = BALL
        pts = np.array(
            [[x - half, y], [x + half, y], [x + half, y + length], [x - half, y + length]]
        )
        cv2.fillPoly(img, [np.rint(pts * 16).astype(np.int32)], level, cv2.LINE_AA, 4)
        _ball(img)
        return img

    assert _stream(frame() for _ in range(30))[-1] == "placed"


def test_f4_a_tee_of_a_ball_at_the_bottom_of_the_zone_is_placed() -> None:
    """The search region goes farther below the zone: the tee of a ball at the bottom of the
    zone (2 R below the ball) does not reach its edge."""
    at = (ZONE.cx, ZONE.cy + ZONE.r - 4.0)

    def frame() -> np.ndarray:
        img = _base()
        half = 0.8 * R / 2.0
        x, y = at
        bottom = y + R + 2.0 * R
        pts = np.array([[x - half, y], [x + half, y], [x + half, bottom], [x - half, bottom]])
        cv2.fillPoly(img, [np.rint(pts * 16).astype(np.int32)], 110.0, cv2.LINE_AA, 4)
        _ball(img, at)
        return img

    assert _stream(frame() for _ in range(30))[-1] == "placed"


def _comp(length: float, width: float = 0.8 * R, pad: int = 40) -> tuple[np.ndarray, object]:
    """A region box (one dark pixel around it) of a ball with a stem below it."""
    size = round(2 * R + length + pad)
    comp = np.zeros((size, 2 * R + 2 * pad), np.uint8)
    cx, cy = R + pad, R + 2
    cv2.circle(comp, (cx, cy), R, 1, -1)
    cv2.rectangle(
        comp, (round(cx - width / 2), cy), (round(cx + width / 2), round(cy + R + length)), 1, -1
    )
    from flopshot.teewatch.finder import Spot

    return comp, Spot(float(cx), float(cy), float(R))


def test_f4_the_length_and_the_edge_rule_of_the_stem() -> None:
    """``extra_area``: a stem up to ``TEE_STEM_MAX_LENGTH`` R below the ball is a tee (not
    counted); a longer stem, or a stem at the bottom edge of the searched image, counts."""
    short, spot = _comp(2.0 * R)
    assert extra_area(short, [spot]) <= 0.05 * math.pi * R * R
    long, spot = _comp((TEE_STEM_MAX_LENGTH + 0.5) * R)
    assert extra_area(long, [spot]) > 0.3 * math.pi * R * R
    # The same short stem when the box ends at the bottom edge of the image.
    edge = short[: round(spot.y + 3 * R) + 2].copy()
    edge[-1] = 0
    assert extra_area(edge, [spot], (False, False, False, True)) > 0.3 * math.pi * R * R
    assert extra_area(edge, [spot], (True, True, True, False)) <= 0.05 * math.pi * R * R
