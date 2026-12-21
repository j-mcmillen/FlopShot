"""Rules of the fixture solver and of the V3-T8 benchmark that the second review of pull request
#202 found without a test (R2-N3):

- m4: a fixture definition without measured positions never gets the scale correction
  (calibration-fixture-spec.md section 14: ``fixture_not_measured``; the design positions are
  not a measurement of the part).
- m7: the pass rule of the benchmark uses the limits of issue #82 (0.2 degrees, 5 mm).

Also the radius range of the ball images, against the numbers of the specification (issue #330).
"""

from __future__ import annotations

import math
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from flopshot.analysis.geometry import FOCAL_NOMINAL_PX
from flopshot.calibration import benchmark as cal_bench
from flopshot.calibration.fixture_solver import ball_radius_range_px, solve_fixture
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects import make_fixture, render_calibration_frames
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition
from flopshot.synth.scene import Strobe
from flopshot.synth.study.arrangement import Arrangement, place
from flopshot.synth.study.optics import F_NUMBER_SELLER, psf_sigma_px
from flopshot.synth.study.rendered import blur_and_expose, strobe_position


@pytest.fixture(scope="module")
def not_measured() -> dict:
    data = dict(DEFAULT_FIXTURE_DEFINITION)
    data["measured_positions_m"] = None
    fdef = FixtureDefinition.from_json(data)
    p = place(Arrangement(0.25, "toed"), 0.60)
    fixture = make_fixture(p.geometry, fdef)
    st = Strobe(position_unit_m=strobe_position(p, "centre"), e_per_us_at_ref=1200.0)
    cal = render_calibration_frames(
        fixture, p.rig, first_us=1_000_000, frames=1, count=1, width_us=16, seed=None, strobe=st
    )[0]
    psf = psf_sigma_px(0.60, 0.60, F_NUMBER_SELLER)
    fa = blur_and_expose(cal.electrons["a"], psf, p, "a", 61)
    fb = blur_and_expose(cal.electrons["b"], psf, p, "b", 62)
    return {"fdef": fdef, "fa": fa, "fb": fb, "cc": synthetic_camera_calibration(p.rig)}


@pytest.mark.parametrize("factor", [1.005, 1.01])
def test_no_scale_correction_without_measured_positions(not_measured: dict, factor: float) -> None:
    cc = not_measured["cc"]
    wrong = replace(cc, t_unit_cam_b=cc.t_unit_cam_b * factor)
    res = solve_fixture([not_measured["fa"]], [not_measured["fb"]], wrong, not_measured["fdef"])
    sc = res.calibration
    assert "fixture_not_measured" in sc.reasons
    assert "scale_corrected" not in sc.reasons
    assert "scale_error_high" not in sc.reasons
    # The position of camera B is not changed.
    assert np.allclose(sc.t_unit_cam_b, wrong.t_unit_cam_b, atol=1e-9)
    # The scale error is still measured and reported (information only).
    assert sc.scale_error_ratio == pytest.approx(factor - 1.0, abs=0.0025)


# --- The pass rule of the benchmark (m7) ----------------------------------------------------


def _rot(axis: np.ndarray, deg: float) -> np.ndarray:
    axis = axis / np.linalg.norm(axis)
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    a = math.radians(deg)
    return np.eye(3) + math.sin(a) * k + (1 - math.cos(a)) * (k @ k)


def _row(*, turn_deg: float = 0.0, offset_mm: float = 0.0) -> cal_bench.CalibrationBenchmarkRow:
    p = place(Arrangement(0.25, "toed"), 0.60)
    g: SessionGeometry = p.geometry
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    # A turn about the vertical through the reference point, and an offset along the line of
    # sight: the aim and the position of the result have these errors.
    up = g.R_unit_fixture[:, 2]
    r = _rot(up, turn_deg) @ g.R_unit_fixture
    t = g.t_unit_fixture * (1.0 + offset_mm / 1000.0 / g.distance_m)
    balls = tuple(
        SimpleNamespace(name=n, p_unit_m=r @ pos + t) for n, pos in fdef.positions_m().items()
    )
    sc = SimpleNamespace(
        R_unit_fixture=r,
        t_unit_fixture=t,
        distance_m=float(np.linalg.norm(t)),
        scale_error_ratio=0.0,
        scale_error_ratio_sigma=0.0003,
        status="ok",
        aim_sigma_deg=0.03,
        level_sigma_deg=0.03,
    )
    res = SimpleNamespace(calibration=sc, matched_balls=balls, distance_sigma_m=0.0001)
    return cal_bench.fixture_row("x", res, g, fdef, "exact")  # type: ignore[arg-type]


def test_the_pass_rule_uses_the_limits_of_the_issue() -> None:
    assert _row().passed
    ok = _row(turn_deg=0.15)
    assert ok.passed and ok.aim_err_deg == pytest.approx(0.15, abs=0.01)
    bad = _row(turn_deg=0.25)
    assert not bad.passed and bad.aim_err_deg == pytest.approx(0.25, abs=0.01)
    assert _row(offset_mm=4.0).passed
    far = _row(offset_mm=6.0)
    assert not far.passed and far.distance_err_mm == pytest.approx(6.0, abs=0.01)


def test_the_radius_range_of_the_ball_images_agrees_with_the_specification() -> None:
    """calibration-fixture-spec.md section 6.2 gives these numbers for the nominal lens."""
    assert ball_radius_range_px(FOCAL_NOMINAL_PX) == pytest.approx((20.5, 96.0), abs=0.05)
