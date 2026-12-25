"""Tests of the detector interface and of the first detector without a render (task V4-T1,
issue #83; vision-design.md sections 6, 7 and 11.2).

The images are drawn here: discs with an exact area of each pixel (a box filter), on a dark
background. The accuracy on rendered frames of ``flopshot.synth`` is in
``test_analysis_detect_synth.py``.
"""

from __future__ import annotations

import math
import warnings

import cv2
import numpy as np
import pytest

from flopshot.analysis.detect import (
    ClassicDetector,
    DetectContext,
    Detector,
    circlefit,
    classic,
    edge_points,
    find_regions,
    fit_circle,
    regions,
    shading,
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
        # Only the pixels in the box of the disc (and 1 px more) can have a sample inside it.
        y0, y1 = max(math.floor(y - r) - 1, 0), min(math.ceil(y + r) + 2, shape[0])
        x0, x1 = max(math.floor(x - r) - 1, 0), min(math.ceil(x + r) + 2, shape[1])
        if y0 >= y1 or x0 >= x1:
            continue
        by, bx = yy[y0:y1, x0:x1], xx[y0:y1, x0:x1]
        inside = np.zeros(by.shape)
        for oy in off:
            for ox in off:
                inside += ((bx + ox - x) ** 2 + (by + oy - y) ** 2 <= r * r).astype(np.float64)
        box = cover[y0:y1, x0:x1]
        cover[y0:y1, x0:x1] = np.maximum(box, inside / (n * n))
    img = background + (level - background) * cover
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


def context(r_min: float = 30.0, r_max: float = 74.0, camera: str = "a") -> DetectContext:
    return DetectContext(camera, 0, 3, r_min, r_max)  # type: ignore[arg-type]


# ---------------------------------------------------------------- interface (section 7.1)


def test_the_classic_detector_obeys_the_detector_interface() -> None:
    det = ClassicDetector()
    assert isinstance(det, Detector)
    assert (det.name, det.version) == ("classic", "1.10.0")
    out = det.detect(disc_image([(200.0, 150.0, 45.0)]), context(camera="b"))
    assert isinstance(out, FrameDetections)
    assert (out.camera, out.frame, out.status) == ("b", 0, "ok")
    assert (out.detector, out.detector_version) == ("classic", "1.10.0")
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


def ball_on_tee_before_a_mat(ball: tuple[float, float, float] = (300.3, 170.6, 45.0)) -> np.ndarray:
    """A ball on a tee in front of a bright mat: the mat (grey level 60 to 130, above the
    threshold of step 2) fills the lower part of the image, and the tee (255) joins the ball to
    it. As the study profile at 0.5 m (review of #173, fix 2)."""
    img = disc_image([ball])
    x, y, r = ball
    rows = np.arange(240, H)
    img[240:, :] = np.rint(60.0 + 70.0 * (rows - 240) / (H - 240))[:, None].astype(np.uint8)
    img[int(y + r) - 2 : 241, int(x) - 6 : int(x) + 7] = 255
    return img


def test_a_ball_on_a_tee_before_a_bright_mat_is_cut_out_of_the_large_region() -> None:
    # Step 3a: the ball, the tee and the mat are one region, more than 4 ball images. Without
    # step 3a (detector 1.1.0) no region is kept; with it, the ball and the tee are one piece.
    img = ball_on_tee_before_a_mat()
    ctx = context(30.0, 50.0)
    old = find_regions(img, ctx, split_large=False)
    assert old.regions == () and old.bright_regions == 1
    found = find_regions(img, ctx)
    assert len(found.regions) == 1
    piece = found.regions[0]
    assert piece.piece and not piece.merged
    # The piece is the ball and the tee: its centre is near the ball centre.
    assert math.hypot(piece.x - 300.3, piece.y - 170.6) < 3.0
    assert 0.98 * math.pi * 45.0**2 < piece.area_px < 1.1 * math.pi * 45.0**2
    # The smooth part of the large region (the mat) is background now.
    assert found.labels is not None and found.labels[300, 100] == 0
    out = ClassicDetector().detect(img, ctx)
    assert len(out.balls) == 1 and out.clubs == ()
    ball = out.balls[0]
    assert (ball.x, ball.y) == pytest.approx((300.3, 170.6), abs=0.1)
    assert ball.r == pytest.approx(45.0, abs=0.5) and not ball.merged


@pytest.mark.parametrize(
    "image",
    [
        disc_image([(312.37, 188.81, 47.3), (100.0, 300.0, 44.0)]),
        disc_image([(250.0, 200.0, 45.0), (310.0, 200.0, 45.0)]),
        disc_image([(300.0, 200.0, 45.0)], level=255.0),
    ],
    ids=["two discs", "merged", "saturated"],
)
def test_step_3a_changes_nothing_in_a_frame_without_a_large_region(image: np.ndarray) -> None:
    ctx = context(30.0, 50.0)
    old = find_regions(image, ctx, split_large=False)
    new = find_regions(image, ctx)
    assert new.regions == old.regions and new.bright_regions == old.bright_regions
    assert old.labels is not None and new.labels is not None
    np.testing.assert_array_equal(new.labels, old.labels)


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


def _covariance_sigmas(fit: circlefit.CircleFit, points: np.ndarray, weights: np.ndarray):
    """The uncertainty of section 7.3 step 7, computed here from its formula: ``(J^T W J)^-1
    x sum(W r^2) / (n - 3)`` on the kept points, W = weight x Huber weight."""
    p, w = points[fit.inliers], weights[fit.inliers] / weights.max()
    d = np.hypot(p[:, 0] - fit.x, p[:, 1] - fit.y)
    res = d - fit.r
    w = w * np.minimum(1.0, circlefit.HUBER_PX / np.maximum(np.abs(res), 1e-12))
    j = np.stack([-(p[:, 0] - fit.x) / d, -(p[:, 1] - fit.y) / d, -np.ones_like(d)], axis=1)
    cov = np.linalg.inv((j.T * w) @ j) * np.sum(w * res * res) / (len(p) - 3)
    return math.sqrt(np.linalg.eigvalsh(cov[:2, :2])[-1]), math.sqrt(cov[2, 2])


def test_the_reported_uncertainty_follows_the_residuals() -> None:
    # Section 7.3 step 7, checked with a Monte Carlo of 400 circles (fixed seed).
    rng = np.random.default_rng(7)
    base = circle_points(300.0, 200.0, 50.0, n=64)
    normal = (base - [300.0, 200.0]) / 50.0
    noisy = [base + normal * rng.normal(0.0, 0.5, 64)[:, None] for _ in range(400)]
    fits = [fit_circle(p) for p in noisy]
    for fit, pts in zip(fits[:5], noisy[:5], strict=True):
        c_sig, r_sig = _covariance_sigmas(fit, pts, np.ones(64))
        assert fit.centre_sigma_px == pytest.approx(c_sig)
        assert fit.r_sigma_px == pytest.approx(r_sig)
        # A full circle with equal weights: the formula of the first version, with n - 3.
        assert fit.centre_sigma_px == pytest.approx(
            fit.rms_px * math.sqrt(2.0 / (fit.n_points - 3)), rel=0.05
        )
    sigma = float(np.mean([f.centre_sigma_px for f in fits]))
    assert np.std([f.x for f in fits]) == pytest.approx(sigma, rel=0.2)
    assert np.std([f.y for f in fits]) == pytest.approx(sigma, rel=0.2)
    assert np.std([f.r for f in fits]) == pytest.approx(
        float(np.mean([f.r_sigma_px for f in fits])), rel=0.2
    )


@pytest.mark.parametrize("weighted", [False, True], ids=["equal_weights", "weights"])
@pytest.mark.parametrize("arc_deg", [240.0, 180.0, 130.0])
def test_the_reported_uncertainty_is_right_for_a_partial_arc(
    arc_deg: float, weighted: bool
) -> None:
    # Review finding F5: the uncertainty comes from the covariance of the fit, thus it is
    # right for a partial arc (the detector accepts arcs down to 120 degrees) and with
    # weights. Monte Carlo of 300 circles of 40 points, 0.5 px radial noise (fixed seed). The
    # weights are relative inverse variances: the noise of a point is 0.5 px / sqrt(weight).
    # The first version reported 1 / 2.3 of the real spread at 180 degrees and 1 / 4 at 130.
    rng = np.random.default_rng(int(arc_deg) + (1000 if weighted else 0))
    a = np.radians(np.linspace(0.0, arc_deg, 40))
    base = np.stack([300.0 + 50.0 * np.cos(a), 200.0 + 50.0 * np.sin(a)], axis=1)
    normal = (base - [300.0, 200.0]) / 50.0
    w = 0.3 + 0.7 * (1.0 + np.cos(a - 0.3)) / 2.0 if weighted else np.ones(a.size)
    noise = 0.5 / np.sqrt(w)
    fits = [
        fit_circle(base + normal * (rng.normal(0.0, 1.0, a.size) * noise)[:, None], w)
        for _ in range(300)
    ]
    assert np.median([f.arc_deg for f in fits]) == pytest.approx(arc_deg, abs=10.0)
    # The centre value is for the worse axis (toward the gap of the arc).
    worst = max(np.std([f.x for f in fits]), np.std([f.y for f in fits]))
    assert worst == pytest.approx(float(np.mean([f.centre_sigma_px for f in fits])), rel=0.2)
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
    # Detector 1.3.0 (section 7.3.2): a head without a shaft has a confidence below 0.3, the
    # smallest confidence that the club step uses (1.2.0 gave 0.5).
    assert club.confidence == 0.25


def _ball_and_head(head_level: int, club: bool = True) -> np.ndarray:
    """A saturated ball (r 40 px) and a bright head band (100 px high, 300 px long) that touches
    it: one region larger than the area limit. The band is narrower than the square of step 3a,
    thus it stays in the piece of the ball: the piece is out of the area limits. ``club``: also
    a club head with its shaft away from the ball (an observation of confidence 0.6)."""
    img = disc_image([(420.0, 200.0, 40.0)], level=255.0, background=20.0)
    band = np.zeros_like(img)
    band[150:250, 90:390] = head_level
    img = np.maximum(img, band)
    if club:
        img[300:370, 500:590] = 160
        cv2.line(img, (545, 300), (585, 0), 90, 12)
    return img


def _loop(img: np.ndarray, ctx: DetectContext) -> tuple:
    """The balls of steps 1 to 10 (the ball loop of detector 1.3.0)."""
    search = find_regions(img, ctx)
    return tuple(b for r in search.regions for b in classic.balls_in_region(img, r, ctx, search))


def test_step_11_finds_the_ball_in_the_saturated_core_of_a_lost_region(monkeypatch) -> None:
    # Section 7.3 step 11 (version 1.4.0): the ball at rest with the club head on it. The
    # ball loop of steps 1 to 10 finds no ball in the region. Without step 13 (version 1.10.0),
    # which runs before step 11 and finds this ball too (the next test).
    monkeypatch.setattr(classic, "balls_in_club_light", lambda *a: list(a[3]))
    img = _ball_and_head(200)
    ctx = context(36.0, 44.0)
    assert _loop(img, ctx) == ()
    out = ClassicDetector().detect(img, ctx)
    assert any(c.confidence >= classic.SATURATED_CORE_CLUB_CONFIDENCE for c in out.clubs)
    assert len(out.balls) == 1
    ball = out.balls[0]
    # The edge toward the head (255 to 200) is weaker than the free edge: 0.37 px toward the
    # head, inside the uncertainty of a ball of step 11.
    assert (ball.x, ball.y, ball.r) == pytest.approx((420.0, 200.0, 40.0), abs=0.5)
    assert ball.merged
    # Review J3: the part 0.07 r of step 11 in the uncertainty.
    assert ball.centre_sigma_px >= classic.SATURATED_CORE_SIGMA_FRACTION * ball.r
    assert ball.r_sigma_px >= classic.SATURATED_CORE_SIGMA_FRACTION * ball.r
    assert math.hypot(ball.x - 420.0, ball.y - 200.0) < ball.centre_sigma_px


def test_step_13_finds_the_ball_of_step_11_before_it() -> None:
    out = ClassicDetector().detect(_ball_and_head(200), context(36.0, 44.0))
    (ball,) = out.balls
    assert ball.merged and ball.refined
    error = math.hypot(ball.x - 420.0, ball.y - 200.0)
    # The uncertainty is less than that of step 11 (0.07 r), and it covers the error.
    assert error < ball.centre_sigma_px < classic.SATURATED_CORE_SIGMA_FRACTION * ball.r


def test_step_11_gives_nothing_without_a_saturated_core() -> None:
    # A head band and a ball that is not saturated (level 230): no core, no ball (as 1.3.0).
    img = _ball_and_head(200)
    img[img == 255] = 230
    ctx = context(36.0, 44.0)
    assert ClassicDetector().detect(img, ctx).balls == _loop(img, ctx)


def test_step_11_does_not_run_in_a_frame_without_a_club_head() -> None:
    # Review J1 and J2: step 11 runs only in a frame with a club observation of 0.3 or more.
    img = _ball_and_head(200, club=False)
    ctx = context(36.0, 44.0)
    out = ClassicDetector().detect(img, ctx)
    assert not any(c.confidence >= classic.SATURATED_CORE_CLUB_CONFIDENCE for c in out.clubs)
    assert out.balls == _loop(img, ctx) == ()


FULL_H, FULL_W = 800, 1280


def _drawn_without_club(kind: str) -> np.ndarray:
    """The drawn conditions of the review of the integration (J1), full size, no club: a
    saturated round object of 0.9 ball radius (r 60 px at 0.5 m: 54 px) inside a glare patch
    of 230 grey levels, or touching a bright stripe of the mat (200), or touching a bright
    shoe-like blob (235)."""
    img = np.full((FULL_H, FULL_W), 20, np.uint8)
    x, y, r = 640, 420, 54
    if kind == "glare":
        cv2.ellipse(img, (x, y), (300, 85), 0, 0, 360, 230, -1)
    elif kind == "stripe":
        img[y + r - 2 : y + r + 88, :] = 200
    else:  # a shoe-like blob
        cv2.ellipse(img, (x + r + 255, y + 10), (260, 75), 5, 0, 360, 235, -1)
    disc = disc_image(
        [(float(x), float(y), float(r))], level=255.0, background=0.0, shape=(FULL_H, FULL_W)
    )
    return np.maximum(img, disc)


@pytest.mark.parametrize("kind", ["glare", "stripe", "shoe"])
def test_a_saturated_round_object_at_a_bright_object_without_a_club_gives_no_added_ball(
    kind: str,
) -> None:
    # Review J1: version 1.4.0 as first built gave false static balls of confidence 1.0 on
    # such frames. Now step 11 does not run without a club head: the balls of the ball loop.
    img = _drawn_without_club(kind)
    ctx = context(50.0, 70.0)
    out = ClassicDetector().detect(img, ctx)
    assert out.balls == _loop(img, ctx)


def test_a_drawn_disc_that_is_not_a_lit_sphere_keeps_the_circle_of_the_edge_fit() -> None:
    # Section 7.3 step 6a: a flat disc is not the image of a lit sphere. The fit of the
    # refinement does not reach the noise (here only the rounding), thus the detector gives
    # the circle of step 5, with refined false and the bias term in its uncertainty.
    img = disc_image([(312.37, 188.81, 47.3)])
    ball = ClassicDetector().detect(img, context()).balls[0]
    assert not ball.refined
    assert (ball.x, ball.y) == pytest.approx((312.37, 188.81), abs=0.05)
    assert ball.centre_sigma_px == pytest.approx(classic.EDGE_BIAS_FRACTION * ball.r, rel=0.05)


def test_the_outline_of_degenerate_sphere_parameters_gives_no_warning() -> None:
    # Review finding F9: the outline of a sphere whose cone is not an ellipse (a sphere very
    # near the camera or far from the axis) took the square root of a negative number.
    lens = shading.Lens.of(None, (800, 1280))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        far = shading.outline_circle(lens, np.array([2600.0, 400.0, 6000.0, 0.0, 0.0, 0.0]))
        assert far is None
        good = shading.outline_circle(lens, np.array([640.0, 400.0, 50.0, 0.0, 0.0, 0.0]))
    assert good is not None and good[2] == pytest.approx(50.0, rel=1e-3)


def _fuzz_images(chosen: set[int]) -> list[np.ndarray]:
    """The random images of the robustness probe of the review of PR #173 (``fuzz.py``, seed
    7): noise, discs and shaded blobs, some across the border of the image. The random draws
    of all 300 images are made in their order; only the ``chosen`` images are built."""
    rng = np.random.default_rng(7)
    out = []
    for i in range(300):
        h, w = int(rng.integers(5, 800)), int(rng.integers(5, 1280))
        level, spread = rng.integers(0, 120), rng.uniform(0, 15)
        noise = rng.normal(level, spread, (h, w))
        img = np.clip(noise, 0, 255).astype(np.uint8) if i in chosen else None
        for _ in range(int(rng.integers(0, 6))):
            c = (int(rng.integers(-60, w + 60)), int(rng.integers(-60, h + 60)))
            r = int(rng.integers(5, 120))
            if rng.random() < 0.5:
                value = int(rng.integers(0, 256))
                if img is not None:
                    cv2.circle(img, c, r, value, -1)
            else:
                gain = rng.uniform(80, 400)
                if img is not None:
                    yy, xx = np.mgrid[0:h, 0:w]
                    d2 = (xx - c[0]) ** 2 + (yy - c[1]) ** 2
                    z = np.sqrt(np.maximum(r * r - d2, 0)) / r
                    val = np.clip(gain * np.maximum(0, 0.6 * z - 0.5 * (xx - c[0]) / r), 0, 255)
                    img = np.where(d2 < r * r, np.maximum(img, val), img).astype(np.uint8)
        if img is not None:
            out.append(img)
    return out


def test_the_detector_gives_no_warning_on_the_images_of_the_robustness_probe() -> None:
    # Review finding F9: image 234 of the probe gave "invalid value encountered in sqrt" in
    # the refinement (the outline of degenerate parameters). The images around it too.
    det = ClassicDetector()
    ctx = DetectContext("a", 0, 3, 30.0, 74.0)  # type: ignore[arg-type]
    images = _fuzz_images(set(range(228, 241)))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        for img in images:
            for ball in det.detect(img, ctx).balls:
                assert np.all(np.isfinite([ball.x, ball.y, ball.r, ball.centre_sigma_px]))


@pytest.mark.parametrize(
    ("xc", "yc", "rc", "dist"),
    [
        (640.0, 400.0, 50.0, (0.0, 0.0, 0.0, 0.0, 0.0)),
        (320.0, 210.0, 48.0, (0.0, 0.0, 0.0, 0.0, 0.0)),
        (980.0, 610.0, 52.0, (-0.18, 0.05, 0.001, -0.002, 0.0)),
    ],
    ids=["on_axis", "off_axis", "distorted"],
)
def test_analytic_shading_jacobians_match_central_differences(
    xc: float, yc: float, rc: float, dist: tuple[float, float, float, float, float]
) -> None:
    from flopshot.analysis.calibration import CameraModel

    model = CameraModel(
        fx_px=1420.0,
        fy_px=1415.0,
        cx_px=645.0,
        cy_px=395.0,
        dist=dist,
        width_px=1280,
        height_px=800,
    )
    lens = shading.Lens.of(model, (800, 1280))
    p = np.array([xc, yc, rc, 0.35, -0.25, -0.8], dtype=np.float64)
    o = shading.outline_circle(lens, p)
    assert o is not None
    ox, oy, orr = o
    x0, x1 = max(0, math.floor(ox - orr - 4)), min(1280, math.ceil(ox + orr + 5))
    y0, y1 = max(0, math.floor(oy - orr - 4)), min(800, math.ceil(oy + orr + 5))
    xs = np.arange(x0, x1, 2, dtype=np.float64)
    ys = np.arange(y0, y1, 2, dtype=np.float64)
    gx, gy = np.meshgrid(xs, ys)
    px, py = gx.ravel(), gy.ravel()
    samples = shading.make_samples(lens, px, py, p)
    val, jl, jg = shading._shade_eval(lens, samples, p, light_jac=True, geom_jac=True)
    assert jl is not None and jg is not None
    assert np.all(np.isfinite(val)) and np.max(val) > 0.1

    # Exclude exact boundary/limb kinks where cover or hit switches branch at h.
    inner_edge = (gx.ravel() - ox) ** 2 + (gy.ravel() - oy) ** 2
    smooth = (np.abs(np.sqrt(inner_edge) - orr) > 1.5) & (val > 1e-4)
    assert np.count_nonzero(smooth) > 50

    jac = np.hstack([jg, jl])
    steps = (1e-5, 1e-5, 1e-5, 1e-6, 1e-6, 1e-6)
    for k, h in enumerate(steps):
        q_plus = p.copy()
        q_minus = p.copy()
        q_plus[k] += h
        q_minus[k] -= h
        v_plus, _, _ = shading._shade_eval(lens, samples, q_plus)
        v_minus, _, _ = shading._shade_eval(lens, samples, q_minus)
        fd = (v_plus - v_minus) / (2.0 * h)
        err = np.abs(jac[smooth, k] - fd[smooth])
        scale = np.maximum(np.max(np.abs(fd[smooth])), 1e-3)
        assert float(np.max(err)) / scale < 1e-5


def test_shade_sparse_batched_matches_scalar_calls() -> None:
    lens = shading.Lens.of(None, (800, 1280))
    px = np.linspace(450.0, 750.0, 900)
    py = np.linspace(300.0, 500.0, 900)
    dx, dy, dz = lens.rays(px, py)
    w = np.ones_like(dx)
    p0 = np.array([550.0, 380.0, 42.0, 0.0, 0.0, 0.0])
    p1 = np.array([640.0, 420.0, 48.0, 0.0, 0.0, 0.0])
    st0 = shading._sphere_state(lens, p0)
    st1 = shading._sphere_state(lens, p1)
    across = 2.0
    half_band = 0.5 / (lens.f * across)
    states = [st0, st1]
    cx = np.array([s[0][0] for s in states])
    cy = np.array([s[0][1] for s in states])
    cz = np.array([s[0][2] for s in states])
    c0x = np.array([s[1][0] for s in states])
    c0y = np.array([s[1][1] for s in states])
    c0z = np.array([s[1][2] for s in states])
    dist = np.array([s[2] for s in states])
    sin_a = np.array([s[3] for s in states])
    alpha = np.array([s[4] for s in states])
    inv_r0 = np.array([s[5] for s in states])
    dalpha_r = np.array([s[6] for s in states])
    ddist_r = np.array([s[7] for s in states])
    cos_lo = np.cos(alpha + half_band)
    cos_hi = np.cos(alpha - half_band)

    dx2 = np.concatenate([dx, dx])
    dy2 = np.concatenate([dy, dy])
    dz2 = np.concatenate([dz, dz])
    w2 = np.concatenate([w, w])
    bid = np.concatenate([np.zeros(dx.size, dtype=np.intp), np.ones(dx.size, dtype=np.intp)])

    b_idx, b_val, b_jl, b_jg = shading.shade_samples(
        dx2,
        dy2,
        dz2,
        w2,
        lens.f,
        lens.model.fx_px,
        lens.model.fy_px,
        across,
        cx,
        cy,
        cz,
        c0x,
        c0y,
        c0z,
        dist,
        sin_a,
        alpha,
        inv_r0,
        dalpha_r,
        ddist_r,
        0.5,
        -0.4,
        -1.2,
        cos_lo,
        cos_hi,
        need_light=True,
        need_geom=True,
        ball_id=bid,
        scale_light_with_dist=False,
    )
    assert b_jl is not None and b_jg is not None
    # Compare against separate single-sphere calls.
    for k, st in enumerate(states):
        s_idx, s_val, s_jl, s_jg = shading.shade_samples(
            dx,
            dy,
            dz,
            w,
            lens.f,
            lens.model.fx_px,
            lens.model.fy_px,
            across,
            st[0][0],
            st[0][1],
            st[0][2],
            st[1][0],
            st[1][1],
            st[1][2],
            st[2],
            st[3],
            st[4],
            st[5],
            st[6],
            st[7],
            0.5,
            -0.4,
            -1.2,
            float(cos_lo[k]),
            float(cos_hi[k]),
            need_light=True,
            need_geom=True,
            scale_light_with_dist=False,
        )
        assert s_jl is not None and s_jg is not None
        off = k * dx.size
        mask = (b_idx >= off) & (b_idx < off + dx.size)
        np.testing.assert_array_equal(b_idx[mask] - off, s_idx)
        np.testing.assert_allclose(b_val[mask], s_val, atol=1e-12, rtol=1e-12)
        for j in range(3):
            np.testing.assert_allclose(b_jl[j][mask], s_jl[j], atol=1e-12, rtol=1e-12)
            np.testing.assert_allclose(b_jg[j][mask], s_jg[j], atol=1e-12, rtol=1e-12)


def test_samples_edge_cache_does_not_alias_shifted_sub_indices() -> None:
    lens = shading.Lens.of(None, (800, 1280))
    xs = np.arange(590.0, 695.0, dtype=np.float64)
    ys = np.arange(350.0, 455.0, dtype=np.float64)
    gx, gy = np.meshgrid(xs, ys)
    px, py = gx.ravel(), gy.ravel()
    sub = shading.sub_grid(4)
    sub_cache = shading.SubRayCache(lens, px, py, sub)
    edge_cache: list = [None, None]
    r = 30.0
    lim = r * 1.02 + shading.EDGE_BAND_PX + 3.0
    for cx in (640.0, 641.0, 643.0):
        p = np.array([cx, 400.0, r, 0.0, 0.0, 0.0])
        idx = np.flatnonzero((px - cx) ** 2 + (py - 400.0) ** 2 <= lim * lim)
        cached = shading.make_samples(
            lens,
            px[idx],
            py[idx],
            p,
            sub,
            sub_cache=sub_cache,
            sub_indices=idx,
            edge_cache=edge_cache,
        )
        uncached = shading.make_samples(lens, px[idx], py[idx], p, sub)
        np.testing.assert_array_equal(cached.owner, uncached.owner)
        np.testing.assert_array_equal(cached.weight, uncached.weight)
        for comp_c, comp_u in zip(cached.rays, uncached.rays, strict=True):
            assert float(np.max(np.abs(comp_c - comp_u))) == 0.0


def test_shade_sparse_chunk_handles_more_than_chunk_size_without_work() -> None:
    lens = shading.Lens.of(None, (800, 1280))
    n = shading.SHADE_CHUNK + 232
    xs = np.linspace(570.0, 710.0, n)
    ys = np.linspace(330.0, 470.0, n)
    dx, dy, dz = lens.rays(xs, ys)
    w = np.ones(n, dtype=np.float64)
    p = np.array([640.0, 400.0, 48.0, 0.0, 0.0, 0.0])
    c, c0, dist, sin_a, alpha, inv_r0, dalpha_r, ddist_r = shading._sphere_state(lens, p)
    across = 4.0
    half_band = 0.5 / (lens.f * across)
    cos_lo = math.cos(alpha + half_band)
    cos_hi = math.cos(alpha - half_band)

    idx_c, val_c, jl_c, jg_c = shading.shade_samples_chunk(
        dx,
        dy,
        dz,
        w,
        lens.f,
        lens.model.fx_px,
        lens.model.fy_px,
        across,
        c[0],
        c[1],
        c[2],
        c0[0],
        c0[1],
        c0[2],
        dist,
        sin_a,
        alpha,
        inv_r0,
        dalpha_r,
        ddist_r,
        0.5,
        -0.4,
        -1.2,
        cos_lo,
        cos_hi,
        need_light=True,
        need_geom=True,
        work=None,
    )
    idx_s, val_s, jl_s, jg_s = shading.shade_samples(
        dx,
        dy,
        dz,
        w,
        lens.f,
        lens.model.fx_px,
        lens.model.fy_px,
        across,
        c[0],
        c[1],
        c[2],
        c0[0],
        c0[1],
        c0[2],
        dist,
        sin_a,
        alpha,
        inv_r0,
        dalpha_r,
        ddist_r,
        0.5,
        -0.4,
        -1.2,
        cos_lo,
        cos_hi,
        need_light=True,
        need_geom=True,
        work=None,
    )
    assert jl_c is not None and jg_c is not None and jl_s is not None and jg_s is not None
    np.testing.assert_array_equal(idx_c, idx_s)
    np.testing.assert_allclose(val_c, val_s, atol=1e-12, rtol=1e-12)
    for j in range(3):
        np.testing.assert_allclose(jl_c[j], jl_s[j], atol=1e-12, rtol=1e-12)
        np.testing.assert_allclose(jg_c[j], jg_s[j], atol=1e-12, rtol=1e-12)
