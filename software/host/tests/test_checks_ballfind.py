"""Ball finder of the first check set: synthetic images, noise, JPEG input and timing."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator

import core_set
import cv2
import numpy as np
import pytest

from flopshot.core import ballfind
from flopshot.core.ballfind import (
    BALL_MAX_POSITIONS,
    BALL_MIN_MOMENT_RATIO,
    BALL_MIN_SEPARATION_PX,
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


@pytest.mark.parametrize("name", core_set.names("shot", "flight-"))
def test_count_and_places_of_the_ball_images_of_a_rendered_shot(name: str) -> None:
    # Frames of the core set of frames (tests/core_set.py): a ball at rest and two moving
    # ball images, default profile, 0.5 m and 0.7 m. The finder gives the centre of the
    # bright area, which is some pixels from the centre of the outline (the side of the ball
    # away from the strobe is darker): 6.0 px at most in these frames.
    scene = core_set.scene(name)
    for cam in ("a", "b"):
        truth = [scene.at_rest(cam), *scene.moving(cam)]
        result = find_balls(scene.images[cam])
        assert result.count == len(truth) == 3
        for p in truth:
            assert p is not None
            nearest = min(
                ((x - p.outline_x_px) ** 2 + (y - p.outline_y_px) ** 2) ** 0.5
                for x, y in result.positions
            )
            assert nearest <= 8.0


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


def ring_with_dot(dot_offset_px: int) -> np.ndarray:
    """A bright ring with a bright dot near its centre: two separate round blobs whose centres
    are nearer than BALL_MIN_SEPARATION_PX (for example a lamp in a round reflector)."""
    img = np.full((H, W), 6, np.uint8)
    cv2.circle(img, (600, 400), 30, 200, thickness=-1)
    cv2.circle(img, (600, 400), 14, 6, thickness=-1)
    cv2.circle(img, (600 + dot_offset_px, 400), 6, 200, thickness=-1)
    return img


def test_separate_blobs_nearer_than_the_separation_are_one_position(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # This exercises the merge in distinct_positions with the real constant: two separate components
    # (the ring and the dot) with centres 3 px apart.
    assert BALL_MIN_SEPARATION_PX > 3
    img = ring_with_dot(3)
    result = find_balls(img)
    assert result.bright_blobs == 2
    assert result.round_blobs == 2
    assert result.count == 1
    assert result.positions[0] == pytest.approx((600.0, 400.0), abs=0.5)  # the ring is larger
    monkeypatch.setattr(ballfind, "BALL_MIN_SEPARATION_PX", 0.0)
    assert find_balls(img).count == 2


def test_distinct_keeps_far_points_and_stops_after_the_limit() -> None:
    d = BALL_MIN_SEPARATION_PX
    points = [(0.0, 0.0), (d * 0.9, 0.0), (d * 1.1, 0.0), (0.0, d * 0.5)]
    assert ballfind.distinct_positions(points) == [(0.0, 0.0), (d * 1.1, 0.0)]
    made: list[int] = []

    def lazy() -> Iterator[tuple[float, float]]:
        for k in range(100):
            made.append(k)
            yield (k * 2 * d, 0.0)

    assert len(ballfind.distinct_positions(lazy())) == BALL_MAX_POSITIONS + 1
    assert len(made) == BALL_MAX_POSITIONS + 1  # the points after the stop are not made


@pytest.mark.parametrize("angle", [0, 15, 30, 45, 60, 90, 135])
@pytest.mark.parametrize("axes", [(36, 18), (30, 15), (44, 22)])
def test_rotated_ellipses_are_not_round(axes: tuple[int, int], angle: int) -> None:
    # 2:1 ellipses: the eigenvalue ratio of the second moments is 0.25 at all angles. At 45
    # degrees the bounding box is a square, so only the moment test refuses them (review B4).
    img = np.full((H, W), 6, np.uint8)
    for k in range(3):
        cv2.ellipse(img, (300 + k * 200, 400), axes, angle, 0, 360, 200, thickness=-1)
    result = find_balls(img)
    assert result.count == 0


def test_moment_test_refuses_an_ellipse_that_the_bounding_box_accepts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    img = np.full((H, W), 6, np.uint8)
    for k in range(3):
        cv2.ellipse(img, (300 + k * 200, 400), (36, 18), 45, 0, 360, 200, thickness=-1)
    assert find_balls(img).round_blobs == 3  # the bounding-box limits accept them
    assert find_balls(img).count == 0
    monkeypatch.setattr(ballfind, "BALL_MIN_MOMENT_RATIO", 0.0)
    assert find_balls(img).count == 3


@pytest.mark.parametrize(("ratio", "count"), [(1.0, 1), (1.2, 1), (1.6, 0), (2.0, 0)])
def test_moment_ratio_limit(ratio: float, count: int) -> None:
    # Eigenvalue ratio = (short / long axis) squared. BALL_MIN_MOMENT_RATIO 0.6 accepts an axis
    # ratio down to approximately 0.77.
    assert BALL_MIN_MOMENT_RATIO == 0.6
    img = np.full((H, W), 6, np.uint8)
    cv2.ellipse(img, (600, 400), (round(18 * ratio), 18), 45, 0, 360, 200, thickness=-1)
    assert find_balls(img).count == count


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


@pytest.mark.parametrize("shape", [(0, 5, 3), (5, 0, 3), (0, 5, 1), (0, 0)])
def test_decode_image_of_an_empty_array_is_none(shape: tuple[int, ...]) -> None:
    # Review B2: an empty 3-channel array made cv2.cvtColor raise.
    assert decode_image(np.zeros(shape, np.uint8)) is None


def best_time(run: Callable[[], object], limit_s: float, max_runs: int = 20) -> float:
    """The shortest time of up to ``max_runs`` runs; stops at the first run under
    ``limit_s``. Other processes on a busy computer make single runs slow: one run without
    them is sufficient to show that the code is in its time limit."""
    best = float("inf")
    for _ in range(max_runs):
        t0 = time.perf_counter()
        run()
        best = min(best, time.perf_counter() - t0)
        if best < limit_s:
            break
    return best


def test_time_for_one_1280x800_image() -> None:
    """Design section 7.1: all checks in less than 0.1 s. Target for one image: 50 ms.
    The best of up to 20 runs (``best_time``), for a busy computer."""
    img = frame(THREE, club=(450, 470))
    rng = np.random.default_rng(5)
    img = np.clip(img.astype(np.int16) + rng.integers(-5, 6, img.shape), 0, 255).astype(np.uint8)
    find_balls(img)  # warm up OpenCV (the first call loads code)
    best = best_time(lambda: find_balls(img), 0.050)
    assert best < 0.050, f"find_balls took {best * 1000:.1f} ms"


def test_time_with_very_many_blobs_that_fail_the_moment_test() -> None:
    """Worst case for the moment test: thousands of rotated ellipses pass the bounding-box
    limits, and each one gets the moment test (approximately 22 ms on the development PC; a
    normal image takes approximately 3 ms). Limit: the time budget of all checks, design
    section 7.1, so that a slow CI machine does not fail the test. The best of up to 20 runs
    (``best_time``): with 3 runs the test failed on a busy computer (138 ms). A computer
    that is busy all the time (all cores at 100 %) can still make each run slow."""
    img = np.full((H, W), 6, np.uint8)
    for y in range(16, H - 16, 16):
        for x in range(16, W - 16, 16):
            cv2.ellipse(img, (x, y), (6, 3), 45, 0, 360, 200, thickness=-1)
    result = find_balls(img)
    best = best_time(lambda: find_balls(img), 0.100)
    assert result.round_blobs > 3000
    assert result.count == 0
    assert best < 0.100, f"find_balls took {best * 1000:.1f} ms"
