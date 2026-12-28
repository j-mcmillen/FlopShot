"""The ball finder of the session calibration on balls that look like the real ones (issue #530).

The renderer of ``flopshot.synth`` gives matt balls without marks, and the shading fit explains
them. The real balls have a drawn line, a logo and a limb that is not dark. The pictures of this
file are drawn with these properties. No real picture is used.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
import pytest

from flopshot.analysis import geometry
from flopshot.analysis.types import BALL_RADIUS_M
from flopshot.calibration import fixture_solver
from flopshot.calibration.fixture_solver import solve_fixture
from flopshot.synth.arrangement import Arrangement, place
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition

W, H = 1280, 800
BALL_DN = 200.0
#: An object behind a ball: above the region threshold (background + 40), below half a ball.
OBJECT_DN = 75.0

PLACEMENT = place(Arrangement(0.25, "toed"), 0.60)
CAMERAS = synthetic_camera_calibration(PLACEMENT.rig)


def _draw_ball(img: np.ndarray, x: float, y: float, r: float, *, marks: bool = True) -> None:
    """A ball with a limb of 0.3 x its centre (the real balls are not matt spheres). The marks:
    a dark line and a logo of three dark spots, the two near the outline."""
    yy, xx = np.mgrid[0:H, 0:W]
    dx, dy = (xx - x) / r, (yy - y) / r
    d = np.hypot(dx, dy)
    grey = BALL_DN * (0.3 + 0.7 * np.sqrt(np.clip(1.0 - d * d, 0.0, 1.0)))
    if marks:
        line = (np.abs(dx - 0.72 + 0.1 * dy) < 0.05) & (np.abs(dy) < 0.6)
        logo = np.zeros_like(line)
        for lx, ly in ((-0.75, -0.25), (-0.72, 0.0), (-0.62, -0.45)):
            logo |= np.hypot(dx - lx, dy - ly) < 0.09
        grey = np.where(line | logo, 0.15 * grey, grey)
    cover = np.clip(r - d * r + 0.5, 0.0, 1.0)
    img[:] = cover * grey + (1.0 - cover) * img


def _box(img: np.ndarray, x0: float, y0: float, x1: float, y1: float, grey: float) -> None:
    img[round(y0) : round(y1), round(x0) : round(x1)] = grey


def _expose(img: np.ndarray, seed: int = 1) -> np.ndarray:
    """The lens blur and a little noise."""
    noise = np.random.default_rng(seed).normal(0.0, 0.8, img.shape)
    return np.clip(np.rint(cv2.GaussianBlur(img, (0, 0), 0.8) + noise), 0, 255).astype(np.uint8)


def _find(frame: np.ndarray) -> list[tuple[float, float, float, float]]:
    """The balls that pass 1 of the solver finds in one picture of camera A."""
    found = fixture_solver._detect_pass1(
        "a", frame.astype(np.float64), frame, CAMERAS.cameras["a"], CAMERAS
    )
    return sorted((c.obs.x, c.obs.y, c.obs.r, c.obs.centre_sigma_px) for c in found)


def _assert_balls(
    found: list[tuple[float, float, float, float]], balls: list[tuple[float, float, float]]
) -> None:
    assert len(found) == len(balls), found
    for (x, y, r, sigma), (bx, by, br) in zip(found, sorted(balls), strict=True):
        # An object behind the ball moves the outline of its side, less than the stated 1 sigma.
        assert math.hypot(x - bx, y - by) < sigma
        assert abs(r - br) < 1.0
        # An outline circle states the systematic error of an outline, not the fit noise.
        assert sigma == pytest.approx(0.02 * r)


def test_a_ball_with_a_line_and_a_logo_is_found_at_its_outline() -> None:
    img = np.zeros((H, W))
    _draw_ball(img, 500.3, 400.6, 47.0)
    _assert_balls(_find(_expose(img)), [(500.3, 400.6, 47.0)])


def test_a_lit_object_behind_a_ball_does_not_hide_the_ball() -> None:
    img = np.zeros((H, W))
    _box(img, 420, 410, 640, 470, OBJECT_DN)
    _draw_ball(img, 500.3, 400.6, 47.0)
    _assert_balls(_find(_expose(img)), [(500.3, 400.6, 47.0)])


def test_a_large_object_that_joins_three_balls_does_not_hide_them() -> None:
    """The joined region is larger than the area limit: ``find_regions`` does not keep it."""
    balls = [(400.4, 300.2, 47.0), (600.7, 310.5, 45.0), (820.1, 500.9, 50.0)]
    img = np.zeros((H, W))
    _box(img, 330, 250, 900, 560, OBJECT_DN)
    for ball in balls:
        _draw_ball(img, *ball)
    _assert_balls(_find(_expose(img)), balls)


def test_a_lit_post_below_a_ball_does_not_move_the_circle() -> None:
    img = np.zeros((H, W))
    _box(img, 494, 430, 507, 640, 0.8 * BALL_DN)
    _draw_ball(img, 500.3, 400.6, 47.0)
    _assert_balls(_find(_expose(img)), [(500.3, 400.6, 47.0)])


def _bar_with_holes(img: np.ndarray, x0: float, y0: float, grey: float) -> None:
    """A bar of 455 px x 140 px with three round holes of the size of a ball image."""
    _box(img, x0, y0, x0 + 455, y0 + 140, grey)
    for k in range(3):
        cv2.circle(img, (round(x0 + 95 + 120 * k), round(y0 + 70)), 45, 0.0, -1)


def test_a_bar_with_round_holes_is_not_a_ball() -> None:
    """One bar touches a ball, a brighter one is alone: only the ball is found."""
    img = np.zeros((H, W))
    _bar_with_holes(img, 545, 330, OBJECT_DN)
    _bar_with_holes(img, 300, 600, 0.7 * BALL_DN)
    _draw_ball(img, 500.3, 400.6, 47.0)
    _assert_balls(_find(_expose(img)), [(500.3, 400.6, 47.0)])


def test_the_solver_finds_the_marked_fixture_and_states_the_outline_uncertainty() -> None:
    """The full solver on marked balls in the two cameras: the names and the pose are correct, and
    the result says that the outline is not accurate enough for the aim and the level."""
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    positions = fdef.positions_m()
    centres = np.stack([PLACEMENT.geometry.fixture_to_unit(positions[n]) for n in fdef.ball_names])
    frames = {}
    for seed, cam in enumerate(("a", "b")):
        pose = geometry.pose_of(CAMERAS, cam, CAMERAS.t_unit_cam_b)
        circles = geometry.ball_circles(CAMERAS.cameras[cam], pose, centres, BALL_RADIUS_M)
        img = np.zeros((H, W))
        x, y, _ = circles[0]
        _box(img, x - 90, y + 5, x + 110, y + 50, OBJECT_DN)
        for x, y, r in circles:
            _box(img, x - 4, y + 0.8 * r, x + 4, y + 1.5 * r, OBJECT_DN)
        for circle in circles:
            _draw_ball(img, *(float(v) for v in circle))
        frames[cam] = _expose(img, seed)

    result = solve_fixture([frames["a"]], [frames["b"]], CAMERAS, fdef)

    assert [b.name for b in result.matched_balls] == list(fdef.ball_names)
    for ball, centre in zip(result.matched_balls, centres, strict=True):
        assert np.linalg.norm(ball.p_unit_m - centre) < 0.002
    assert result.centre_sigma_px > 0.8
    assert "uncertainty_high" in result.calibration.reasons
