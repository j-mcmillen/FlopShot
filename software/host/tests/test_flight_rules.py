"""Tests of the rules and the accuracy of the flight fit (issue #627, vision-design.md section 8):
the lamp, the uncertainty, the amount of work of the search, objects that do not move, the images
at the edge of a picture and the direction of a path with two flashes."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import replace
from functools import cache
from typing import Any

import numpy as np
import pytest

from flopshot.analysis.calibration import CameraCalibration, SessionCalibration
from flopshot.analysis.flight import Solution, engine, solve_shot
from flopshot.analysis.flight.optics import View
from flopshot.analysis.flight.path import Path, Prior, Seen, shown, solve
from flopshot.analysis.flight.pictures import FlashFrames, Pictures
from flopshot.analysis.flight.result import velocity_cov
from flopshot.analysis.reference import angles_of
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import Flash
from flopshot.synth import Renderer, ShotSpec, render_shot
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.flash import pattern_around_launch
from flopshot.synth.scene import Strobe
from flopshot.synth.sets import profiles
from flopshot.synth.sets.build import BALL_Z_M

LAUNCH_US = 1_000_000.0
#: The synthetic ball images have no glare and no dark seam: their radius is the true one.
SETTINGS = replace(AnalysisSettings(), flight_grow=0.0)


class Shot:
    """A rendered shot: all the flashes in one picture of each camera."""

    def __init__(
        self,
        distance: float,
        values: tuple[float, float, float],
        flashes: tuple[int, int, float, float],
        lamp: str,
    ) -> None:
        before, after, period, delay = flashes
        rig, geometry = profiles.unit(profiles.PROFILES["measured"], distance)
        middle = 0.5 * np.asarray(rig.t_unit_cam_b, dtype=np.float64)
        strobe = {
            "centre": Strobe(position_unit_m=middle),  # the real unit
            "side": Strobe(),  # beside camera A
        }[lamp]
        spec = ShotSpec(
            ball_speed_mps=values[0],
            vla_deg=values[1],
            hla_deg=values[2],
            launch_us=LAUNCH_US,
            spin_rate_rpm=3000.0,
            spin_axis_deg=0.0,
            club_speed_mps=values[0] / 1.4,
            ball_fixture_m=(0.0, 0.0, BALL_Z_M),
        )
        pattern = pattern_around_launch(
            LAUNCH_US,
            before=before,
            after=after,
            period_us=int(period),
            width_us=12,
            first_after_us=delay,
        )
        made = render_shot(
            spec, geometry, rig, pattern, seed=7, strobe=strobe, renderer=Renderer(rig)
        )
        self.true = values
        self.cameras: CameraCalibration = synthetic_camera_calibration(rig, strobe=strobe)
        self.session: SessionCalibration = synthetic_session_calibration(geometry, rig)
        self.places = {f.flash.t_us: (f.at_rest, f.p_unit_m) for f in made.truth.flashes}
        times = tuple(
            Flash(f.frame, f.flash, f.start_us, f.t_us, f.width_us) for f in pattern.flashes()
        )
        lists = tuple(FlashFrames("ball", 0, f.flash, f.t_us, (0,)) for f in times)
        self.pictures = Pictures(
            {("a", 0): made.images["a"], ("b", 0): made.images["b"]},
            {"a": lists, "b": lists},
            ball_flashes=times,
        )

    def solve(self, settings: AnalysisSettings = SETTINGS, **changes: Any) -> Solution:
        pictures = replace(self.pictures, **changes)
        return solve_shot(pictures, self.cameras, self.session, settings=settings)

    def errors(self, solution: Solution) -> tuple[float, float, float]:
        """The errors of the speed (a part of 1), the VLA and the HLA (degrees)."""
        v = solution.result.fit.v_unit_mps
        assert v is not None, solution.result.fit
        speed, vla, hla = angles_of(self.session.R_unit_fixture.T @ v)
        assert hla is not None
        return speed / self.true[0] - 1.0, vla - self.true[1], hla - self.true[2]


@cache
def shot(
    distance: float,
    values: tuple[float, float, float],
    flashes: tuple[int, int, float, float],
    lamp: str = "centre",
) -> Shot:
    return Shot(distance, values, flashes, lamp)


EIGHT = (2, 6, 1750.0, 700.0)


# ---------------------------------------------------------------- the lamp (section 9.12)


@pytest.mark.parametrize("lamp", ["centre", "side"])
def test_the_lamp_does_not_move_the_centres(lamp: str) -> None:
    """The conditions of section 9.13 (AC2). Without the correction of the edge the centres of
    camera A and of camera B are 1 px wrong, in opposite directions for a lamp between the
    cameras: the speed is then 0.4 % too small."""
    speeds, moves = [], {"a": [], "b": []}
    for values in ((60.0, 12.0, 1.0), (33.0, 22.0, -2.0)):
        s = shot(0.6, values, EIGHT, lamp)
        solution = s.solve()
        speeds.append(s.errors(solution)[0])
        assert solution.context is not None
        zero, views = solution.context.zero_us, solution.context.views
        for seen in solution.candidates[0].seen:
            assert seen.t is not None
            at = min(s.places, key=lambda t, now=zero + 1e6 * seen.t: abs(t - now))
            moves[seen.camera].append(seen.xy - views[seen.camera].project(s.places[at][1]))
    print(lamp, speeds, {c: np.mean(m, axis=0).round(3) for c, m in moves.items()})
    for found in moves.values():
        assert len(found) >= 6
        assert np.all(np.abs(np.mean(found, axis=0)) < 0.2)
    assert max(abs(e) for e in speeds) < 0.002


# ---------------------------------------------------------------- the uncertainty (section 8.4)


def test_the_uncertainty_agrees_with_the_error() -> None:
    """A Monte Carlo test without pictures: centres with a known random error. The uncertainty has
    the factor ``flight_sigma_factor`` for the real ball images: the errors are smaller by it."""
    s = replace(AnalysisSettings(), flight_grow=0.0)
    rig, _ = profiles.unit(profiles.PROFILES["measured"], 0.6)
    cal = synthetic_camera_calibration(rig)
    views = {
        "a": View("a", cal.cameras["a"], np.eye(3), np.zeros(3)),
        "b": View(
            "b",
            cal.cameras["b"],
            np.asarray(cal.R_unit_cam_b, dtype=np.float64),
            np.asarray(cal.t_unit_cam_b, dtype=np.float64),
        ),
    }
    gravity = np.array([0.0, 9.81, 0.0])
    rest, v = np.array([-0.1, 0.05, 0.6]), np.array([40.0, -9.0, 1.0])
    true = Path(True, 0.004, rest, v, rest, 0.0, 0.0, gravity)
    prior = Prior(gravity, None, None, None, np.array([1.0, 0.0, 0.0]), 0.1)
    own = 0.3  # px
    spread = math.hypot(own, s.flight_centre_sigma_px)
    g = np.random.default_rng(627)

    def image(view: View, t: float | None) -> Seen:
        p = rest if t is None else true.at(t)
        xy = shown(view, p, 0.0) + g.normal(0.0, spread, 2)
        r = float(view.radius(p)) + g.normal(0.0, math.hypot(0.5, s.flight_radius_sigma_px))
        return Seen(view.camera, t, xy, np.eye(2) * own**2, r, 0.5)

    ratios = []
    for _ in range(150):
        seen = [image(w, t) for w in views.values() for t in (None, 0.0045, 0.0062, 0.0079)]
        got = solve(views, seen, true, prior, s)
        assert got is not None
        ratios.append((got.v - v) / np.sqrt(np.diag(velocity_cov(got, s))))
    rms = np.sqrt(np.mean(np.square(ratios), axis=0)) * s.flight_sigma_factor
    print("error / uncertainty without the factor:", rms.round(2))
    # The free launch point (``flight_launch_sigma_m``) is exact here: a little below 1.
    assert np.all(rms > 0.55) and np.all(rms < 1.15)
    assert np.all(np.abs(np.mean(ratios, axis=0)) < 0.25)


# ---------------------------------------------------------------- the work of the search


#: About 2 times the work that the test measured on 31 December 2026.
WORK_MAX = {"solve": 80, "measure": 1350}


def test_the_slowest_search_has_a_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """The work of the search, not its time: the number of least-squares fits and of measured
    images, for slow balls and for pictures with many round bright things."""
    work: Counter[str] = Counter()

    def counted(name: str) -> None:
        real = getattr(engine, name)

        def call(*args: Any, **kwargs: Any) -> Any:
            work[name] += 1
            return real(*args, **kwargs)

        monkeypatch.setattr(engine, name, call)

    counted("solve")
    counted("measure")
    # The ball images of a slow ball overlap: these shots had the longest time of 240 shots.
    most: Counter[str] = Counter()
    for distance, values, delay in (
        (0.633, (10.62, 12.57, -3.51), 995.0),
        (0.666, (8.29, 7.31, -1.14), 559.0),
    ):
        s = shot(distance, values, (2, 6, 1750.0, delay))
        g = np.random.default_rng(1)
        discs = {}
        for key, image in s.pictures.images.items():
            full = image.copy()
            yy, xx = np.mgrid[0 : full.shape[0], 0 : full.shape[1]]
            for _ in range(20):
                x, y = g.uniform(0, full.shape[1]), g.uniform(0, full.shape[0])
                full[np.hypot(xx - x, yy - y) < g.uniform(28, 45)] = g.integers(90, 250)
            discs[key] = full
        for images in (s.pictures.images, discs):
            work.clear()
            fit = s.solve(images=images).result.fit
            print(values, fit.status, fit.reason, dict(work))
            most |= work
    assert most["solve"] > 0 and most["measure"] > 0
    assert all(most[name] <= limit for name, limit in WORK_MAX.items()), most


# ---------------------------------------------------------------- what is not a ball in flight


def test_bright_round_objects_that_do_not_move() -> None:
    """Balls that lie near the path, as bright as the ball at rest: they are not images of the
    shot, and the values stay."""
    s = shot(0.6, (60.0, 12.0, 1.0), EIGHT)
    clean = s.solve()
    assert clean.context is not None
    r_unit, rest = s.session.R_unit_fixture, next(p for still, p in s.places.values() if still)
    images = {k: v.copy() for k, v in s.pictures.images.items()}
    for ahead, side, up in ((0.10, 0.02, -0.03), (0.22, -0.03, 0.09), (0.05, 0.0, 0.10)):
        p = rest + r_unit @ np.array([ahead, side, up])
        for cam, view in clean.context.views.items():
            image = images[cam, 0]
            yy, xx = np.mgrid[0 : image.shape[0], 0 : image.shape[1]]
            x, y = view.project(p)
            image[np.hypot(xx - x, yy - y) < float(view.radius(p))] = 235
    solution = s.solve(images=images)
    fit = solution.result.fit
    if fit.status != "ok":  # no value is permitted, a wrong one is not
        assert fit.reason is not None
        return
    speed, vla, hla = s.errors(solution)
    assert abs(speed) < 0.01 and abs(vla) < 0.5 and abs(hla) < 1.0


# ---------------------------------------------------------------- paths with two flashes


def test_an_image_at_the_edge_is_a_flash_of_the_path() -> None:
    """``checks`` has only the full images. An image that the edge cuts and that the fit used is a
    flash of the path (section 8.4, the rule of two flashes)."""
    solution = shot(0.6, (60.0, 12.0, 1.0), EIGHT).solve()
    c, context = solution.candidates[0], solution.context
    assert context is not None
    agree = SETTINGS.flight_agree_px
    times = c.flashes(context.views, agree)
    last = times[-1]
    assert len(times) >= 3 and {x.camera for x in c.seen if x.t == last} == {"a", "b"}
    cut = replace(c, checks=[k for k in c.checks if k.event.t != last])
    assert cut.flashes(context.views, agree) == times
    # It must be on the path.
    far = [replace(x, xy=x.xy + 2.0 * agree) if x.t == last else x for x in c.seen]
    assert replace(cut, seen=far).flashes(context.views, agree) == times[:-1]
    # A full image that does not agree never counts, also if the fit used it: else a path with
    # half the speed and an empty place between its two images had three flashes.
    empty = [
        replace(k, state="not_measured", used=False) if k.event.t == last else k for k in c.checks
    ]
    assert replace(c, checks=empty).flashes(context.views, agree) == times[:-1]


def test_two_flashes_far_from_the_target_line_give_no_value() -> None:
    """Two flashes cannot show that an unusual direction is wrong. Here the direction is true and
    the limit is small."""
    s = shot(0.559, (35.66, 29.63, 7.16), (1, 3, 4400.0, 3630.0), "side")
    usual = s.solve()
    c = usual.candidates[0]
    assert usual.context is not None
    assert len(c.flashes(usual.context.views, SETTINGS.flight_agree_px)) == 2
    assert usual.result.fit.status == "ok" and abs(s.errors(usual)[2]) < 1.0
    found = s.solve(replace(SETTINGS, flight_side_deg=5.0)).result.fit
    assert (found.status, found.reason) == ("rejected", "direction")
