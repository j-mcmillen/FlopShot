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

from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.detect import (
    ClassicDetector,
    DetectContext,
    classic,
    clublight,
    dimball,
    dimfit,
)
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


def real_case(
    *balls: tuple[float, float, float, float],
    hide: Any = (),
    glints: bool = False,
    seed: int = 4,
) -> np.ndarray:
    """A frame with the properties of the real frames of issue #694: the core of a ball image has a
    level of about 30, the background 0 to 5 (a mat in the lower half). ``hide``: for each ball the
    part of the diameter that a dark club head hides from the left, with a round edge. ``glints``:
    a small bright glint on each club head, at the edge of the ball."""
    rng = np.random.default_rng(seed)
    image = picture(*balls, light=(0.1, -0.05), noise=0.6, seed=seed).astype(float)
    yy, xx = np.mgrid[: SHAPE[0], : SHAPE[1]].astype(float)
    grains = np.abs(cv2.GaussianBlur(rng.normal(0.0, 1.0, SHAPE), (0, 0), 2.0))
    mat = np.where(yy > 480, np.minimum(12.0 * grains, 5.0), 0.0)
    image = np.maximum(image, mat)
    for (x, y, r, _), part in zip(balls, hide, strict=False):
        if part <= 0.0:
            continue
        edge = x - r + 2.0 * r * part
        head = np.hypot(xx - (edge - 90.0), yy - y) < 90.0
        image[head & (np.abs(yy - y) < 1.2 * r)] = 1.0
        if glints:
            image[(np.abs(xx - edge + 16.0) < 11.0) & (np.abs(yy - y + 10.0) < 5.0)] = 220.0
    image = np.clip(np.rint(cv2.GaussianBlur(image, (0, 0), 0.7)), 0, 255).astype(np.uint8)
    return cv2.imdecode(cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 92])[1], 0)


REAL_CASES: dict[str, tuple[list[tuple[float, float, float, float]], tuple[float, ...], bool]] = {
    "the club hides a half": ([(700.0, 430.0, 44.0, 30.0)], (0.55,), False),
    "the club hides a half, glint": ([(700.0, 430.0, 44.0, 24.0)], (0.55,), True),
    "two images, one behind the club": (
        [(700.0, 430.0, 44.0, 30.0), (880.0, 400.0, 43.0, 22.0)],
        (0.55,),
        False,
    ),
    "three images that touch": (
        [(640.0, 440.0, 45.0, 31.0), (685.0, 415.25, 44.0, 30.0), (730.0, 390.5, 43.0, 29.0)],
        (),
        False,
    ),
    "a ball that is far away": ([(1100.0, 400.0, 37.5, 15.0)], (), False),
}


@pytest.mark.parametrize("name", sorted(REAL_CASES))
def test_the_second_search_finds_the_images_of_the_real_frames(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #694: a dark club head with a glint in front of the ball, images that touch and a ball
    that is far away. Without the second search, one image or more is not found."""
    balls, hide, glints = REAL_CASES[name]
    image = real_case(*balls, hide=hide, glints=glints)
    out = match(detect(image, len(balls)).balls, balls, 8.0)
    for (x, y, *_), b in zip(balls, out, strict=True):
        assert math.hypot(b.x - x, b.y - y) < 3.0 * b.centre_sigma_px
    monkeypatch.setattr(dimball, "find_hidden", first_search_only)
    assert len(detect(image, len(balls)).balls) < len(balls)


def test_the_second_search_needs_a_flash_without_an_image(monkeypatch: pytest.MonkeyPatch) -> None:
    def no(*args: Any) -> Any:
        raise AssertionError("the second search ran")

    monkeypatch.setattr(dimball, "find_hidden", no)
    image = picture((500.0, 400.0, 46.0, 25.0))
    assert len(detect(image, 1).balls) == 1
    with pytest.raises(AssertionError, match="second search"):
        detect(image, 2)


def first_search_only(*args: Any) -> Any:
    """In place of ``find_hidden``: no second search."""
    return list(args[-1])


@pytest.mark.parametrize("leg", [(1.76, 46.0, 42.0), (3.24, 40.0, 33.0), (4.88, 48.0, 40.0)])
def test_a_leg_is_not_an_image_of_the_second_search(
    leg: tuple[float, float, float], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The light of a leg agrees with a sphere on a large part, but the leg continues (``beyond``).
    These legs pass all the other gates: only the gate at the end refuses them."""
    image = smooth_object("leg", *leg)
    assert detect(image, 2).balls == ()
    monkeypatch.setattr(dimball, "BEYOND_MAX", 1.0)
    assert len(detect(image, 2).balls) == 1


@pytest.mark.parametrize("level", [24.0, 30.0])
def test_a_refused_leg_does_not_use_the_flash_of_a_ball(level: float) -> None:
    """Finding 2 of the review of pull request #702. The search accepts the leg before the ball that
    the club half hides, and the gate at the end refuses the leg."""
    ball = (200.0, 250.0, 44.0, level)
    leg = smooth_object("leg", 3.24, 40.0, 33.0)
    image = np.maximum(leg, real_case(ball, hide=(0.55,)))
    match(detect(image, 1).balls, [ball], 8.0)


@pytest.mark.parametrize(
    ("leg", "ball"),
    [
        ((3.24, 40.0, 33.0), (694.0, 445.0, 44.0, 30.0)),
        ((4.88, 48.0, 40.0), (591.0, 450.0, 44.0, 30.0)),
    ],
)
def test_a_refused_image_does_not_move_its_neighbour(
    leg: tuple[float, float, float],
    ball: tuple[float, float, float, float],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Finding 5 of the review of pull request #702: the ball touches the leg."""
    image = np.maximum(smooth_object("leg", *leg), real_case(ball))
    out = dimball.find_dim_balls(image, R_MIN, R_MAX, 2, None)
    with monkeypatch.context() as m:
        m.setattr(dimball, "BEYOND_MAX", 1.0)
        both = dimball.find_dim_balls(image, R_MIN, R_MAX, 2, None)
    monkeypatch.setattr(dimball, "find_hidden", first_search_only)
    first = dimball.find_dim_balls(image, R_MIN, R_MAX, 2, None)
    assert len(first) == 1 and out == first
    # The common fit with the leg gives a different circle.
    assert len(both) == 2 and both[0].x != first[0].x


@pytest.mark.parametrize(
    "balls",
    [
        [(600.0, 420.0, 43.0, 22.0), (646.0, 418.0, 42.0, 30.0), (692.0, 417.0, 41.0, 22.0)],
        [(600.0, 420.0, 43.0, 30.0), (642.0, 446.0, 42.0, 31.0), (685.0, 472.0, 41.0, 31.0)],
    ],
)
def test_the_middle_image_of_three_gets_a_fit_with_the_two_others(
    balls: list[tuple[float, float, float, float]],
) -> None:
    """Finding 6 of the review of pull request #702. The middle ball continues outside its circle
    until the fit has its two neighbours, which do not touch each other."""
    match(detect(real_case(*balls), 3).balls, balls, 4.0)


def test_a_disc_without_a_common_light_gets_no_fit(monkeypatch: pytest.MonkeyPatch) -> None:
    """``LIGHT_PART_MIN``: the light of this disc goes from 10 to 120 grey levels."""
    yy, xx = np.mgrid[: SHAPE[0], : SHAPE[1]].astype(float)
    ramp = 10.0 + 110.0 * np.clip((xx - 594.0) / 92.0, 0.0, 1.0)
    image = np.rint(np.where(np.hypot(xx - 640.0, yy - 400.0) < 46.0, ramp, 0.0)).astype(np.uint8)
    circle = (640.0, 400.0, 46.0)
    assert dimball.fit_hidden(image, [circle], 2, None) is None
    assert dimball.fit_hidden(picture((*circle, 25.0)), [circle], 2, None) is not None
    monkeypatch.setattr(dimball, "LIGHT_PART_MIN", 0.0)
    assert dimball.fit_hidden(image, [circle], 2, None) is not None


@pytest.mark.parametrize(("apart", "number"), [(0.5, 1), (0.7, 2)])
def test_a_new_image_does_not_replace_a_known_one(
    apart: float, number: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A brighter fit nearer than ``SAME_FRACTION`` to a ball of the first search is not accepted.
    The fit is a fixed one: only the rule of the sequence is examined."""
    new = dataclasses.replace(GOOD, x=GOOD.x + apart * GOOD.r, level=30.0)
    image = picture((GOOD.x, GOOD.y, GOOD.r, GOOD.level))
    monkeypatch.setattr(dimball, "start_circles", lambda *args: [(new.x, new.y, new.r)])
    monkeypatch.setattr(dimball, "fit_hidden", lambda *args: [new, GOOD])
    monkeypatch.setattr(dimball, "START_CONTRAST_DN", 0.0)
    out = dimball.find_hidden(image, R_MIN, R_MAX, 2, None, [], [GOOD])
    assert out == [GOOD, new][:number]


@pytest.mark.parametrize(
    ("limit", "good", "bad"),
    [
        ("beside the start", {"x": 648.0}, {"x": 650.0}),
        ("sectors", {"sectors": 0.36}, {"sectors": 0.34}),
        ("near", {"r": 0.84 * R_MAX}, {"r": 0.86 * R_MAX}),
        ("far", {"r": R_MIN - 1.0, "level": 19.0}, {"r": R_MIN - 1.0, "level": 21.0}),
        (
            "far, hidden",
            {"r": R_MIN - 1.0, "level": 19.0},
            {"r": 37.0, "level": 19.0, "share": 0.7},
        ),
        ("very far", {"r": 0.86 * R_MIN, "level": 19.0}, {"r": 0.84 * R_MIN, "level": 19.0}),
        ("round", {"noise_dn": 1.79}, {"noise_dn": 1.81}),
        ("round, level", {"noise_dn": 1.79}, {"noise_dn": 1.79, "level": 24.9}),
    ],
)
def test_each_gate_of_the_second_search(
    limit: str, good: dict[str, float], bad: dict[str, float]
) -> None:
    def passes(values: dict[str, float]) -> bool:
        ball = dataclasses.replace(GOOD, **values)
        return dimball.passes_hidden(ball, (640.0, 400.0, 45.0), R_MIN, R_MAX)

    assert passes({})
    assert passes(good) and not passes(bad), limit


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


LENS = CameraModel(
    fx_px=1010.0,
    fy_px=1008.0,
    cx_px=652.0,
    cy_px=391.0,
    width_px=SHAPE[1],
    height_px=SHAPE[0],
    dist=(-0.09, 0.07, 0.0008, -0.0006, 0.01),
)


def fixed_pictures() -> dict[str, tuple[np.ndarray, CameraModel | None, list[Any]]]:
    """Different pictures with their lens and the circles that the other steps know. Also
    ``test_native.py`` uses them."""
    ball = (640.0, 400.0, 46.0, 24.0)
    rng = np.random.default_rng(5)
    mat = picture(ball).astype(float)
    mat[430:] += np.maximum(8.0 + 60.0 * cv2.GaussianBlur(rng.normal(size=SHAPE), (0, 0), 3.0), 0)[
        430:
    ]
    beside = picture(ball)
    cv2.circle(beside, (760, 420), 50, 28, -1)
    good, blocks = cv2.imencode(".jpg", picture(ball, (735.0, 390.0, 46.0, 14.0)), [1, 85])
    assert good
    three = [(500.0 + 70.0 * k, 420.0 - 18.0 * k, 46.0, 26.0 - 4.0 * k) for k in range(3)]
    club = ((600, 330, 622, 800), 150.0)
    rest = (600.0, 500.0, 46.0, 120.0)
    return {
        "one": (picture(ball), None, []),
        "one, a lens with distortion": (picture((1000.0, 250.0, 55.0, 30.0)), LENS, []),
        "light from the side": (picture((400.0, 300.0, 60.0, 17.0), light=(-0.4, 0.2)), LENS, []),
        "three that touch": (picture(*three), None, []),
        "two that overlap": (picture(ball, (675.0, 405.0, 46.0, 20.0)), LENS, []),
        "a club in front": (picture(ball, cover=club), None, []),
        "the edge of the frame": (picture((1262.0, 400.0, 46.0, 30.0)), None, []),
        "a bright ball at rest": (picture(rest, (684.0, 470.0, 46.0, 22.0)), LENS, [rest[:3]]),
        "a mat": (np.clip(mat, 0, 255).astype(np.uint8), None, []),
        "a flat disc beside it": (beside, None, []),
        "compressed": (cv2.imdecode(blocks, cv2.IMREAD_GRAYSCALE), None, []),
        "a shoe": (smooth_object("shoe", 0.4, 44.0, 20.0), None, []),
        "nothing": (picture(), None, []),
    }


#: The results of version 1.13.0 of the detector for ``fixed_pictures`` (before issue #587): x, y,
#: r,
#: the uncertainty of the centre and of the radius, the brightness, the level, the share, the
#: sectors, the noise and the part of the outline that does not agree.
FIXED: dict[str, list[tuple[float, ...]]] = {
    "one": [
        (
            640.2791,
            399.9154,
            45.3978,
            0.9644,
            1.5983,
            12.3580,
            24.5666,
            0.9932,
            0.7083,
            0.6807,
            0.0000,
        ),
    ],
    "one, a lens with distortion": [
        (
            999.0624,
            249.6130,
            53.9365,
            1.1186,
            1.8939,
            15.7362,
            30.3810,
            0.9980,
            0.8125,
            0.8628,
            0.0000,
        ),
    ],
    "light from the side": [
        (
            399.9983,
            301.3929,
            58.8754,
            1.1951,
            2.0671,
            7.8493,
            17.6526,
            0.9983,
            1.0000,
            0.4975,
            0.0000,
        ),
    ],
    "three that touch": [
        (
            500.3301,
            419.6922,
            45.4050,
            0.9379,
            1.5988,
            13.5325,
            26.5555,
            0.9982,
            1.0000,
            0.8121,
            0.0000,
        ),
        (
            571.8121,
            401.5081,
            43.8618,
            2.0960,
            2.0819,
            10.3646,
            21.7025,
            0.9848,
            0.7917,
            1.2175,
            0.2083,
        ),
        (
            640.9742,
            383.4228,
            44.8989,
            1.0402,
            1.5883,
            9.0164,
            18.8672,
            0.9953,
            1.0000,
            0.8202,
            0.0000,
        ),
    ],
    "two that overlap": [
        (
            641.0131,
            399.8582,
            45.1221,
            1.6278,
            1.9532,
            12.0864,
            23.1623,
            0.9725,
            0.6250,
            0.8248,
            0.0000,
        ),
        (
            674.7489,
            404.5275,
            45.2031,
            1.5094,
            1.9455,
            9.9568,
            20.4732,
            0.9976,
            1.0000,
            0.9174,
            0.0000,
        ),
    ],
    "a club in front": [
        (
            640.6842,
            399.7315,
            45.0216,
            4.3452,
            3.1164,
            11.9631,
            23.9801,
            0.9065,
            0.6250,
            1.1211,
            0.3750,
        ),
    ],
    "the edge of the frame": [
        (
            1263.1669,
            399.1700,
            46.9815,
            8.0229,
            3.1185,
            14.2331,
            31.2163,
            0.7189,
            0.3333,
            0.7435,
            0.0000,
        ),
    ],
    "a bright ball at rest": [
        (
            684.8283,
            469.8076,
            44.8611,
            0.9623,
            1.5803,
            11.1365,
            22.4162,
            0.9996,
            0.8333,
            0.7287,
            0.0000,
        ),
    ],
    "a mat": [
        (
            641.7132,
            398.7603,
            43.5802,
            2.3762,
            2.2462,
            10.8476,
            22.1375,
            0.9930,
            0.7500,
            0.9173,
            0.2500,
        ),
    ],
    "a flat disc beside it": [
        (
            640.2791,
            399.9154,
            45.3978,
            0.9644,
            1.5983,
            12.3580,
            24.5666,
            0.9932,
            0.7083,
            0.6807,
            0.0000,
        ),
    ],
    "compressed": [
        (
            640.0965,
            399.9600,
            45.3608,
            0.9388,
            1.5916,
            12.2368,
            24.4415,
            1.0000,
            0.8125,
            0.4654,
            0.0000,
        ),
        (
            734.8855,
            389.5705,
            45.6657,
            1.6743,
            1.6707,
            6.9918,
            14.7908,
            0.9517,
            0.5000,
            0.4596,
            0.0000,
        ),
    ],
    "a shoe": [],
    "nothing": [],
}


@pytest.mark.parametrize("name", FIXED)
def test_the_results_are_those_of_the_version_before(name: str) -> None:
    """Issue #587: a smaller time, and the same balls. The owner permits a change of 0.05 px."""
    image, lens, known = fixed_pictures()[name]
    found = dimball.find_dim_balls(image, R_MIN, R_MAX, 4, lens, known)
    assert len(found) == len(FIXED[name])
    for ball, want in zip(found, FIXED[name], strict=True):
        got = (ball.x, ball.y, ball.r, ball.centre_sigma_px, ball.r_sigma_px, ball.brightness)
        got += (ball.level, ball.share, ball.sectors, ball.noise_dn, ball.against)
        assert got == pytest.approx(want, abs=0.01)


def test_the_power_of_the_cosine() -> None:
    x = np.concatenate([np.geomspace(dimfit.COSINE_MIN, 1.0, 20001), 2.0 ** -np.arange(20.0)])
    got = dimfit.power_of(x)
    assert np.max(np.abs(got / x**dimfit.LIGHT_POWER - 1.0)) < 2e-11
    assert dimfit.power_of(np.array([1.0]))[0] == pytest.approx(1.0, abs=2e-11)
    # Outside the range: the value of the nearest end.
    ends = dimfit.power_of(np.array([dimfit.COSINE_MIN, 1.0]))
    assert np.array_equal(dimfit.power_of(np.array([-3.0, 2.0])), ends)
    # The steps between the parts of the table are not visible.
    edges = np.arange(1.0, 32.0) / 64.0 + 0.5
    steps = dimfit.power_of(np.nextafter(edges, 1.0)) - dimfit.power_of(np.nextafter(edges, 0.0))
    assert np.max(np.abs(steps)) < 1e-11


def test_the_sum_in_lanes() -> None:
    rng = np.random.default_rng(4)
    for n in (0, 1, 63, 64, 65, 200):
        values = rng.normal(size=(3, n))
        want = [math.fsum(row) for row in values]
        assert dimfit._lane_sum(values) == pytest.approx(want, abs=1e-12)
        # The fixed sequence, one value after the other.
        lanes = [0.0] * dimfit.LANES
        for k, v in enumerate(values[0].tolist()):
            lanes[k % dimfit.LANES] += v
        while len(lanes) > 1:
            half = len(lanes) // 2
            lanes = [a + b for a, b in zip(lanes[:half], lanes[half:], strict=True)]
        assert float(dimfit._lane_sum(values[0])) == lanes[0]


def test_the_circle_agrees_with_the_circle_of_step_13() -> None:
    """``edge_circle`` has the method of ``clublight._fit_near``: only the last digits differ."""
    count = 0
    for image, _, _ in fixed_pictures().values():
        area = np.ones(image.shape, dtype=bool)
        edges = clublight.edge_pixels(image, area, min_gradient=1.0, smooth_px=1.5)
        for x, y, r in ((640.0, 400.0, 42.0), (500.0, 418.0, 38.0), (1000.0, 250.0, 47.0)):
            want = clublight._fit_near(edges, x, y, r)
            got = dimfit.edge_circle(edges, x, y, r)
            assert (got is None) == (want is None)
            if got is not None and want is not None:
                count += 1
                assert got == pytest.approx((want.x, want.y, want.r, want.arc), abs=1e-6)
    assert count >= 8
