"""Tests of the measured spin of a marked ball with rendered records (Vision 8, issues #103 and
#104): ``analyse_record`` of synthetic full swings of a marked ball (profile ``measured``,
8 flashes, 0.5 m), whose dots are placed with an error of 1.5 degrees while the analysis
uses the nominal pattern (owner decision 4 of 17 December 2026). One record has unequal
times between the flashes. The analysis does not read ``truth.json``; the tests compare with
it.
"""

from __future__ import annotations

import dataclasses
import json
import math
from typing import Any

import numpy as np
import pytest

from flopshot.analysis import analyse_record, pipeline, record_input, spin
from flopshot.analysis import orientation as ori
from flopshot.analysis.spin import IMAGE_REASONS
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


def test_the_orientation_error_of_the_images(marked) -> None:
    """Part 1 (#103): the orientation of each image against the truth. The limit of 4 degrees
    is the limit of one image (95 %) that the spin targets need with 6 or more flashes
    (``ball-marking-pattern.md`` section 5); the dots are placed with 1.5 degrees of error."""
    errors = []
    for _inp, res, truth in marked:
        tr = {
            f["flash"]: np.asarray(f["R_unit_ball"])
            for f in truth["objects"]["marked_ball"]["flashes"]
        }
        for im in res.spin_measurement.images:
            if im.R_unit_ball is not None:
                errors.append(ori.angle_deg(im.R_unit_ball, tr[im.flash]))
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
    assert obj["analysis_version"] == pipeline.ANALYSIS_VERSION == "0.9.0"
    assert shot["spin_rate_rpm"]["method"] == "pattern"
    assert shot["spin_axis_deg"]["method"] == "pattern"
    assert shot["spin_axis_deg"]["status"] in ("measured", "estimated")
