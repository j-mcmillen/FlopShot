"""The measurement script of the marking pattern study (issue #102): the orientation of a
marked ball in a synthetic image, the spin from two orientations, the CSV files."""

from __future__ import annotations

import csv
import math

import numpy as np
import pytest

from flopshot.synth.flight import ShotSpec
from flopshot.synth.objects.marked import BallPattern, candidate_pattern
from flopshot.synth.study.marking import measure
from flopshot.synth.study.marking import orient as om
from flopshot.synth.study.marking import render as rd


def _image(pattern: BallPattern, r0: np.ndarray, distance_m: float = 0.7) -> tuple:
    """One noisy ball image of a slow shot (camera A), its setup and its truth."""
    su = rd.setup(distance_m, supersample=4, blur_samples=4)
    shot = ShotSpec(
        ball_speed_mps=40.0,
        vla_deg=20.0,
        hla_deg=0.0,
        launch_us=rd.LAUNCH_US,
        spin_rate_rpm=6000.0,
        spin_axis_deg=4.0,
    )
    si = rd.render_shot(su, shot, pattern, r0, "a", first_after_us=900.0, after=2, noise_seed=3)
    assert si.images
    return su, si.images[0]


def _orient(su: rd.Setup, b: rd.BallImage, pattern: BallPattern) -> om.OrientResult:
    c = (b.circle.x_px, b.circle.y_px, b.circle.r_px)
    return om.orient(b.image, b.x0, b.y0, c, su.rig, "a", su.strobe.position_unit_m, pattern)


def test_the_measurement_finds_a_known_orientation_of_a_pattern_without_symmetry() -> None:
    pattern = candidate_pattern("a1")
    r0 = om.rotvec_to_matrix(np.array([0.4, -1.1, 0.7]))
    su, b = _image(pattern, r0)
    res = _orient(su, b, pattern)
    # The ideal error of the method is approximately 0.06 degree (the true circle, the nominal
    # pattern; the run ``full``); this image gives 0.054 degree. The limit has a margin.
    assert om.angle_deg(res.R_unit_ball, b.R_unit_ball) < 0.3
    # The best other orientation is clearly worse: no symmetry.
    assert res.second_angle_deg > om.SECOND_MIN_DEG
    assert res.second_score < res.score - 0.02


def test_a_symmetric_line_gives_a_second_orientation_with_nearly_the_same_score() -> None:
    pattern = BallPattern("line")
    r0 = om.rotvec_to_matrix(np.array([0.9, 0.3, -0.5]))
    su, b = _image(pattern, r0)
    res = _orient(su, b, pattern)
    assert res.second_angle_deg > om.SECOND_MIN_DEG
    assert res.second_score > res.score - 0.01


def test_rotations_and_the_super_fibonacci_grid() -> None:
    rng = np.random.default_rng(1)
    v = rng.normal(size=3)
    r = om.rotvec_to_matrix(v)
    assert np.allclose(r.T @ r, np.eye(3), atol=1e-12)
    v_small = v / np.linalg.norm(v) * 2.0
    assert np.allclose(om.matrix_to_rotvec(om.rotvec_to_matrix(v_small)), v_small, atol=1e-9)
    near_pi = v / np.linalg.norm(v) * (math.pi - 1e-6)
    assert np.allclose(om.matrix_to_rotvec(om.rotvec_to_matrix(near_pi)), near_pi, atol=1e-4)
    grid = om.so3_grid(512)
    probes = np.array([om.random_rotation(rng) for _ in range(50)])
    worst = max(float(np.min(om._angles_deg(grid, p))) for p in probes)
    assert worst < 35.0


def test_the_spin_from_two_known_orientations() -> None:
    _, geometry = rd.unit(rd.PROFILE, 0.5)
    shot = ShotSpec(
        ball_speed_mps=45.0,
        vla_deg=18.0,
        hla_deg=2.0,
        launch_us=rd.LAUNCH_US,
        spin_rate_rpm=7000.0,
        spin_axis_deg=-6.0,
    )
    w_unit = geometry.dir_to_unit(shot.omega_target_radps())
    r0 = om.rotvec_to_matrix(np.array([0.2, 0.5, -0.3]))
    dt_us = 1750
    times = np.array([0.0, dt_us * 1e-6])
    rs = [om.rotvec_to_matrix(w_unit * t) @ r0 for t in times]
    sp = measure.spin_from_orientations(rs, times, shot, geometry)
    assert sp.rate_rpm == pytest.approx(7000.0, rel=1e-6)
    assert sp.axis_deg == pytest.approx(-6.0, abs=1e-6)
    # A rotation of more than 180 degrees between the flashes (8500 us, 7000 RPM: 357
    # degrees): the smallest rotation is wrong, the prior of back spin is right.
    times = np.array([0.0, 8500e-6])
    rs = [om.rotvec_to_matrix(w_unit * t) @ r0 for t in times]
    sp = measure.spin_from_orientations(rs, times, shot, geometry)
    assert abs(sp.rate_rpm - 7000.0) > 1000.0
    assert sp.prior_rate_rpm == pytest.approx(7000.0, rel=1e-6)
    assert sp.prior_axis_deg == pytest.approx(-6.0, abs=1e-6)


def test_the_columns_of_the_csv_files(tmp_path) -> None:
    rc = measure.main(
        [
            "--patterns",
            "a1",
            "--size",
            "test",
            "--distances",
            "0.7",
            "--out",
            str(tmp_path),
        ]
    )
    assert rc == 0
    for name, cols in (
        ("orientation.csv", measure.ORIENTATION_COLUMNS),
        ("spin.csv", measure.SPIN_COLUMNS),
        ("summary.csv", measure.SUMMARY_COLUMNS),
    ):
        with (tmp_path / name).open(newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        assert tuple(rows[0][: len(cols)]) == cols
        assert len(rows) > 1
    assert measure.ORIENTATION_COLUMNS[:16] == (
        "pattern",
        "mark_albedo",
        "distance_m",
        "camera",
        "ball_diameter_px",
        "club",
        "speed_mps",
        "spin_rpm",
        "spin_axis_deg",
        "dt_us",
        "shot",
        "flash",
        "orient_err_deg",
        "score",
        "second_score",
        "second_angle_deg",
    )
    assert measure.SPIN_COLUMNS[:16] == (
        "pattern",
        "mark_albedo",
        "distance_m",
        "camera",
        "club",
        "speed_mps",
        "spin_rpm",
        "spin_axis_deg",
        "dt_us",
        "shot",
        "n_images",
        "spin_rate_meas_rpm",
        "spin_rate_err_pct",
        "spin_axis_meas_deg",
        "spin_axis_err_deg",
        "turns_wrong",
    )


def test_the_measurement_gets_the_nominal_pattern_and_the_circle_with_its_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``run_task`` gives the NOMINAL pattern and the circle WITH the error to ``orient``, and
    the MOVED pattern only to the render."""
    variant = measure.Variant(
        "a1", 0.08, rd.DT_DEFAULT_US, circle_sigma_px=0.5, placement_sigma_deg=2.0
    )
    task = measure.Task(variant, 0.7, 0, 102)
    shot = measure.make_shot(task.seed, task.shot_index)
    rendered_pats: list[BallPattern] = []
    orient_calls: list[tuple] = []
    true_circles: list[tuple[float, float, float]] = []

    def fake_ball(spec, geometry, pat):  # noqa: ANN001, ANN202
        rendered_pats.append(pat)
        return pat

    def fake_render(su, ball, cam, flash, *, noise_seed):  # noqa: ANN001, ANN202
        c = rd.Circle(600.0 + 10.0 * flash.flash, 400.0, 40.0)
        true_circles.append((c.x_px, c.y_px, c.r_px))
        img = np.zeros((4, 4), dtype=np.uint8)
        return rd.BallImage(
            cam, int(flash.flash), float(flash.t_us), img, 0, 0, c, np.eye(3),
            np.zeros(3), np.zeros(3), np.zeros(3),
        )  # fmt: skip

    def fake_orient(image, x0, y0, circle, rig, cam, strobe, pattern):  # noqa: ANN001, ANN202
        orient_calls.append((circle, pattern))
        return om.OrientResult(np.eye(3), 1.0, None, 0.0, 180.0, 1)

    monkeypatch.setattr(rd, "make_marked_ball", fake_ball)
    monkeypatch.setattr(rd, "render_flash", fake_render)
    monkeypatch.setattr(om, "orient", fake_orient)
    monkeypatch.setattr(om, "score_at", lambda *a, **k: 1.0)
    o_rows, _ = measure.run_task(task)
    assert len(o_rows) == len(orient_calls) == len(true_circles) > 0
    nominal = variant.nominal()
    # The measurement: the nominal pattern, and the circle with the Gaussian error (the draws
    # of ``run_task``, in the sequence of the images).
    rng = np.random.default_rng([shot.noise_seed, 7, 700])
    for (circle, pattern), true in zip(orient_calls, true_circles, strict=True):
        assert pattern == nominal
        e = rng.normal(0.0, 0.5, size=3)
        assert circle == pytest.approx(tuple(np.add(true, e)), abs=1e-12)
        assert circle != pytest.approx(true, abs=1e-6)
    # The render: the moved pattern with the orientation at rest of the shot.
    assert rendered_pats
    expected = rd.with_r0(variant.rendered(shot), shot.r0)
    for pat in rendered_pats:
        assert pat == expected
        assert pat.dotset is not None and nominal.dotset is not None
        d_moved = pat.dotset.directions()
        d_nom = nominal.dotset.directions()
        ang = np.degrees(np.arccos(np.clip(np.sum(d_moved * d_nom, axis=1), -1.0, 1.0)))
        # Each dot moved (2 degrees in each direction: a few degrees in total).
        assert np.all(ang > 0.0)
        assert 0.5 < float(np.median(ang)) < 8.0


def test_the_shot_options_limit_the_clubs_and_the_spin() -> None:
    clubs, spin = measure.shot_options("DR", "1800,2600")
    assert clubs == ("DR",) and spin == (1800.0, 2600.0)
    assert measure.shot_options(None, None) == (measure.CLUB_CYCLE, None)
    for i in range(12):
        s = measure.make_shot(102, i, clubs, spin)
        assert s.club == "DR"
        assert 1800.0 <= s.spec.spin_rate_rpm <= 2600.0
    # The same draws: shot 0 (DR in CLUB_CYCLE) keeps its speed, angles and orientation.
    a = measure.make_shot(102, 0)
    b = measure.make_shot(102, 0, clubs, spin)
    assert a.club == b.club == "DR"
    assert a.spec.ball_speed_mps == b.spec.ball_speed_mps
    assert a.spec.spin_axis_deg == b.spec.spin_axis_deg
    assert np.array_equal(a.r0, b.r0) and a.noise_seed == b.noise_seed
    assert a.spec.spin_rate_rpm != b.spec.spin_rate_rpm
    for bad in (("XX", None), ("DR", "1000,2600"), ("DR,SW", "1800,2600"), ("DR", "2600,1800")):
        with pytest.raises(ValueError):
            measure.shot_options(*bad)
    assert measure.main(["--clubs", "DR", "--spin-rpm", "100,200", "--patterns", "a1"]) == 2
