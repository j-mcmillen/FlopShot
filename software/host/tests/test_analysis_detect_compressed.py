"""Tests of a ball image whose noise estimate is too small (issue #513, detectors 1.11.0 and 1.11.1;
vision-design.md section 7.3, steps 6a, 7 and 12).

All images are synthetic: the model of a lit sphere of ``shading``, a small blur, a noise of 1.2
grey levels, and the two effects of a real camera: the JPEG compression (it removes the fine noise,
thus the estimate is too small) and a grey curve that is not linear. ``GREY_OF_FLASHES`` has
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
#: A strobe near the plane of the camera, as in the real unit.
LOW_LIGHT = (-0.13, 0.1, 0.0)
CONTEXT = DetectContext("b", 0, 8, 45.0, 75.0)


def grey_curve(light: np.ndarray | float) -> np.ndarray:
    """The grey level relative to 1 flash for a light in flashes: a smooth curve through
    ``GREY_OF_FLASHES``."""
    return (1.0 - 0.65 ** np.asarray(light, dtype=np.float64)) / 0.35


def light_of(
    flashes: float,
    balls: tuple[tuple[float, float], ...] = ((X, Y),),
    light: tuple[float, float, float] = LIGHT,
    mat: float = MAT,
    r: float = R,
) -> np.ndarray:
    """The light (in flashes: the median inside a ball is ``flashes``) of a frame with lit
    spheres of the radius ``r`` at ``balls``, on a mat with a little light."""
    lens = shading.Lens.of(None, SHAPE)
    out = np.zeros(SHAPE)
    for x, y in balls:
        x0, y0 = int(x) - 80, int(y) - 80
        ys, xs = np.mgrid[y0 : y0 + 160, x0 : x0 + 160].astype(np.float64)
        px, py = xs.ravel(), ys.ravel()
        p = np.array([*shading.start_sphere(lens, x, y, r), *light, 1.0, 0.0, 0.0, 0.0])
        shade = shading._shade(lens, shading.make_samples(lens, px, py, p), p)[0].reshape(xs.shape)
        shade /= np.median(shade[np.hypot(xs - x, ys - y) < 0.8 * r])
        out[y0 : y0 + 160, x0 : x0 + 160] += shade
    return flashes * (cv2.GaussianBlur(out, (0, 0), 0.6) + mat)


def leg_of(
    half: tuple[float, float], length: float, lean: float, side: float, fold: float, k: float
):
    """The light (1: the brightest line) of a smooth long object that is not a ball: a trouser leg.
    ``half``: half of its width at the top and at the bottom (px), ``lean``: its slope, ``side``:
    the light from one side, ``fold``: the depth of the folds, ``k``: the form of its cross
    section."""
    ys, xs = np.mgrid[: SHAPE[0], : SHAPE[1]].astype(np.float64)
    down = ys - 60.0
    width = half[0] + (half[1] - half[0]) * np.clip(down / length, 0.0, 1.0)
    u = (xs - (500.0 + lean * down)) / width
    light = np.sqrt(np.clip(1.0 - u * u, 0.0, 1.0)) ** k * (1.0 + side * u)
    light *= 1.0 + fold * np.sin(ys / 37.0 + u)
    return cv2.GaussianBlur(light * ((down > 0.0) & (down < length)), (0, 0), 1.5)


def mat_of(
    seed: int, density: float, size: float, bright: float, dark: float, soft: float, level: float
) -> np.ndarray:
    """The grey levels of a bare mat with grains at the lower edge of the frame, without a ball.
    ``density``: the part of the pixels with a grain, ``size``: the blur of a grain (px),
    ``bright`` and ``dark``: the mean levels of the grains, ``soft``: the soft texture (its
    standard deviation), ``level``: the level of the mat at the lower edge."""
    rng = np.random.default_rng(seed)
    ys = np.mgrid[: SHAPE[0], : SHAPE[1]][0].astype(np.float64)
    grain = rng.random(SHAPE) < density
    height = rng.exponential(1.0, SHAPE) * np.where(rng.random(SHAPE) < 0.6, bright, -dark)
    texture = cv2.GaussianBlur(np.where(grain, height, 0.0), (0, 0), size)
    texture *= 2.0 * math.pi * size**2
    cloth = cv2.GaussianBlur(rng.normal(0.0, 1.0, SHAPE), (0, 0), 6.0)
    texture += cloth * soft / cloth.std()
    down = np.clip((ys - 680.0) / 120.0, 0.0, 1.0)
    return np.where(ys < 680.0, 11.0, np.maximum(36.0 + (level - 36.0) * down + texture, 5.0))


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


def test_a_small_estimate_is_replaced_and_a_larger_one_is_not() -> None:
    floor = shading.QUANTISATION_DN
    limit = shading.REPLACED_NOISE_MAX_DN
    assert (shading.GREY_NOISE_FRACTION, limit) == (0.02, 0.5)
    # The steps of the estimate: the median of a whole-number response is 0 or 1, 2 and 3.
    steps = [max(k / (6.0 * 0.6745), floor) for k in (1, 2, 3)]
    assert steps == pytest.approx([0.289, 0.494, 0.741], abs=1e-3)
    assert [shading.limit_noise_dn(s, 100.0)[1] for s in steps] == [True, True, False]
    assert shading.limit_noise_dn(floor, 100.0) == (2.0, True)
    assert shading.limit_noise_dn(limit, 100.0) == (2.0, True)
    above = math.nextafter(limit, 1.0)
    assert shading.limit_noise_dn(above, 100.0) == (above, False)  # the hard switch
    assert shading.limit_noise_dn(floor, 5.0) == (floor, False)  # never a smaller noise
    assert shading.limit_noise_dn(0.494, 24.0) == (0.494, False)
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


@pytest.mark.parametrize(("quality", "noise"), [(90, 1.7), (95, 1.2), (98, 0.6)])
@pytest.mark.parametrize("flashes", [1, 2])
def test_an_estimate_one_step_above_the_floor(flashes: int, quality: int, noise: float) -> None:
    # The images of one real ball at rest have the estimate 0.289 or 0.494.
    image = picture(GREY_1 * grey_curve(light_of(float(flashes))), quality, noise)
    before = refine(image, grey_noise=False)
    assert before.noise_dn == pytest.approx(0.494, abs=1e-3)
    after = refine(image)
    assert after.noise_replaced and after.fit_ratio < before.fit_ratio
    ball = ClassicDetector().detect(image, CONTEXT).balls[0]
    assert ball.refined
    limit = classic.EDGE_BIAS_FRACTION * ball.r  # the lower limit goes with the replacement
    assert ball.centre_sigma_px >= limit and ball.r_sigma_px >= limit
    assert math.hypot(ball.x - X, ball.y - Y) <= ball.centre_sigma_px


def test_a_ball_with_noise_above_the_limit_keeps_the_old_limit() -> None:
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
    monkeypatch.setattr(classic, "_replaced_noise_sigma", lambda sigma, *_: sigma)
    image = picture(GREY_1 * grey_curve(light_of(2.0)), 75)
    ball = ClassicDetector().detect(image, CONTEXT).balls[0]
    assert ball.refined
    assert math.hypot(ball.x - X, ball.y - Y) > 5.0 * ball.centre_sigma_px


def test_the_lower_limit_is_only_for_a_replaced_noise() -> None:
    assert classic._replaced_noise_sigma(0.3, 57.5, False) == 0.3
    assert classic._replaced_noise_sigma(0.3, 57.5, True) == pytest.approx(1.15)
    assert classic._replaced_noise_sigma(1.6, 57.5, True) == 1.6  # it never decreases


@pytest.mark.parametrize("light", [LIGHT, LOW_LIGHT], ids=["high", "low"])
@pytest.mark.parametrize(
    ("mat", "flashes"),
    [(mat, flashes) for mat in (0.1, 0.2) for flashes in (1, 2, 3, 4, 5)],
)
def test_the_uncertainty_for_the_level_of_the_mat_and_the_light(
    mat: float, flashes: int, light: tuple[float, float, float], request: pytest.FixtureRequest
) -> None:
    if (mat, flashes, light) == (0.1, 5, LIGHT):
        reason = (
            "A known limit: the fit ratio is 3.4, thus the refinement is not used. The circle of "
            "step 5 is 2.3 px wrong with an uncertainty of 1.1 px."
        )
        request.applymarker(pytest.mark.xfail(reason=reason, strict=True))
    image = picture(GREY_1 * grey_curve(light_of(float(flashes), light=light, mat=mat)), 75)
    ball = ClassicDetector().detect(image, CONTEXT).balls[0]
    assert math.hypot(ball.x - X, ball.y - Y) <= ball.centre_sigma_px
    assert abs(ball.r - R) <= ball.r_sigma_px


@pytest.mark.xfail(
    reason="A known limit: with a light near the plane of the camera and 4 or 5 flashes, the "
    "refinement is not used and the detector gives the circle of step 5.",
    strict=True,
)
@pytest.mark.parametrize("mat", [0.1, 0.2])
@pytest.mark.parametrize("flashes", [4, 5])
def test_a_low_light_and_many_flashes_give_a_refined_circle(flashes: int, mat: float) -> None:
    image = picture(GREY_1 * grey_curve(light_of(float(flashes), light=LOW_LIGHT, mat=mat)), 75)
    assert ClassicDetector().detect(image, CONTEXT).balls[0].refined


@pytest.mark.parametrize(
    ("x", "y", "r", "light", "mat", "grey"),
    [
        (986.0, 637.0, 63.8, (-0.29, 0.25, -0.01), 0.13, 78.0),
        (929.0, 190.0, 55.3, (-0.18, -0.27, 0.03), 0.25, 70.0),
    ],
)
def test_a_wrong_refinement_near_the_limit_of_the_ratio_has_a_large_uncertainty(
    x: float, y: float, r: float, light: tuple[float, float, float], mat: float, grey: float
) -> None:
    # 5 flashes: the refinement is accepted, and its centre is 4.6 px and 2.7 px wrong.
    image = picture(grey * grey_curve(light_of(5.0, ((x, y),), light, mat, r)), 75)
    ball = ClassicDetector().detect(image, CONTEXT).balls[0]
    error = math.hypot(ball.x - x, ball.y - y)
    assert ball.refined
    assert error > 2.0 * classic.EDGE_BIAS_FRACTION * ball.r  # the first lower limit is too small
    assert error <= ball.centre_sigma_px
    assert abs(ball.r - r) <= ball.r_sigma_px


def test_the_lower_limit_of_the_centre_grows_with_the_ratio() -> None:
    fraction = classic._replaced_centre_fraction
    assert [fraction(q) for q in (0.6, 1.0, 2.0)] == [classic.EDGE_BIAS_FRACTION] * 3
    assert fraction(2.15) == pytest.approx(0.05)
    assert [fraction(q) for q in (2.3, 3.0, 6.0)] == [classic.REPLACED_SIGMA_FRACTION] * 3
    assert classic._replaced_noise_sigma(1.2, 50.0, True, fraction(3.0)) == pytest.approx(4.0)
    assert classic._replaced_noise_sigma(1.2, 50.0, False, fraction(3.0)) == 1.2


# ---------------------------------------------------------------- objects that are not balls


@pytest.mark.parametrize("quality", [75, 90])
@pytest.mark.parametrize(
    "leg",
    [
        ((61.19, 62.58), 351.47, 0.04, 0.13, 0.01, 0.57),
        ((55.67, 47.69), 342.52, 0.09, 0.22, 0.07, 0.63),
    ],
    ids=["straight", "narrow"],
)
def test_a_smooth_leg_is_not_a_chain_of_balls(leg: tuple, quality: int) -> None:
    # With the replacement noise in step 12, a chain of 7 spheres fits these legs: false balls at
    # the levels 45, 55 and 65 (the review of pull request #521).
    light = leg_of(*leg)
    context = DetectContext("b", 0, 8, 40.0, 75.0)
    for grey in (45.0, 55.0, 65.0, 80.0, 100.0):
        image = picture(grey * light + 6.0, quality)
        assert ClassicDetector().detect(image, context).balls == (), grey


@pytest.mark.xfail(
    reason="A known limit: step 10 uses the replacement noise, and one sphere fits a part of this "
    "leg. 6 of 1000 random legs give such a false ball.",
    strict=True,
)
def test_a_wide_leg_gives_no_ball_in_step_10() -> None:
    light = leg_of((72.63, 65.65), 225.73, -0.02, -0.25, 0.01, 0.41)
    image = picture(108.0 * light + 6.0, 90, seed=59)
    context = DetectContext("b", 0, 8, 40.0, 75.0)
    assert ClassicDetector().detect(image, context).balls == ()


@pytest.mark.parametrize(
    ("mat", "replaced"),
    [
        ((417, 0.0134, 1.5, 49.0, 11.0, 2.0, 54.0), True),
        ((29, 0.0205, 0.9, 31.0, 16.0, 2.5, 50.0), False),
    ],
    ids=["noise replaced", "noise not replaced"],
)
def test_a_circle_that_the_pixels_do_not_define_is_not_a_ball(
    mat: tuple, replaced: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A bare mat at the lower edge of the frame: the refinement passes the other gates, but its
    # uncertainty is more than its radius (version 1.11.1).
    image = picture(mat_of(*mat), 90, seed=mat[0])
    context = DetectContext("b", 0, 0, 31.0, 76.0)
    assert ClassicDetector().detect(image, context).balls == ()

    # Without the gate the detector gives the false ball.
    seen: list[shading.ShadedCircle | None] = []
    original = shading.refine_circle
    monkeypatch.setattr(
        shading, "refine_circle", lambda *a, **k: seen.append(original(*a, **k)) or seen[-1]
    )
    monkeypatch.setattr(classic, "REFINED_SIGMA_MAX_FRACTION", math.inf)
    (ball,) = ClassicDetector().detect(image, context).balls
    assert ball.refined and ball.centre_sigma_px > ball.r
    assert [c.noise_replaced for c in seen if c is not None and c.x == ball.x][0] is replaced


def test_the_limit_of_the_uncertainty_is_far_from_a_real_ball() -> None:
    # The largest lower limit of step 7 for a replaced noise is far below the gate.
    assert classic.REFINED_SIGMA_MAX_FRACTION == 1.0
    assert classic.REPLACED_SIGMA_FRACTION < 0.1 * classic.REFINED_SIGMA_MAX_FRACTION


# ---------------------------------------------------------------- step 12


def test_the_overlap_fit_does_not_use_the_replacement() -> None:
    # Two compressed ball images that overlap: the fit of step 12 is near the truth, but its noise
    # stays the estimate (the floor), thus the fit is refused as in 1.10.0. The price of no false
    # balls on a smooth leg.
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
    assert fit is not None and len(fit.balls) == 2
    for b, (x, y) in zip(sorted(fit.balls, key=lambda b: b.x), truth, strict=True):
        assert math.hypot(b.x - x, b.y - y) < 0.5
    assert fit.noise_dn == shading.QUANTISATION_DN
    assert fit.fit_ratio > classic.OVERLAP_FIT_RATIO_MAX
    assert balls is None
