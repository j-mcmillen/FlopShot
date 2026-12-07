"""Ball finder of the first check set: synthetic images, noise, JPEG input and timing."""

from __future__ import annotations

import time

import cv2
import numpy as np
import pytest

from flopshot.core import ballfind
from flopshot.core.ballfind import (
    BALL_MAX_POSITIONS,
    decode_image,
    find_balls,
)

H, W = 800, 1280


def frame(
    balls: list[tuple[int, int]],
    *,
    radius: int = 18,
    level: int = 200,
    background: int = 6,
    club: tuple[int, int] | None = None,
) -> np.ndarray:
    """Dark frame with bright discs (ball images) and, optionally, a long club-face bar."""
    img = np.full((H, W), background, np.uint8)
    for x, y in balls:
        cv2.circle(img, (x, y), radius, level, thickness=-1)
    if club is not None:
        cx, cy = club
        cv2.rectangle(img, (cx - 60, cy - 12), (cx + 60, cy + 12), 150, thickness=-1)
    return img


THREE = [(500, 430), (580, 418), (660, 406)]


@pytest.mark.parametrize(
    ("balls", "expected"),
    [([], 0), (THREE[:1], 1), (THREE[:2], 2), (THREE, 3)],
)
def test_count_of_discs(balls: list[tuple[int, int]], expected: int) -> None:
    result = find_balls(frame(balls))
    assert result.count == expected
    for (x, y), (px, py) in zip(sorted(balls), sorted(result.positions), strict=True):
        assert abs(px - x) < 1.5 and abs(py - y) < 1.5


def test_ball_that_does_not_move_gives_one_position() -> None:
    # Three flashes on a ball that does not move: the images are at the same place.
    img = frame([(600, 400)])
    img2 = frame([(601, 401)])
    both = np.maximum(img, img2)
    assert find_balls(both).count == 1


def test_close_blobs_are_one_position(monkeypatch: pytest.MonkeyPatch) -> None:
    # Two separate round blobs with centres nearer than the minimum distance: one position.
    img = frame([(600, 400), (650, 400)])
    assert find_balls(img).count == 2
    monkeypatch.setattr(ballfind, "BALL_MIN_SEPARATION_PX", 60.0)
    result = find_balls(img)
    assert result.round_blobs == 2
    assert result.count == 1


def test_club_bar_is_not_round() -> None:
    result = find_balls(frame([], club=(600, 460)))
    assert result.bright_blobs == 1
    assert result.round_blobs == 0
    assert result.count == 0


def test_balls_with_club_bar() -> None:
    result = find_balls(frame(THREE[1:], club=(450, 470)))
    assert result.count == 2


def test_too_small_and_too_large_blobs_are_not_balls() -> None:
    assert find_balls(frame([(300, 300)], radius=2)).count == 0
    assert find_balls(frame([(640, 400)], radius=150)).count == 0


def test_square_is_not_round() -> None:
    img = np.full((H, W), 6, np.uint8)
    img[300:340, 300:340] = 200
    assert find_balls(img).count == 0


def test_background_level_moves_the_threshold() -> None:
    dark = find_balls(frame(THREE, background=6))
    bright = find_balls(frame(THREE, background=100, level=220))
    assert bright.threshold > dark.threshold
    assert bright.count == 3


def test_dim_blobs_under_the_threshold_are_not_seen() -> None:
    assert find_balls(frame(THREE, level=30)).count == 0


@pytest.mark.parametrize("kind", ["uniform", "gauss", "black", "white"])
def test_noise_and_flat_images_give_no_ball(kind: str) -> None:
    rng = np.random.default_rng(3)
    if kind == "uniform":
        img = rng.integers(0, 256, (H, W), dtype=np.uint8)
    elif kind == "gauss":
        img = np.clip(rng.normal(20, 10, (H, W)), 0, 255).astype(np.uint8)
    elif kind == "black":
        img = np.zeros((H, W), np.uint8)
    else:
        img = np.full((H, W), 255, np.uint8)
    assert find_balls(img).count < 2


def test_balls_in_gaussian_noise() -> None:
    rng = np.random.default_rng(4)
    noise = np.clip(rng.normal(0, 8, (H, W)), -50, 50)
    img = np.clip(frame(THREE).astype(np.float64) + noise, 0, 255).astype(np.uint8)
    assert find_balls(img).count == 3


def test_many_round_objects_stop_after_the_limit() -> None:
    spots = [(100 + 70 * (k % 15), 100 + 80 * (k // 15)) for k in range(30)]
    result = find_balls(frame(spots, radius=12))
    assert result.count == BALL_MAX_POSITIONS + 1


def test_find_balls_refuses_a_wrong_image() -> None:
    with pytest.raises(ValueError):
        find_balls(np.zeros((10, 10), np.uint16))
    with pytest.raises(ValueError):
        find_balls(np.zeros((10, 10, 3), np.uint8))
    with pytest.raises(ValueError):
        find_balls(np.zeros((0, 0), np.uint8))


def test_decode_image() -> None:
    img = frame(THREE)
    assert decode_image(img) is img
    ok, jpeg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    assert ok
    decoded = decode_image(jpeg.tobytes())
    assert decoded is not None and decoded.shape == (H, W) and decoded.dtype == np.uint8
    assert find_balls(decoded).count == 3
    bgr = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    decoded_bgr = decode_image(bgr)
    assert decoded_bgr is not None and decoded_bgr.shape == (H, W)
    assert decode_image(img[:, :, None]) is not None
    assert decode_image(b"") is None
    assert decode_image(b"not a jpeg") is None
    assert decode_image(img.astype(np.uint16)) is None
    assert decode_image(np.zeros((2, 2, 2, 2), np.uint8)) is None


def test_time_for_one_1280x800_image() -> None:
    """Design section 7.1: all checks in less than 0.1 s. Target for one image: 50 ms."""
    img = frame(THREE, club=(450, 470))
    rng = np.random.default_rng(5)
    img = np.clip(img.astype(np.int16) + rng.integers(-5, 6, img.shape), 0, 255).astype(np.uint8)
    find_balls(img)  # warm up OpenCV (the first call loads code)
    best = float("inf")
    for _ in range(5):
        t0 = time.perf_counter()
        find_balls(img)
        best = min(best, time.perf_counter() - t0)
    assert best < 0.050, f"find_balls took {best * 1000:.1f} ms"
