"""The ball finder of the session calibration on balls that look like the real ones (issue #530).

The renderer of ``flopshot.synth`` gives matt balls without marks, and the shading fit explains
them. The real balls have a drawn line, a logo and a limb that is not dark. The pictures of this
file are drawn with these properties, or they are rendered matt balls with marks added. No real
picture is used.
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
from flopshot.synth.arrangement import Arrangement, place, strobe_position
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.lens_blur import F_NUMBER_SELLER, blur_and_expose, psf_sigma_px
from flopshot.synth.objects import make_fixture, render_calibration_frames
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition
from flopshot.synth.scene import Strobe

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


def _no_marked_fit(monkeypatch: pytest.MonkeyPatch) -> None:
    """The balls keep their outline circles, as if the fit for balls with marks refused them."""
    monkeypatch.setattr(fixture_solver, "fit_marked_balls", lambda *args: None)


def test_the_solver_finds_the_marked_fixture_and_states_the_outline_uncertainty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The full solver with only the outline circles of marked balls: the names and the pose are
    correct, and the result says that the outline is not accurate enough for the aim and the
    level."""
    _no_marked_fit(monkeypatch)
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


def test_the_stated_uncertainty_agrees_with_the_error_of_light_from_one_side() -> None:
    """The reason for the uncertainty of 0.02 x r: the light comes from 12 degrees beside the
    camera, the dark side goes to zero inside the outline, and the circle moves to the light."""
    x, y, r, tilt = 500.3, 400.6, 47.0, math.radians(12.0)
    img = np.zeros((H, W))
    _draw_ball(img, x, y, r)
    yy, xx = np.mgrid[0:H, 0:W]
    dx, dy = (xx - x) / r, (yy - y) / r
    depth = np.sqrt(np.clip(1.0 - dx * dx - dy * dy, 0.0, 1.0))
    # The marks of ``_draw_ball`` on a matt ball: its grey level is replaced.
    limb = 0.3 + 0.7 * depth
    img *= np.clip(math.cos(tilt) * depth - math.sin(tilt) * dx, 0.0, None) / limb

    ((fx, fy, _, sigma),) = _find(_expose(img))

    assert sigma > 0.5  # an outline circle, not a shading circle
    # The error is systematic and approximately 1 sigma: much more than the scatter between frames
    # (0.2 px or less), and not much more than the stated value.
    assert -1.5 * sigma < fx - x < -0.5 * sigma
    assert abs(fy - y) < sigma


@pytest.mark.parametrize("sigma_px", [18.0, 30.0, 40.0])
def test_a_soft_light_spot_without_an_edge_is_not_a_ball(sigma_px: float) -> None:
    yy, xx = np.mgrid[0:H, 0:W]
    spot = 3.0 + 200.0 * np.exp(-((xx - 600) ** 2 + (yy - 400) ** 2) / (2.0 * sigma_px**2))
    assert _find(_expose(spot)) == []


FDEF = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)


@pytest.fixture(scope="module")
def matt_fixture() -> tuple[dict[str, np.ndarray], dict[str, np.ndarray]]:
    """The rendered matt fixture at 0.6 m with the strobe of the enclosure: the electrons and the
    true circles of each camera."""
    strobe = Strobe(position_unit_m=strobe_position(PLACEMENT, "enclosure"), e_per_us_at_ref=1200.0)
    frame = render_calibration_frames(
        make_fixture(PLACEMENT.geometry, FDEF),
        PLACEMENT.rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=None,
        strobe=strobe,
    )[0]
    positions = FDEF.positions_m()
    centres = np.stack([PLACEMENT.geometry.fixture_to_unit(positions[n]) for n in FDEF.ball_names])
    circles = {}
    for cam in ("a", "b"):
        pose = geometry.pose_of(CAMERAS, cam, CAMERAS.t_unit_cam_b)
        circles[cam] = np.array(
            geometry.ball_circles(CAMERAS.cameras[cam], pose, centres, BALL_RADIUS_M)
        )
    return {cam: np.array(frame.electrons[cam], dtype=float) for cam in ("a", "b")}, circles


def _mark(
    electrons: np.ndarray, circles: np.ndarray, balls: tuple[int, ...], keep: float, seed: int
) -> np.ndarray:
    """A line and three spots, with a random turn, on each ball of ``balls``. ``keep``: the part
    of the light that a mark keeps."""
    out = electrons.copy()
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:H, 0:W]
    for i, (x, y, r) in enumerate(circles):
        turn, offset = rng.uniform(0.0, 2.0 * np.pi), rng.uniform(-0.6, 0.6)
        if i not in balls:
            continue
        dx, dy = (xx - x) / r, (yy - y) / r
        u, v = dx * np.cos(turn) + dy * np.sin(turn), dy * np.cos(turn) - dx * np.sin(turn)
        mark = (np.abs(u - offset) < 0.05) & (np.abs(v) < 0.6)
        for a in (0.0, 0.35, 0.7):
            spot = turn + 2.0 + a
            mark |= np.hypot(dx - 0.7 * np.cos(spot), dy - 0.7 * np.sin(spot)) < 0.09
        out[mark & (np.hypot(dx, dy) < 0.97)] *= keep
    return out


def _picture(electrons: np.ndarray, cam: str, seed: int) -> list[np.ndarray]:
    psf = psf_sigma_px(0.60, 0.60, F_NUMBER_SELLER)
    first = seed + (100 if cam == "b" else 0)
    return [blur_and_expose(electrons, psf, PLACEMENT, cam, first + k) for k in range(2)]


def test_a_mark_does_not_give_a_small_shading_circle_inside_the_ball(
    matt_fixture: tuple[dict[str, np.ndarray], dict[str, np.ndarray]],
) -> None:
    """The strongest edges of ball 4 are of its marks. The shading fit then accepts a circle that
    is 10 px wrong, with a small uncertainty. The outline circle of the ball is good."""
    electrons, circles = matt_fixture
    marked = 0.7 * _mark(electrons["b"], circles["b"], (0, 1, 2, 3), 0.8, 7)
    mean = np.mean(_picture(marked, "b", 0), axis=0)
    found = fixture_solver._detect_pass1(
        "b", mean, np.rint(mean).astype(np.uint8), CAMERAS.cameras["b"], CAMERAS
    )
    assert len(found) == 4
    for x, y, r in circles["b"]:
        obs = min((c.obs for c in found), key=lambda o: math.hypot(o.x - x, o.y - y))
        assert math.hypot(obs.x - x, obs.y - y) < 3.0 * obs.centre_sigma_px
        assert abs(obs.r - r) < 3.0


def test_a_mixed_fixture_states_the_uncertainty_of_its_outline_circles(
    matt_fixture: tuple[dict[str, np.ndarray], dict[str, np.ndarray]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Three marked balls have an outline circle and five balls have an accurate shading circle.
    The true level error is above its fail limit. The mean of the ball uncertainties hid it."""
    _no_marked_fit(monkeypatch)
    electrons, circles = matt_fixture
    on = {"a": (1, 2, 3), "b": ()}
    frames = {
        cam: _picture(_mark(electrons[cam], circles[cam], on[cam], 0.15, seed), cam, 0)
        for cam, seed in (("a", 300), ("b", 350))
    }

    result = solve_fixture(frames["a"], frames["b"], CAMERAS, FDEF)

    sigmas = [o.centre_sigma_px for ball in result.matched_balls for o in (ball.a, ball.b)]
    assert sum(s > 0.5 for s in sigmas) == 3
    cal = result.calibration
    up = PLACEMENT.geometry.R_unit_fixture[:, 2]
    error = math.degrees(math.acos(float(np.clip(cal.R_unit_fixture[:, 2] @ up, -1.0, 1.0))))
    assert error > fixture_solver.LEVEL_FAIL_DEG
    assert cal.level_sigma_deg > error
    assert cal.status == "fail"
    assert "uncertainty_high" in cal.reasons
    assert result.centre_sigma_px >= max(sigmas)
