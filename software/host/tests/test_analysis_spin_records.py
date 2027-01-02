"""Tests of the measured spin of a marked ball with rendered records (Vision 8, issues #103 and
#104): ``analyse_record`` of synthetic full swings of a marked ball (profile ``measured``,
8 flashes, 0.5 m), whose dots are placed with an error of 1.5 degrees while the analysis
uses the nominal pattern (owner decision 4 of 17 December 2026). One record has unequal
times between the flashes. The fixture ``more`` adds a low driver shot (2200 RPM), a high
wedge shot (10 500 RPM) and an iron shot of 60 RPM (no spin axis; its scene also gives the
image reasons ``edge`` and ``touches``). One test compares a failed session calibration with no
session calibration (issue #309). The analysis does not read ``truth.json``; the tests
compare with it.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from flopshot.analysis import analyse_record, pipeline, record_input, spin
from flopshot.analysis import orientation as ori
from flopshot.analysis.spin import IMAGE_REASONS
from flopshot.analysis.types import ClubObservation
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.objects import SceneOptions
from flopshot.synth.objects.marked import DotSet, candidate_pattern
from flopshot.synth.objects.options import record_spec
from flopshot.synth.session import write_session
from flopshot.synth.sets import build
from flopshot.synth.sets import plan as plans
from flopshot.synth.study.marking.measure import _tangent_turn

#: The unequal offsets of the flashes of record 2 (us; 2 flashes before the impact as the
#: profile ``measured``).
UNEQUAL_OFFSETS_US = (0, 1750, 3500, 5000, 6900, 8400, 10500, 12000)


def _marked_pattern(seed: int, placement_deg: float) -> Any:
    """The pattern a1 with the dots moved by ``placement_deg`` (standard deviation of each
    dot, ``measure._tangent_turn``) and a random orientation of the ball."""
    rng = np.random.default_rng([seed, 103])
    pat = candidate_pattern("a1")
    q = rng.normal(size=4)
    r0 = ori.quat_to_matrix(q / np.linalg.norm(q))
    d = _tangent_turn(pat.dotset.directions(), math.radians(placement_deg), rng)
    moved = DotSet("a1-moved", tuple(map(tuple, d)), pat.dotset.radii_m)
    rows = tuple(tuple(float(v) for v in row) for row in r0)
    return dataclasses.replace(pat, dotset=moved, R0_unit_ball=rows)


@pytest.fixture(scope="module")
def marked(tmp_path_factory: pytest.TempPathFactory) -> list[tuple[Any, Any, dict]]:
    """Two iron shots of a marked ball at 0.5 m (the third and the fourth shot of the plan of
    ``full-irons``), the second with ``UNEQUAL_OFFSETS_US``: (input, result, truth)."""
    root = tmp_path_factory.mktemp("spin")
    set_name, distance = "full-irons", 0.5
    sessions = plans.plan_set(set_name, "full", count=4)
    sp = dataclasses.replace(sessions[0], shots=sessions[0].shots[2:4])
    seed = build.session_seed(set_name, "measured", distance, 0)
    spec = build.session_spec(
        set_name, sp, profile="measured", distance_m=distance, scale=1.0, seed=seed
    )
    items = []
    for k, it in enumerate(spec.items):
        pattern = it.pattern
        if k == 1:
            pattern = dataclasses.replace(pattern, offsets_us=UNEQUAL_OFFSETS_US)
        items.append(
            record_spec(
                it.shot,
                pattern,
                SceneOptions(marked_ball=_marked_pattern(seed + k, 1.5)),
                rig=spec.rig,
                geometry=it.geometry,
                noise=True,
                club=it.club,
                player=it.player,
                ball="marked",
            )
        )
    spec = dataclasses.replace(spec, items=tuple(items))
    return _analyse(spec, root)


def _analyse(spec: Any, root: Path) -> list[tuple[Any, Any, dict]]:
    """Writes the session ``spec`` and analyses each record: (input, result, truth)."""
    folder = write_session(spec, root).folder
    session = read_session(folder)
    provider = SyntheticCalibrationProvider()
    out = []
    for ref in session.records:
        record = read_shot(ref.path, load_images=True)
        inp = record_input(session, ref.path, record, provider)
        truth = json.loads((ref.path / "truth.json").read_text(encoding="utf-8"))
        out.append((inp, analyse_record(inp), truth))
    return out


#: The shots of the fixture ``more``: (set, shot index of the plan, spin rate in RPM, seed of
#: the pattern). The spin rate replaces the spin rate of the plan.
MORE_SHOTS = (
    ("full-driver", 0, 2200.0, 201),
    ("full-wedges", 0, 10500.0, 202),
    ("full-irons", 0, 60.0, 203),
)


@pytest.fixture(scope="module")
def more(tmp_path_factory: pytest.TempPathFactory) -> dict[str, tuple[Any, Any, dict]]:
    """One record of each shot of ``MORE_SHOTS`` at 0.5 m: (input, result, truth) by set."""
    root = tmp_path_factory.mktemp("spin-more")
    distance = 0.5
    out = {}
    for set_name, index, rpm, pattern_seed in MORE_SHOTS:
        sessions = plans.plan_set(set_name, "full", count=index + 1)
        shot = dataclasses.replace(sessions[0].shots[index], spin_rate_rpm=rpm)
        sp = dataclasses.replace(sessions[0], shots=(shot,))
        seed = build.session_seed(set_name, "measured", distance, 0)
        spec = build.session_spec(
            set_name, sp, profile="measured", distance_m=distance, scale=1.0, seed=seed
        )
        it = spec.items[0]
        item = record_spec(
            it.shot,
            it.pattern,
            SceneOptions(marked_ball=_marked_pattern(pattern_seed, 1.5)),
            rig=spec.rig,
            geometry=it.geometry,
            noise=True,
            club=it.club,
            player=it.player,
            ball="marked",
        )
        spec = dataclasses.replace(spec, items=(item,))
        out[set_name] = _analyse(spec, root / set_name)[0]
    return out


def _orientation_errors(res: Any, truth: dict) -> list[float]:
    """The orientation error of each image of the spin fit (degrees). In one picture with all the
    flashes the launch time can be possible at more than one flash: then ``launch_us`` is None and
    the flash numbers of all the images can be wrong by the same count (issue #627). Only then
    the shift by -1, 0 or +1 with the smallest errors counts."""
    true = {
        f["flash"]: np.asarray(f["R_unit_ball"]) for f in truth["objects"]["marked_ball"]["flashes"]
    }
    used = [im for im in res.spin_measurement.images if im.R_unit_ball is not None]
    shifts = (0,) if res.fit.launch_us is not None else (0, -1, 1)
    lists = [
        [ori.angle_deg(im.R_unit_ball, true[im.flash + s]) for im in used]
        for s in shifts
        if all(im.flash + s in true for im in used)
    ]
    return min(lists, key=max)


def _wrap(monkeypatch: pytest.MonkeyPatch, change: Any) -> list[Any]:
    """Replaces ``pipeline.measure_spin`` by a call of the real function with the arguments
    changed by ``change(args, kwargs)``; returns the list of its results."""
    seen: list[Any] = []
    original = pipeline.measure_spin

    def call(*a: Any, **k: Any) -> Any:
        a, k = change(list(a), dict(k))
        seen.append(original(*a, **k))
        return seen[-1]

    monkeypatch.setattr(pipeline, "measure_spin", call)
    return seen


def test_the_flash_times_of_the_second_record_are_unequal(marked) -> None:
    for k, count in ((0, 1), (1, 4)):
        times = [f.t_us for f in marked[k][1].association.flashes]
        steps = {round(b - a) for a, b in zip(times, times[1:], strict=False)}
        assert len(steps) == count


@pytest.mark.parametrize("index", [0, 1])
def test_the_measured_spin_of_a_marked_ball(marked, index: int) -> None:
    inp, res, truth = marked[index]
    assert inp.labels.ball == "marked"
    m = res.spin_measurement
    assert m is not None and m.reason is None
    assert res.spin is not None and res.spin.method == "pattern"
    rate = res.quality.values["spin_rate_rpm"]
    axis = res.quality.values["spin_axis_deg"]
    assert rate.method == "pattern" and axis.method == "pattern"
    assert rate.status == "measured" and axis.status == "measured"
    true_rate = truth["shot"]["spin_rate_rpm"]
    true_axis = truth["shot"]["spin_axis_deg"]
    assert abs(rate.value - true_rate) < 0.10 * true_rate
    assert abs(axis.value - true_axis) < 3.0
    # Each image has an orientation or a reason.
    for im in m.images:
        assert (im.R_unit_ball is None) == (im.reason is not None)
        assert im.reason is None or im.reason in IMAGE_REASONS
    used = [im for im in m.images if im.reason is None]
    assert len({im.camera for im in used}) == 2
    assert len(used) >= 6
    # flashes_used (issue #307): the number of different flashes of the images of the fit,
    # not the number of these images (the two cameras give two images of one flash).
    flashes = {im.flash for im in used}
    assert res.spin.flashes_used == len(flashes)
    assert len(used) > len(flashes)
    assert res.spin.flashes_used != len(used)


def test_the_orientation_error_of_the_images(marked) -> None:
    """Part 1 (#103): the orientation of each image against the truth. The limit of 4 degrees
    is the limit of one image (95 %) that the spin targets need with 6 or more flashes
    (``ball-marking-pattern.md`` section 5); the dots are placed with 1.5 degrees of error."""
    errors = []
    for _inp, res, truth in marked:
        errors += _orientation_errors(res, truth)
    assert len(errors) >= 12
    assert max(errors) < 4.0
    assert float(np.median(errors)) < 2.5


def test_a_ball_that_is_not_marked_gets_the_model(marked, monkeypatch) -> None:
    """A plain ball does not run the spin step (its result is the result of version 0.8.0)."""

    def fail(*_a: Any, **_k: Any) -> None:
        raise AssertionError("measure_spin runs for a plain ball")

    monkeypatch.setattr(pipeline, "measure_spin", fail)
    inp = marked[0][0]
    for ball in ("normal", "radar", None):
        res = analyse_record(
            dataclasses.replace(inp, labels=dataclasses.replace(inp.labels, ball=ball))
        )
        assert res.spin is not None and res.spin.method == "model"
        assert res.spin_measurement is None
        assert res.quality.values["spin_axis_deg"].status == "none"


def test_one_gross_orientation_error_does_not_spoil_the_spin(marked, monkeypatch) -> None:
    """The local search of one image gives an orientation 30 degrees wrong: the image is not
    used (``no_match`` or ``outlier``) and the spin stays within its targets."""
    inp, _res, truth = marked[0]
    real = ori.search_local
    calls = {"n": 0}

    def wrong(levels: Any, start: Any, **kw: Any) -> Any:
        res = real(levels, start, **kw)
        calls["n"] += 1
        if calls["n"] == 3:
            turn = ori.rotvec_to_matrix(np.radians(30.0) * np.array([0.0, 0.6, 0.8]))
            return dataclasses.replace(res, R_unit_ball=turn @ res.R_unit_ball)
        return res

    monkeypatch.setattr(spin.ori, "search_local", wrong)
    res = analyse_record(inp)
    m = res.spin_measurement
    assert m is not None and m.spin is not None
    assert any(im.reason in ("no_match", "outlier") for im in m.images)
    rate = res.quality.values["spin_rate_rpm"].value
    assert abs(rate - truth["shot"]["spin_rate_rpm"]) < 0.10 * truth["shot"]["spin_rate_rpm"]
    assert abs(res.quality.values["spin_axis_deg"].value - truth["shot"]["spin_axis_deg"]) < 3.0


def test_the_honesty_of_the_uncertainty(marked) -> None:
    """The error of the spin rate is less than 4 of its uncertainties (a check of the scale
    of the uncertainty; the measured ratio is in the pull request)."""
    for _inp, res, truth in marked:
        rate = res.quality.values["spin_rate_rpm"]
        assert abs(rate.value - truth["shot"]["spin_rate_rpm"]) < 4.0 * rate.uncertainty + 1.0


def test_no_spin_without_images(marked, monkeypatch) -> None:
    """All images saturated (a limit below 0): no measured spin, the model gives the value."""
    inp, _res, _truth = marked[0]
    seen = []
    original = pipeline.measure_spin

    def call(*a: Any, **k: Any) -> Any:
        seen.append(original(*a, settings=spin.SpinSettings(saturated_max=-1.0), **k))
        return seen[-1]

    monkeypatch.setattr(pipeline, "measure_spin", call)
    res = analyse_record(inp)
    m = seen[0]
    assert m.spin is None and m.reason == "no_images"
    assert all(im.reason == "saturated" for im in m.images)
    assert res.spin is not None and res.spin.method == "model"
    assert res.quality.values["spin_rate_rpm"].status == "estimated"


def test_the_result_file_has_the_method_pattern(marked) -> None:
    from flopshot.analysis.result import to_json
    from flopshot.storage.model import AppInfo

    inp, res, _truth = marked[0]
    obj = to_json(
        res,
        1,
        "replay",
        record_number=1,
        session_id="s",
        created_utc="2026-12-17T00:00:00.000000Z",
        app=AppInfo("0.1.0", None),
    )
    shot = obj["shot"]
    assert obj["analysis_version"] == pipeline.ANALYSIS_VERSION == "0.22.0"
    assert shot["spin_rate_rpm"]["method"] == "pattern"
    assert shot["spin_axis_deg"]["method"] == "pattern"
    assert shot["spin_axis_deg"]["status"] in ("measured", "estimated")


# ---------------------------------------------------------------- corrections of the review


def test_no_number_of_turns_up_to_the_largest_rate_gives_the_model(marked, monkeypatch) -> None:
    """Finding 1 of the review of #303: the rotation between the anchors needs more than
    ``rate_max_rpm`` (here a limit of 1000 RPM for a spin of more than 5000 RPM): no
    candidate, no measured spin with the reason ``rate_too_high``, the spin model gives the
    value and the shot does not fail."""
    inp, _res, _truth = marked[0]
    seen = _wrap(
        monkeypatch, lambda a, k: (a, {**k, "settings": spin.SpinSettings(rate_max_rpm=1000.0)})
    )
    res = analyse_record(inp)
    assert seen[0].spin is None and seen[0].reason == "rate_too_high"
    assert res.spin is not None and res.spin.method == "model"
    assert res.quality.values["ball_speed_mps"].value is not None
    assert res.spin_measurement is seen[0]


def test_an_exception_of_the_spin_step_does_not_fail_the_shot(marked, monkeypatch, caplog):
    """Finding 1 of the review of #303: an exception in the spin step is logged, the
    measurement has the reason ``error`` and a text for a person, and the spin model gives the
    spin."""
    inp, res0, _truth = marked[0]

    def fail(*_a: Any, **_k: Any) -> None:
        raise ValueError("min() arg is an empty sequence")

    monkeypatch.setattr(pipeline, "measure_spin", fail)
    with caplog.at_level(logging.ERROR, logger=pipeline.__name__):
        res = analyse_record(inp)
    m = res.spin_measurement
    assert m is not None and m.spin is None and m.reason == "error"
    assert m.detail is not None and "empty sequence" in m.detail
    assert any("spin step failed" in r.getMessage() for r in caplog.records)
    assert res.spin is not None and res.spin.method == "model"
    assert res.quality.values["spin_rate_rpm"].status == "estimated"
    for name in ("ball_speed_mps", "vla_deg", "hla_deg"):
        assert res.quality.values[name].value == res0.quality.values[name].value


def test_no_model_rate_and_more_than_one_number_of_turns(marked, monkeypatch) -> None:
    """Finding 4 of the review of #303: with a limit of 40 000 RPM, 1750 us between the flashes
    and equal times, two numbers of turns fit the images. Without a model rate nothing selects:
    no measured spin (``turns_unknown``); with the model rate the result is the true spin."""
    inp, _res, truth = marked[0]
    wide = spin.SpinSettings(rate_max_rpm=40000.0)
    seen = _wrap(monkeypatch, lambda a, k: (a, {**k, "settings": wide, "model_rate_rpm": None}))
    res = analyse_record(inp)
    m = seen[0]
    assert m.spin is None and m.reason == "turns_unknown" and m.turns_candidates >= 2
    assert res.spin is not None and res.spin.method == "model"
    monkeypatch.undo()
    seen = _wrap(monkeypatch, lambda a, k: (a, {**k, "settings": wide}))
    res = analyse_record(inp)
    assert seen[0].spin is not None and seen[0].turns_candidates >= 2
    true_rate = truth["shot"]["spin_rate_rpm"]
    assert abs(res.quality.values["spin_rate_rpm"].value - true_rate) < 0.10 * true_rate


def test_no_model_rate_and_one_number_of_turns(marked, monkeypatch) -> None:
    """With one candidate (1750 us, the limit of 16 000 RPM) no model rate changes nothing."""
    inp, res0, _truth = marked[0]
    seen = _wrap(monkeypatch, lambda a, k: (a, {**k, "model_rate_rpm": None}))
    res = analyse_record(inp)
    assert seen[0].spin is not None and seen[0].turns_candidates == 1
    rate = res.quality.values["spin_rate_rpm"].value
    assert rate == pytest.approx(res0.quality.values["spin_rate_rpm"].value, rel=1e-9)


def test_the_label_radar_marked_through_the_pipeline(marked) -> None:
    inp, res0, _truth = marked[0]
    inp2 = dataclasses.replace(inp, labels=dataclasses.replace(inp.labels, ball="radar-marked"))
    res = analyse_record(inp2)
    assert res.spin is not None and res.spin.method == "pattern"
    assert res.quality.values["spin_rate_rpm"].value == pytest.approx(
        res0.quality.values["spin_rate_rpm"].value, rel=1e-9
    )


def test_the_uncertainty_of_the_orientation_of_one_image(marked, more) -> None:
    """Finding 2 of the review of #303: each orientation of the fit has an uncertainty (each
    axis) from the scatter of the fit, at least ``orientation_sigma_deg``; the mean of one flash
    has the same value (not divided by the square root of the number of cameras). The real
    errors (dots moved by 1.5 degrees) agree with it: the median of the angle error divided by
    the uncertainty is near the median of the length of a 3-D Gaussian vector (1.54), and no
    error is more than 5 uncertainties. A turn common to all images (from a flash
    number that is wrong by one in each image, issue #305) is not in the uncertainty:
    ``_orientation_errors`` removes it."""
    st = spin.SpinSettings()
    ratios = []
    for _inp, res, truth in [*marked, *more.values()]:
        m = res.spin_measurement
        if m.spin is None:
            continue
        used = [im for im in m.images if im.R_unit_ball is not None]
        sigmas = {im.sigma_deg for im in used}
        assert len(sigmas) == 1
        sigma = sigmas.pop()
        assert sigma is not None and sigma >= st.orientation_sigma_deg
        assert all(im.sigma_deg is None for im in m.images if im.R_unit_ball is None)
        assert {s for _f, _q, s in m.spin.orientations} == {sigma}
        ratios += [e / sigma for e in _orientation_errors(res, truth)]
    assert len(ratios) >= 40
    assert 0.6 < float(np.median(ratios)) < 2.5
    assert max(ratios) < 5.0


def test_a_low_driver_shot_and_a_high_wedge_shot(more) -> None:
    for set_name, tol_rate in (("full-driver", 0.05), ("full-wedges", 0.03)):
        _inp, res, truth = more[set_name]
        assert res.spin is not None and res.spin.method == "pattern", set_name
        rate = res.quality.values["spin_rate_rpm"].value
        axis = res.quality.values["spin_axis_deg"].value
        true_rate = truth["shot"]["spin_rate_rpm"]
        assert abs(rate - true_rate) < tol_rate * true_rate, set_name
        assert abs(axis - truth["shot"]["spin_axis_deg"]) < 3.0, set_name


def test_a_spin_below_100_rpm_gives_no_axis(more) -> None:
    """A real spin of 60 RPM: a measured spin rate, no spin axis (status ``none``)."""
    _inp, res, truth = more["full-irons"]
    assert truth["shot"]["spin_rate_rpm"] == pytest.approx(60.0)
    assert res.spin is not None and res.spin.method == "pattern"
    assert res.spin.spin_rate_rpm < spin.SpinSettings().axis_rate_min_rpm
    assert res.spin.spin_axis_deg is None
    axis = res.quality.values["spin_axis_deg"]
    assert axis.value is None and axis.status == "none"


def test_the_reason_touches_through_measure_spin(more) -> None:
    """The scene of the 60 RPM iron shot has ball images that touch: these images get the
    reason, the spin comes from the others. The image that the edge of the frame cuts is not in
    the spin step: the flight fit does not use it (issue #627)."""
    _inp, res, _truth = more["full-irons"]
    reasons = [im.reason for im in res.spin_measurement.images]
    assert "touches" in reasons and "edge" not in reasons
    assert res.spin is not None and res.spin.method == "pattern"


def test_the_reasons_club_and_few_marks_through_measure_spin(marked, monkeypatch) -> None:
    """``club``: a club observation is added over the first used ball image of camera A (the
    synthetic scenes of these tests have no club over a ball image). ``few_marks``: a
    ``marks_min`` that no image reaches; then no anchor."""
    inp, res0, _truth = marked[0]
    target = next(
        im for im in res0.spin_measurement.images if im.camera == "a" and im.reason is None
    )

    def add_club(a: list, k: dict) -> tuple[list, dict]:
        association, detections = a[0], a[2]
        o = next(bi.obs for bi in association.moving["a"] if bi.flash == target.flash)
        club = ClubObservation("a", target.frame, o.x, o.y, o.x - 5, o.y - 5, o.x + 5, o.y + 5, 0.9)
        new = [
            dataclasses.replace(d, clubs=(*d.clubs, club))
            if d.camera == "a" and d.frame == target.frame
            else d
            for d in detections
        ]
        a[2] = new
        return a, k

    seen = _wrap(monkeypatch, add_club)
    analyse_record(inp)
    by_flash = {(im.camera, im.flash): im.reason for im in seen[0].images}
    assert by_flash[("a", target.flash)] == "club"
    assert seen[0].spin is not None
    monkeypatch.undo()
    seen = _wrap(monkeypatch, lambda a, k: (a, {**k, "settings": spin.SpinSettings(marks_min=99)}))
    res = analyse_record(inp)
    assert seen[0].spin is None and seen[0].reason == "no_anchor"
    assert "few_marks" in [im.reason for im in seen[0].images]
    assert res.spin is not None and res.spin.method == "model"


def _differences(first: Any, second: Any, path: str = "") -> list[str]:
    """The paths of the values that are not exactly equal in two results: each field of each
    dataclass, each item of each mapping and sequence, each array (NaN is equal to NaN)."""
    if type(first) is not type(second):
        return [f"{path}: {first!r} / {second!r}"]
    if dataclasses.is_dataclass(first):
        items = [
            (f".{f.name}", getattr(first, f.name), getattr(second, f.name))
            for f in dataclasses.fields(first)
        ]
    elif isinstance(first, Mapping):
        if first.keys() != second.keys():
            return [f"{path}: the keys {list(first)} / {list(second)}"]
        items = [(f"[{k!r}]", first[k], second[k]) for k in first]
    elif isinstance(first, list | tuple):
        if len(first) != len(second):
            return [f"{path}: the lengths {len(first)} / {len(second)}"]
        items = [(f"[{k}]", a, b) for k, (a, b) in enumerate(zip(first, second, strict=True))]
    elif isinstance(first, np.ndarray):
        same = np.array_equal(first, second, equal_nan=first.dtype.kind == "f")
        return [] if same else [f"{path}: {first.tolist()} / {second.tolist()}"]
    else:
        same = first == second or (first != first and second != second)
        return [] if same else [f"{path}: {first!r} / {second!r}"]
    return [d for name, a, b in items for d in _differences(a, b, path + name)]


def _with_wrong_calibration(inp: Any, tilt_deg: float, aim_deg: float) -> tuple[Any, Any, Any]:
    """Three analyses of one record: with no session calibration, and with a wrong session
    calibration of the status ``fail`` and of the status ``ok``. The wrong calibration has the
    fixture turned by ``tilt_deg`` about its X axis and ``aim_deg`` about its Z axis."""
    good = inp.session_calibration
    turn = ori.rotvec_to_matrix(np.radians([tilt_deg, 0.0, aim_deg]))
    wrong = dataclasses.replace(
        good,
        R_unit_fixture=good.R_unit_fixture @ turn,
        t_unit_fixture=good.t_unit_fixture + np.array([0.02, -0.01, 0.03]),
        t_unit_cam_b=1.02 * good.t_unit_cam_b,
        distance_m=1.05 * good.distance_m,
        scale_error_ratio_sigma=0.01,
    )
    without, failed, applied = (
        analyse_record(dataclasses.replace(inp, session_calibration=calibration))
        for calibration in (
            None,
            dataclasses.replace(wrong, status="fail"),
            dataclasses.replace(wrong, status="ok"),
        )
    )
    return without, failed, applied


def test_a_failed_session_calibration_gives_the_result_without_one(marked) -> None:
    """Issue #309: with a session calibration of the status ``fail``, each step (the fit, the
    reference, the spin step and the others) uses the same values as with no session
    calibration. With the status ``ok`` the same calibration changes the fit, the launch
    direction and the spin axis: the test can see the orientation in each of these steps."""
    without, failed, applied = _with_wrong_calibration(marked[0][0], tilt_deg=4.0, aim_deg=6.0)

    # The fit, the reference and the spin step gave values: the comparison is not empty.
    assert without.fit.ok and without.angles.orientation_source == "nominal"
    assert without.spin.method == "pattern" and without.spin.spin_axis_deg is not None

    # Each field of the result is equal. No field is an exception: a failed calibration does
    # not apply, thus ``session_calibration_id``, ``level_reference`` and
    # ``pointing_sigma_deg`` are None and the flag is ``no_session_calibration``, as without one.
    assert _differences(without, failed) == []
    assert failed.session_calibration_id is None
    assert "no_session_calibration" in [f.name for f in failed.quality.flags]

    # The same calibration with the status ``ok`` applies and changes the three steps.
    assert applied.angles.orientation_source == "session_calibration"
    assert applied.session_calibration_id is not None
    assert abs(applied.angles.hla_deg - without.angles.hla_deg) > 3.0
    assert abs(applied.spin.spin_axis_deg - without.spin.spin_axis_deg) > 3.0


def test_a_failed_session_calibration_does_not_change_the_direction_check(marked) -> None:
    """Issue #309: the directions that the search permits (section 8.2) are the only use of the
    aim in the fit, and an aim error of some degrees does not change it. With an aim error of 90
    degrees, with the status ``ok`` the fit finds no path and the status ``fail`` does
    not."""
    without, failed, applied = _with_wrong_calibration(marked[0][0], tilt_deg=0.0, aim_deg=90.0)
    assert without.fit.ok
    assert _differences(without, failed) == []
    assert applied.fit.status == "none" and applied.fit.reason == "no_path"
