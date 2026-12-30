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
from flopshot.acoustics import SPEED_OF_SOUND_M_S
from flopshot.analysis import ANALYSIS_VERSION, AnalysisResult, analyse_record, record_input
from flopshot.analysis.calibration import CalibrationProvider, RecordCalibration
from flopshot.analysis.detect import ClassicDetector
from flopshot.analysis.settings import SETTINGS_VERSION, AnalysisSettings
from flopshot.analysis.types import (
    SHOT_KEYS,
    AnalysisInput,
    Circle,
    ClubObservation,
    RadarValues,
)
from flopshot.benchmark.interface import cameras_used, resolve_analysis, two_cameras
from flopshot.benchmark.interface import record_input as benchmark_input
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
    # The toy radar signal of the simulated controller gives no value (section 8.10): a
    # RadarValues with every value None, not None.
    assert inp.radar == RadarValues()
    assert inp.sound_delay_us == pytest.approx(0.7 / SPEED_OF_SOUND_M_S * 1e6)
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
        # The HLA: a two-camera "measured" value must meet the milestone limit (0.5 degrees);
        # another value must be inside 4 reported sigma (the default profile has a sigma above
        # 1 degree: "estimated").
        hla = values["hla_deg"]
        hla_error = abs(hla.value - truth["shot"]["hla_deg"])
        if hla.status == "measured":
            assert hla_error < 0.5
        else:
            assert hla_error < 4.0 * hla.uncertainty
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


def test_the_associate_step_gets_the_occluder_boxes_and_the_club_images_of_the_floor(
    results, monkeypatch
):
    # Integration of Vision 6 (review J4): the boxes that can hide a ball image are the boxes
    # of detector 1.2.0 (FrameDetections.occluders), independent of the club observations;
    # the club images of the association are the club observations of club_confidence_min or
    # more. With the club boxes of detector 1.3.0 the associate step gave other ball values
    # (the legs of the player; wrong values on club frames). The result keeps all detections.
    _, inp, first, _ = results[0]
    seen: list = []
    real = pipeline.associate

    def spy(detections, *args, **kwargs):
        seen.append(detections)
        return real(detections, *args, **kwargs)

    class WithClubs(pipeline.ClassicDetector):
        def detect(self, image, context):
            d = super().detect(image, context)
            clubs = tuple(
                ClubObservation(context.camera, context.frame, 50.0, 40.0, 30, 20, 70, 60, c)
                for c in (0.1, 0.25, 0.3, 0.6)
            )
            return replace(d, clubs=clubs)

    monkeypatch.setattr(pipeline, "associate", spy)
    res = analyse_record(inp, WithClubs())
    assert len(seen) == 1
    detections = {(d.camera, d.frame): d for d in res.detections}
    for d in seen[0]:
        if d.status == "ok":
            own = detections[(d.camera, d.frame)]
            assert own.occluders is not None and d.clubs == own.occluders
    floor = AnalysisSettings().club_confidence_min
    images = [i.obs.confidence for imgs in res.association.club.values() for i in imgs]
    assert images and all(c >= floor for c in images) and set(images) == {0.3, 0.6}
    kept = [c.confidence for d in res.detections if d.status == "ok" for c in d.clubs]
    assert kept and set(kept) == {0.1, 0.25, 0.3, 0.6}
    # The club observations do not change the ball values.
    for k in ("ball_speed_mps", "vla_deg", "hla_deg"):
        assert res.quality.values[k] == first.quality.values[k]


def test_a_moved_session_without_a_club_keeps_its_measured_values(tmp_path: Path) -> None:
    # Review of the integration, J2: moved-plain, study, 0.5 m, session 03-turn, record 2. With
    # step 11 in every frame (detector 1.4.0 as first built), the ball at rest of camera B was
    # found as a merged observation, the association became ambiguous, and the ball speed and
    # the VLA went from measured to estimated. Detector 1.2.0 gives measured values and "ok".
    (job,) = [
        j
        for j in jobs(sets=["moved-plain"], profiles=["study"], distances=[0.5], size="ci", count=3)
        if "03-turn" in j.key
    ]
    folder = write_job(job, tmp_path).folder
    session = read_session(folder)
    (ref,) = [r for r in session.records if r.number == 2]
    record = read_shot(ref.path, load_images=True)
    res = analyse_record(record_input(session, ref.path, record, SyntheticCalibrationProvider()))
    assert res.quality.result == "ok"
    assert res.quality.values["ball_speed_mps"].status == "measured"
    assert res.quality.values["vla_deg"].status == "measured"
    assert not res.ambiguous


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


def test_the_new_reason_hint_conflict_is_carried_to_the_result(results, monkeypatch):
    _, inp, _, _ = results[0]
    real = pipeline.associate

    def conflict(*args, **kwargs):
        return replace(real(*args, **kwargs), ambiguous=True, reasons=("hint-conflict",))

    monkeypatch.setattr(pipeline, "associate", conflict)
    res = analyse_record(inp)
    assert res.ambiguous_reasons == ("hint-conflict",)
    assert res.positions.ambiguous_reasons == ("hint-conflict",)
    assert res.quality.result == "partial"


def test_the_fit_uses_the_range_of_the_count_of_the_association(results, monkeypatch):
    """The launch window of the fit is the union over ``Association.flashes_at_rest_range``."""
    _, inp, _, _ = results[0]
    real = pipeline.associate
    seen = {}

    def widened(*args, **kwargs):
        a = real(*args, **kwargs)
        seen["count"] = a.flashes_at_rest
        return replace(a, flashes_at_rest_range=(0, a.flashes_at_rest))

    monkeypatch.setattr(pipeline, "associate", widened)
    res = analyse_record(inp)
    times = sorted(f.t_us for f in res.association.flashes if f.frame == res.fit.residuals[0].frame)
    assert seen["count"] >= 1
    # The count 0 is in the range: the window has no lower limit.
    assert res.fit.checks.launch_window_lo_us is None
    assert res.fit.checks.launch_window_hi_us == min(
        times[seen["count"]], res.fit.residuals[0].t_us
    )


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


@pytest.mark.parametrize(
    "case",
    ["record_none", "cameras_none", "frames_none", "frames_a_string", "cameras_a_list"],
)
def test_a_record_of_the_wrong_shape_gives_a_failed_result_without_an_exception(results, case):
    """The cases of the review probe ``p6_fuzz.py`` that raised in ``record_flashes`` of the
    associate step (``record=None``, ``cameras=None``, ``frames=None``): the pipeline guards
    them at its input (review of task V4-T4, finding 8)."""
    _, inp, _, _ = results[0]
    rec = inp.record
    record = {
        "record_none": None,
        "cameras_none": replace(rec, cameras=None),
        "frames_none": replace(
            rec, cameras={c: replace(r, frames=None) for c, r in rec.cameras.items()}
        ),
        "frames_a_string": replace(
            rec, cameras={c: replace(r, frames="x") for c, r in rec.cameras.items()}
        ),
        "cameras_a_list": replace(rec, cameras=[1, 2]),
    }[case]
    res = analyse_record(replace(inp, record=record, record_dir=None))
    assert isinstance(res, AnalysisResult)
    assert res.quality.result == "failed" and res.cameras_used == ()
    assert res.input_problems, case
    assert set(res.camera_text) == {"a", "b"}


@pytest.mark.parametrize(
    "change",
    [
        {"fx_px": float("nan")},
        {"fy_px": float("inf")},
        {"cx_px": float("nan")},
        {"dist": (0.0, float("nan"), 0.0, 0.0, 0.0)},
        {"fx_px": -1.0},
    ],
    ids=["fx_nan", "fy_inf", "cx_nan", "dist_nan", "fx_negative"],
)
def test_a_camera_calibration_with_a_bad_lens_value_is_not_used(results, change):
    """``p6_fuzz.py``: a ``CameraModel`` with ``fx_px`` NaN raised in the detector interface.
    The pipeline treats a calibration with a value that is not a finite number (or a focal
    length that is not positive) as no calibration, with the marked reason."""
    _, inp, _, _ = results[0]
    cc = inp.camera_calibration
    model = replace(cc.cameras["b"])
    for key, value in change.items():
        object.__setattr__(model, key, value)  # past the check of the type, as bad data can be
    bad = replace(cc, cameras={**cc.cameras, "b": model})
    res = analyse_record(replace(inp, camera_calibration=bad))
    assert res.input_problems == ("camera_calibration_not_valid",)
    assert res.calibration_id is None
    # As without a camera calibration (section 11.4): the default lens, camera A only.
    assert res.cameras_used in ((), ("a",))
    for k in ("ball_speed_mps", "vla_deg", "hla_deg"):
        assert res.quality.values[k].status != "measured"


def test_a_bad_pose_of_camera_b_is_not_used(results):
    _, inp, _, _ = results[0]
    cc = inp.camera_calibration
    bad = replace(cc)
    object.__setattr__(bad, "t_unit_cam_b", np.array([np.nan, 0.0, 0.0]))
    res = analyse_record(replace(inp, camera_calibration=bad))
    assert res.input_problems == ("camera_calibration_not_valid",)


def test_a_wrong_focal_length_is_inside_the_reported_scale_uncertainty(results):
    """Section 8.4: a focal length 1 % too large (both cameras) gives a speed about 1 % low.
    The synthetic calibration says that its scale is exact (``scale_error_ratio_sigma`` 0):
    then the speed stays ``measured`` (the limit of section 8.4). A calibration that reports a
    scale uncertainty of 1 % gives the speed ``estimated`` and the error inside it."""
    _, inp, first, truth = results[0]
    cc = inp.camera_calibration
    lens = {
        k: replace(m, fx_px=m.fx_px * 1.01, fy_px=m.fy_px * 1.01) for k, m in cc.cameras.items()
    }
    wrong = replace(cc, cameras=lens)
    true_speed = truth["shot"]["ball_speed_mps"]
    res = analyse_record(replace(inp, camera_calibration=wrong))
    speed = res.quality.values["ball_speed_mps"]
    error = _err("ball_speed_mps", speed.value, true_speed)
    print(f"\nfocal length +1 %: speed {error:+.2f} % ({speed.status})")
    assert -1.5 < error < -0.5
    assert speed.status == "measured"  # the known limit: the calibration claims no error
    session = replace(inp.session_calibration, scale_error_ratio_sigma=0.01)
    res = analyse_record(replace(inp, camera_calibration=wrong, session_calibration=session))
    speed = res.quality.values["ball_speed_mps"]
    assert res.fit.scale_sigma_ratio == 0.01
    assert speed.status == "estimated"
    assert abs(speed.value - true_speed) < 3.0 * speed.uncertainty
    # Without the value (None): not known, not 0.
    session = replace(inp.session_calibration, scale_error_ratio_sigma=None)
    res = analyse_record(replace(inp, session_calibration=session))
    assert res.fit.scale_sigma_ratio is None
    assert res.quality.values["ball_speed_mps"].status == "estimated"
    assert "calibration_scale_not_known" in [c.name for c in res.quality.causes]
    assert first.quality.values["ball_speed_mps"].status == "measured"


def test_without_a_session_calibration_the_hla_is_none_and_the_vla_is_honest(results):
    """Section 8.5 (review of task V4-T4): the nominal orientation is the designed mounting of
    the unit from the pose of camera B; its aim is not known. Each synthetic shot then has no
    HLA (not a wrong ``estimated``) and a VLA inside 3 reported sigma."""
    checked = 0
    for path, inp, _, truth in results:
        res = analyse_record(replace(inp, session_calibration=None))
        if res.angles is None:
            continue
        checked += 1
        assert res.angles.orientation_source == "nominal"
        assert res.quality.values["hla_deg"].status == "none"
        vla = res.quality.values["vla_deg"]
        assert vla.status == "estimated", path
        assert abs(vla.value - truth["shot"]["vla_deg"]) < 3.0 * vla.uncertainty
    assert checked >= 6


def test_the_radar_and_the_microphone_seam_carries_injected_values(results):
    """The input fields of the radar and of the sound delay are the seam: injected values reach
    ``FitChecks`` and the status (the microphone only with the setting ``mic_hint``). Without
    them, the checks have no value."""
    _, inp, first, truth = results[0]
    assert first.fit.checks.mic_launch_z is None and first.fit.checks.radar_ball_z is None
    launch = truth["times"]["launch_us"]
    speed = truth["shot"]["ball_speed_mps"]
    settings = AnalysisSettings()
    mic = {**(inp.record.controller_record or {}), "mic_us": launch - settings.contact_half_us}
    record = replace(inp.record, controller_record=mic)
    good = replace(
        inp,
        record=record,
        sound_delay_us=0.0,
        settings=AnalysisSettings(mic_hint=True),
        radar=RadarValues(ball_speed_mps=0.97 * speed, ball_speed_sigma_mps=0.5),
    )
    res = analyse_record(good)
    c = res.fit.checks
    assert abs(c.mic_launch_z) < 1.0 and c.mic_contradiction is False
    assert c.radar_contradiction is False
    assert res.quality.values["ball_speed_mps"].status == "measured"
    # A microphone one period late and a radar speed 40 % above the ball speed.
    late = {**mic, "mic_us": mic["mic_us"] + 2000.0}
    res = analyse_record(
        replace(
            good,
            record=replace(record, controller_record=late),
            radar=RadarValues(ball_speed_mps=1.4 * speed, ball_speed_sigma_mps=0.5),
        )
    )
    c = res.fit.checks
    assert c.mic_contradiction is True and c.radar_contradiction is True
    names = [x.name for x in res.quality.causes]
    assert "mic_disagrees" in names and "radar_disagrees" in names
    assert res.quality.values["ball_speed_mps"].status == "estimated"
    assert res.quality.launch_status == "estimated"


class _FixedProvider:
    """A ``CalibrationProvider`` that gives the same values for each record."""

    def __init__(self, cal: RecordCalibration) -> None:
        self._cal = cal

    def calibration(self, session, record_dir, record) -> RecordCalibration:
        return self._cal


@pytest.mark.parametrize(
    ("change", "distance_m", "delay_us"),
    [
        ({"status": "ok"}, 0.5, 1457.73),
        ({"status": "warn"}, 0.6, 1749.27),
        ({"status": "fail"}, 0.6, None),
        # The session calibration used another camera calibration: it does not apply.
        ({"calibration_id": "other"}, 0.6, None),
    ],
)
def test_record_input_gives_the_sound_delay_of_the_session_calibration(
    results, made, change, distance_m, delay_us
):
    """Issue #335: the sound delay is ``distance_m`` / 343 m/s, only with a session calibration
    that applies (the rule of ``analyse_record``)."""
    path, inp, _, _ = results[0]
    session_cal = replace(inp.session_calibration, distance_m=distance_m, **change)
    provider = _FixedProvider(RecordCalibration(inp.camera_calibration, session_cal))
    got = record_input(read_session(made[0]), path, inp.record, provider)
    assert got.session_calibration is session_cal
    if delay_us is None:
        assert got.sound_delay_us is None
    else:
        assert got.sound_delay_us == pytest.approx(delay_us, abs=0.01)


def test_a_session_calibration_of_another_camera_calibration_gives_one_warning(
    results, made, caplog
):
    """``record_input`` and ``analyse_record`` both examine if the session calibration applies:
    only ``analyse_record`` gives the warning."""
    path, inp, _, _ = results[0]
    other = replace(inp.session_calibration, calibration_id="other")
    provider = _FixedProvider(RecordCalibration(inp.camera_calibration, other))
    caplog.set_level("WARNING", logger="flopshot")
    got = record_input(read_session(made[0]), path, inp.record, provider)
    analyse_record(got)
    texts = [r.getMessage() for r in caplog.records if "it does not apply" in r.getMessage()]
    assert len(texts) == 1


def test_record_input_gives_no_sound_delay_without_a_session_calibration(results, made):
    path, inp, _, _ = results[0]
    session = read_session(made[0])
    camera_only = _FixedProvider(RecordCalibration(inp.camera_calibration, None))
    assert record_input(session, path, inp.record, camera_only).sound_delay_us is None
    assert record_input(session, path, inp.record).sound_delay_us is None


def test_the_sound_delay_of_record_input_gives_the_launch_time_check(results, made, monkeypatch):
    """Issue #335, the setting ``mic_hint``: with a microphone at the distance of the session
    calibration, the impact time reaches the associate step, and the launch time of the fit agrees
    with it. Without a session calibration, no step gets an impact time."""
    path, inp, _, truth = results[0]
    session = read_session(made[0])
    impact = truth["times"]["launch_us"] - AnalysisSettings().contact_half_us
    mic_us = impact + inp.session_calibration.distance_m / SPEED_OF_SOUND_M_S * 1e6
    record = replace(
        inp.record, controller_record={**inp.record.controller_record, "mic_us": mic_us}
    )
    seen = []
    real = pipeline.associate

    def spy(*args, **kwargs):
        seen.append(kwargs["impact_us"])
        return real(*args, **kwargs)

    monkeypatch.setattr(pipeline, "associate", spy)
    cal = RecordCalibration(inp.camera_calibration, inp.session_calibration)
    hint = AnalysisSettings(mic_hint=True)
    res = analyse_record(record_input(session, path, record, _FixedProvider(cal), settings=hint))
    assert seen == [pytest.approx(impact, abs=0.01)]
    c = res.fit.checks
    assert abs(c.mic_launch_difference_us) < 100.0 and c.mic_contradiction is False
    assert "hint-conflict" not in res.association.reasons
    failed = replace(cal, session_calibration=replace(inp.session_calibration, status="fail"))
    provider = _FixedProvider(failed)
    res = analyse_record(record_input(session, path, record, provider, settings=hint))
    assert seen[1:] == [None]
    assert res.fit is None or res.fit.checks.mic_launch_z is None


def _steps(res: AnalysisResult) -> str:
    """The result without the microphone time that the club step reports."""
    club = replace(res.club, mic_impact_us=None, mic_difference_us=None)
    return repr(replace(res, club=club))


@pytest.mark.parametrize("late_us", [0.0, 1750.0])
def test_by_default_the_microphone_only_gives_the_reported_difference(results, late_us):
    """Issue #335: the setting ``mic_hint`` is off by default. Each step gives the result of no
    sound delay, also with a wrong microphone time. Only the club step reports the difference,
    with the delay of the session calibration. With the setting, the wrong time changes the
    result."""
    _, inp, _, _ = results[0]
    rec = dict(inp.record.controller_record)
    rec["mic_us"] += late_us
    inp = replace(inp, record=replace(inp.record, controller_record=rec))
    assert inp.settings.mic_hint is False
    nothing = analyse_record(replace(inp, sound_delay_us=None))
    off = analyse_record(inp)
    assert _steps(off) == _steps(nothing)
    assert off.fit.checks.mic_launch_z is None and off.fit.checks.mic_contradiction is None
    assert nothing.club.mic_impact_us is None and nothing.club.mic_difference_us is None
    delay_us = inp.session_calibration.distance_m / SPEED_OF_SOUND_M_S * 1e6
    assert off.club.mic_impact_us == pytest.approx(rec["mic_us"] - delay_us)
    assert off.club.mic_difference_us == pytest.approx(off.club.impact_us - off.club.mic_impact_us)
    on = analyse_record(replace(inp, settings=AnalysisSettings(mic_hint=True)))
    assert on.fit.checks.mic_launch_z is not None or on.association.reasons
    assert _steps(on) != _steps(nothing)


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


@pytest.mark.parametrize("make", [record_input, benchmark_input])
def test_record_input_uses_only_a_zone_of_the_rotation_of_the_record(results, made, make):
    """Issue #556: the rotation of a camera can change in a session."""
    path, inp, _, _ = results[0]
    session = read_session(made[0])
    zone = {"cx": 640.0, "cy": 520.0, "r": 60.0}
    tee = {"zones": {"a": zone, "b": zone}, "rotations": {"a": 0, "b": 0}}
    session.info.extra["settings"] = {"tee_watch": tee}
    turned = {"a": {"rotation": 180}, "b": {"rotation": 0}}
    record = replace(inp.record, camera_settings=turned)
    assert set(make(session, path, record).tee_zones) == {"b"}
    record = replace(inp.record, camera_settings={**turned, "a": {"rotation": 0}})
    assert set(make(session, path, record).tee_zones) == {"a", "b"}


def test_parallel_classic_detection_matches_sequential(results, monkeypatch):
    """Parallel ClassicDetector frame detection matches sequential execution identically."""
    import flopshot.analysis.pipeline as pipeline_mod

    _, inp, par, _ = results[0]
    monkeypatch.setattr(pipeline_mod, "_DETECT_WORKERS_MAX", 1)
    seq = analyse_record(inp)
    assert par.detections == seq.detections
    assert par.cameras_used == seq.cameras_used
    assert par.camera_text == seq.camera_text
    assert par.quality.flags == seq.quality.flags
    assert par.quality.examined == seq.quality.examined
    assert par.quality.values == seq.quality.values
    assert par.quality.result == seq.quality.result
    assert par.quality.causes == seq.quality.causes
    assert par.quality.launch_status == seq.quality.launch_status


def test_non_classic_and_subclassed_detectors_run_sequentially(results):
    """Custom detectors and ClassicDetector subclasses run sequentially in frame order."""
    import threading

    _, inp, _, _ = results[0]
    main_tid = threading.get_ident()

    class RecordingSubDetector(ClassicDetector):
        def __init__(self) -> None:
            super().__init__()
            self.calls: list[tuple[str, int, int]] = []

        def detect(self, image, context):
            self.calls.append((context.camera, context.frame, threading.get_ident()))
            return super().detect(image, context)

    sub = RecordingSubDetector()
    analyse_record(inp, sub)
    assert [(c, f) for c, f, _ in sub.calls] == [("a", 0), ("b", 0)]
    assert all(tid == main_tid for _, _, tid in sub.calls)
