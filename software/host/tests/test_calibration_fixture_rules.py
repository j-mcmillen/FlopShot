"""Rules of the fixture solver and of the V3-T8 benchmark that the second review of pull request
#202 found without a test (R2-N3):

- m4: a fixture definition without measured positions never gets the scale correction
  (calibration-fixture-spec.md section 14: ``fixture_not_measured``; the design positions are
  not a measurement of the part).
- m7: the pass rule of the benchmark uses the limits of issue #82 (0.2 degrees, 5 mm).

Also the radius range of the ball images, against the numbers of the specification (issue #330).
"""

from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from flopshot.analysis.geometry import FOCAL_NOMINAL_PX
from flopshot.calibration import benchmark as cal_bench
from flopshot.calibration.fixture_solver import ball_radius_range_px, solve_fixture
from flopshot.calibration.store import (
    default_fixture_file,
    load_fixture_definition,
    save_print_scale,
)
from flopshot.synth.arrangement import Arrangement, place, strobe_position
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.lens_blur import F_NUMBER_SELLER, blur_and_expose, psf_sigma_px
from flopshot.synth.objects import make_fixture, render_calibration_frames
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition
from flopshot.synth.scene import Strobe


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


# --- The scale factor of the print (issue #681) ---------------------------------------------


def _printed(**fields: object) -> FixtureDefinition:
    data = dict(DEFAULT_FIXTURE_DEFINITION) | {"measured_positions_m": None, "measurement": None}
    return FixtureDefinition.from_json(data | fields)


def test_the_factor_makes_a_small_print_agree_with_the_cameras() -> None:
    """A real part that is 0.35 % smaller than the design: without the factor, the scale check and
    the residual contain the shrinkage; with it, they do not."""
    small = _printed(print_scale=0.9965)
    p = place(Arrangement(0.25, "toed"), 0.60)
    st = Strobe(position_unit_m=strobe_position(p, "centre"), e_per_us_at_ref=1200.0)
    cal = render_calibration_frames(
        make_fixture(p.geometry, small),
        p.rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=None,
        strobe=st,
    )[0]
    psf = psf_sigma_px(0.60, 0.60, F_NUMBER_SELLER)
    frames = [[blur_and_expose(cal.electrons[c], psf, p, c, 61)] for c in ("a", "b")]
    cc = synthetic_camera_calibration(p.rig)
    without = solve_fixture(*frames, cc, _printed())
    with_factor = solve_fixture(*frames, cc, small)
    assert without.calibration.scale_error_ratio == pytest.approx(-0.0035, abs=0.001)
    assert abs(with_factor.calibration.scale_error_ratio) < 0.001
    assert with_factor.ball_residual_max_m < without.ball_residual_max_m - 0.0001
    assert with_factor.calibration.status == "warning"
    assert {"fixture_not_measured", "print_scale=0.9965"} <= set(with_factor.calibration.reasons)
    assert not any(r.startswith("print_scale") for r in without.calibration.reasons)


def test_measured_positions_do_not_use_the_factor() -> None:
    plain = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    both = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION | {"print_scale": 0.99})
    assert plain.print_scale == 1.0  # a file without the field is valid
    for name, position in plain.positions_m().items():
        assert np.array_equal(position, both.positions_m()[name])
        assert np.allclose(
            _printed(print_scale=0.99).positions_m()[name],
            np.array(DEFAULT_FIXTURE_DEFINITION["design_positions_m"][name]) * 0.99,
            atol=1e-15,
        )


@pytest.mark.parametrize("value", [0.979, 1.021, float("nan"), "0.9965", True, None])
def test_a_factor_that_is_not_permitted(value: object) -> None:
    with pytest.raises(ValueError, match="print_scale"):
        _printed(print_scale=value)


def test_the_store_writes_the_factor_with_a_new_fixture_id(tmp_path: Path) -> None:
    path = default_fixture_file(tmp_path)
    with pytest.raises(ValueError, match="no fixture file"):
        save_print_scale(0.9965, tmp_path)
    path.write_text(json.dumps(dict(_printed(fixture_id="x" * 55, notes="n").data)))
    for factor, end in ((0.9965, "x-ps0.9965"), (0.997, "x-ps0.9970"), (1.0, "xx")):
        save_print_scale(factor, tmp_path)
        fdef = load_fixture_definition(path)
        assert fdef is not None and fdef.print_scale == factor
        assert fdef.fixture_id.endswith(end) and len(fdef.fixture_id) <= 64
        assert fdef.data["notes"] == "n" and fdef.fixture_id.count("-ps") == (factor != 1.0)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="print_scale"):
        save_print_scale(0.9, tmp_path)
    assert path.read_bytes() == before
    path.write_text(json.dumps(DEFAULT_FIXTURE_DEFINITION))
    with pytest.raises(ValueError, match="measured positions"):
        save_print_scale(0.9965, tmp_path)


@pytest.mark.parametrize("name", ["printer-ps5", "printer-ps0.9965", "printer-ps1.0"])
def test_the_factor_does_not_change_the_name_of_the_user(tmp_path: Path, name: str) -> None:
    path = default_fixture_file(tmp_path)
    path.write_text(json.dumps(dict(_printed(fixture_id=name).data)))
    for factor, end in ((0.9965, "-ps0.9965"), (0.998, "-ps0.9980"), (1.0, ""), (1.0, "")):
        save_print_scale(factor, tmp_path)
        fdef = load_fixture_definition(path)
        assert fdef is not None and fdef.fixture_id == name + end


def test_a_name_that_is_too_long_for_the_factor_is_refused(tmp_path: Path) -> None:
    """A part of the name could be the identifier of another fixture."""
    path = default_fixture_file(tmp_path)
    path.write_text(json.dumps(dict(_printed(fixture_id="x" * 56).data)))
    before = path.read_bytes()
    with pytest.raises(ValueError, match="too long"):
        save_print_scale(0.9965, tmp_path)
    assert path.read_bytes() == before
    save_print_scale(1.0, tmp_path)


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
