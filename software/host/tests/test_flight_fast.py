"""Tests of the flight fit with fast balls and few ball images (issue #692, vision-design.md
sections 8.2 and 8.4): rendered shots of the stream mode (``flopshot.synth.fast``). The truth of the
render is only for the comparison."""

from __future__ import annotations

from dataclasses import replace
from functools import cache

import numpy as np
import pytest

from flopshot.analysis import AnalysisInput, AnalysisResult, analyse_record
from flopshot.analysis.flight import Solution, record_pictures, solve_shot, spacing
from flopshot.analysis.flight.engine import (
    Candidate,
    launch_shifts,
    rest_before,
    rest_missing,
    unused_between,
)
from flopshot.analysis.flight.result import build, judge
from flopshot.analysis.quality import CONTACT_TEXT
from flopshot.analysis.reference import angles_of
from flopshot.analysis.settings import AnalysisSettings
from flopshot.storage.model import Labels
from flopshot.synth.fast import LAUNCH_US, FastShot, MadeShot, make

#: No flash before the launch: no picture shows the ball at rest.
AWAY_3 = FastShot(65.0, 14.0, 2.0, 2000, 1000.0, 3, club_flashes=False, seed=11)
#: The pictures with its two images have no other flash that permits another time between them.
AWAY_2 = FastShot(65.0, 14.0, 2.0, 2000, 1000.0, 2, club_flashes=False, seed=111)
#: A driver: a ball on a tee of 40 mm with a low launch.
TEED = FastShot(
    53.6,
    11.87,
    -2.49,
    2000,
    2306.0,
    distance_m=0.654,
    club_flashes=False,
    seed=754800,
    unit="v2",
    along_m=-0.03,
    tee_m=0.04,
)
#: Club flashes before the launch light the ball at rest.
REST_2 = FastShot(65.0, 16.67, 5.47, 1500, 1000.0, 2, distance_m=0.643, seed=17)
REST_4 = FastShot(70.0, 11.0, -2.0, 1500, 1000.0, 4, seed=14)
#: Enclosure version 2. Before issue #692 its launch time was one flash too late.
REST_V2 = FastShot(
    50.11, 8.97, 3.73, 2000, 1866.0, distance_m=0.648, seed=52092, unit="v2", along_m=-0.027
)
SLOW_4 = FastShot(42.0, 14.0, 1.0, 1500, 1000.0, 4, seed=15)
#: The first flash comes during the contact with the club.
CONTACT = FastShot(55.0, 22.5, -3.3, 2000, 0.0, 4, club=True, club_flashes=False, seed=57)

#: The ball is almost at its place at the first flash, thus the path has two flashes.
REST_SHOWS = FastShot(
    67.8, 23.06, 4.04, 2000, 213.0, distance_m=0.698, seed=54090, unit="v2", along_m=0.032
)
#: The second ball flash gives no light: with and without a picture of the ball at rest. In
#: ``LOST_CUT`` the edge of the picture cuts one more image.
LOST_REST = FastShot(33.65, 23.83, -5.67, 2000, 1359.0, 3, distance_m=0.571, seed=731406, lost=(1,))
LOST_AWAY = FastShot(
    38.91, 15.17, -1.14, 2000, 1723.0, 3, 0.672, club_flashes=False, seed=731404, lost=(1,)
)
LOST_CUT = FastShot(
    32.53, 12.5, -4.91, 2000, 1762.0, 3, 0.688, club_flashes=False, seed=731432, lost=(1,)
)

CONTACT_V2 = FastShot(
    ball_speed_mps=66.0,
    vla_deg=21.28,
    hla_deg=3.4,
    period_us=2000,
    first_us=41,
    images=0,
    distance_m=0.677,
    club=True,
    club_flashes=False,
    seed=52076,
    unit="v2",
    along_m=-0.002,
)


@cache
def made(shot: FastShot) -> MadeShot:
    out = make(shot)
    assert out is not None
    return out


def solve(shot: FastShot) -> Solution:
    m = made(shot)
    return solve_shot(record_pictures(m.record, None), m.cameras, m.session, scale_sigma_ratio=0.0)


def errors(shot: FastShot, solution: Solution) -> tuple[float, float, float]:
    """The errors of the speed (a part of 1), the VLA and the HLA (degrees)."""
    v = solution.result.fit.v_unit_mps
    assert v is not None, solution.result.fit
    speed, vla, hla = angles_of(made(shot).session.R_unit_fixture.T @ v)
    assert hla is not None
    return speed / shot.ball_speed_mps - 1.0, vla - shot.vla_deg, hla - shot.hla_deg


def check(shot: FastShot, solution: Solution, flashes: int) -> None:
    fit = solution.result.fit
    assert (fit.status, fit.reason, fit.model) == ("ok", None, "straight")
    assert fit.n_positions == flashes
    speed, vla, hla = errors(shot, solution)
    assert abs(speed) < 0.005 and abs(vla) < 0.2 and abs(hla) < 0.4


@pytest.mark.parametrize(("shot", "flashes"), [(AWAY_3, 3), (AWAY_2, 2)])
def test_the_first_ball_in_flight_is_not_the_ball_at_rest(shot: FastShot, flashes: int) -> None:
    """Each image counts as an image in flight, and the launch time is not known. Before, the first
    image was the "ball at rest", and the launch time was the time of a flash."""
    solution = solve(shot)
    check(shot, solution, flashes)
    assert solution.result.fit.launch_us is None
    assert solution.result.positions.at_rest is None


def test_a_low_launch_from_a_tee_without_a_picture_of_the_ball_at_rest() -> None:
    """The path is at the height of the mat 0.19 m behind the tee. With a search of 0.20 m
    (``flight_tee_reach_m``), the small errors of the first values gave no path."""
    check(TEED, solve(TEED), 3)


def test_a_ball_at_rest_in_the_pictures_gives_the_launch_time() -> None:
    """The fit took the first image in flight of ``REST_V2`` as the ball at rest: a launch time that
    was 2 ms too late, without a sign."""
    for shot, flashes in ((REST_4, 4), (REST_V2, 3)):
        solution = solve(shot)
        check(shot, solution, flashes)
        assert solution.result.fit.launch_us == pytest.approx(LAUNCH_US, abs=60.0)


def test_a_dark_place_of_the_ball_at_rest_excludes_a_launch_time() -> None:
    """Two images can have the flashes 0 and 1, or 2 and 3. With 2 and 3, the picture of camera B
    must show the ball at rest at the flashes 0 and 1."""
    solution = solve(REST_2)
    assert solution.result.fit.launch_us == pytest.approx(LAUNCH_US, abs=60.0)
    ctx, best = solution.context, solution.candidates[0]
    assert ctx is not None
    assert launch_shifts(ctx.shot, best) == []
    assert rest_missing(ctx.shot, best, best.path.t0) == 0
    assert rest_missing(ctx.shot, best, best.path.t0 + 0.003) > 0


def test_the_contact_with_the_club_does_not_change_the_path() -> None:
    """At the first flash the ball is still at the club face, thus not on the line of its flight.
    With that image the speed was 0.7 % to 1.4 % wrong."""
    solution = solve(CONTACT)
    check(CONTACT, solution, 3)


# ---------------------------------------------------------------- two flashes


def analyse(shot: FastShot) -> AnalysisResult:
    m = made(shot)
    return analyse_record(
        AnalysisInput(
            record=m.record,
            record_dir=None,
            labels=Labels(),
            camera_calibration=m.cameras,
            session_calibration=m.session,
        )
    )


def test_two_flashes_without_a_ball_at_rest_do_not_give_a_measured_speed() -> None:
    """Nothing shows if the club touched the ball at the first flash."""
    result = analyse(AWAY_2)
    assert result.fit is not None and result.fit.ok
    assert result.fit.checks.contact_possible
    for key in ("ball_speed_mps", "hla_deg"):
        assert result.quality.values[key].status == "estimated", key
    assert result.quality.values["vla_deg"].status == "measured"
    (flag,) = [f for f in result.quality.flags if f.name == "few_ball_images"]
    assert CONTACT_TEXT in flag.text


def test_a_contact_that_the_residuals_do_not_show_is_in_the_uncertainty() -> None:
    """Enclosure version 2: with the first flash the speed is 0.7 % too low, and its images add less
    than the limit to the squared residuals. The speed was ``measured`` with an error of 3 standard
    uncertainties."""
    result = analyse(CONTACT_V2)
    value = result.quality.values["ball_speed_mps"]
    assert result.fit is not None and result.fit.ok and result.fit.n_positions == 3
    assert value.value is not None and value.uncertainty is not None
    assert value.status == "estimated"
    assert abs(value.value - CONTACT_V2.ball_speed_mps) < 2.0 * value.uncertainty


def test_three_flashes_give_a_measured_speed() -> None:
    result = analyse(AWAY_3)
    assert result.fit is not None and not result.fit.checks.contact_possible
    assert result.quality.values["ball_speed_mps"].status == "measured"


@pytest.mark.parametrize("shot", [LOST_REST, LOST_AWAY, LOST_CUT])
def test_a_lost_ball_image_does_not_give_double_the_speed(shot: FastShot) -> None:
    """The second ball flash gives no light. The images of the flashes 0 and 2 then look like those
    of two adjacent flashes of a ball with double the speed: 67, 78 and 65 m/s."""
    solution = solve(shot)
    fit = solution.result.fit
    assert fit.status == "rejected"
    # The wrong path is there: only the rules for its flashes stop it.
    fast = float(np.linalg.norm(solution.candidates[0].path.v))
    assert fast == pytest.approx(2.0 * shot.ball_speed_mps, rel=0.02)
    assert analyse(shot).quality.values["ball_speed_mps"].status == "none"


def test_a_cut_image_shows_that_a_ball_image_is_not_used() -> None:
    """The path takes the flashes 0, 2 and 4 of a ball: the edge of the picture cuts the image of
    the last one. Only camera A has the place between the last two images fully in the picture, and
    it shows the ball of flash 3 there."""
    solution = solve(LOST_CUT)
    best, ctx = solution.candidates[0], solution.context
    assert ctx is not None
    assert unused_between(ctx.shot, best) is not None
    assert solution.result.fit.reason == "image_mismatch"


def test_two_images_that_can_have_other_flashes_give_no_speed() -> None:
    """All the flashes are in the same picture, and nothing shows the time between the two images:
    a dark place between them can also be a lost image."""
    fit = solve(replace(AWAY_2, seed=109)).result.fit
    assert (fit.status, fit.reason) == ("rejected", "few_images")


def test_the_pictures_of_the_ball_at_rest_exclude_another_spacing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With more time between the two images, the ball is slower and its launch is earlier. A
    picture that shows the ball at rest with later flashes only excludes that launch."""
    solution = solve(REST_SHOWS)
    check(REST_SHOWS, solution, 2)
    ctx, best = solution.context, solution.candidates[0]
    assert ctx is not None
    assert rest_before(ctx.shot, best, best.path.t0)
    assert not rest_before(ctx.shot, best, best.path.t0 - 0.02)
    monkeypatch.setattr(spacing, "rest_before", lambda *_: True)
    assert solve(REST_SHOWS).result.fit.reason == "few_images"


# ---------------------------------------------------------------- the club as a ball


def test_a_bounce_needs_images_after_the_bounce() -> None:
    """Images of the club head gave a flat "flight after a bounce" that was at the mat only after
    most of its images: 30 m/s for a ball of 65 m/s."""
    from test_flight_fit import bounce_shot

    s = bounce_shot(14.0, 30.0, 2.0, 0.08)
    solution = solve_shot(s.pictures, s.cameras, s.session, settings=AnalysisSettings())
    c, ctx = solution.candidates[0], solution.context
    assert ctx is not None and not c.path.straight and c.rest is not None
    assert judge(c, (), ctx) is None
    last = max(k.event.t for k in c.checks)
    assert judge(replace(c, begin=last), (), ctx) == "few_images"


def test_a_path_that_skips_each_second_ball_image_is_not_a_result() -> None:
    """The ball images 0 and 2 as the images of two flashes, one after the other: the double speed.
    The ball image between them tells that it is wrong."""
    solution = solve(SLOW_4)
    c, ctx = solution.candidates[0], solution.context
    assert ctx is not None and c.rest is not None
    assert unused_between(ctx.shot, c) is None
    times = sorted({k.event.t for k in c.checks})
    first, third = c.path.at(times[0]), c.path.at(times[2])
    v = (third - first) / (times[1] - times[0])
    fast = replace(c.path, straight=False, t0=times[0], start=first, v=v)
    kept = tuple(k for k in c.checks if k.event.t in times[:2])
    wrong = replace(c, path=fast, rest=None, checks=kept)
    assert unused_between(ctx.shot, wrong) == (times[0], times[1])
    assert judge(wrong, (), ctx) == "image_mismatch"


def test_a_path_with_few_flashes_that_agree_poorly_is_estimated() -> None:
    """Between the limit of a straight path (4) and that of each path (12), the values stay, but
    they are not ``measured``: two real shots with a correct speed had 4.4 and 5.4."""
    solution = solve(AWAY_3)
    c, ctx = solution.candidates[0], solution.context
    assert ctx is not None

    def with_quality(chi2: float) -> Candidate:
        return replace(c, path=replace(c.path, chi2=chi2 * c.path.dof))

    limit = ctx.settings.flight_bounce_chi2
    for chi2, poor in ((0.9 * limit, False), (1.5 * limit, True)):
        path = with_quality(chi2)
        assert judge(path, (), ctx) is None
        assert build(path, None, ctx).fit.checks.images_poor is poor
    wrong = with_quality(1.1 * ctx.settings.flight_chi2_max)
    assert judge(wrong, (), ctx) == "image_mismatch"


def test_a_flash_at_the_launch_shows_the_ball_at_rest() -> None:
    """The first flash is at the launch, and its picture has more flashes: the same images agree
    with a launch one flash later. Then there is no launch time, not one of the two."""
    shot = FastShot(40.0, 16.78, 5.25, 2000, 0.0, 4, distance_m=0.583, seed=1004)
    solution = solve(shot)
    check(shot, solution, 3)
    launch = solution.result.fit.launch_us
    assert launch is None or launch == pytest.approx(LAUNCH_US, abs=60.0)
