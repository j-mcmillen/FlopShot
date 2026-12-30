"""The faster steps of the tee watcher (issue #604) give exactly the result of the slow steps.

The tee watcher decides if the strobe may arm, thus a faster step must not change a spot, a level
or a state. Each test compares with a reference: the step as it was before issue #604.
"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from flopshot.teewatch import finder


@pytest.fixture(autouse=True)
def same_distances(monkeypatch: pytest.MonkeyPatch) -> None:
    """One result of ``cv2.distanceTransform`` for the same input: OpenCV gives values that differ
    by up to 1e-6 from run to run (capture-app-design.md, 18.2), which can change the sequence of
    two discs of the same size."""
    real = cv2.distanceTransform
    kept: dict[tuple[object, ...], np.ndarray] = {}

    def distances(src: np.ndarray, kind: int, size: int) -> np.ndarray:
        key = (src.shape, src.tobytes(), kind, size)
        if key not in kept:
            kept[key] = real(src, kind, size)
        return kept[key].copy()

    monkeypatch.setattr(cv2, "distanceTransform", distances)


# --- the dark image --------------------------------------------------------------------------


def _slow_find_spots(image: np.ndarray, r_min: float, r_max: float) -> finder.FindResult:
    """``find_spots`` with a bright pixel in each image that the fast steps ask about."""

    def bright_somewhere(*_: object) -> tuple[float, float, tuple[int, int], tuple[int, int]]:
        return 0.0, 256.0, (0, 0), (0, 0)

    real = cv2.minMaxLoc
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(cv2, "minMaxLoc", lambda a: bright_somewhere() if a is image else real(a))
        patch.setattr(cv2, "countNonZero", lambda _: 1)
        return finder.find_spots(image, r_min, r_max)


def test_the_box_filter_gives_no_value_above_the_maximum() -> None:
    """All sums of 9 pixels: the rounded mean never decreases with the sum, and 9 equal pixels
    give their value. Thus a mean of pixels up to M is M at most."""
    k = finder.TEE_BLUR_PX
    sums = np.arange(9 * 255 + 1)
    tiles = np.zeros((k, k * sums.size), np.uint8)
    for i in range(k * k):  # the pixels of tile n have the sum n
        tiles[i // k, i % k :: k] = (sums + i) // (k * k)
    means = cv2.blur(tiles, (k, k))[1, 1::k].astype(int)
    assert (np.diff(means) >= 0).all()
    assert (means[::9] == np.arange(256)).all()
    rng = np.random.default_rng(1)
    for h, w in [(1, 1), (1, 2), (2, 1), (1, 40), (40, 1), (2, 2), (3, 3), (17, 33), (40, 70)]:
        for high in (1, 20, 21, 50, 128, 255):
            image = rng.integers(0, high + 1, (h, w), dtype=np.uint8)
            assert cv2.blur(image, (k, k)).max() <= image.max()


def test_the_edge_of_a_region_does_not_use_the_pixels_outside_it() -> None:
    """The search image is a part of the camera image: bright pixels beside it do not count."""
    whole = np.full((60, 80), 255, np.uint8)
    whole[10:50, 20:60] = 5
    part = whole[10:50, 20:60]
    assert cv2.blur(part, (3, 3)).max() == 5
    assert finder.find_spots(part, 6.0, 60.0) == finder.FindResult((), 5.0, 35)


@pytest.mark.parametrize("background", [0, 5, 40, 220, 224, 225, 226, 255])
def test_the_levels_at_the_threshold(background: int) -> None:
    """A disc one grey level below, at and above the threshold, also with one bright pixel."""
    threshold = finder.find_spots(np.full((80, 90), background, np.uint8), 6.0, 60.0).threshold
    for level in range(max(0, threshold - 2), min(255, threshold + 2) + 1):
        for radius in (0, 1, 7, 12):
            image = np.full((80, 90), background, np.uint8)
            cv2.circle(image, (44, 38), radius, level, thickness=-1)
            fast = finder.find_spots(image, 6.0, 60.0)
            assert fast == _slow_find_spots(image, 6.0, 60.0)
            if radius != 7:  # the blur makes the smallest ball image too small at some levels
                ball = level >= threshold and radius == 12 and threshold < 255
                assert bool(fast.spots) == ball


def _drawn(rng: np.random.Generator) -> np.ndarray:
    """A random scene: noise, and discs, squares, tees and dark dots with random levels."""
    h, w = (int(v) for v in rng.integers(40, 150, 2))
    base = int(rng.choice([0, 0, 4, 12, 60, 215, 224, 230]))
    image = np.full((h, w), float(base))
    for _ in range(int(rng.integers(0, 5))):
        x, y, r = int(rng.integers(0, w)), int(rng.integers(0, h)), int(rng.integers(1, 26))
        level = float(rng.choice([base + 28, base + 30, base + 32, base + 90, 255]))
        if rng.random() < 0.7:
            cv2.circle(image, (x, y), r, level, thickness=-1)
            if rng.random() < 0.5:
                cv2.rectangle(image, (x - r // 5, y), (x + r // 5, y + 2 * r), level, -1)
            for _ in range(int(rng.integers(0, 4))):
                dx, dy = (int(v) for v in rng.integers(-r, r + 1, 2))
                cv2.circle(image, (x + dx, y + dy), max(1, r // 7), base, thickness=-1)
        else:
            cv2.rectangle(image, (x, y), (x + r, y + int(rng.integers(1, 30))), level, -1)
    image += rng.normal(0.0, float(rng.choice([0.0, 1.0, 3.0, 12.0])), (h, w))
    return np.clip(np.rint(image), 0, 255).astype(np.uint8)


def test_random_scenes_give_the_same_spots() -> None:
    rng = np.random.default_rng(604)
    dark = balls = 0
    for _ in range(300):
        image = _drawn(rng)
        r_min = float(rng.choice([2.0, 6.0, 9.7]))
        r_max = r_min + float(rng.choice([6.0, 50.0]))
        fast = finder.find_spots(image, r_min, r_max)
        assert fast == _slow_find_spots(image, r_min, r_max)
        dark += int(image.max() < fast.threshold)
        balls += bool(fast.spots)
    assert dark > 30 and balls > 30  # the scenes have the two cases
