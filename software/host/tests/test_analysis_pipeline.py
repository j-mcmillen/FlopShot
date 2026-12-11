"""Tests of ``analyse_record`` and ``record_input`` (vision-design.md sections 4.3, 12.2 and 12.5;
task V4-T4, issue #86).

- End to end: small synthetic sessions of ``flopshot-synth`` (the sets at the size ``ci``,
  scale 0.25, and two full-size shots), through ``record_input`` with the synthetic calibration
  provider and ``analyse_record``. Only the test reads ``truth.json`` to judge the result.
- The benchmark with the real analysis: the interface of ``flopshot.benchmark.interface``, the
  result files of the benchmark, the two-camera rule.
- The carried evidence: an ambiguous association, a missing ball at rest, one camera.
- Damaged and hostile record content: a defined failure result, never an exception.
"""

from __future__ import annotations

import math
import shutil
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

import flopshot.analysis.pipeline as pipeline
from flopshot.analysis import ANALYSIS_VERSION, AnalysisResult, analyse_record, record_input
from flopshot.analysis.calibration import CalibrationProvider
from flopshot.analysis.settings import SETTINGS_VERSION
from flopshot.analysis.types import SHOT_KEYS, AnalysisInput, Circle
from flopshot.benchmark.interface import cameras_used, resolve_analysis, two_cameras
from flopshot.benchmark.runner import run_benchmark
from flopshot.storage import names
from flopshot.storage.lock import LOCK_FILE
from flopshot.storage.reader import read_session, read_shot
from flopshot.storage.results import read_analysis_file
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.sets.build import jobs, write_job
from flopshot.synth.truth import read_truth

#: (profile, set, distance, size, count): the cases where the detector of task V4-T1 finds the
#: ball today (study 0.7 m, default 0.5 m), small and full size.
SETS = [
    ("study", "full-driver", 0.7, "ci", 2),
    ("study", "full-wedges", 0.7, "ci", 2),
    ("default", "full-irons", 0.5, "ci", 2),
    ("study", "full-irons", 0.7, "full", 2),
]


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    root = tmp_path_factory.mktemp("pipeline-made")
    out = []
    for profile, name, distance, size, count in SETS:
        for job in jobs(
            sets=[name], profiles=[profile], distances=[distance], size=size, count=count
        ):
            out.append(write_job(job, root).folder)
    return out


@pytest.fixture(scope="module")
def results(made: list[Path]) -> list[tuple[Path, object, AnalysisResult, dict]]:
    provider = SyntheticCalibrationProvider()
    out = []
    for folder in made:
        session = read_session(folder)
        for ref in session.records:
            record = read_shot(ref.path, load_images=True)
            inp = record_input(session, ref.path, record, provider)
            out.append((ref.path, inp, analyse_record(inp), read_truth(ref.path)))
    return out


def _err(key: str, value: float, truth: float) -> float:
    if key == "ball_speed_mps":
        return 100.0 * (value - truth) / truth
    return value - truth


# ---------------------------------------------------------------- end to end


def test_the_provider_satisfies_the_interface_and_gives_the_calibrations(results):
    assert isinstance(SyntheticCalibrationProvider(), CalibrationProvider)
    _, inp, _, _ = results[0]
    assert inp.camera_calibration is not None and inp.session_calibration is not None
    assert inp.movement.movement == "not_run"
    assert inp.radar is None and inp.sound_delay_us is None
    # The synthetic sessions have no settings.tee_watch (no tee zones).
    assert inp.tee_zones == {}


def test_the_synthetic_sessions_give_the_truth_with_two_cameras(results):
    counted = 0
    for path, _, res, truth in results:
        assert res.analysis_version == ANALYSIS_VERSION
        assert res.settings_version == SETTINGS_VERSION
        assert res.detector == "classic"
        assert res.calibration_id is not None and res.session_calibration_id is not None
        assert set(res.quality.values) == set(SHOT_KEYS)
        for v in res.quality.values.values():
            assert (v.value is None) == (v.status == "none")
        if not two_cameras(res):
            assert res.quality.result != "ok" or res.cameras_used != ("a", "b"), path
            continue
        counted += 1
        assert res.fit.ok and res.fit.method == "stereo" and res.angles is not None
        values = res.quality.values
        shot = truth["shot"]
        text = ", ".join(
            f"{k} {_err(k, values[k].value, shot[k]):+.3f}"
            f" ({values[k].status}, sigma {values[k].uncertainty:.3f})"
            for k in ("ball_speed_mps", "vla_deg", "hla_deg")
        )
        if res.fit.launch_us is not None:
            text += f"; launch {res.fit.launch_us - truth['times']['launch_us']:+.1f} us"
        print(f"\n{path.parent.name}/{path.name}: {text}")
        speed = values["ball_speed_mps"].value
        assert abs(_err("ball_speed_mps", speed, shot["ball_speed_mps"])) < 1.0
        assert abs(values["vla_deg"].value - shot["vla_deg"]) < 0.5
        # The HLA: inside 4 reported sigma (the default profile has sigma above 1 degree).
        hla = values["hla_deg"]
        assert abs(hla.value - truth["shot"]["hla_deg"]) < max(0.5, 4.0 * hla.uncertainty)
        if res.fit.launch_us is not None:
            # A ball at rest from one camera (the radius method) has a depth sigma of about
            # 13 mm: the launch time then has a sigma of 30 us to 80 us.
            error = abs(res.fit.launch_us - truth["times"]["launch_us"])
            assert error < max(10.0, 4.0 * res.fit.launch_sigma_us)
    assert counted >= 6


def test_the_analysis_is_deterministic(results):
    _, inp, first, _ = results[0]
    again = analyse_record(inp)
    for k in SHOT_KEYS:
        assert again.quality.values[k] == first.quality.values[k]


def test_the_camera_text_says_why_a_camera_gave_no_position(results):
    for _, _, res, _ in results:
        assert set(res.camera_text) == {"a", "b"}
        if res.quality.result == "failed":
            assert any(res.camera_text.values())


# ---------------------------------------------------------------- the benchmark


@pytest.fixture
def sessions(made: list[Path], tmp_path: Path) -> list[Path]:
    out = []
    for folder in made[:3]:
        target = tmp_path / "data" / folder.name
        shutil.copytree(folder, target, ignore=shutil.ignore_patterns(LOCK_FILE))
        out.append(target)
    return out


def test_the_benchmark_runs_the_real_analysis_and_writes_its_result_files(sessions):
    analysis = resolve_analysis("auto")
    assert not analysis.empty and analysis.analyse is analyse_record
    run = run_benchmark(sessions, analysis, write_results=True)
    assert run.outcomes and not any(o.error for o in run.outcomes)
    files = sorted(p for f in sessions for p in (f / names.RECORDS_DIR).rglob("analysis*.json"))
    assert len(files) == len(run.outcomes)
    data = read_analysis_file(files[0])
    assert data["origin"] == "benchmark" and data["analysis_version"] == ANALYSIS_VERSION
    good = [o for o in run.outcomes if o.result is not None and two_cameras(o.result)]
    assert good
    rows = [r for r in run.rows if r.key == "ball_speed_mps" and r.counts]
    assert rows and all(r.inside for r in rows)


# ---------------------------------------------------------------- carried evidence


def test_an_ambiguous_association_is_carried_to_the_result(results, monkeypatch):
    _, inp, _, _ = results[0]
    real = pipeline.associate

    def ambiguous(*args, **kwargs):
        return replace(real(*args, **kwargs), ambiguous=True, reasons=("rival", "no-launch"))

    monkeypatch.setattr(pipeline, "associate", ambiguous)
    res = analyse_record(inp)
    assert res.ambiguous and res.ambiguous_reasons == ("rival", "no-launch")
    assert res.association.ambiguous
    for k in ("ball_speed_mps", "vla_deg", "hla_deg"):
        assert res.quality.values[k].status == "estimated"
    assert res.quality.result == "partial"


def test_a_missing_ball_at_rest_gives_values_without_a_launch_time(results, monkeypatch):
    _, inp, first, truth = results[0]
    assert first.fit.launch_us is not None
    real = pipeline.associate

    def no_rest(*args, **kwargs):
        return replace(real(*args, **kwargs), at_rest={"a": None, "b": None})

    monkeypatch.setattr(pipeline, "associate", no_rest)
    res = analyse_record(inp)
    assert res.ball_at_rest is None or res.ball_at_rest.status == "none"
    assert res.fit.ok and res.fit.launch_us is None and res.fit.launch_sigma_us is None
    speed = res.quality.values["ball_speed_mps"]
    assert speed.status == "measured"
    assert abs(_err("ball_speed_mps", speed.value, truth["shot"]["ball_speed_mps"])) < 1.0


def test_one_camera_is_marked_and_not_a_two_camera_result(results):
    path, inp, first, _ = results[0]
    assert two_cameras(first)
    rec = inp.record
    cams = dict(rec.cameras)
    cams["b"] = replace(cams["b"], frames=[replace(f, image=b"") for f in cams["b"].frames])
    res = analyse_record(replace(inp, record=replace(rec, cameras=cams), record_dir=None))
    assert res.cameras_used in ((), ("a",))
    assert not two_cameras(res) and cameras_used(res) == res.cameras_used
    assert res.camera_text["b"].startswith("No usable frame.")
    if res.fit.ok:
        assert res.fit.method == "radius" and res.quality.values["hla_deg"].status != "measured"


def test_without_a_calibration_the_values_are_estimated_at_best(results):
    _, inp, _, _ = results[0]
    res = analyse_record(replace(inp, camera_calibration=None, session_calibration=None))
    assert res.calibration_id is None and res.session_calibration_id is None
    assert all(
        res.quality.values[k].status != "measured" for k in ("ball_speed_mps", "vla_deg", "hla_deg")
    )


# ---------------------------------------------------------------- hostile input


def _frames(rec, fn):
    return {c: replace(r, frames=[fn(f) for f in r.frames]) for c, r in rec.cameras.items()}


def _each_frame(**change):
    return lambda r: replace(r, cameras=_frames(r, lambda f: replace(f, **change)))


def _each_frame_fn(fn):
    return lambda r: replace(r, cameras=_frames(r, fn))


_NOISE = np.random.default_rng(5).integers(0, 256, (200, 320), dtype=np.uint8)

HOSTILE = {
    "no_cameras": lambda r: replace(r, cameras={}),
    "no_frames": lambda r: replace(
        r, cameras={c: replace(v, frames=[]) for c, v in r.cameras.items()}
    ),
    "duplicate_frames": lambda r: replace(
        r, cameras={c: replace(v, frames=v.frames * 3) for c, v in r.cameras.items()}
    ),
    "missing_frames": _each_frame(status="missing"),
    "no_images": _each_frame(image=None),
    "garbage_bytes": _each_frame(image=b"\x00not a jpeg" * 50),
    "float_images": _each_frame(image=np.zeros((80, 80))),
    "colour_images": _each_frame(image=np.zeros((80, 80, 3), np.uint8)),
    "tiny_images": _each_frame(image=np.zeros((4, 4), np.uint8)),
    "black_images": _each_frame(image=np.zeros((200, 320), np.uint8)),
    "white_images": _each_frame(image=np.full((200, 320), 255, np.uint8)),
    "noise_images": _each_frame(image=_NOISE),
    "no_flashes": _each_frame(flash_us=[]),
    "bad_flashes": _each_frame(flash_us=["x", None]),
    "flashes_backward": _each_frame_fn(lambda f: replace(f, flash_us=f.flash_us[::-1])),
    "one_flash": _each_frame_fn(lambda f: replace(f, flash_us=f.flash_us[:1])),
    "many_flashes": _each_frame(flash_us=list(range(0, 4_000_000, 1000))),
    "odd_frame_numbers": _each_frame(frame=-7),
    "bad_controller_record": lambda r: replace(
        r, controller_record={"mic_us": "x", "flash": [1, 2], "frame_flash_us": {"0": "y"}}
    ),
}
NO_RESULT = {
    "no_cameras",
    "no_frames",
    "missing_frames",
    "no_images",
    "garbage_bytes",
    "float_images",
    "colour_images",
    "tiny_images",
    "no_flashes",
    "bad_flashes",
}


@pytest.mark.parametrize("case", sorted(HOSTILE))
def test_damaged_record_content_gives_a_defined_result_without_an_exception(results, case):
    _, inp, _, _ = results[0]
    bad = replace(inp, record=HOSTILE[case](inp.record), record_dir=None)
    res = analyse_record(bad)
    assert isinstance(res, AnalysisResult)
    assert set(res.quality.values) == set(SHOT_KEYS)
    assert res.quality.result in ("ok", "partial", "failed")
    for v in res.quality.values.values():
        assert v.status in ("measured", "estimated", "none")
        if v.value is not None:
            assert math.isfinite(v.value)
    if case in NO_RESULT:
        assert res.quality.result == "failed" and res.cameras_used == ()


def test_hostile_input_fields_give_no_exception(results):
    _, inp, _, _ = results[0]
    for change in (
        {"tee_zones": {"a": Circle(float("nan"), 0.0, -1.0)}},
        {"settings": None},
        {"camera_calibration": "x", "session_calibration": 3},
        {"radar": "fast"},
        {"sound_delay_us": float("nan")},
    ):
        try:
            res = analyse_record(replace(inp, **change))
        except ValueError as exc:  # a bad tee zone: see the report of task V4-T4
            pytest.fail(f"{change}: {exc}")
        assert isinstance(res, AnalysisResult)


def test_record_input_without_a_provider_and_with_bad_tee_zones(results, made):
    path, inp, _, _ = results[0]
    session = read_session(made[0])
    good = {"cx": 640.0, "cy": 520.0, "r": 60.0}
    session.info.extra["settings"] = {"tee_watch": {"zones": {"a": good}}}
    assert record_input(session, path, inp.record).tee_zones == {"a": Circle(640.0, 520.0, 60.0)}
    session.info.extra["settings"] = {"tee_watch": {"zones": {"a": {"cx": "x"}, "b": [1]}}}
    plain = record_input(session, path, inp.record)
    assert isinstance(plain, AnalysisInput)
    assert plain.camera_calibration is None and plain.session_calibration is None
    assert plain.tee_zones == {}
    res = analyse_record(plain)
    assert res.calibration_id is None
