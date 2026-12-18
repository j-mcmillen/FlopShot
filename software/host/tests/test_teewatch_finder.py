"""Tee watcher: the ball finder of the search region, the still timer and the hint texts."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from flopshot.analysis.detect.regions import background_level
from flopshot.teewatch.finder import TEE_BACKGROUND_STEP, find_spots, percentile
from flopshot.teewatch.hints import (
    HINT_DARK,
    HINT_INTO_ZONE,
    HINT_MOVING,
    HINT_NO_BALL,
    HINT_SEVERAL,
    hint_for,
    move_hint,
)
from flopshot.teewatch.still import StillTimer


def region(seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return np.clip(rng.normal(12.0, 3.0, (300, 300)), 0, 255).astype(np.uint8)


def spots(img: np.ndarray, r_min: float = 6.0, r_max: float = 60.0) -> list[tuple[float, ...]]:
    return [(s.x, s.y, s.r) for s in find_spots(img, r_min, r_max).spots]


def test_one_disc_gives_centre_and_radius() -> None:
    img = region()
    cv2.circle(img, (150, 140), 18, 180, thickness=-1)
    [(x, y, r)] = spots(img)
    assert x == pytest.approx(150, abs=0.3)
    assert y == pytest.approx(140, abs=0.3)
    assert r == pytest.approx(18, abs=0.7)


def test_disc_on_a_tee_is_one_ball() -> None:
    img = region()
    cv2.circle(img, (150, 140), 18, 180, thickness=-1)
    cv2.rectangle(img, (147, 150), (153, 200), 140, thickness=-1)
    [(x, y, r)] = spots(img)
    assert (x, y) == pytest.approx((150, 140), abs=0.5)
    assert r == pytest.approx(18, abs=1.0)


def test_large_ball_on_a_wide_tee() -> None:
    img = region()
    cv2.circle(img, (150, 120), 40, 180, thickness=-1)
    cv2.rectangle(img, (144, 155), (156, 290), 150, thickness=-1)
    [(x, y, r)] = spots(img)
    assert (x, y) == pytest.approx((150, 120), abs=0.5)
    assert r == pytest.approx(40, abs=1.0)


def test_two_balls_that_touch_give_two_spots() -> None:
    img = region()
    cv2.circle(img, (130, 150), 18, 180, thickness=-1)
    cv2.circle(img, (166, 150), 18, 180, thickness=-1)
    found = sorted(spots(img))
    assert len(found) == 2
    assert found[0][0] == pytest.approx(130, abs=1.5)
    assert found[1][0] == pytest.approx(166, abs=1.5)


@pytest.mark.parametrize(
    "shape",
    [
        ((132, 132), (168, 168)),  # a square of the size of a ball
        ((50, 132), (250, 168)),  # a bar (club shaft, edge of the mat)
    ],
)
def test_not_round_shapes_are_not_balls(shape: tuple[tuple[int, int], tuple[int, int]]) -> None:
    img = region()
    cv2.rectangle(img, shape[0], shape[1], 180, thickness=-1)
    assert spots(img) == []


def test_radius_limits() -> None:
    small = region()
    cv2.circle(small, (150, 150), 4, 180, thickness=-1)
    assert spots(small) == []
    big = region()
    cv2.circle(big, (150, 150), 80, 180, thickness=-1)
    assert spots(big) == []
    assert spots(big, r_max=100.0) != []


def test_noise_and_flat_images_give_nothing() -> None:
    rng = np.random.default_rng(3)
    assert spots(rng.integers(0, 256, (300, 300)).astype(np.uint8)) == []
    assert spots(np.full((300, 300), 255, np.uint8)) == []
    assert spots(np.zeros((300, 300), np.uint8)) == []


def test_the_percentile_of_step_7_is_that_of_numpy() -> None:
    """``finder.percentile`` (a partial sort, issue #300) gives the value of ``np.percentile``."""
    rng = np.random.default_rng(300)
    for k in range(3000):
        values = rng.integers(0, 256, int(rng.integers(1, 2000))).astype(np.uint8)
        p = 95.0 if k % 2 else float(rng.uniform(0.0, 100.0))
        assert percentile(values, p) == float(np.percentile(values, p))


def test_the_background_is_that_of_background_level() -> None:
    """``find_spots`` calculates the value of ``regions.background_level`` with its own
    function (``finder.median_int``, issue #300). The two must give the same value: images
    of each size parity (an even and an odd number of samples), with a dark and a bright
    background, with many bright pixels, all one level, and the image sizes of the watcher."""
    rng = np.random.default_rng(54)
    images = [
        region(1),
        region(2)[:299, :297],
        np.full((40, 41), 255, np.uint8),
        np.zeros((7, 5), np.uint8),
        np.zeros((1, 1), np.uint8),
    ]
    for k in range(200):
        h, w = (int(v) for v in rng.integers(1, 500, 2))
        img = rng.normal(rng.uniform(0, 255), rng.uniform(0, 60), (h, w))
        if k % 3 == 0:
            cv2.circle(img, (w // 2, h // 2), max(1, min(h, w) // 3), 250.0, -1)
        images.append(np.clip(np.rint(img), 0, 255).astype(np.uint8))
    for img in images:
        expected = background_level(img, TEE_BACKGROUND_STEP)
        assert find_spots(img, 6.0, 60.0).background == expected, img.shape


def test_bad_image_raises() -> None:
    with pytest.raises(ValueError):
        find_spots(np.zeros((0, 0), np.uint8), 6, 60)
    with pytest.raises(ValueError):
        find_spots(np.zeros((10, 10), np.float32), 6, 60)


# --- still timer --------------------------------------------------------------------------------


def test_still_timer_counts_from_the_first_near_position() -> None:
    timer = StillTimer()
    assert timer.add(0.0, 100.0, 100.0, 2.0) == 0.0
    assert timer.add(0.5, 101.0, 100.0, 2.0) == pytest.approx(0.5)
    assert timer.add(1.0, 101.5, 100.5, 2.0) == pytest.approx(1.0)
    # A step of 3 px: the run starts again at this position.
    assert timer.add(1.5, 104.5, 100.5, 2.0) == 0.0
    assert timer.add(2.0, 104.0, 100.0, 2.0) == pytest.approx(0.5)


def test_still_timer_far_position_in_the_middle_cuts_the_run() -> None:
    timer = StillTimer()
    timer.add(0.0, 100.0, 100.0, 2.0)
    timer.add(0.1, 103.0, 100.0, 2.0)  # far from the first
    # Near the first again, but the position at 0.1 s was far: the run starts after it.
    assert timer.add(0.2, 100.5, 100.0, 2.0) == pytest.approx(0.0)
    assert timer.peek(0.3, 100.5, 100.0, 2.0) == pytest.approx(0.1)
    assert timer.peek(0.3, 110.0, 100.0, 2.0) == 0.0


def test_still_timer_keeps_the_start_of_a_long_run() -> None:
    timer = StillTimer()
    for i in range(1000):
        still = timer.add(i * 0.05, 100.0, 100.0, 2.0)
    assert still == pytest.approx(999 * 0.05)
    timer.clear()
    assert timer.add(60.0, 100.0, 100.0, 2.0) == 0.0


def test_still_timer_ignores_an_older_frame() -> None:
    timer = StillTimer()
    timer.add(1.0, 100.0, 100.0, 2.0)
    timer.add(2.0, 100.0, 100.0, 2.0)
    assert timer.add(1.5, 150.0, 100.0, 2.0) == 0.0
    assert timer.add(2.5, 100.0, 100.0, 2.0) == pytest.approx(1.5)


# --- hints --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("dx", "dy", "text"),
    [
        (12.2, 0.4, "Move the ball 12 mm left"),
        (-12.2, 0.0, "Move the ball 12 mm right"),
        (0.0, 7.6, "Move the ball 8 mm up"),
        (0.0, -7.6, "Move the ball 8 mm down"),
        (20.0, -5.0, "Move the ball 20 mm left and 5 mm down"),
        (1.0, -1.2, HINT_INTO_ZONE),
    ],
)
def test_move_hint(dx: float, dy: float, text: str) -> None:
    assert move_hint(dx, dy) == text


def test_hint_for_each_state() -> None:
    assert hint_for("placed", (1.0, 1.0)) == ""
    assert hint_for("off", None) == ""
    assert hint_for("no_ball", None) == HINT_NO_BALL == "Put a ball on the tee"
    assert hint_for("moving", (1.0, 1.0)) == HINT_MOVING == "Keep the ball still"
    assert hint_for("several", None) == HINT_SEVERAL == "More than one ball in the zone"
    assert hint_for("dark", None) == HINT_DARK == "No light in the tee zone"
    assert hint_for("outside", (30.0, 0.0)) == "Move the ball 30 mm left"
    assert hint_for("outside", None) == HINT_INTO_ZONE
    assert hint_for("stale", None, "b") == "No frames from camera B"
