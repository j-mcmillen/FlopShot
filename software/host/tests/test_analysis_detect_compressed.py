"""Tests of a ball image whose noise estimate is at its floor (issue #513, detector 1.11.0;
vision-design.md section 7.3, steps 6a, 7 and 12).

All images are synthetic: the model of a lit sphere of ``shading``, a small blur, a noise of 1.2
grey levels, and the two effects of a real camera: the JPEG compression (it removes the fine noise,
thus the estimate is at its floor) and a grey curve that is not linear. ``GREY_OF_FLASHES`` has
the numbers of the measurement on real balls at rest (issue #513).
"""

from __future__ import annotations

import math

import cv2
import numpy as np
import pytest

from flopshot.analysis.detect import (
    ClassicDetector,
    DetectContext,
    classic,
    find_regions,
    overlap,
    shading,
)

SHAPE = (800, 1280)
#: The true circle of the ball (px).
X, Y, R = 568.0, 560.0, 57.5
#: The median grey level of a ball with the light of one flash.
GREY_1 = 76.0
#: The grey level of a ball with the light of 1 to 5 flashes, relative to 1 flash (measured).
GREY_OF_FLASHES = {1: 1.0, 2: 1.65, 3: 2.06, 4: 2.35, 5: 2.55}
#: The strobe, in units of the distance of the ball. Of the places that were examined, this one
#: gives the largest errors of the centre with the grey curve.
LIGHT = (-0.13, 0.1, 0.66)
#: The light of the mat, relative to the ball (real frames of camera A: 15 of 76 grey levels).
MAT = 0.2
CONTEXT = DetectContext("b", 0, 8, 45.0, 75.0)


def grey_curve(light: np.ndarray | float) -> np.ndarray:
    """The grey level relative to 1 flash for a light in flashes: a smooth curve through
    ``GREY_OF_FLASHES``."""
    return (1.0 - 0.65 ** np.asarray(light, dtype=np.float64)) / 0.35


def light_of(flashes: float, balls: tuple[tuple[float, float], ...] = ((X, Y),)) -> np.ndarray:
    """The light (in flashes: the median inside a ball is ``flashes``) of a frame with lit
    spheres at ``balls``, on a mat with a little light."""
    lens = shading.Lens.of(None, SHAPE)
    out = np.zeros(SHAPE)
    for x, y in balls:
        x0, y0 = int(x) - 80, int(y) - 80
        ys, xs = np.mgrid[y0 : y0 + 160, x0 : x0 + 160].astype(np.float64)
        px, py = xs.ravel(), ys.ravel()
        p = np.array([*shading.start_sphere(lens, x, y, R), *LIGHT, 1.0, 0.0, 0.0, 0.0])
        shade = shading._shade(lens, shading.make_samples(lens, px, py, p), p)[0].reshape(xs.shape)
        shade /= np.median(shade[np.hypot(xs - x, ys - y) < 0.8 * R])
        out[y0 : y0 + 160, x0 : x0 + 160] += shade
    return flashes * (cv2.GaussianBlur(out, (0, 0), 0.6) + MAT)


def picture(grey: np.ndarray, quality: int | None, noise: float = 1.2, seed: int = 1) -> np.ndarray:
    """The camera image: noise, whole grey levels, and the JPEG compression (``None``: none)."""
    rng = np.random.default_rng(seed)
    img = np.clip(np.rint(grey + rng.normal(0.0, noise, grey.shape)), 0, 255).astype(np.uint8)
    if quality is None:
        return img
    ok, data = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    assert ok
    return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)


def refine(image: np.ndarray, **kwargs) -> shading.ShadedCircle:
    """The refinement from a circle of step 5: too small, and moved toward the light."""
    out = shading.refine_circle(image, X + 0.8, Y, R - 1.2, **kwargs)
    assert out is not None
    return out


def test_the_grey_curve_of_the_tests_is_the_measured_one() -> None:
    for flashes, grey in GREY_OF_FLASHES.items():
        assert float(grey_curve(flashes)) == pytest.approx(grey, abs=0.03)


# ---------------------------------------------------------------- the noise for the fit ratio


def test_an_estimate_at_its_floor_is_replaced_and_one_above_it_is_not() -> None:
    floor = shading.QUANTISATION_DN
    assert shading.GREY_NOISE_FRACTION == 0.02
    assert shading.limit_noise_dn(floor, 100.0) == (2.0, True)
    above = math.nextafter(floor, 1.0)
    assert shading.limit_noise_dn(above, 100.0) == (above, False)  # the hard switch
    assert shading.limit_noise_dn(floor, 5.0) == (floor, False)  # never a smaller noise
    noise, replaced = shading.limit_noise_dn(math.nan, 100.0)
    assert math.isnan(noise) and not replaced


@pytest.mark.parametrize("quality", [75, 90])
def test_a_compressed_ball_is_refined_again(quality: int) -> None:
    image = picture(GREY_1 * light_of(1.0), quality)
    before = refine(image, grey_noise=False)
    assert before.noise_dn == shading.QUANTISATION_DN and not before.noise_replaced
    assert before.fit_ratio > classic.FIT_RATIO_MAX  # detector 1.10.0 refused it
    after = refine(image)
    assert after.noise_replaced and after.fit_ratio <= classic.FIT_RATIO_MAX
    assert (after.x, after.y, after.r) == (before.x, before.y, before.r)
    ball = ClassicDetector().detect(image, CONTEXT).balls[0]
    assert ball.refined
    assert math.hypot(ball.x - X, ball.y - Y) < 0.5
    limit = classic.EDGE_BIAS_FRACTION * ball.r
    assert ball.centre_sigma_px >= limit and ball.r_sigma_px >= limit


def test_a_ball_with_noise_above_the_floor_keeps_the_old_limit() -> None:
    # The hard switch: without the compression the estimate is the noise. The grey curve then
    # makes the fit ratio larger than the limit, as before.
    image = picture(GREY_1 * grey_curve(light_of(4.0)), None)
    out = refine(image)
    assert out.noise_dn == pytest.approx(1.2, rel=0.15) and not out.noise_replaced
    assert out == refine(image, grey_noise=False)
    assert out.fit_ratio > classic.FIT_RATIO_MAX
    assert not any(b.refined for b in ClassicDetector().detect(image, CONTEXT).balls)


def test_a_flat_compressed_disc_is_not_a_lit_sphere() -> None:
    ys, xs = np.mgrid[: SHAPE[0], : SHAPE[1]]
    flat = np.where(np.hypot(xs - X, ys - Y) < R, 150.0, 10.0)
    balls = ClassicDetector().detect(picture(flat, 90), CONTEXT).balls
    assert not any(b.refined for b in balls)


# ---------------------------------------------------------------- the lower limit (step 7)


@pytest.mark.parametrize("quality", [75, 90])
@pytest.mark.parametrize("flashes", [1, 2, 3, 4, 5])
def test_the_uncertainty_covers_the_error_of_the_grey_curve(flashes: int, quality: int) -> None:
    image = picture(GREY_1 * grey_curve(light_of(float(flashes))), quality)
    ball = ClassicDetector().detect(image, CONTEXT).balls[0]
    assert ball.refined
    limit = classic.EDGE_BIAS_FRACTION * ball.r
    error = math.hypot(ball.x - X, ball.y - Y)
    assert ball.centre_sigma_px >= limit and ball.r_sigma_px >= limit
    assert error <= ball.centre_sigma_px and abs(ball.r - R) <= ball.r_sigma_px


def test_the_uncertainty_without_the_lower_limit_is_too_small(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The reason of the lower limit: the fit ratio does not show the error of the grey curve.
    monkeypatch.setattr(classic, "_replaced_noise_sigma", lambda sigma, r, replaced: sigma)
    image = picture(GREY_1 * grey_curve(light_of(2.0)), 75)
    ball = ClassicDetector().detect(image, CONTEXT).balls[0]
    assert ball.refined
    assert math.hypot(ball.x - X, ball.y - Y) > 5.0 * ball.centre_sigma_px


def test_the_lower_limit_is_only_for_a_replaced_noise() -> None:
    assert classic._replaced_noise_sigma(0.3, 57.5, False) == 0.3
    assert classic._replaced_noise_sigma(0.3, 57.5, True) == pytest.approx(1.15)
    assert classic._replaced_noise_sigma(1.6, 57.5, True) == 1.6  # it never decreases


# ---------------------------------------------------------------- step 12


def test_the_overlap_fit_of_compressed_ball_images() -> None:
    truth = ((X, Y), (X + 1.4 * R, Y - 0.4 * R))
    image = picture(GREY_1 * light_of(1.0, truth), 75)
    search = find_regions(image, CONTEXT)
    region = max(search.regions, key=lambda g: g.area_px)
    seen: list[overlap.OverlapFit | None] = []
    original = overlap.fit_overlap
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            overlap, "fit_overlap", lambda *a, **k: seen.append(original(*a, **k)) or seen[-1]
        )
        balls = classic.balls_in_chain(image, region, CONTEXT, search)
    fit = seen[0]
    assert fit is not None and fit.noise_replaced
    # Detector 1.10.0 refused the fit.
    assert fit.robust_dn / shading.QUANTISATION_DN > classic.OVERLAP_FIT_RATIO_MAX
    assert balls is not None and len(balls) == 2
    for b, (x, y) in zip(sorted(balls, key=lambda b: b.x), truth, strict=True):
        limit = classic.EDGE_BIAS_FRACTION * b.r
        assert b.centre_sigma_px >= limit and b.r_sigma_px >= limit
        assert math.hypot(b.x - x, b.y - y) <= b.centre_sigma_px
