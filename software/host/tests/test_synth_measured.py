"""The measured unit of the owner in the synthetic tools (issue #219, part).

``flopshot.synth.measured`` keeps the lens of each camera and the position of camera B of the
stereo calibration with the 850 nm filters (values: issue #219; the comparison with room
light: issue #75).
``flopshot-synth session --unit measured`` makes a
session with these cameras; the default (``nominal``) does not change.
"""

from __future__ import annotations

import dataclasses
import json
import math
from pathlib import Path

import numpy as np
import pytest

from flopshot.analysis import geometry as ageo
from flopshot.analysis.pipeline import analyse_record, record_input
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth import cli as synth_cli
from flopshot.synth.calibration import SyntheticCalibrationProvider, synthetic_camera_calibration
from flopshot.synth.camera import (
    CameraModel,
    SensorModel,
    scaled_image_size,
    scaled_lens,
    stereo_rig,
)
from flopshot.synth.geometry import place_unit
from flopshot.synth.measured import (
    _R_UNIT_CAM_B_SOURCE,
    MEASURED_CAMERA_A,
    MEASURED_CAMERA_B,
    MEASURED_SOURCE,
    MEASURED_T_UNIT_CAM_B,
    measured_R_unit_cam_b,
    measured_rig,
    measured_unit,
)
from flopshot.synth.projection import project_ball
from flopshot.synth.session import default_notes, write_session
from flopshot.synth.sets.profiles import PROFILES, unit
from flopshot.synth.study.arrangement import (
    TEE_MARGIN_M,
    Arrangement,
    common_view_x,
    place,
    place_rig,
    rig_frame,
)
from flopshot.synth.truth import read_truth, rig_from_json

# ---------------------------------------------------------------- the values


def test_the_values_are_those_of_the_source() -> None:
    assert "#219" in MEASURED_SOURCE and "#75" in MEASURED_SOURCE
    assert "with the 850 nm filters" in MEASURED_SOURCE
    rig = measured_rig()
    assert rig.camera_a == MEASURED_CAMERA_A and rig.camera_b == MEASURED_CAMERA_B
    assert rig.camera_a.fx_px == 1372.5259021618 and rig.camera_b.cy_px == 372.8758611216
    assert rig.camera_a.dist[0] == -0.3749806576 and rig.camera_b.dist[1] == 0.184078905
    assert rig.camera_a.dist[3] == -0.0010023531 and rig.camera_b.dist[2] == 0.0005236885
    assert (rig.camera_a.width_px, rig.camera_a.height_px) == (1280, 800)
    assert tuple(rig.t_unit_cam_b) == MEASURED_T_UNIT_CAM_B
    assert np.linalg.norm(rig.t_unit_cam_b) == pytest.approx(0.24543, abs=5e-6)


def test_the_rotation_is_exact_and_near_the_source() -> None:
    r = measured_R_unit_cam_b()
    assert np.abs(r.T @ r - np.eye(3)).max() < 1e-14
    assert np.linalg.det(r) == pytest.approx(1.0, abs=1e-14)
    # The source has 10 digits: the exact rotation differs by less than 1e-9 (rounding only).
    assert np.abs(r - np.array(_R_UNIT_CAM_B_SOURCE)).max() < 1e-9
    assert measured_R_unit_cam_b() is not measured_R_unit_cam_b()  # a new array each time


def test_the_convention_is_that_of_the_study_rig() -> None:
    """The design of the profile study: t = (0.2447, 0, 0.0510) m, each camera turned 11.8
    degrees toward the other (23.54 degrees between the axes). The measured rig must be near it
    with the same signs: t differs by 4.4 mm or less, the angle between the axes is 22.40
    degrees (1.14 degrees less)."""
    study, _ = unit(PROFILES["study"], 0.6)
    meas = measured_rig()
    assert np.abs(meas.t_unit_cam_b - study.t_unit_cam_b).max() < 0.005
    angle = math.degrees(math.acos(meas.R_unit_cam_b[2, 2]))
    assert angle == pytest.approx(22.40, abs=0.005)
    assert angle == pytest.approx(math.degrees(math.acos(study.R_unit_cam_b[2, 2])), abs=1.5)
    assert np.all(np.sign(meas.R_unit_cam_b[[0, 2], [2, 0]]) == [-1, 1])
    # The toe of each camera: the angle of the optical axis from the normal of the baseline.
    x = rig_frame(meas)[0]
    toe_a = math.degrees(math.asin(float(x @ [0.0, 0.0, 1.0])))
    toe_b = math.degrees(math.asin(-float(x @ meas.R_unit_cam_b[:, 2])))
    assert toe_a == pytest.approx(11.66, abs=0.005) and toe_b == pytest.approx(10.73, abs=0.005)


# ---------------------------------------------------------------- the lens


@pytest.mark.parametrize("scale", [1.0, 0.5, 0.25])
@pytest.mark.parametrize("cam", ["a", "b"])
def test_project_and_undistort_agree_over_the_whole_image(cam: str, scale: float) -> None:
    m = measured_rig(scale).model(cam)
    # A 1 px grid from edge to edge (-0.5 to size - 0.5: the corners are in it), and the four
    # edges of the image at 0.25 px (the largest distortion is on the border).
    ys, xs = np.mgrid[-0.5 : m.height_px : 1.0, -0.5 : m.width_px : 1.0]
    ex = np.arange(-0.5, m.width_px - 0.5 + 1e-9, 0.25)
    ey = np.arange(-0.5, m.height_px - 0.5 + 1e-9, 0.25)
    top, bottom = np.full_like(ex, -0.5), np.full_like(ex, m.height_px - 0.5)
    left, right = np.full_like(ey, -0.5), np.full_like(ey, m.width_px - 0.5)
    xs = np.concatenate([xs.ravel(), ex, ex, left, right])
    ys = np.concatenate([ys.ravel(), top, bottom, ey, ey])
    rays = m.rays_cam(xs, ys)
    back = m.project_cam(rays)
    assert np.hypot(back[:, 0] - xs, back[:, 1] - ys).max() < 1e-9
    # The lens of the analysis (from the synthetic calibration) gives the same rays.
    lens = synthetic_camera_calibration(measured_rig(scale)).cameras[cam]
    rx, ry, rz = ageo.rays_cam(lens, xs, ys)
    assert np.abs(np.stack([rx, ry, rz], axis=1) - rays).max() < 1e-12
    px = ageo.to_pixels(lens, rx / rz, ry / rz)
    assert np.hypot(px[:, 0] - xs, px[:, 1] - ys).max() < 1e-9


@pytest.mark.parametrize("model", [MEASURED_CAMERA_A, MEASURED_CAMERA_B])
def test_the_radial_function_is_monotonic_far_outside_the_image(model: CameraModel) -> None:
    """In the image the undistorted radius is 0.71 or less; the distortion must not fold
    points back into the image up to a radius of 3 (72 degrees from the axis). With k3 = 0 the
    radial function increases for each radius if 9 k1^2 - 20 k2 < 0."""
    k1, k2, _p1, _p2, k3 = model.dist
    assert k3 == 0.0 and 9.0 * k1 * k1 - 20.0 * k2 < -2.0
    r = np.linspace(0.0, 3.0, 30001)
    xd, yd = model.distort(r, np.zeros_like(r))
    assert np.all(np.diff(xd) > 0)
    xd, yd = model.distort(np.zeros_like(r), r)
    assert np.all(np.diff(yd) > 0)
    corners = np.array([[-0.5, -0.5], [1279.5, -0.5], [-0.5, 799.5], [1279.5, 799.5]])
    rays = model.rays_cam(corners[:, 0], corners[:, 1])
    assert np.hypot(rays[:, 0] / rays[:, 2], rays[:, 1] / rays[:, 2]).max() < 0.71


@pytest.mark.parametrize("scale", [0.5, 0.25, 0.3])
def test_the_scaled_lens_has_the_same_view(scale: float) -> None:
    full, small = measured_rig(1.0), measured_rig(scale)
    w, h = scaled_image_size(scale)
    rng = np.random.default_rng(1)
    p = np.column_stack(
        [rng.uniform(-0.3, 0.3, 50), rng.uniform(-0.2, 0.2, 50), rng.uniform(0.4, 0.8, 50)]
    )
    for cam in ("a", "b"):
        assert small.model(cam).dist == full.model(cam).dist
        assert (small.model(cam).width_px, small.model(cam).height_px) == (w, h)
        big = full.model(cam).project_cam(p)
        sm = small.model(cam).project_cam(p)
        np.testing.assert_allclose(sm[:, 0], (big[:, 0] + 0.5) * w / 1280 - 0.5, atol=1e-9)
        np.testing.assert_allclose(sm[:, 1], (big[:, 1] + 0.5) * h / 800 - 0.5, atol=1e-9)
    # The scale of the nominal lens: the centre of ``scaled_camera``.
    nominal = scaled_lens(CameraModel(), w, h)
    assert (nominal.cx_px, nominal.cy_px) == pytest.approx(((w - 1) / 2, (h - 1) / 2))
    assert scaled_lens(MEASURED_CAMERA_A, 1280, 800) is MEASURED_CAMERA_A


# ---------------------------------------------------------------- the placement


@pytest.mark.parametrize("distance", [0.5, 0.6, 0.7])
def test_place_rig_gives_the_placement_of_the_study_for_its_rig(distance: float) -> None:
    p = place(Arrangement(0.25, "toed"), distance)
    g = place_rig(p.rig, distance)
    assert np.abs(g.R_unit_fixture - p.geometry.R_unit_fixture).max() < 1e-12
    assert np.abs(g.t_unit_fixture - p.geometry.t_unit_fixture).max() < 1e-12


@pytest.mark.parametrize("scale", [0.5, 0.25])
def test_place_rig_refuses_a_rig_without_the_full_image_size(scale: float) -> None:
    """``common_view_x`` compares with 1280 x 800: a smaller image would give a wrong view."""
    with pytest.raises(ValueError, match="full image size"):
        place_rig(measured_rig(scale), 0.6)
    # Only camera B small: also refused.
    w, h = scaled_image_size(scale)
    full = measured_rig()
    mixed = dataclasses.replace(
        full,
        camera_b=scaled_lens(full.camera_b, w, h),
        sensor_b=SensorModel(width_px=w, height_px=h),
    )
    with pytest.raises(ValueError, match="full image size"):
        place_rig(mixed, 0.6)
    place_rig(full, 0.6)  # the full-size rig is accepted


@pytest.mark.parametrize("distance", [0.5, 0.6, 0.7])
def test_the_measured_unit_is_placed_as_the_study(distance: float) -> None:
    rig, g = measured_unit(distance)
    assert g.distance_m == pytest.approx(distance, abs=1e-12)
    lo, _hi = common_view_x(rig, g)
    assert lo == pytest.approx(-TEE_MARGIN_M, abs=1e-3)
    # The baseline is level and along the target line; the mean optical axis is level.
    x_rig, _y, z_rig = rig_frame(rig)
    np.testing.assert_allclose(g.dir_to_fixture(x_rig), [1.0, 0.0, 0.0], atol=1e-12)
    np.testing.assert_allclose(g.dir_to_fixture(z_rig), [0.0, 1.0, 0.0], atol=1e-12)
    a_f = g.unit_origin_fixture()
    b_f = g.unit_to_fixture(rig.t_unit_cam_b)
    assert a_f[2] == pytest.approx(0.10) and b_f[2] == pytest.approx(0.10)
    assert a_f[1] < 0 and b_f[0] > a_f[0]
    # The ball at rest is in the two images.
    p0 = g.fixture_to_unit(np.array([0.0, 0.0, 0.030]))
    for cam in ("a", "b"):
        assert project_ball(rig, cam, p0).visible
    small, g_small = measured_unit(distance, scale=0.25)
    assert small.camera_a.width_px == 320
    assert np.array_equal(g_small.R_unit_fixture, g.R_unit_fixture)


# ---------------------------------------------------------------- the command


def test_the_nominal_unit_is_the_rig_of_before() -> None:
    """``--unit nominal`` (the default) gives the rig and the placement of the command before
    the option: ``stereo_rig(baseline, scaled_camera(scale))`` and ``place_unit``."""
    for scale, baseline in ((1.0, None), (0.25, 0.12)):
        rig, g = synth_cli.session_unit("nominal", 0.55, scale=scale, baseline_m=baseline)
        old = stereo_rig(baseline or 0.10, camera=synth_cli.scaled_camera(scale))
        old_g = place_unit(0.55, height_m=0.10)
        assert rig.camera_a == old.camera_a and rig.camera_b == old.camera_b
        assert np.array_equal(rig.R_unit_cam_b, old.R_unit_cam_b)
        assert np.array_equal(rig.t_unit_cam_b, old.t_unit_cam_b)
        assert np.array_equal(g.R_unit_fixture, old_g.R_unit_fixture)
        assert np.array_equal(g.t_unit_fixture, old_g.t_unit_fixture)
    study, gs = synth_cli.session_unit("study", 0.6, scale=0.25)
    ref, gr = unit(PROFILES["study"], 0.6, 0.25)
    assert study.camera_a == ref.camera_a and np.array_equal(gs.t_unit_fixture, gr.t_unit_fixture)
    with pytest.raises(ValueError, match="own baseline"):
        synth_cli.session_unit("measured", 0.6, baseline_m=0.2)
    with pytest.raises(ValueError, match="unit must be"):
        synth_cli.session_unit("other", 0.6)


def test_the_notes_tell_the_unit() -> None:
    """``nominal`` keeps the default notes (no ``notes`` in the spec); ``study`` and
    ``measured`` put the name of the unit in ``setup`` and ``text``, ``measured`` also the
    source of its values."""
    args = {"seed": 5, "shots": 1, "scale": 0.25, "distance_m": 0.55}
    assert synth_cli.full_swing_session(**args).notes is None
    assert synth_cli.full_swing_session(**args, unit="nominal").notes is None
    base = default_notes(0.55, 5)
    for name in ("study", "measured"):
        notes = synth_cli.full_swing_session(**args, unit=name).notes
        assert notes is not None
        assert notes.setup == f"{base.setup}, camera unit {name}"
        assert notes.text.startswith(f"{base.text}. Camera unit {name} (")
        assert (MEASURED_SOURCE in notes.text) == (name == "measured")
        assert notes.ball == base.ball
    with pytest.raises(ValueError, match="unit must be"):
        synth_cli.unit_notes("other", 0.6, 1)


def _files(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p.name != "session.lock"
    }


def test_the_option_nominal_gives_the_same_bytes_as_no_option(tmp_path: Path) -> None:
    args = ["--seed", "3", "--shots", "1", "--scale", "0.25", "--clubs", "7i"]
    assert synth_cli.main(["session", str(tmp_path / "x"), *args]) == 0
    assert synth_cli.main(["session", str(tmp_path / "y"), *args, "--unit", "nominal"]) == 0
    (x,) = list((tmp_path / "x").iterdir())
    (y,) = list((tmp_path / "y").iterdir())
    assert _files(x) == _files(y)


def test_the_command_writes_a_measured_session(tmp_path: Path) -> None:
    root = tmp_path / "data"
    args = ["--seed", "3", "--shots", "2", "--scale", "0.25", "--no-noise"]
    assert synth_cli.main(["session", str(root), *args, "--unit", "measured"]) == 0
    assert synth_cli.main(["session", str(tmp_path / "n"), *args, "--name", "n"]) == 0
    (folder,) = list(root.iterdir())
    data = read_session(folder)
    truth = read_truth(data.records[0].path)
    rig = rig_from_json(truth["rig"])
    expected = measured_rig(0.25)
    assert rig.camera_a == expected.camera_a and rig.camera_b == expected.camera_b
    assert np.array_equal(rig.R_unit_cam_b, expected.R_unit_cam_b)
    assert truth["geometry"]["distance_m"] == pytest.approx(0.6)
    # The same seed gives the same shots for each unit.
    (other,) = list((tmp_path / "n").iterdir())
    n_truth = read_truth(read_session(other).records[0].path)
    assert truth["shot"] == n_truth["shot"]
    # The synthetic calibration gives the measured lens with its distortion to the analysis.
    cal = SyntheticCalibrationProvider().calibration(
        data, data.records[0].path, read_shot(data.records[0].path)
    )
    assert cal.camera_calibration.cameras["b"].dist == MEASURED_CAMERA_B.dist
    doc = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    assert doc["synthetic"]
    # The notes tell the unit and the source of the values; the nominal notes do not change.
    notes = doc["notes"]
    assert notes["setup"] == "Unit 0.600 m from the reference point, camera unit measured"
    assert "Camera unit measured" in notes["text"] and MEASURED_SOURCE in notes["text"]
    assert notes["text"].startswith("SYNTHETIC SESSION: ") and "seed 3" in notes["text"]
    n_notes = json.loads((other / "session.json").read_text(encoding="utf-8"))["notes"]
    assert n_notes["setup"] == "Unit 0.600 m from the reference point"
    assert n_notes["text"] == default_notes(0.6, 3).text
    assert synth_cli.main(["session", str(root), "--unit", "measured", "--baseline", "0.2"]) == 2


# ---------------------------------------------------------------- end to end


@pytest.fixture(scope="module")
def measured_session(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Two full-size shots of the measured unit at 0.6 m, 8 flashes (2 before, 6 after)."""
    root = tmp_path_factory.mktemp("measured-e2e")
    spec = synth_cli.full_swing_session(
        seed=219,
        shots=2,
        clubs=("DR", "7i"),
        flashes_before=2,
        flashes_after=6,
        unit="measured",
    )
    return write_session(spec, root).folder


def test_the_analysis_with_the_synthetic_calibration_gives_the_truth(
    measured_session: Path,
) -> None:
    """The analysis of the measured unit (real distortion) with the exact calibration. The
    limits are the targets of the benchmark (1 %, 0.5 degrees)."""
    session = read_session(measured_session)
    provider = SyntheticCalibrationProvider()
    for ref in session.records:
        truth = read_truth(ref.path)["shot"]
        res = analyse_record(
            record_input(session, ref.path, read_shot(ref.path, load_images=True), provider)
        )
        assert res.cameras_used == ("a", "b"), ref.number
        v = res.quality.values
        assert abs(v["ball_speed_mps"].value / truth["ball_speed_mps"] - 1.0) < 0.01
        assert abs(v["vla_deg"].value - truth["vla_deg"]) < 0.5
        assert abs(v["hla_deg"].value - truth["hla_deg"]) < 0.5


def test_the_analysis_without_calibration_runs_on_the_measured_unit(
    measured_session: Path,
) -> None:
    """Without a calibration the analysis uses the default lens and one camera: no HLA."""
    session = read_session(measured_session)
    for ref in session.records:
        res = analyse_record(
            record_input(session, ref.path, read_shot(ref.path, load_images=True), None)
        )
        assert res.calibration_id is None
        assert res.quality.values["hla_deg"].status == "none"
        assert res.quality.values["vla_deg"].status in ("estimated", "none")
