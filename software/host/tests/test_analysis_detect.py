"""Tests of the detector interface and of the first detector without a render (task V4-T1,
issue #83; vision-design.md sections 6, 7 and 11.2).

The images are drawn here: discs with an exact area of each pixel (a box filter), on a dark
background. The accuracy on rendered frames of ``flopshot.synth`` is in
``test_analysis_detect_synth.py``.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from flopshot.analysis.detect import (
    ClassicDetector,
    DetectContext,
    Detector,
    circlefit,
    edge_points,
    find_regions,
    fit_circle,
    regions,
)
from flopshot.analysis.types import BallObservation, FrameDetections
from flopshot.core import ballfind

H, W = 400, 640


def disc_image(
    discs: list[tuple[float, float, float]],
    level: float = 200.0,
    background: float = 8.0,
    shape: tuple[int, int] = (H, W),
) -> np.ndarray:
    """Discs ``(x, y, r)`` with the exact covered area of each pixel (8 x 8 samples)."""
    n = 8
    off = (np.arange(n) + 0.5) / n - 0.5
    yy, xx = np.mgrid[0 : shape[0], 0 : shape[1]].astype(np.float64)
    cover = np.zeros(shape)
    for x, y, r in discs:
        inside = np.zeros(shape)
        for oy in off:
            for ox in off:
                inside += ((xx + ox - x) ** 2 + (yy + oy - y) ** 2 <= r * r).astype(np.float64)
        cover = np.maximum(cover, inside / (n * n))
    img = background + (level - background) * cover
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


def context(r_min: float = 30.0, r_max: float = 74.0, camera: str = "a") -> DetectContext:
    return DetectContext(camera, 0, 3, r_min, r_max)  # type: ignore[arg-type]


# ---------------------------------------------------------------- interface (section 7.1)


def test_the_classic_detector_obeys_the_detector_interface() -> None:
    det = ClassicDetector()
    assert isinstance(det, Detector)
    assert (det.name, det.version) == ("classic", "1.0.0")
    out = det.detect(disc_image([(200.0, 150.0, 45.0)]), context(camera="b"))
    assert isinstance(out, FrameDetections)
    assert (out.camera, out.frame, out.status) == ("b", 0, "ok")
    assert (out.detector, out.detector_version) == ("classic", "1.0.0")
    assert all(isinstance(b, BallObservation) for b in out.balls)


@pytest.mark.parametrize(
    "image",
    [
        np.zeros((H, W), np.float32),
        np.zeros((H, W, 3), np.uint8),
        np.zeros((0, 0), np.uint8),
        "not an image",
    ],
)
def test_a_bad_image_gives_the_status_no_image_and_no_exception(image: object) -> None:
    out = ClassicDetector().detect(image, context())  # type: ignore[arg-type]
    assert out.status == "no_image" and out.balls == () and out.clubs == ()


def test_a_dark_frame_gives_the_status_dark() -> None:
    out = ClassicDetector().detect(np.full((H, W), 5, np.uint8), context())
    assert out.status == "dark" and out.balls == ()
    assert out.background_level == 5.0


# ---------------------------------------------------------------- regions (steps 1 to 3)


def test_the_background_and_the_threshold_are_those_of_the_ball_finder_of_the_checks() -> None:
    # Section 7.3 steps 1 and 2: background + 40 grey levels, not below 30, as ballfind.
    assert regions.bright_threshold(10.0) == 50
    assert regions.bright_threshold(0.0) == 40
    assert regions.bright_threshold(0.0, above=20.0) == 30  # never below 30
    assert regions.bright_threshold(215.0) == 255
    img = np.full((80, 80), 3, np.uint8)
    img[::8, ::8] = 20  # only the sub-sampled pixels count
    assert regions.background_level(img) == 20.0
    assert ballfind.BALL_BACKGROUND_STEP == regions.BACKGROUND_STEP == 8
    assert ballfind.BALL_THRESHOLD_ABOVE_BACKGROUND == regions.THRESHOLD_ABOVE_BACKGROUND == 40
    assert ballfind.BALL_MIN_LEVEL == regions.THRESHOLD_MIN_LEVEL == 30
    assert ballfind.find_balls(disc_image([(300.0, 200.0, 40.0)])).threshold == 48


def test_find_regions_gives_the_area_the_box_and_the_centre_of_a_disc() -> None:
    img = disc_image([(300.25, 180.75, 45.0)])
    found = find_regions(img, context())
    assert found.background_level == 8.0 and found.threshold == 48
    assert len(found.regions) == 1
    reg = found.regions[0]
    assert (reg.x, reg.y) == pytest.approx((300.25, 180.75), abs=0.1)
    assert reg.radius_px == pytest.approx(45.0, abs=0.7)
    assert not reg.merged and reg.moment_ratio > 0.97
    # Box convention of section 7.2: the outer edges of the pixels.
    assert reg.box_x_min == pytest.approx(300.25 - 45.0, abs=1.0)
    assert reg.box_x_max == pytest.approx(300.25 + 45.0, abs=1.0)
    assert reg.box_x_min % 1.0 == 0.5 and reg.box_y_max % 1.0 == 0.5
    assert found.mask(reg).sum() == reg.area_px


def test_two_ball_images_that_overlap_are_one_merged_region() -> None:
    img = disc_image([(250.0, 200.0, 45.0), (310.0, 200.0, 45.0)])
    found = find_regions(img, context(30.0, 50.0))
    assert len(found.regions) == 1 and found.regions[0].merged


def test_a_dark_mark_does_not_cut_the_region_into_pieces() -> None:
    img = disc_image([(300.0, 200.0, 45.0)])
    img[150:251, 299:301] = 8  # a dark line of 2 px across the ball (a marked ball)
    found = find_regions(img, context())
    assert len(found.regions) == 1 and found.regions[0].area_px > 0.95 * math.pi * 45.0**2


def test_regions_that_are_too_small_or_too_large_are_not_kept() -> None:
    img = disc_image([(100.0, 100.0, 10.0), (400.0, 200.0, 45.0)])
    img[300:, :] = 200  # a bright area much larger than 4 ball images
    found = find_regions(img, context(40.0, 50.0))
    assert [round(r.radius_px) for r in found.regions] == [45]
    assert found.bright_regions == 3


def test_a_white_frame_has_no_regions() -> None:
    found = find_regions(np.full((H, W), 250, np.uint8), context())
    assert found.threshold >= 255 and found.regions == () and found.labels is None


# ---------------------------------------------------------------- circle fit (steps 5 and 7)


def circle_points(
    x: float, y: float, r: float, n: int = 64, start: float = 0.0, arc: float = 360.0
):
    a = np.radians(start + arc * np.arange(n) / n)
    return np.stack([x + r * np.cos(a), y + r * np.sin(a)], axis=1)


def test_fit_circle_gives_the_exact_circle_of_exact_points() -> None:
    fit = fit_circle(circle_points(123.4, 56.7, 41.0))
    assert (fit.x, fit.y, fit.r) == pytest.approx((123.4, 56.7, 41.0), abs=1e-9)
    assert fit.rms_px == pytest.approx(0.0, abs=1e-9)
    assert fit.arc_deg == pytest.approx(360.0)
    assert fit.n_points == 64 and fit.inliers.all()
    assert fit.centre_sigma_px == circlefit.SIGMA_MIN_PX  # the minimum of section 7.3 step 7


def test_the_reported_uncertainty_follows_the_residuals() -> None:
    # Section 7.3 step 7, checked with a Monte Carlo of 400 circles (fixed seed).
    rng = np.random.default_rng(7)
    base = circle_points(300.0, 200.0, 50.0, n=64)
    normal = (base - [300.0, 200.0]) / 50.0
    fits = [fit_circle(base + normal * rng.normal(0.0, 0.5, 64)[:, None]) for _ in range(400)]
    for fit in fits[:5]:
        assert fit.centre_sigma_px == pytest.approx(fit.rms_px * math.sqrt(2.0 / fit.n_points))
        assert fit.r_sigma_px == pytest.approx(fit.rms_px * math.sqrt(1.0 / fit.n_points))
    sigma = float(np.mean([f.centre_sigma_px for f in fits]))
    assert np.std([f.x for f in fits]) == pytest.approx(sigma, rel=0.2)
    assert np.std([f.y for f in fits]) == pytest.approx(sigma, rel=0.2)
    assert np.std([f.r for f in fits]) == pytest.approx(
        float(np.mean([f.r_sigma_px for f in fits])), rel=0.2
    )


def test_fit_circle_removes_the_edge_points_of_a_tee() -> None:
    pts = circle_points(300.0, 200.0, 50.0, n=64)
    below = np.degrees(np.arctan2(pts[:, 1] - 200.0, pts[:, 0] - 300.0)) % 360.0
    tee = (below > 75.0) & (below < 105.0)  # the lines toward the tee find its far edge
    pts[tee, 1] += 12.0
    fit = fit_circle(pts)
    assert (fit.x, fit.y, fit.r) == pytest.approx((300.0, 200.0, 50.0), abs=1e-6)
    assert not fit.inliers[tee].any() and fit.inliers[~tee].all()


def test_fit_circle_uses_the_weights_of_the_caller() -> None:
    pts = circle_points(300.0, 200.0, 50.0, n=64)
    side = pts[:, 0] > 300.0
    biased = pts.copy()
    biased[side, 0] -= 0.8  # an edge inside the outline on one side (less than 1 px)
    w_low = np.where(side, 0.05, 1.0)
    heavy = fit_circle(biased)
    light = fit_circle(biased, w_low)
    assert abs(light.x - 300.0) < 0.5 * abs(heavy.x - 300.0)


def test_fit_circle_reports_the_arc_of_the_used_points() -> None:
    fit = fit_circle(circle_points(100.0, 100.0, 40.0, n=32, start=10.0, arc=180.0))
    assert fit.arc_deg == pytest.approx(180.0, abs=0.5)
    assert (fit.x, fit.y, fit.r) == pytest.approx((100.0, 100.0, 40.0), abs=1e-6)


@pytest.mark.parametrize(
    ("points", "weights"),
    [
        (np.zeros((2, 2)), None),
        (np.zeros((5, 3)), None),
        (np.full((5, 2), 3.0), None),
        (np.stack([np.arange(6.0), np.arange(6.0)], axis=1), None),
        (circle_points(0.0, 0.0, 10.0, n=8), np.zeros(8)),
        (circle_points(0.0, 0.0, 10.0, n=8), np.ones(7)),
        (circle_points(0.0, 0.0, 10.0, n=8), -np.ones(8)),
    ],
)
def test_fit_circle_refuses_bad_input(points: np.ndarray, weights: np.ndarray | None) -> None:
    with pytest.raises(ValueError):
        fit_circle(points, weights)


# ---------------------------------------------------------------- the first detector


def test_edge_points_lie_on_the_outline_of_a_disc() -> None:
    img = disc_image([(300.4, 190.6, 48.0)])
    edges = edge_points(img, 300.0, 190.0, 48.0)
    assert edges.points.shape == (64, 2) and np.all(edges.gradients > 10.0)
    d = np.hypot(edges.points[:, 0] - 300.4, edges.points[:, 1] - 190.6)
    assert np.abs(d - 48.0).max() < 0.2


def test_the_detector_finds_a_drawn_disc_to_a_small_part_of_a_pixel() -> None:
    img = disc_image([(312.37, 188.81, 47.3), (100.0, 300.0, 44.0)])
    before = img.copy()
    out = ClassicDetector().detect(img, context())
    np.testing.assert_array_equal(img, before)  # the detector does not change the array
    assert out.status == "ok" and len(out.balls) == 2 and out.clubs == ()
    ball = min(out.balls, key=lambda b: abs(b.x - 312.37))
    assert (ball.x, ball.y) == pytest.approx((312.37, 188.81), abs=0.05)
    assert ball.r == pytest.approx(47.3, abs=0.5)
    assert ball.arc_deg == pytest.approx(360.0, abs=0.5) and not ball.merged
    assert ball.brightness == pytest.approx(200.0, abs=3.0) and ball.saturated_fraction == 0.0
    assert 0.5 < ball.confidence <= 1.0
    assert ball.centre_sigma_px >= circlefit.SIGMA_MIN_PX


def test_the_detector_keeps_no_data_between_calls() -> None:
    det = ClassicDetector()
    a = disc_image([(312.37, 188.81, 47.3)])
    first = det.detect(a, context())
    det.detect(disc_image([(100.0, 100.0, 60.0)]), context())
    assert det.detect(a, context()) == first


def test_a_ball_out_of_the_radius_range_gives_no_observation() -> None:
    img = disc_image([(300.0, 200.0, 45.0)])
    assert ClassicDetector().detect(img, context(50.0, 60.0)).balls == ()


def test_a_saturated_ball_gives_its_saturated_fraction() -> None:
    img = disc_image([(300.0, 200.0, 45.0)], level=255.0)
    ball = ClassicDetector().detect(img, context()).balls[0]
    assert ball.saturated_fraction > 0.9
    assert (ball.x, ball.y) == pytest.approx((300.0, 200.0), abs=0.1)


def test_a_large_region_that_is_not_a_ball_is_a_club_head_with_its_box() -> None:
    img = np.full((H, W), 8, np.uint8)
    img[100:180, 200:420] = 180  # 220 x 80 px: more than 2 ball images, not round
    out = ClassicDetector().detect(img, context(30.0, 50.0))
    assert out.balls == () and len(out.clubs) == 1
    club = out.clubs[0]
    assert (club.box_x_min, club.box_y_min, club.box_x_max, club.box_y_max) == (
        199.5,
        99.5,
        419.5,
        179.5,
    )
    assert (club.x, club.y) == pytest.approx((309.5, 139.5))
    assert club.confidence == 0.5
