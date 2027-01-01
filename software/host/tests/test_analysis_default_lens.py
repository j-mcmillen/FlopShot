"""The default lens of the analysis without a camera calibration (vision-design.md section 11.4,
issue #230): the measured lens of the unit of the owner, for each camera, scaled to the image.

The images of these tests come from the MEASURED unit (``flopshot.synth.measured``: the real
lenses with their distortion). The analysis gets no camera calibration. A test compares with
``truth.json``; the analysis does not read it.
"""

from __future__ import annotations

import ast
import dataclasses
import shutil
from pathlib import Path

import numpy as np
import pytest

from flopshot.analysis import cli as analyse_cli
from flopshot.analysis import default_lens
from flopshot.analysis import geometry as ageo
from flopshot.analysis import pipeline as pipeline_module
from flopshot.analysis.calibration import (
    CameraCalibration,
    CameraModel,
    RecordCalibration,
    ball_radius_range_px,
)
from flopshot.analysis.default_lens import DEFAULT_LENS, default_camera_model
from flopshot.analysis.detect.classic import ClassicDetector
from flopshot.analysis.detect.interface import DetectContext
from flopshot.analysis.lenses import Lenses, camera_lenses
from flopshot.analysis.pipeline import analyse_record, record_input
from flopshot.analysis.types import FrameDetections
from flopshot.storage import names
from flopshot.storage.lock import LOCK_FILE
from flopshot.storage.reader import read_session, read_shot
from flopshot.storage.results import analysis_files, read_analysis_file, version_key
from flopshot.synth import cli as synth_cli
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.camera import scaled_lens
from flopshot.synth.measured import MEASURED_CAMERA_A, MEASURED_CAMERA_B
from flopshot.synth.session import write_session
from flopshot.synth.truth import read_truth

_FIELDS = ("fx_px", "fy_px", "cx_px", "cy_px", "dist", "width_px", "height_px")
_MEASURED = {"a": MEASURED_CAMERA_A, "b": MEASURED_CAMERA_B}

#: The limit of the ball speed error without a camera calibration on images of the measured
#: lens. Measured: -0.07 % to -0.05 % (1280 x 800) and -0.06 % to -0.04 % (640 x 400). With
#: the nominal lens (before issue #230) the error was +11.8 % and +18.1 %, and 2 of the 4
#: full-size shots had no value. The review of pull request #267 measured 28 shots of the
#: measured unit: -0.08 % to -0.03 %, one shot with a club head +0.195 %.
_SPEED_LIMIT = 0.002


def _same(model: CameraModel, other: object) -> bool:
    return all(getattr(model, f) == getattr(other, f) for f in _FIELDS)


# ---------------------------------------------------------------- the values


@pytest.mark.parametrize("cam", ["a", "b"])
def test_the_values_are_those_of_the_measured_unit_of_the_synthetic_images(cam: str) -> None:
    """The analysis does not import the synthetic generator, thus there are two copies of the
    measured lens values. They must be equal."""
    assert _same(DEFAULT_LENS[cam], _MEASURED[cam])
    assert default_camera_model(cam, 1280, 800) is DEFAULT_LENS[cam]
    assert ageo.has_distortion(DEFAULT_LENS[cam])
    assert DEFAULT_LENS["a"] != DEFAULT_LENS["b"]


@pytest.mark.parametrize("size", [(640, 400), (320, 200), (1024, 800), (333, 517)])
@pytest.mark.parametrize("cam", ["a", "b"])
def test_an_image_of_another_size_gets_the_same_view(cam: str, size: tuple[int, int]) -> None:
    """The rule of ``flopshot.synth.camera.scaled_lens``."""
    model = default_camera_model(cam, *size)
    assert _same(model, scaled_lens(_MEASURED[cam], *size))
    assert (model.width_px, model.height_px) == size and model.dist == DEFAULT_LENS[cam].dist
    # The same view: the ray of the outer corner of the image does not change.
    full = DEFAULT_LENS[cam]
    for u, v in ((0.0, 0.0), (1.0, 1.0), (0.3, 0.8)):
        ray = ageo.rays_cam(model, np.array([u * size[0] - 0.5]), np.array([v * size[1] - 0.5]))
        ref = ageo.rays_cam(full, np.array([u * 1280 - 0.5]), np.array([v * 800 - 0.5]))
        assert np.max(np.abs(np.array(ray) - np.array(ref))) < 1e-12


def test_the_module_does_not_import_the_synthetic_generator() -> None:
    tree = ast.parse(Path(default_lens.__file__).read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.append(node.module or "")
        elif isinstance(node, ast.Import):
            names.extend(a.name for a in node.names)
    assert names and not any(n.startswith("flopshot.synth") for n in names)


# ---------------------------------------------------------------- which lens a step uses


def _calibration(width_px: int, height_px: int) -> CameraCalibration:
    """A camera calibration with lens values that are clearly not the default lens."""
    lens = CameraModel(
        fx_px=1000.0,
        fy_px=1001.0,
        cx_px=width_px / 2.0,
        cy_px=height_px / 2.0,
        dist=(-0.1, 0.0, 0.0, 0.0, 0.0),
        width_px=width_px,
        height_px=height_px,
    )
    return CameraCalibration(
        "test-calibration",
        {"a": lens, "b": dataclasses.replace(lens, fx_px=1002.0)},
        R_unit_cam_b=np.eye(3),
        t_unit_cam_b=np.array([0.2, 0.0, 0.0]),
    )


def test_a_camera_calibration_wins_over_the_default_lens() -> None:
    cal = _calibration(1280, 800)
    sizes = {"a": (1280, 800), "b": (1280, 800)}
    found = Lenses(cal, None, sizes)
    models = found.models
    assert not found.nominal and models["a"] is cal.cameras["a"] and models["b"] is cal.cameras["b"]
    lenses = camera_lenses(cal, None, sizes)
    assert lenses["a"][0] is cal.cameras["a"] and lenses["b"][0] is cal.cameras["b"]


def test_without_a_calibration_each_camera_gets_its_default_lens() -> None:
    sizes = {"a": (1280, 800), "b": (640, 400)}
    found = Lenses(None, None, sizes)
    models = found.models
    assert found.nominal
    assert models["a"] is DEFAULT_LENS["a"]
    assert _same(models["b"], scaled_lens(MEASURED_CAMERA_B, 640, 400))
    # The default lens of camera A; camera B has no pose (one camera).
    lenses = camera_lenses(None, None, sizes)
    assert set(lenses) == {"a"} and lenses["a"][0] is DEFAULT_LENS["a"]


def test_a_calibration_of_another_image_size_gives_the_scaled_default_lens() -> None:
    """Section 11.4: the calibration of 1280 x 800 does not apply to frames of 640 x 400."""
    cal = _calibration(1280, 800)
    sizes = {"a": (640, 400), "b": (640, 400)}
    found = Lenses(cal, None, sizes)
    models = found.models
    assert found.nominal
    for cam in ("a", "b"):
        assert _same(models[cam], scaled_lens(_MEASURED[cam], 640, 400))
    lenses = camera_lenses(cal, None, sizes)
    assert set(lenses) == {"a"}
    assert _same(lenses["a"][0], scaled_lens(MEASURED_CAMERA_A, 640, 400))


# ---------------------------------------------------------------- end to end


def _session(root: Path, *, distance_m: float, shots: int, scale: float) -> Path:
    """Shots of the measured unit with 8 flashes (2 before the launch, 6 after)."""
    spec = synth_cli.full_swing_session(
        seed=219,
        shots=shots,
        distance_m=distance_m,
        flashes_before=2,
        flashes_after=6,
        scale=scale,
        unit="measured",
    )
    return write_session(spec, root).folder


@pytest.fixture(scope="module")
def full_size_session(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The 4 shots of the table of issue #230: 1280 x 800, 0.5 m."""
    return _session(tmp_path_factory.mktemp("default-lens-full"), distance_m=0.5, shots=4, scale=1)


@pytest.fixture(scope="module")
def half_size_session(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """3 shots at 640 x 400, 0.6 m."""
    return _session(
        tmp_path_factory.mktemp("default-lens-half"), distance_m=0.6, shots=3, scale=0.5
    )


class _FixedCalibration:
    """A provider that gives one camera calibration and no session calibration."""

    def __init__(self, calibration: CameraCalibration) -> None:
        self._calibration = calibration

    def calibration(self, session: object, record_dir: Path, record: object) -> RecordCalibration:
        return RecordCalibration(camera_calibration=self._calibration)


def _analyse(folder: Path, provider: object = None) -> list[tuple[dict, object]]:
    session = read_session(folder)
    out = []
    for ref in session.records:
        record = read_shot(ref.path, load_images=True)
        res = analyse_record(record_input(session, ref.path, record, provider))
        out.append((read_truth(ref.path)["shot"], res))
    return out


def _check_no_ball_values(res) -> None:
    """Issue #627: the flight fit needs the pose of the two cameras. Without a camera calibration
    that applies, there are no ball values, and the result tells why."""
    assert res.calibration_id is None and res.positions.nominal_lens
    assert (res.fit.status, res.fit.reason) == ("none", "no_calibration")
    assert res.cameras_used == () and res.positions.moving == ()
    for key in ("ball_speed_mps", "vla_deg", "hla_deg"):
        value = res.quality.values[key]
        assert value.status == "none" and value.value is None, key
    flags = {f.name for f in res.quality.flags}
    assert "no_camera_calibration" in flags and "ball_not_found" not in flags
    assert "not calibrated" in res.camera_text["a"]


@pytest.mark.parametrize("size", ["full_size_session", "half_size_session"])
def test_no_ball_values_without_a_calibration(size: str, request: pytest.FixtureRequest) -> None:
    results = _analyse(request.getfixturevalue(size))
    assert len(results) >= 3
    for _truth, res in results:
        _check_no_ball_values(res)


def test_a_calibration_of_another_size_gives_the_result_of_no_calibration(
    half_size_session: Path,
) -> None:
    """Frames of 640 x 400 with a camera calibration of 1280 x 800: the calibration does not
    apply."""
    for _truth, res in _analyse(half_size_session, _FixedCalibration(_calibration(1280, 800))):
        _check_no_ball_values(res)


def test_a_given_calibration_wins_over_the_default_lens_in_the_analysis(
    full_size_session: Path,
) -> None:
    """With the camera calibration of the session (and no session calibration) the analysis
    uses the calibration: two cameras, the calibration id, no flag ``no_camera_calibration``.
    A WRONG calibration (the distance of the cameras is 4 % too large) is used too: the ball speed
    is then wrong by approximately this part."""
    provider = SyntheticCalibrationProvider(with_session_calibration=False)
    good = _analyse(full_size_session, provider)
    for truth, res in good:
        assert res.calibration_id is not None and res.cameras_used == ("a", "b")
        assert not res.positions.nominal_lens
        assert "no_camera_calibration" not in {f.name for f in res.quality.flags}
        speed = res.quality.values["ball_speed_mps"]
        assert abs(speed.value / truth["ball_speed_mps"] - 1.0) < _SPEED_LIMIT
    session = read_session(full_size_session)
    first = session.records[0]
    given = provider.calibration(session, first.path, read_shot(first.path)).camera_calibration
    assert given is not None
    wrong = dataclasses.replace(
        given, calibration_id="wrong-pose", t_unit_cam_b=1.04 * given.t_unit_cam_b
    )
    errors = []
    for truth, res in _analyse(full_size_session, _FixedCalibration(wrong)):
        assert res.calibration_id == "wrong-pose"
        assert "no_camera_calibration" not in {f.name for f in res.quality.flags}
        speed = res.quality.values["ball_speed_mps"].value
        if speed is not None:
            errors.append(speed / truth["ball_speed_mps"] - 1.0)
    print("\nball speed error, wrong pose:", ", ".join(f"{e * 100:+.3f} %" for e in errors))
    assert errors and max(abs(e) for e in errors) > 2.0 * _SPEED_LIMIT


def test_a_result_of_analysis_0_6_0_is_analysed_again_without_force(
    half_size_session: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A result of analysis 0.6.0 without a camera calibration used the nominal lens. The
    version of this change is newer, thus ``flopshot-analyse`` adds a new result without
    ``--force`` (the rule for a newer analysis, vision-design.md section 12.4)."""
    assert version_key(pipeline_module.ANALYSIS_VERSION) > version_key("0.6.0")
    folder = tmp_path / half_size_session.name
    shutil.copytree(half_size_session, folder, ignore=shutil.ignore_patterns(LOCK_FILE))
    args = [str(folder), "--calibration", "none", "--utc", "2026-12-14T10:00:00.000000Z"]
    with monkeypatch.context() as m:
        m.setattr(pipeline_module, "ANALYSIS_VERSION", "0.6.0")  # the result of the old code
        assert analyse_cli.main(args) == analyse_cli.EXIT_OK
    assert analyse_cli.main(args) == analyse_cli.EXIT_OK  # no --force
    records = sorted((folder / names.RECORDS_DIR).iterdir())
    assert len(records) == 3
    for record in records:
        assert [run for run, _p in analysis_files(record)] == [1, 2]
        assert read_analysis_file(record / "analysis.json")["analysis_version"] == "0.6.0"
        newer = read_analysis_file(record / "analysis_2.json")
        assert newer["analysis_version"] == pipeline_module.ANALYSIS_VERSION
        assert newer["calibration_id"] is None


# ---------------------------------------------------------------- what the steps get


class _Recording:
    """The first detector, which also keeps the image size and the ``DetectContext`` of each
    call."""

    def __init__(self) -> None:
        self._inner = ClassicDetector()
        self.name = self._inner.name
        self.version = self._inner.version
        self.calls: list[tuple[tuple[int, int], DetectContext]] = []

    def detect(self, image: np.ndarray, ctx: DetectContext) -> FrameDetections:
        self.calls.append(((image.shape[1], image.shape[0]), ctx))
        return self._inner.detect(image, ctx)


def test_the_detector_gets_the_default_lens_of_its_camera_and_the_scaled_radius_range(
    half_size_session: Path,
) -> None:
    """Without a camera calibration the pipeline gives the detector the default lens of THAT
    camera for the frame size, and the radius range of section 11.3 multiplied by ``fx_px`` of
    that lens over the nominal focal length (section 11.4)."""
    session = read_session(half_size_session)
    ref = session.records[0]
    detector = _Recording()
    analyse_record(record_input(session, ref.path, read_shot(ref.path, load_images=True)), detector)
    assert {ctx.camera for _size, ctx in detector.calls} == {"a", "b"}
    for (w, h), ctx in detector.calls:
        assert (w, h) == (640, 400)
        model = ctx.camera_model
        assert model is not None and _same(model, default_camera_model(ctx.camera, w, h))
        assert _same(model, scaled_lens(_MEASURED[ctx.camera], w, h))
        other = "b" if ctx.camera == "a" else "a"
        assert not _same(model, default_camera_model(other, w, h))
        lo, hi = ball_radius_range_px(None, None, ctx.camera)  # with 1333.3 px
        factor = model.fx_px / ageo.FOCAL_NOMINAL_PX
        assert ageo.FOCAL_NOMINAL_PX == 1333.3 and abs(factor - w / 1280) > 0.01
        assert ctx.ball_r_min_px == pytest.approx(lo * factor, rel=1e-12)
        assert ctx.ball_r_max_px == pytest.approx(hi * factor, rel=1e-12)


class _SessionOnly:
    """A provider that gives the session calibration of the synthetic session and, instead of
    its camera calibration, ``camera_calibration`` (``None``: no camera calibration)."""

    def __init__(self, camera_calibration: CameraCalibration | None = None) -> None:
        self._synthetic = SyntheticCalibrationProvider()
        self._camera = camera_calibration

    def calibration(self, session: object, record_dir: Path, record: object) -> RecordCalibration:
        given = self._synthetic.calibration(session, record_dir, record)
        camera = self._camera
        if camera is not None:  # the id of the synthetic one, thus the session calibration applies
            camera = dataclasses.replace(
                camera, calibration_id=given.camera_calibration.calibration_id
            )
        return dataclasses.replace(given, camera_calibration=camera)


@pytest.mark.parametrize("other_size", [False, True], ids=["no-camera-cal", "other-size"])
def test_a_session_calibration_without_a_camera_calibration_gives_no_ball_values(
    half_size_session: Path, other_size: bool
) -> None:
    """Section 11.4: also with a session calibration."""
    provider = _SessionOnly(_calibration(1280, 800) if other_size else None)
    results = _analyse(half_size_session, provider)
    assert len(results) == 3
    for _truth, res in results:
        assert res.session_calibration_id is not None
        _check_no_ball_values(res)
