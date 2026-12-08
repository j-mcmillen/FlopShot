"""Realistic scenes for ball_seen_a and ball_seen_b: the known limits of the first ball finder.

These tests DOCUMENT the present behaviour. They do not show the wanted behaviour.

False positives (OWNER-ACCEPTED LIMIT, capture-app-design.md section 13): the ball finder counts
bright round objects. Two bright round objects that do not move (a second ball, a lamp, specks,
highlights on the club face) also pass ball_seen. Then is_real_shot is true and a false trigger
can extend the arm time. The firmware limit auto_limit_s still applies. Reviews: checks-spec 1,
checks-ballfind 1.

False negatives (milestone 5 tunes the ball finder with real images): a slow ball gives
overlapping images, and a frame that is more than half bright moves the threshold above the
ball. Reviews: checks-ballfind 3 and 5.

If a change of the ball finder makes one of these tests fail, update the test and section 13.
"""

from __future__ import annotations

from collections.abc import Callable

import cv2
import numpy as np
import pytest

from flopshot.core.checks import (
    ChecksInput,
    FrameInput,
    check_ball_seen,
    is_real_shot,
    run_checks,
)

H, W = 800, 1280
BALL_RADIUS_PX = 18  # the ball (43 mm) is approximately 36 px wide in the example images
FLASH_PERIOD_US = 1500  # default flash.period_us of the simulator


def canvas(background: int = 6) -> np.ndarray:
    return np.full((H, W), background, np.uint8)


def disc(img: np.ndarray, x: int, y: int, r: int = BALL_RADIUS_PX, level: int = 200) -> None:
    cv2.circle(img, (x, y), r, level, thickness=-1)


def ball_seen(img: np.ndarray) -> tuple[bool, int | float | str | None]:
    r = check_ball_seen("a", [FrameInput("ok", img)])
    return r["pass"], r["value"]


# --- false positives: OWNER-ACCEPTED LIMIT ------------------------------------------------------


def two_still_balls() -> np.ndarray:
    img = canvas()
    disc(img, 400, 600)  # the teed ball
    disc(img, 520, 610)  # a spare ball on the mat
    return img


def ball_and_lamp() -> np.ndarray:
    img = canvas()
    disc(img, 400, 600)
    disc(img, 1100, 80, r=10, level=255)  # a small lamp or LED in the field of view
    return img


def two_specks() -> np.ndarray:
    img = canvas()  # no ball
    disc(img, 300, 200, r=3, level=255)
    disc(img, 900, 500, r=3, level=255)
    return img


def club_highlights(radius: int) -> np.ndarray:
    img = canvas()  # no ball: specular highlights on the club face
    for x in (500, 560, 620):
        disc(img, x, 420, r=radius, level=255)
    return img


def ball_and_five_spare_balls() -> np.ndarray:
    img = canvas()
    disc(img, 400, 600)
    for k in range(5):
        disc(img, 900 + 45 * k, 700)
    return img


@pytest.mark.parametrize(
    ("scene", "count"),
    [
        (two_still_balls, 2),
        (ball_and_lamp, 2),
        (two_specks, 2),
        (lambda: club_highlights(4), 3),
        (lambda: club_highlights(5), 3),
        (ball_and_five_spare_balls, 6),
    ],
    ids=["two-still-balls", "ball-and-lamp", "specks", "highlights-r4", "highlights-r5", "6-balls"],
)
def test_objects_that_do_not_move_pass_ball_seen(
    scene: Callable[[], np.ndarray], count: int
) -> None:
    # OWNER-ACCEPTED LIMIT: no moving ball, but ball_seen passes.
    assert ball_seen(scene()) == (True, count)


def test_two_still_balls_make_a_real_shot_without_controller_record() -> None:
    # OWNER-ACCEPTED LIMIT: is_real_shot (design section 9) uses frame_a, frame_b, ball_seen_a and
    # ball_seen_b only. A false trigger with two still balls in view, and with the controller
    # record lost (thus no flash data), is a real shot. The firmware limit auto_limit_s applies.
    img = two_still_balls()
    inp = ChecksInput(
        controller_record=None,
        frames_a=[FrameInput("ok", img)],
        frames_b=[FrameInput("ok", img)],
        radar_status="incomplete",
        radar_missing=None,
        mic_distance_m=0.6,
    )
    checks = run_checks(inp)
    assert checks["verdict"] == "fail"
    assert is_real_shot(checks)


def test_one_still_ball_is_not_a_real_shot() -> None:
    # The case that the first method does find: one ball that does not move.
    img = canvas()
    disc(img, 400, 600)
    assert ball_seen(img) == (False, 1)


# --- false negatives: milestone 5 -------------------------------------------------------------


def ball_at_speed(speed_m_s: float, flashes: int = 3) -> np.ndarray:
    """The images of a ball at ``speed_m_s``, one for each flash (36 px = 43 mm)."""
    mm_per_px = 43.0 / (2 * BALL_RADIUS_PX)
    step_px = speed_m_s * FLASH_PERIOD_US / 1000 / mm_per_px
    img = canvas()
    for k in range(flashes):
        disc(img, round(300 + k * step_px), 400)
    return img


@pytest.mark.parametrize("speed_m_s", [5, 15, 25, 30])
def test_slow_ball_fails_ball_seen(speed_m_s: float) -> None:
    # FALSE NEGATIVE: the images overlap and make one long blob (or one position). Chips,
    # pitches and putts are never real shots with the first method.
    passed, value = ball_seen(ball_at_speed(speed_m_s))
    assert passed is False
    assert value in (0, 1)


@pytest.mark.parametrize("speed_m_s", [33, 40, 70])
def test_fast_ball_passes_ball_seen(speed_m_s: float) -> None:
    # At 1500 us between flashes, the images are separate from approximately 33 m/s.
    assert ball_seen(ball_at_speed(speed_m_s)) == (True, 3)


def test_bright_half_frame_fails_ball_seen() -> None:
    # FALSE NEGATIVE: more than half of the frame is bright (a window, a lamp on a wall). The
    # median background moves the threshold above the ball images.
    img = canvas()
    img[:, :700] = 180
    for x in (900, 980, 1060):
        disc(img, x, 420)
    assert ball_seen(img) == (False, 0)
    # The same balls with a bright third of the frame: found.
    img = canvas()
    img[:, :400] = 180
    for x in (900, 980, 1060):
        disc(img, x, 420)
    assert ball_seen(img) == (True, 3)
