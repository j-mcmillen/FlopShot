"""Tests of the finder for dim ball images of a stream window (vision-design.md section 7.3, step
14; issue #562). The pictures are synthetic. Their properties are the measured ones of 13 real
shots: a ball level of 13 to 37 grey levels on a background of 0 to 2, an outline with a gradient
of 1.8 to 3.1 grey levels for each pixel, 2 or 3 images in a frame, images that touch, a bright ball
at rest and a club. The renderer is not the model of the finder: it has a simple sphere without a
lens, and its black level and its power of the light are not those of the finder."""

from __future__ import annotations

import dataclasses
import math
from typing import Any

import cv2
import numpy as np
import pytest

from flopshot.analysis.detect import ClassicDetector, DetectContext, classic, dimball, dimfit
from flopshot.analysis.types import ClubObservation, FrameDetections

SHAPE = (800, 1280)
R_MIN, R_MAX = 38.6, 66.9
#: The light that the black level of the camera hides (grey levels), and the power of the cosine of
#: the light. Not the values of the finder (``BLACK_DN`` 7.0, ``LIGHT_POWER`` 1.4): with the same
#: values the tests would confirm the model of the finder with itself.
BLACK = 6.0
POWER = 1.55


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
            u * u + v * v < 1.0, np.maximum(lx * u + ly * v + lz * w, 0.0) ** POWER, 0.0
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


def test_the_renderer_does_not_use_the_constants_of_the_finder() -> None:
    assert abs(BLACK - dimfit.BLACK_DN) >= 0.5 and abs(POWER - dimfit.LIGHT_POWER) >= 0.1


GOOD = dimball.DimBall(
    x=640.0,
    y=400.0,
    r=46.0,
    centre_sigma_px=1.0,
    r_sigma_px=1.6,
    brightness=12.0,
    level=25.0,
    share=1.0,
    sectors=1.0,
    noise_dn=0.5,
)


@pytest.mark.parametrize(
    ("limit", "good", "bad"),
    [
        ("level", {"level": 10.1}, {"level": 9.9}),
        ("noise", {"level": 19.0, "noise_dn": 2.1}, {"level": 19.0, "noise_dn": 2.3}),
        ("noise, bright", {"level": 21.0, "noise_dn": 3.5}, {"level": 21.0, "noise_dn": 3.7}),
        ("share", {"share": 0.41}, {"share": 0.39}),
        ("sectors", {"sectors": 0.26}, {"sectors": 0.24}),
        ("sigma", {"centre_sigma_px": 16.0}, {"centre_sigma_px": 16.2}),
        ("small", {"r": R_MIN + 0.1}, {"r": R_MIN - 0.1}),
        ("large", {"r": R_MAX - 0.1}, {"r": R_MAX + 0.1}),
    ],
)
def test_each_gate(limit: str, good: dict[str, float], bad: dict[str, float]) -> None:
    assert dimball.passes(GOOD, R_MIN, R_MAX)
    assert dimball.passes(dataclasses.replace(GOOD, **good), R_MIN, R_MAX), limit
    assert not dimball.passes(dataclasses.replace(GOOD, **bad), R_MIN, R_MAX), limit


def test_the_gate_at_the_end_permits_more_noise_for_a_hidden_ball() -> None:
    """Finding 4 of the review of pull request #570."""
    for share, limit in ((1.0, 0.06), (0.75, 0.09), (0.5, 0.12)):
        for noise, result in ((limit - 0.002, True), (limit + 0.002, False)):
            ball = dataclasses.replace(GOOD, share=share, noise_dn=noise * GOOD.level)
            assert dimball.like_a_ball(ball) is result, (share, noise)


def smooth_object(kind: str, turn: float, half_width: float, level: float) -> np.ndarray:
    """A lit object that is round but not a sphere: a shoe (an ellipsoid) or a leg (a cylinder with
    a round end)."""
    yy, xx = np.mgrid[: SHAPE[0], : SHAPE[1]].astype(float)
    a = (xx - 640.0) * math.cos(turn) + (yy - 400.0) * math.sin(turn)
    b = (yy - 400.0) * math.cos(turn) - (xx - 640.0) * math.sin(turn)
    if kind == "shoe":
        q = (a / (1.35 * half_width)) ** 2 + (b / half_width) ** 2
    else:
        q = (np.minimum(a, 0.0) / half_width) ** 2 + (b / half_width) ** 2
        q[a > 260.0] = 2.0
    light = 1.0 + level_light(level) * np.where(q < 1.0, np.maximum(1.0 - q, 0.0), 0.0) ** 0.75
    light = cv2.GaussianBlur(light, (0, 0), 0.8)
    light += np.random.default_rng(2).normal(0.0, 0.8, SHAPE)
    return np.clip(np.rint(light - BLACK), 0, 255).astype(np.uint8)


def test_a_smooth_object_is_not_a_ball(monkeypatch: pytest.MonkeyPatch) -> None:
    images = [
        smooth_object(kind, turn, half_width, level)
        for kind in ("shoe", "leg")
        for turn, half_width, level in ((0.4, 44.0, 20.0), (1.9, 50.0, 30.0), (2.7, 56.0, 38.0))
    ]
    assert [len(detect(image).balls) for image in images] == [0] * 6
    # Without the gate at the end, some of them are ball images.
    monkeypatch.setattr(dimball, "like_a_ball", lambda ball: True)
    assert sum(len(detect(image).balls) for image in images) >= 3


@pytest.mark.parametrize("share", [0.15, 0.22, 0.30, 0.45])
@pytest.mark.parametrize("grey", [-BLACK, 60.0])
def test_the_uncertainty_covers_the_error_of_a_ball_that_is_partly_hidden(
    share: float, grey: float
) -> None:
    """Finding 5 of the review of pull request #570. The image is found with an uncertainty that
    covers its error, or it is not found."""
    ball = (640.0, 400.0, 46.0, 20.0)
    edge = round(640.0 - 46.0 + 92.0 * share)
    image = picture(ball, light=(0.1, -0.05), cover=((560, 330, edge, 470), grey))
    for b in detect(image).balls:
        error = math.hypot(b.x - ball[0], b.y - ball[1])
        if error < 23.0:  # not an image of the cover
            assert error / math.sqrt(2.0) < 2.0 * b.centre_sigma_px
            assert abs(b.r - ball[2]) < 2.5 * b.r_sigma_px


@pytest.mark.parametrize("apart", [0.3, 0.4, 0.5])
@pytest.mark.parametrize("level", [20.0, 34.0])
def test_one_circle_for_two_images_is_not_a_certain_image(apart: float, level: float) -> None:
    """The circle is between the two images: its uncertainty covers the error, or there is none."""
    balls = [(500.0, 400.0, 46.0, level), (500.0 + 46.0 * apart, 396.0, 46.0, 0.9 * level)]
    for b in detect(picture(*balls)).balls:
        near = min(math.hypot(b.x - x, b.y - y) for x, y, *_ in balls)
        assert near / math.sqrt(2.0) < 2.0 * b.centre_sigma_px


def test_an_outline_that_does_not_agree_makes_the_uncertainty_larger() -> None:
    """A bright club hides a small part: almost all the disc agrees with a circle that is too small,
    but the outline does not."""
    ball = (640.0, 400.0, 46.0, 30.0)
    (full,) = detect(picture(ball)).balls
    image = picture(ball, cover=((560, 330, 600, 470), 60.0))
    (b,) = dimball.find_dim_balls(image, R_MIN, R_MAX, 1, None)
    assert b.share > 0.9 and b.against > 0.2
    assert b.centre_sigma_px > 2.0 * full.centre_sigma_px
    assert b.r_sigma_px > 1.3 * full.r_sigma_px


def test_a_large_overlap_makes_the_uncertainty_larger(monkeypatch: pytest.MonkeyPatch) -> None:
    first = (500.0, 400.0, 46.0, 24.0)
    (alone,) = detect(picture(first)).balls
    for apart, more in ((0.75, 1.3), (1.2, 0.0)):
        second = (500.0 + 46.0 * apart, 396.0, 46.0, 22.0)
        found = match(detect(picture(first, second)).balls, [first, second])
        assert found[0].centre_sigma_px > more * alone.centre_sigma_px
    # The finder uses this part: it is not only the uncertainty of the fit.
    image = picture(first, (500.0 + 46.0 * 0.75, 396.0, 46.0, 22.0))
    found = dimball.find_dim_balls(image, R_MIN, R_MAX, 3, None)
    with monkeypatch.context() as m:
        m.setattr(dimball, "_overlap", lambda balls: balls)
        fits = dimball.find_dim_balls(image, R_MIN, R_MAX, 3, None)
    part = 0.1 * 46.0 * 0.25
    for b, one in zip(found, fits, strict=True):
        assert b.centre_sigma_px == pytest.approx(math.hypot(one.centre_sigma_px, part), rel=0.02)
    # Of two images at almost the same place only the brighter one stays.
    near = dataclasses.replace(GOOD, x=GOOD.x + 20.0, level=20.0)
    assert [b.x for b in dimball._overlap([near, GOOD])] == [GOOD.x]


def test_a_circle_that_fails_alone_is_tried_again_with_its_neighbour() -> None:
    balls = [(500.0, 400.0, 46.0, 47.4), (527.7, 408.8, 46.0, 35.3)]
    match(detect(picture(*balls)).balls, balls, 3.0)


def test_the_box_of_the_ball_itself_is_not_an_occluder() -> None:
    def box(x: int, y: int, half: int) -> ClubObservation:
        return ClubObservation(
            camera="a",
            frame=0,
            x=float(x),
            y=float(y),
            box_x_min=x - half,
            box_y_min=y - half,
            box_x_max=x + half,
            box_y_max=y + half,
            confidence=0.5,
        )

    ball, other = box(640, 400, 40), box(300, 300, 60)
    found = FrameDetections("a", 0, "dark", (), (), 0.0, "classic", "test", (ball, other))
    image = picture((640.0, 400.0, 46.0, 25.0))
    out = classic.with_dim_balls(image, context(2), found)
    assert len(out.balls) == 1 and out.status == "ok"
    assert out.occluders == (other,)
    nothing = classic.with_dim_balls(picture(), context(2), found)
    assert nothing.occluders == (ball, other)


def test_the_context_refuses_a_negative_number() -> None:
    with pytest.raises(ValueError, match="stream_flashes"):
        context(-1)
