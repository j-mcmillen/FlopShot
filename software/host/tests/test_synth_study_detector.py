"""The first detector on the images of the camera geometry study (issue #188,
``python -m flopshot.synth.study --detector``, ``flopshot.synth.study.detector``).

A small case only (one shot at 0.7 m, one fixture frame, one frame of the ball at rest): its
numbers are not the results. The results are in software/docs/camera-geometry-study/detector.
"""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest

from flopshot.synth import lens_blur
from flopshot.synth.arrangement import place
from flopshot.synth.study import optics, rendered
from flopshot.synth.study.detector import (
    ARRANGEMENT,
    QUICK,
    DetectorEstimator,
    _strobe,
    pooled_spread,
)
from flopshot.synth.study.montecarlo import SHOT_CLASSES, config_seed


def _csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_the_detector_option_writes_the_new_tables(tmp_path: Path) -> None:
    from flopshot.synth.study.__main__ import main

    out = tmp_path / "out"
    cache = tmp_path / "cache"
    args = ["--detector", "--quick", "--strobe", "enclosure", "--out", str(out)]
    assert main([*args, "--cache", str(cache)]) == 0
    names = sorted(p.name for p in out.iterdir())
    for n in (
        "results.md",
        "detector_conditions.csv",
        "detector_centres.csv",
        "detector_e2e.csv",
        "detector_fixture.csv",
        "detector_rest.csv",
        "detector_time.csv",
    ):
        assert n in names
    # No table of the study is written.
    assert "pattern_rendered_centres.csv" not in names
    cond = _csv(out / "detector_conditions.csv")
    assert {r["condition"] for r in cond} == {
        "AC1 spread",
        "AC2 centre bias",
        "AC2 speed bias",
        "AC3 fixture (FX-1)",
        "AC5 ball at rest",
    }
    assert all(r["strobe"] == "enclosure" for r in cond)
    assert all(r["result"] in ("pass", "fail", "fail (not found)") for r in cond)
    centres = _csv(out / "detector_centres.csv")
    assert {r["estimator"] for r in centres} == {"detector", "reference"}
    det = next(r for r in centres if r["estimator"] == "detector")
    assert int(det["found"]) == int(det["images"]) > 0
    # A second run from the cache gives the same files.
    out2 = tmp_path / "out2"
    assert main([*args[:-1], str(out2), "--cache", str(cache)]) == 0
    for n in names:
        assert (out / n).read_bytes() == (out2 / n).read_bytes(), n


def test_the_detector_gets_the_same_images_as_the_reference_estimator() -> None:
    # The estimator option does not change the images: the reference estimator that the
    # detector adapter runs on each image gives the errors of the study path.
    plan = QUICK.plans[0]
    d = QUICK.distances[0]
    cls = SHOT_CLASSES[0]
    p = place(ARRANGEMENT, d)
    kwargs = {
        "shots": 1,
        "seed": config_seed("pattern-rendered", plan.label, d, cls.name),
        "strobe": _strobe("centre", d, plan),
        "psf_sigma_px": lens_blur.psf_sigma_px(
            d, optics.best_focus_m(0.5, 0.7), lens_blur.F_NUMBER_SELLER
        ),
    }
    study, _ = rendered.moving_ball(p, cls, plan, **kwargs)
    det = DetectorEstimator(p)
    mine, shots = rendered.moving_ball(p, cls, plan, estimator=det, **kwargs)
    assert len(det.records) == len(study) > 0
    ref = np.array([(r.ref_x_px - r.true_x_px, r.ref_y_px - r.true_y_px) for r in det.records])
    assert np.array_equal(ref, np.array([(e.dx_px, e.dy_px) for e in study]))
    # The detector finds each image, detects each frame one time, and the shot has a value.
    assert all(r.found for r in det.records)
    assert det.frames == 2
    assert len(mine) == len(study) and len(shots) == 1


def test_pooled_spread() -> None:
    rng = np.random.default_rng(1)
    groups = [rng.normal(m, 0.3, size=(400, 2)) for m in (0.0, 5.0)]
    assert pooled_spread(groups) == pytest.approx(0.3, rel=0.06)
    assert np.isnan(pooled_spread([np.zeros((1, 2))]))


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["--out", "my_folder"], "my_folder"),
        (["--out=my_folder"], "my_folder"),
        ([], "camera-geometry-study-detector"),
    ],
)
def test_the_detector_option_uses_an_explicit_out_in_each_form(
    monkeypatch: pytest.MonkeyPatch, args: list[str], expected: str
) -> None:
    # Review finding F2: "--out=PATH" was ignored. A stub in place of the study.
    from flopshot.synth.study import detector
    from flopshot.synth.study.__main__ import main

    got: list[Path] = []
    monkeypatch.setattr(detector, "run_detector_study", lambda out, **_kw: got.append(out))
    assert main(["--detector", "--quick", *args]) == 0
    assert got == [Path(expected)]


@pytest.mark.parametrize("args", [["--out", "my_folder"], ["--out=my_folder"], []])
def test_the_study_uses_an_explicit_out_in_each_form(
    monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    from types import SimpleNamespace

    from flopshot.synth.study import __main__ as cli

    got: list[Path] = []

    def stub(out: Path, **_kw: object) -> dict:
        got.append(out)
        return {"arrangement": SimpleNamespace(label="a"), "plan": SimpleNamespace(label="p")}

    monkeypatch.setattr(cli, "run_study", stub)
    assert cli.main(["--quick", *args]) == 0
    assert got == [Path("my_folder" if args else "camera-geometry-study")]
