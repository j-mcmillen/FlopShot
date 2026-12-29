"""Tests of the finder for dim ball images of a stream window (vision-design.md section 7.3, step
14; issue #562). The pictures are synthetic. Their properties are the measured ones of 13 real
shots: a ball level of 13 to 37 grey levels on a background of 0 to 2, an outline with a gradient
of 1.8 to 3.1 grey levels for each pixel, 2 or 3 images in a frame, images that touch, a bright ball
at rest and a club. The renderer is not the model of the finder: it has a simple sphere without a
lens."""

from __future__ import annotations

import dataclasses
import math
from typing import Any

import cv2
import numpy as np
import pytest

from flopshot.analysis.detect import ClassicDetector, DetectContext, dimball

SHAPE = (800, 1280)
R_MIN, R_MAX = 38.6, 66.9
#: The light that the black level of the camera hides (grey levels).
BLACK = 7.0


def picture(
    *balls: tuple[float, float, float, float],
    light: tuple[float, float] = (0.25, -0.15),
    cover: tuple[tuple[int, int, int, int], float] | None = None,
    noise: float = 0.8,
    seed: int = 1,
) -> np.ndarray:
    """A frame with the ball images ``(x, y, r, level)``. ``cover``: a box (x0, y0, x1, y1) of a
    club in front of the balls and its grey level."""
    yy, xx = np.mgrid[: SHAPE[0], : SHAPE[1]].astype(float)
    total = np.full(SHAPE, 1.0)
    lx, ly = light
    lz = math.sqrt(1.0 - lx * lx - ly * ly)
    for x, y, r, level in balls:
        u, v = (xx - x) / r, (yy - y) / r
        w = np.sqrt(np.maximum(1.0 - u * u - v * v, 0.0))
        total += level_light(level) * np.where(
            u * u + v * v < 1.0, np.maximum(lx * u + ly * v + lz * w, 0.0) ** 1.4, 0.0
        )
    if cover is not None:
        (x0, y0, x1, y1), grey = cover
        total[y0:y1, x0:x1] = grey + BLACK
    total = cv2.GaussianBlur(total, (0, 0), 0.8)
    total += np.random.default_rng(seed).normal(0.0, noise, SHAPE)
    return np.clip(np.rint(total - BLACK), 0, 255).astype(np.uint8)


def level_light(level: float) -> float:
    return level + BLACK


def context(stream_flashes: int, flash_count: int = 3) -> DetectContext:
    return DetectContext("a", 0, flash_count, R_MIN, R_MAX, None, None, stream_flashes)


def detect(image: np.ndarray, flashes: int = 3) -> Any:
    return ClassicDetector().detect(image, context(flashes))


def match(found: Any, balls: Any, tolerance: float = 4.0) -> list[Any]:
    """The found image of each true ball. Each true ball is found, and there is no other image."""
    assert len(found) == len(balls), [(b.x, b.y, b.r) for b in found]
    out = []
    for x, y, r, _ in balls:
        near = min(found, key=lambda b: math.hypot(b.x - x, b.y - y))
        assert math.hypot(near.x - x, near.y - y) < tolerance
        assert abs(near.r - r) < tolerance
        out.append(near)
    return out


@pytest.mark.parametrize("level", [13.0, 20.0, 28.0, 37.0])
def test_a_dim_ball_is_found(level: float) -> None:
    ball = (640.3, 402.7, 46.0, level)
    image = picture(ball)
    assert ClassicDetector().detect(image, context(0)).balls == ()
    out = detect(image)
    assert out.status == "ok"
    (b,) = match(out.balls, [ball], 2.5)
    assert b.refined and not b.merged and b.saturated_fraction == 0.0
    assert 0.0 < b.confidence <= 1.0
    # The uncertainty is not too small for the error and is still useful.
    assert math.hypot(b.x - ball[0], b.y - ball[1]) < 3.0 * b.centre_sigma_px
    assert abs(b.r - ball[2]) < 3.0 * b.r_sigma_px
    assert b.centre_sigma_px < 4.0 and b.r_sigma_px < 5.0


def test_the_pictures_have_the_measured_gradient() -> None:
    """The outline is as weak as in the real images (measured in the same way: the largest falling
    edge of each line from the centre, without smoothing; the median of the lines)."""
    for level, low, high in ((13.0, 1.3, 2.2), (37.0, 2.5, 3.5)):
        image = picture((640.0, 400.0, 46.0, level)).astype(float)
        gy, gx = np.gradient(image)
        steep = np.hypot(gx, gy)
        lines = [
            max(
                steep[round(400 + q * math.sin(t)), round(640 + q * math.cos(t))]
                for q in range(34, 50)
            )
            for t in np.linspace(0.0, 2.0 * math.pi, 90, endpoint=False)
        ]
        assert low < float(np.median(lines)) < high


@pytest.mark.parametrize("r", [41.0, 51.0, 60.0])
@pytest.mark.parametrize("light", [(0.0, 0.0), (0.4, -0.1), (-0.35, 0.2)])
def test_the_side_light_does_not_move_the_circle(r: float, light: tuple[float, float]) -> None:
    ball = (500.0, 300.0, r, 25.0)
    match(detect(picture(ball, light=light)).balls, [ball], 3.0)


def test_two_and_three_images_that_touch() -> None:
    for gap in (62.0, 80.0, 96.0):
        balls = [(500.0 + k * gap, 420.0 - 0.3 * k * gap, 46.0, 24.0 - 3 * k) for k in range(3)]
        for n in (2, 3):
            out = match(detect(picture(*balls[:n])).balls, balls[:n], 5.0)
            touch = math.hypot(gap, 0.3 * gap) < 92.0
            assert all(b.merged for b in out) or not touch


def test_a_bright_ball_at_rest_beside_the_dim_image() -> None:
    rest, moving = (600.0, 500.0, 46.0, 120.0), (684.0, 470.0, 46.0, 22.0)
    image = picture(rest, moving)
    without = ClassicDetector().detect(image, context(0)).balls
    assert len(without) == 1
    out = match(detect(image).balls, [rest, moving], 4.0)
    # The observation of the other steps does not change, but it now touches a different image.
    assert dataclasses.replace(out[0], merged=without[0].merged) == without[0]
    assert out[0].merged and out[1].merged


def test_a_club_that_hides_a_part_of_the_ball() -> None:
    ball = (640.0, 400.0, 46.0, 28.0)
    image = picture(ball, cover=((600, 330, 622, 800), 150.0))
    near = min(detect(image).balls, key=lambda b: math.hypot(b.x - 640, b.y - 400))
    error = math.hypot(near.x - 640, near.y - 400)
    assert error < 8.0 and error < 3.0 * near.centre_sigma_px
    # The hidden part makes the uncertainty larger.
    (full,) = detect(picture(ball)).balls
    assert near.centre_sigma_px > 1.5 * full.centre_sigma_px


def test_no_false_image() -> None:
    rng = np.random.default_rng(3)
    dark = picture()
    # A mat: noise of the size of its fibres.
    grains = cv2.GaussianBlur(rng.normal(0.0, 1.0, SHAPE), (0, 0), 3.0)
    mat = np.clip(12.0 + 60.0 * grains, 0, 255).astype(np.uint8)
    # A panel with round holes and a flat disc of the size of a ball.
    panel = np.full(SHAPE, 16, np.uint8)
    for x in range(60, 1280, 110):
        for y in range(60, 800, 110):
            cv2.circle(panel, (x, y), 14, 1, -1)
    disc = dark.copy()
    cv2.circle(disc, (640, 400), 46, 25, -1)
    bar = dark.copy()
    cv2.line(bar, (500, 0), (700, 799), 30, 25)
    for name, image in {"dark": dark, "mat": mat, "panel": panel, "disc": disc, "bar": bar}.items():
        assert dimball.find_dim_balls(image, R_MIN, R_MAX, 3, None) == [], name


def test_not_more_images_than_flashes() -> None:
    balls = [(300.0 + 200 * k, 400.0, 46.0, 25.0) for k in range(3)]
    image = picture(*balls)
    assert len(detect(image, 3).balls) == 3
    assert len(detect(image, 2).balls) == 2


def test_the_known_circles_are_not_found_again() -> None:
    image = picture((500.0, 400.0, 46.0, 25.0), (700.0, 400.0, 46.0, 25.0))
    (new,) = dimball.find_dim_balls(image, R_MIN, R_MAX, 3, None, [(501.0, 400.0, 46.0)])
    assert abs(new.x - 700.0) < 3.0


def test_a_ball_that_the_frame_cuts_has_a_large_uncertainty() -> None:
    out = detect(picture((1262.0, 400.0, 46.0, 30.0))).balls
    (full,) = detect(picture((640.0, 400.0, 46.0, 30.0))).balls
    for b in out:
        assert math.hypot(b.x - 1262.0, b.y - 400.0) < 3.0 * b.centre_sigma_px
        assert b.centre_sigma_px > full.centre_sigma_px


def test_the_result_is_the_same_each_time() -> None:
    image = picture((500.0, 400.0, 46.0, 25.0), (570.0, 380.0, 46.0, 20.0))
    before = image.copy()
    assert detect(image) == detect(image)
    assert np.array_equal(image, before)


def test_the_context_refuses_a_negative_number() -> None:
    with pytest.raises(ValueError, match="stream_flashes"):
        context(-1)
