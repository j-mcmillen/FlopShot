"""Tests of the error model (``flopshot.analysis.errors``, vision-design.md section 9) and of
the camera geometry study (``flopshot.synth.study``, task V2-T6, issue #74).

vision-design.md section 12.6: "A test of the error formulas of errors.py against a Monte Carlo
simulation with fixed seeds". The printed numbers of sections 9 and 14.1 and of
calibration-fixture-spec.md sections 5.3 and 5.4 are test vectors.
"""

from __future__ import annotations

import ast
import math
from pathlib import Path

import numpy as np
import pytest

import flopshot
from flopshot.analysis import errors as E
from flopshot.synth import project_ball, stereo_rig
from flopshot.synth.arrangement import Arrangement, common_view_x, place
from flopshot.synth.flight import launch_velocity_target
from flopshot.synth.study import pattern as pt
from flopshot.synth.study import run, stereo
from flopshot.synth.study.estimator import estimate_circle
from flopshot.synth.study.montecarlo import DRIVER, SHORT_IRON, FlashPlan, linear_sigmas, simulate
from flopshot.synth.study.printed import printed_checks

F = E.FOCAL_NOMINAL_PX

# The printed numbers that do not agree with the calculation that the document tells. The
# study reports them (camera-geometry-study.md); a change of this set is a change of a result.
KNOWN_DISAGREE = {
    ("9.2", "sigma_l mm, D=0.7, sigma_c=0.1"),
    ("9.3", "exact model speed %, D=0.5, b=0.3, 35 m/s, centred, unweighted fit"),
    ("5.3", "sigma_lat mm at 0.7"),
} | {
    ("9.7", f"VLA deg, D={d}, b={b}, {v} m/s, first-order formulas (as the text tells)")
    for d in (0.5, 0.7)
    for b in (0.1, 0.2, 0.3)
    for v in (60, 35)
}


STUDY = "flopshot.synth.study"


def _study_imports(source: str, package: str) -> list[int]:
    """The lines of ``source`` (a module of the package ``package``) that import the study
    package or a module of it: also a relative import, an import in a function, and a call that
    gets the name of the module as a text (``importlib.import_module``, ``__import__``). A
    docstring or a comment that names the study is not an import."""
    lines = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            parts = package.split(".")
            base = parts[: len(parts) - node.level + 1] if node.level else []
            module = ".".join([*base, *([node.module] if node.module else [])])
            names = [f"{module}.{a.name}" for a in node.names]
        elif isinstance(node, ast.Call):
            values = [*node.args, *(k.value for k in node.keywords)]
            names = [
                v.value for v in values if isinstance(v, ast.Constant) and isinstance(v.value, str)
            ]
        else:
            continue
        if any(f"{n}.".startswith(f"{STUDY}.") for n in names):
            lines.append(node.lineno)
    return lines


@pytest.mark.parametrize(
    "line",
    [
        "import flopshot.synth.study.stereo",
        "from flopshot.synth.study.stereo import triangulate",
        "from flopshot.synth.study import stereo",
        "from flopshot.synth import study",
        "from .study import stereo",
        "from . import study",
        "def f():\n    from flopshot.synth.study import run",
        'importlib.import_module("flopshot.synth.study")',
        'importlib.import_module("flopshot.synth.study.run")',
        'def f():\n    return import_module(name="flopshot.synth.study.run").main()',
        '__import__("flopshot.synth.study.run")',
    ],
)
def test_the_scan_for_study_imports_finds_each_form(line: str) -> None:
    assert _study_imports(line, "flopshot.synth") == [line.count("\n") + 1]


def test_the_scan_for_study_imports_finds_an_import_from_a_module_below_synth() -> None:
    assert _study_imports("from ..study import run", "flopshot.synth.sets") == [1]
    assert _study_imports("from .. import study", "flopshot.synth.sets") == [1]


@pytest.mark.parametrize(
    "source",
    [
        '"""flopshot.synth.study.run makes the tables."""',
        'def f():\n    """flopshot.synth.study"""',
        "x = 1  # as flopshot.synth.study.run",
        'x = 1\n"""flopshot.synth.study.run"""',
        "from flopshot.synth import study_other",
        'importlib.import_module("flopshot.synth.study_other")',
    ],
)
def test_the_scan_for_study_imports_permits_a_name_in_a_text(source: str) -> None:
    assert _study_imports(source, "flopshot.synth") == []


def test_no_module_out_of_the_study_imports_the_study() -> None:
    """The app, the shot sets and the benchmarks do not use the study package (issue #379)."""
    src = Path(flopshot.__file__).parent
    study = src / "synth" / "study"
    files = [p for p in src.rglob("*.py") if not p.is_relative_to(study)]
    assert len(files) > 100
    found = []
    for path in files:
        package = ".".join(path.relative_to(src.parent).parent.parts)
        for line in _study_imports(path.read_text(encoding="utf-8"), package):
            found.append(f"{path.relative_to(src).as_posix()}:{line}")
    assert found == []


def test_printed_numbers_agree_except_the_reported_ones() -> None:
    checks = printed_checks()
    assert len(checks) > 250
    bad = {(c.section, c.item) for c in checks if c.kind == "check" and not c.agrees}
    assert bad == KNOWN_DISAGREE


def test_printed_fx1_and_fixture_accuracy_reproduce() -> None:
    by_item = {c.item: c for c in printed_checks() if c.document.startswith("calibration")}
    for b in (60, 100, 150):
        assert by_item[f"FX-1 px at 0.7 m, b={b} mm"].agrees
    assert by_item["aim deg at 0.7 m, 0.1 px, b=100 mm"].agrees


def test_formulas_of_section_9_4_and_14_1() -> None:
    bud = E.hla_fit_budget_deg()
    assert bud == pytest.approx(math.sqrt(0.25**2 - 0.1**2))
    # D_max is the inverse of the HLA formula, for N = 3 and for other N.
    for n in (3, 4, 6):
        d = E.d_max_m(bud, 0.2, 0.25, 0.002, 35.0, 12.0, n)
        assert E.sigma_hla_fit_deg(d, 0.2, 0.25, 0.002, n, 35.0, 12.0) == pytest.approx(bud)
        c = E.centre_error_max_px(bud, 0.7, 0.2, 0.002, 35.0, 12.0, n)
        assert E.sigma_hla_fit_deg(0.7, 0.2, c, 0.002, n, 35.0, 12.0) == pytest.approx(bud)
    # N = 6 against N = 3 (section 9.4) and the exact gamma form (larger, small b/D: equal).
    assert math.sqrt(E.s_n(6) / E.s_n(3)) == pytest.approx(2.958, abs=1e-3)
    a = E.sigma_hla_fit_deg(0.7, 0.01, 0.25, 0.0015, 3, 60)
    b = E.sigma_hla_fit_deg(0.7, 0.01, 0.25, 0.0015, 3, 60, exact_gamma=True)
    assert b == pytest.approx(a, rel=1e-4)
    assert E.s_times([0.0, 0.0015, 0.003]) == pytest.approx(0.0015**2 * E.s_n(3))


def test_slope_formula_against_monte_carlo() -> None:
    rng = np.random.default_rng(20261209)
    for n in (2, 3, 4, 6):
        t = np.arange(n) * 0.0015
        sigma = 1e-4
        y = rng.normal(0.0, sigma, size=(40000, n))
        tc = t - t.mean()
        slopes = (y * tc).sum(axis=1) / (tc * tc).sum()
        assert slopes.std() == pytest.approx(E.sigma_slope(sigma, 0.0015, n), rel=0.02)


def test_depth_formula_against_monte_carlo_triangulation() -> None:
    """Two parallel pinhole cameras: the depth error of the triangulation (section 9.4)."""
    rng = np.random.default_rng(7)
    for d, b in ((0.5, 0.1), (0.7, 0.2), (0.6, 0.3)):
        rig = stereo_rig(baseline_m=b)
        p = np.array([[b / 2.0, 0.0, d]])
        n = 20000
        xa = rig.project("a", p) + rng.normal(0.0, 0.25, (n, 2))
        xb = rig.project("b", p) + rng.normal(0.0, 0.25, (n, 2))
        est = stereo.triangulate(rig, xa, xb)
        # First order: the formulas do not include the cos^2 of the angle off the axis (3 %
        # for b / D = 0.5).
        tol = 0.03 + 0.5 * (b / d) ** 2
        exact = E.sigma_depth_m(E.sigma_lateral_m(d, 0.25), E.gamma_rad(b, d))
        assert est[:, 2].std() == pytest.approx(exact, rel=tol)
        assert est[:, 2].std() == pytest.approx(E.sigma_depth_parallel_m(d, 0.25, b), rel=tol)
        # The covariance of the study gives the same value.
        cov = stereo.position_cov(rig, p, 0.25)[0]
        assert math.sqrt(cov[2, 2]) == pytest.approx(est[:, 2].std(), rel=0.03)


def test_radius_depth_formula_against_monte_carlo() -> None:
    rng = np.random.default_rng(11)
    for d in (0.5, 0.7):
        r = E.ball_radius_px(d)
        z = F * E.BALL_RADIUS_M / (r + rng.normal(0.0, 0.25, 50000))
        assert z.std() == pytest.approx(E.sigma_depth_radius_m(d, 0.25), rel=0.03)


def test_sphere_offset_against_the_exact_projection() -> None:
    """vision-design.md 9.6: the ellipse centre is not the image of the sphere centre."""
    rig = stereo_rig(baseline_m=0.1)
    for d, off in ((0.5, 320.0), (0.5, 640.0), (0.7, 640.0)):
        p = np.array([off * d / F, 0.0, d])
        pr = project_ball(rig, "a", p)
        assert pr.ellipse.x_px - pr.x_px == pytest.approx(E.sphere_offset_px(off, d), abs=0.01)
        # The correction of section 8.3 step 1 gives back the image of the centre when r is
        # the radial semi-axis of the ellipse; with the radius of a circle (sqrt(a b)) a part
        # remains (0.12 px at the image edge at 0.5 m: a result of the study).
        cx, cy = stereo.sphere_corrected_centre(
            rig, "a", pr.ellipse.x_px, pr.ellipse.y_px, pr.ellipse.semi_major_px
        )
        assert float(cx) == pytest.approx(pr.x_px, abs=1e-3)
        assert float(cy) == pytest.approx(pr.y_px, abs=1e-3)
        cx2, _ = stereo.sphere_corrected_centre(
            rig, "a", pr.ellipse.x_px, pr.ellipse.y_px, pr.nominal_r_px
        )
        assert 0.0 < float(cx2) - pr.x_px < 0.13 * (off / 640.0) ** 3 + 1e-3


def test_monte_carlo_agrees_with_the_linear_model() -> None:
    """The Monte Carlo errors and the reported (linear) uncertainty agree: the normalised HLA
    error has a standard deviation of approximately 1 (vision-design 7.3 asks 0.8 to 1.25)."""
    p = place(Arrangement(0.2, "toed"), 0.6)
    r = simulate(p, FlashPlan(2, 4, 2000), SHORT_IRON, 0.25, trials=3000, seed=5)
    assert r.valid == 3000
    assert r.hla_std_deg == pytest.approx(r.hla_lin_deg, rel=0.06)
    assert r.speed_std_pct == pytest.approx(r.speed_lin_pct, rel=0.06)
    assert 0.94 < r.hla_norm_std < 1.06
    assert abs(r.hla_mean_deg) < 4 * r.hla_std_deg / math.sqrt(3000)
    # The same seed gives the same numbers.
    r2 = simulate(p, FlashPlan(2, 4, 2000), SHORT_IRON, 0.25, trials=3000, seed=5)
    assert r2 == r


def test_monte_carlo_against_the_first_order_hla() -> None:
    """With the unweighted fit the exact model equals the first-order formula of 9.4; the
    weighted fit of 8.4 is better (never worse)."""
    from flopshot.synth.study.printed import doc_parallel_model

    for b in (0.1, 0.3):
        fo = E.sigma_hla_fit_deg(0.6, b, 0.25, 0.0015, 3, 60)
        _, _, h_u = doc_parallel_model(b, 0.6, 60, 0.0, vla_deg=0.0, weighted=False)
        _, _, h_w = doc_parallel_model(b, 0.6, 60, 0.0, vla_deg=0.0, weighted=True)
        assert h_u == pytest.approx(fo, rel=0.01)
        assert h_w <= h_u * 1.0001


def test_view_is_lost_with_parallel_cameras_and_a_large_baseline() -> None:
    near = place(Arrangement(0.3, "parallel"), 0.5)
    toed = place(Arrangement(0.3, "toed"), 0.5)
    lo_p, hi_p = common_view_x(near.rig, near.geometry)
    lo_t, hi_t = common_view_x(toed.rig, toed.geometry)
    assert (hi_t - lo_t) > (hi_p - lo_p) + 0.2
    # The tee is at the set margin from the left edge of the common view.
    assert lo_t == pytest.approx(-0.08, abs=1e-3)
    r = simulate(near, FlashPlan(2, 4, 1500), DRIVER, 0.25, trials=200, seed=1)
    assert r.frac_lost > 0.5


def test_triangulation_and_fit_are_exact_without_noise() -> None:
    p = place(Arrangement(0.25, "toed"), 0.7)
    vt = launch_velocity_target(50.0, 14.0, -3.0)
    s, a, h = linear_sigmas(p, np.array([0.001, 0.003, 0.005]), vt, 0.25)
    assert 0 < h < 1 and 0 < a < h and 0 < s < 1
    r = simulate(p, FlashPlan(2, 4, 2000), DRIVER, 1e-9, trials=50, seed=2)
    assert r.hla_p95_deg < 1e-6 and r.speed_p95_pct < 1e-6


def test_reference_estimator_on_a_sharp_disc() -> None:
    """A flat disc without noise: the estimator finds the centre within 0.02 px."""
    yy, xx = np.mgrid[0:200, 0:240].astype(float)
    cx, cy, r = 117.3, 96.6, 41.0
    # Area-weighted edge (4 x 4 sub-pixels).
    img = np.zeros_like(xx)
    for dy in np.arange(4) / 4 - 0.375:
        for dx in np.arange(4) / 4 - 0.375:
            img += ((xx + dx - cx) ** 2 + (yy + dy - cy) ** 2 <= r * r) / 16.0
    img = np.rint(20 + 180 * img).astype(np.uint8)
    est = estimate_circle(img, (cx, cy), r)
    assert est.ok
    assert est.x_px == pytest.approx(cx, abs=0.02)
    assert est.y_px == pytest.approx(cy, abs=0.02)
    assert est.r_px == pytest.approx(r, abs=0.05)


def test_quick_study_writes_tables_and_is_repeatable(tmp_path: Path) -> None:
    from flopshot.synth.study.__main__ import main

    out1 = tmp_path / "one"
    assert main(["--quick", "--out", str(out1)]) == 0
    out2 = tmp_path / "two"
    cache = tmp_path / "cache"
    assert main(["--quick", "--out", str(out2), "--cache", str(cache)]) == 0
    # A run from the cache of all stages gives the same files.
    out3 = tmp_path / "three"
    assert main(["--quick", "--out", str(out3), "--cache", str(cache)]) == 0
    names = sorted(p.name for p in out1.iterdir())
    assert "results.md" in names
    for n in (
        "summary.csv",
        "sweep.csv",
        "recommended.csv",
        "dmax.csv",
        "fixture_fx1.csv",
        "rendered_summary.csv",
        "rendered_e2e.csv",
        "fixture_rendered.csv",
        "focus.csv",
        "pattern_candidates.csv",
        "pattern_worst.csv",
        "pattern_accuracy.csv",
        "pattern_toe.csv",
        "pattern_light_summary.csv",
        "pattern_light.csv",
        "mount_bar.csv",
        "pattern_rendered_e2e.csv",
        "pattern_rendered_centres.csv",
        "rest_centre.csv",
        "rest_position.csv",
    ):
        assert n in names
    for n in names:
        assert (out1 / n).read_bytes() == (out2 / n).read_bytes(), n
        assert (out1 / n).read_bytes() == (out3 / n).read_bytes(), n
    text = (out1 / "results.md").read_text(encoding="utf-8")
    assert "not measurements" in text
    # The pattern comparison of the quick subset (follow-up task F1): only patterns of
    # docs/safety.md section 2.4 can be selected, and the selection meets vision-design 5.1.
    cand = _csv(out1 / "pattern_candidates.csv")
    chosen = {r["choice"]: r for r in cand if r["choice"]}
    assert set(chosen) <= {"selected", "alternative"}
    assert "selected" in chosen
    for r in chosen.values():
        assert r["in_safety_2_4"] == "yes" and r["meets_5_1"] == "yes"
        assert r["passes_margin"] == "yes"
        assert int(r["flashes"]) in (7, 8) and int(r["period_us"]) >= 1500
    assert any(r["meets_5_1"] == "no" and r["choice"] == "" for r in cand)
    plans = {r["plan"] for r in _csv(out1 / "pattern_rendered_e2e.csv")}
    assert plans == {chosen["selected"]["plan"], chosen["alternative"]["plan"]}
    rest = _csv(out1 / "rest_centre.csv")
    assert {r["plan"][0] for r in rest} == {"1", "2"}  # 2 flashes before, and 1 for comparison
    assert all(float(r["exposure_ratio_default"]) > 2.5 for r in cand)
    light = _csv(out1 / "pattern_light_summary.csv")
    assert light and all(float(r["moving_max_saturated_fraction"]) <= 0.1 for r in light)


def _csv(path: Path) -> list[dict[str, str]]:
    import csv

    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_pattern_timing_and_rules() -> None:
    """Timing of a candidate (vision-design 5.1, issue #162) and the range of docs/safety.md
    section 2.4. 2 + 5 at 2000 us: the numbers of camera-geometry-study.md section 7.1."""
    plan = FlashPlan(2, 5, 2000)
    tm = pt.timing(plan)
    assert tm.sequence_us == 12012
    assert tm.lead_us == 4000 and tm.lead_min_us == 2000
    assert tm.exposure_us == 12012 + pt.FLASH_DELAY_US
    assert tm.blank_end_us == 12012 + 1500
    # Issue #162: the sound comes approximately 5500 us to 6000 us after the first flash.
    assert tm.sound_max_us == pytest.approx(4000 + 0.7 / 343.0 * 1e6)
    assert tm.sound_in_blank
    assert pt.in_safety_2_4(plan) and pt.meets_5_1(plan)
    assert not pt.meets_5_1(FlashPlan(1, 6, 2000))
    assert not pt.in_safety_2_4(FlashPlan(2, 7, 2000))  # 9 flashes
    assert not pt.in_safety_2_4(FlashPlan(2, 6, 1250))  # less than 1500 us
    assert len(pt.candidate_plans()) == 12
    assert all(pt.in_safety_2_4(p) for p in pt.candidate_plans())
    assert pt.separate_above_mps(plan) == pytest.approx(2 * 0.021335 / 0.002)


def test_pattern_images_in_view() -> None:
    """A longer interval puts fewer images of the fastest ball in the common view at 0.5 m."""
    p = place(Arrangement(0.25, "toed"), 0.5)
    n1500 = pt.images_in_view(p, FlashPlan(2, 6, 1500), DRIVER)
    n2000 = pt.images_in_view(p, FlashPlan(2, 6, 2000), DRIVER)
    assert 2 <= n2000 <= n1500 < 6
    v = pt.fastest_all_in_view_mps(p, FlashPlan(2, 6, 1750), DRIVER)
    assert pt.images_in_view(p, FlashPlan(2, 6, 1750), DRIVER, v) == 6
    assert pt.images_in_view(p, FlashPlan(2, 6, 1750), DRIVER, v + 1.0) < 6
    assert pt.images_in_view(p, FlashPlan(2, 6, 1750), SHORT_IRON, 10.0) == 6


def test_pattern_selection_rule() -> None:
    def row(plan, flashes, sigma, ratio, ok=True, five=True, seq=12000):
        return dict(
            plan=plan,
            flashes=flashes,
            in_safety_2_4=True,
            meets_5_1=five,
            passes_margin=ok,
            sigma_c_max_value=sigma,
            worst_ratio=ratio,
            sequence_us=seq,
        )

    rows = [
        row("a7", 7, 0.25, 0.80),
        row("b8", 8, 0.30, 0.85),
        row("c8", 8, 0.30, 0.75),
        row("d7", 7, 0.40, 0.70, five=False),
        row("e7", 7, 0.40, 0.70, ok=False),
    ]
    sel, alt = run.select_pattern(rows)
    assert sel["plan"] == "c8"
    assert alt["plan"] == "a7"  # the best with the other number of flashes
    assert run.select_pattern([row("x", 7, 0.2, 0.95, ok=False)]) == (None, None)


def test_mount_bar_geometry() -> None:
    # The diagonal of the P1S bed is 362 mm; with 5 mm at each edge and a bar 40 mm wide:
    assert pt.bed_diagonal_max_mm(0.0, margin_mm=0.0) == pytest.approx(362.04, abs=0.01)
    lim = pt.bed_diagonal_max_mm(40.0)
    assert lim == pytest.approx(math.sqrt(2) * 246 - 40)
    # Parallel boards (no toe): the bar is b + w + 2 end walls.
    assert pt.bar_length_mm(0.25, 38.0, converge_m=1e9) == pytest.approx(250 + 38 + 10)
    assert pt.toe_deg(0.25) == pytest.approx(11.77, abs=0.01)
    b = pt.largest_baseline_m(38.0, 40.0)
    assert pt.bar_length_mm(b, 38.0) <= lim < pt.bar_length_mm(b + 0.001, 38.0)
