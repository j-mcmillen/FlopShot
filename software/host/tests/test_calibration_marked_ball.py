"""The fit for fixture balls with marks (issue #535): rendered balls with marks, a camera that
compresses the bright grey levels, and JPEG compression. No real picture is used."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import replace

import cv2
import numpy as np
import pytest

from flopshot.analysis import geometry
from flopshot.analysis.types import BALL_RADIUS_M, BallObservation
from flopshot.calibration import fixture_solver, marked_ball
from flopshot.calibration.fixture_solver import FixtureSolveResult, solve_fixture
from flopshot.calibration.marked_ball import MarkedFit, fit_marked_balls
from flopshot.synth.arrangement import Arrangement, place, strobe_position
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.objects import make_fixture, render_calibration_frames
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition
from flopshot.synth.scene import Strobe

FDEF = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
H, W = 800, 1280
#: A soft shadow on one ball: the ball, its direction (+1: the right side), the light in the shadow,
#: and where it starts (ball radii from the centre).
Shadow = tuple[int, float, float, float]


class _Fixture:
    """The rendered matt fixture at one distance: the light and the true circles."""

    def __init__(self, distance_m: float) -> None:
        self.placement = place(Arrangement(0.25, "toed"), distance_m)
        self.cameras = synthetic_camera_calibration(self.placement.rig)
        strobe = Strobe(
            position_unit_m=strobe_position(self.placement, "enclosure"), e_per_us_at_ref=1200.0
        )
        frame = render_calibration_frames(
            make_fixture(self.placement.geometry, FDEF),
            self.placement.rig,
            first_us=1_000_000,
            frames=1,
            count=1,
            width_us=16,
            seed=None,
            strobe=strobe,
        )[0]
        pos = FDEF.positions_m()
        centres = np.stack(
            [self.placement.geometry.fixture_to_unit(pos[n]) for n in FDEF.ball_names]
        )
        self.circles = {
            cam: np.array(
                geometry.ball_circles(
                    self.cameras.cameras[cam],
                    geometry.pose_of(self.cameras, cam, self.cameras.t_unit_cam_b),
                    centres,
                    BALL_RADIUS_M,
                )
            )
            for cam in ("a", "b")
        }
        top = max(float(np.max(frame.electrons[cam])) for cam in ("a", "b"))
        self.light = {cam: np.array(frame.electrons[cam], dtype=float) / top for cam in ("a", "b")}

    def picture(
        self,
        cam: str,
        *,
        seed: int,
        marks: bool = True,
        gain: float = 1.0,
        shadow: Shadow | None = None,
    ) -> np.ndarray:
        """The picture of a camera whose grey level is not in proportion to the light."""
        light = self.light[cam].copy()
        rng = np.random.default_rng(seed)
        yy, xx = np.mgrid[0:H, 0:W]
        for x, y, r in self.circles[cam] if marks else ():
            turn, offset = rng.uniform(0.0, 2.0 * np.pi), rng.uniform(-0.6, 0.6)
            dx, dy = (xx - x) / r, (yy - y) / r
            u, v = dx * np.cos(turn) + dy * np.sin(turn), dy * np.cos(turn) - dx * np.sin(turn)
            mark = (np.abs(u - offset) < 0.05) & (np.abs(v) < 0.6)
            for a in (0.0, 0.35, 0.7):
                spot = turn + 2.0 + a
                mark |= np.hypot(dx - 0.7 * np.cos(spot), dy - 0.7 * np.sin(spot)) < 0.09
            light[mark & (np.hypot(dx, dy) < 0.97)] *= 0.15
        if shadow is not None:
            ball, side, level, edge = shadow
            x, y, r = self.circles[cam][ball]
            part = np.clip((side * (xx - x) / r - edge) / 0.15 + 0.5, 0.0, 1.0)
            light *= np.where(np.hypot(xx - x, yy - y) < r, 1.0 - (1.0 - level) * part, 1.0)
        light = np.maximum(cv2.GaussianBlur(light + 0.01, (0, 0), 0.9), 0.0)
        light += np.sqrt(light) * 0.01 * rng.normal(size=light.shape)
        grey = 245.0 * np.maximum(gain * light, 0.0) ** 0.4
        frame = np.clip(np.rint(grey), 0, 255).astype(np.uint8)
        done, data = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        assert done
        return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)

    def solve(
        self, *, marks: bool = True, gain: float = 1.0, shadow: Shadow | None = None
    ) -> FixtureSolveResult:
        a, b = (
            [
                self.picture(cam, seed=seed + k, marks=marks, gain=gain, shadow=shadow)
                for k in range(2)
            ]
            for cam, seed in (("a", 10), ("b", 20))
        )
        return solve_fixture(a, b, self.cameras, FDEF, level_reference="spirit_level_adjusted")


@pytest.fixture(scope="module")
def near() -> _Fixture:
    return _Fixture(0.60)


def _assert_good(fixture: _Fixture, result: FixtureSolveResult) -> None:
    cal = result.calibration
    assert not {"uncertainty_high", "accuracy_below_target"} & set(cal.reasons)
    assert cal.status != "fail"
    errors = []
    for k, ball in enumerate(result.matched_balls):
        for cam, obs in (("a", ball.a), ("b", ball.b)):
            x, y, _ = fixture.circles[cam][k]
            assert obs.centre_sigma_px < 0.4
            errors += [(obs.x - x) / obs.centre_sigma_px, (obs.y - y) / obs.centre_sigma_px]
    assert np.max(np.abs(errors)) < 4.0
    assert math.sqrt(float(np.mean(np.square(errors)))) < 1.5
    truth = fixture.placement.geometry.R_unit_fixture
    for column, sigma in ((0, cal.aim_sigma_deg), (2, cal.level_sigma_deg)):
        cosine = float(cal.R_unit_fixture[:, column] @ truth[:, column])
        assert math.degrees(math.acos(min(1.0, cosine))) < 2.5 * sigma


@pytest.mark.parametrize("marks", [True, False])
def test_the_solver_is_accurate_with_a_camera_that_compresses_the_grey_levels(
    near: _Fixture, marks: bool
) -> None:
    """The shading fit refuses each of these balls, also without marks: before, each ball had an
    outline circle and the result was ``uncertainty_high``."""
    _assert_good(near, near.solve(marks=marks))


@pytest.mark.parametrize("distance_m", [0.50, 0.70])
def test_the_limits_of_the_distance(distance_m: float) -> None:
    """At 0.7 m the names were ambiguous with the uncertainty of the outline circles."""
    fixture = _Fixture(distance_m)
    _assert_good(fixture, fixture.solve())


def test_a_saturated_ball_is_accurate(near: _Fixture) -> None:
    """The saturated pixels are not used. The curve is not known there, and this is not a reason
    to refuse the ball."""
    result = near.solve(gain=1.3)
    assert np.mean(near.picture("a", seed=10, gain=1.3) == 255) > 0.002
    _assert_good(near, result)


def test_a_fixture_that_is_far_from_the_strobe_is_accurate(near: _Fixture) -> None:
    """The brightest light has the grey level 151 here (issue #693: 171 in camera B with the real
    fixture at 0.67 m). Before, the limit was 180 and the result was ``uncertainty_high``."""
    _assert_good(near, near.solve(gain=0.3))


def test_a_dark_picture_does_not_give_a_small_uncertainty(near: _Fixture) -> None:
    """The fit is not accurate in dark pictures: the outline circles and their uncertainty stay."""
    result = near.solve(gain=0.2)
    assert "uncertainty_high" in result.calibration.reasons
    assert result.centre_sigma_px > 0.5


def _fit(fixture: _Fixture, cam: str, picture: np.ndarray, shift: float) -> list[MarkedFit]:
    circles = [(x + shift, y - shift, r + shift) for x, y, r in fixture.circles[cam]]
    uses = [
        ~fixture_solver._exclude_sector_mask((H, W), x, y, r, math.pi / 2.0, math.radians(60.0))
        for x, y, r in circles
    ]
    fits = fit_marked_balls(picture.astype(np.float64), circles, uses, fixture.cameras.cameras[cam])
    assert fits is not None
    return fits


@pytest.mark.parametrize("shift", [0.0, 1.5])
def test_the_error_is_small_from_a_start_that_is_wrong(near: _Fixture, shift: float) -> None:
    """An outline circle is 1 px to 3 px wrong. The robust fit can stop at a different minimum
    (up to 0.3 px away), but not at the start."""
    for fit, (x, y, _) in zip(
        _fit(near, "a", near.picture("a", seed=3), shift), near.circles["a"], strict=True
    ):
        assert math.hypot(fit.x - x, fit.y - y) < 0.5
        assert fit.explained > 0.8


def test_a_flat_disc_has_no_shading() -> None:
    """The grey curve of a flat disc does not increase to the full light: not a ball."""
    img = np.full((H, W), 3.0)
    cv2.circle(img, (500, 400), 45, 180.0, -1)
    img = cv2.GaussianBlur(img, (0, 0), 0.9)
    cameras = synthetic_camera_calibration(place(Arrangement(0.25, "toed"), 0.60).rig)
    use = ~fixture_solver._exclude_sector_mask(
        (H, W), 500.0, 400.0, 45.5, math.pi / 2.0, math.radians(60.0)
    )
    fits = fit_marked_balls(img, [(500.0, 400.0, 45.5)], [use], cameras.cameras["a"])
    assert fits is None or fits[0].curve_rise < 0.02


@pytest.mark.parametrize("shadow", [(1, 1.0, 0.25, 0.7)])
def test_a_shadow_on_one_ball_does_not_give_a_small_uncertainty(
    near: _Fixture, shadow: Shadow
) -> None:
    """The fit gives the shadow no weight and moves the sphere to the lit part of the ball. Before,
    such a result could be ``ok``."""
    result = near.solve(shadow=shadow)
    assert "uncertainty_high" in result.calibration.reasons
    ball = result.matched_balls[shadow[0]]
    assert max(ball.a.centre_sigma_px, ball.b.centre_sigma_px) > 0.5


Candidates = tuple[np.ndarray, np.ndarray, list[fixture_solver._BallCandidate]]


def _candidates(fixture: _Fixture, picture: np.ndarray, *, cam: str = "a") -> Candidates:
    """The mean picture of one camera and its four balls, from left to right."""
    mean_f, mean_u8 = fixture_solver._mean_frames([picture])
    model = fixture.cameras.cameras[cam]
    found = fixture_solver._detect_pass1(cam, mean_f, mean_u8, model, fixture.cameras)
    assert len(found) == 4
    return mean_f, mean_u8, sorted(found, key=lambda c: c.obs.x)


def _marked(fixture: _Fixture, balls: Candidates, *, cam: str = "a") -> list[BallObservation]:
    """The circles that the solver uses after the fit for balls with marks."""
    model = fixture.cameras.cameras[cam]
    out = fixture_solver._with_marks(cam, *balls, model, fixture.cameras)
    return [c.obs for c in out]


def _used(fixture: _Fixture, balls: Candidates) -> list[bool]:
    """For each ball: does the solver use the circle of the fit for balls with marks?"""
    return [o is not c.obs for o, c in zip(_marked(fixture, balls), balls[2], strict=True)]


@pytest.fixture(scope="module")
def balls(near: _Fixture) -> Candidates:
    return _candidates(near, near.picture("a", seed=10))


@pytest.fixture(scope="module")
def good_fits(near: _Fixture, balls: Candidates) -> list[MarkedFit]:
    """The fits of four balls that the solver uses."""
    kept: list[list[MarkedFit]] = []

    def fit(*args: object) -> list[MarkedFit] | None:
        fits = fit_marked_balls(*args)  # type: ignore[arg-type]
        assert fits is not None
        kept.append(fits)
        return fits

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(fixture_solver, "fit_marked_balls", fit)
        assert _used(near, balls) == [True] * 4
    return kept[0]


@pytest.mark.parametrize(
    ("change", "on", "used"),
    [
        ({"scale_dn": 7.5}, (0, 1, 2, 3), True),
        ({"scale_dn": 8.5}, (0, 1, 2, 3), False),
        ({"explained": 0.72}, (0, 1, 2, 3), True),
        ({"explained": 0.68}, (0, 1, 2, 3), False),
        ({"explained": -0.12}, (1,), True),
        ({"explained": -0.14}, (1,), False),
        ({"dark_arc_deg": 37.5}, (1,), True),
        ({"dark_arc_deg": 45.0}, (1,), False),
        ({"curve_rise": 0.03}, (0, 1, 2, 3), True),
        ({"curve_rise": 0.01}, (0, 1, 2, 3), False),
        ({"bright_dn": 137.0}, (0, 1, 2, 3), True),
        ({"bright_dn": 133.0}, (0, 1, 2, 3), False),
    ],
)
def test_the_solver_refuses_a_fit_outside_its_limits(
    near: _Fixture,
    balls: Candidates,
    good_fits: list[MarkedFit],
    monkeypatch: pytest.MonkeyPatch,
    change: dict[str, float],
    on: Sequence[int],
    used: bool,
) -> None:
    """The limits of step 6 of the specification, on the two sides of each limit. A negative
    ``explained`` is the difference from the other balls."""
    fits = [replace(f, explained=0.9) for f in good_fits]
    for k in on:
        values = dict(change)
        if values.get("explained", 0.0) < 0.0:
            values["explained"] += 0.9
        fits[k] = replace(fits[k], **values)  # type: ignore[arg-type]
    monkeypatch.setattr(fixture_solver, "fit_marked_balls", lambda *args: fits)
    assert _used(near, balls) == [used or k not in on for k in range(4)]


def test_a_fit_that_does_not_converge_is_refused(
    near: _Fixture, balls: Candidates, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fit stops at the limit of the iterations: no result, and the outline circles stay."""
    monkeypatch.setattr(marked_ball, "ITERATIONS", 5)
    assert _used(near, balls) == [False] * 4


def test_the_stated_uncertainty_agrees_with_the_true_error(
    near: _Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The surface does not follow the law of Lambert exactly: the fit has an error of its model,
    which it does not see. The true error divided by the stated uncertainty is 0.77 (root mean
    square). It is approximately two times larger if the uncertainty has only the value of the fit
    itself, and 0.52 if the uncertainty is 1.6 times larger."""
    monkeypatch.setattr(near, "light", {cam: light**0.85 for cam, light in near.light.items()})
    ratios: list[float] = []
    for seed, cam in ((100, "a"), (100, "b"), (101, "a"), (101, "b")):
        found = _candidates(near, near.picture(cam, seed=seed), cam=cam)
        circles = sorted(near.circles[cam].tolist())
        for obs, old, (x, y, _) in zip(
            _marked(near, found, cam=cam), found[2], circles, strict=True
        ):
            assert obs is not old.obs
            ratios += [(obs.x - x) / obs.centre_sigma_px, (obs.y - y) / obs.centre_sigma_px]
    assert 0.6 < math.sqrt(float(np.mean(np.square(ratios)))) < 1.1
    assert float(np.max(np.abs(ratios))) < 2.0


def test_only_a_shadow_gives_a_dark_arc(near: _Fixture) -> None:
    """A lit object at the outline also has no weight in the fit, but it is not a dark arc: real
    balls have such objects behind them."""
    dark = _fit(near, "a", near.picture("a", seed=3, shadow=(1, 1.0, 0.25, 0.7)), 0.0)
    assert dark[1].dark_arc_deg >= 45.0
    assert max(dark[k].dark_arc_deg for k in (0, 2, 3)) <= 22.5
    picture = near.picture("a", seed=3)
    x, y, r = near.circles["a"][1]
    yy, xx = np.mgrid[0:H, 0:W]
    picture[(np.hypot(xx - x, yy - y) > r) & (xx > x + 0.3 * r) & (xx < x + 1.3 * r) & (yy < y)] = (
        200
    )
    lit = _fit(near, "a", picture, 0.0)
    assert max(f.dark_arc_deg for f in lit) <= 22.5
