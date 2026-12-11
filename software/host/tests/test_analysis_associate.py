"""Tests of the associate step (vision-design.md section 8.2, task V4-T2, issue #84) without
images: the ball observations come from the projection of known 3D positions
(``geometry.sphere_circles``). The tests with rendered images are in
``test_analysis_associate_synth.py``.
"""

from __future__ import annotations

import logging
import math
import subprocess
import sys
from dataclasses import dataclass

import numpy as np
import pytest

from flopshot.analysis.associate import associate, impact_from_microphone, record_flashes
from flopshot.analysis.calibration import CameraCalibration, CameraModel, MovementStatus
from flopshot.analysis.geometry import (
    epipolar_distance_px,
    sphere_circles,
    sphere_from_circles,
)
from flopshot.analysis.settings import SETTINGS_VERSION, AnalysisSettings
from flopshot.analysis.types import (
    BALL_RADIUS_M,
    GRAVITY_MPS2,
    AnalysisInput,
    BallObservation,
    ClubObservation,
    Flash,
    FrameDetections,
)
from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.model import (
    AppInfo,
    CameraRecord,
    ControllerInfo,
    FrameRecord,
    Labels,
    ShotRecord,
)

#: Camera B 0.10 m to the right of camera A, parallel (the default rig of the synthetic sets).
BASELINE_M = 0.10
MOVING_BRIGHTNESS = 60.0


def calibration(toe_deg: float = 0.0) -> CameraCalibration:
    """Two nominal cameras. With ``toe_deg``, each camera is turned by that angle toward the
    other camera (the cameras of the study profile)."""
    if toe_deg == 0.0:
        rot_b = np.eye(3)
    else:
        # Camera A turned to the right by toe; camera B turned to the left: the rotation of B
        # relative to A is 2 x toe about the Y axis.
        a = math.radians(-2.0 * toe_deg)
        rot_b = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    return CameraCalibration(
        "unit-test",
        {"a": CameraModel(), "b": CameraModel()},
        rot_b,
        np.array([BASELINE_M, 0.0, 0.0]),
    )


@dataclass
class Scene:
    flashes: tuple[Flash, ...]
    #: For each flash: the centre of the ball in camera frame A (m).
    centres: list[np.ndarray]
    #: For each flash: True if the ball is still at rest.
    at_rest: list[bool]
    launch_us: float

    @property
    def flashes_at_rest(self) -> int:
        return sum(self.at_rest)


def scene(
    count: int,
    period_us: int,
    launch_after: int,
    speed_mps: float,
    *,
    launch_fraction: float = 0.25,
    rest: tuple[float, float, float] = (-0.10, 0.05, 0.50),
    vla_deg: float = 12.0,
    toward_mps: float = 0.0,
) -> Scene:
    """A shot: ``count`` flashes ``period_us`` apart, the launch after flash ``launch_after``
    (``launch_fraction`` of the interval after it), the ball from ``rest`` to the right and up
    with ``speed_mps``, and the nominal gravity (camera frame A: X right, Y down, Z forward)."""
    flashes = tuple(Flash(0, k, k * period_us, k * period_us + 6.0, 12) for k in range(count))
    launch = flashes[launch_after].t_us + launch_fraction * period_us
    p0 = np.array(rest)
    a = math.radians(vla_deg)
    v = np.array([speed_mps * math.cos(a), -speed_mps * math.sin(a), toward_mps])
    centres, at_rest = [], []
    for f in flashes:
        t = (f.t_us - launch) * 1e-6
        if t <= 0.0:
            centres.append(p0)
            at_rest.append(True)
        else:
            centres.append(p0 + v * t + np.array([0.0, 0.5 * GRAVITY_MPS2 * t * t, 0.0]))
            at_rest.append(False)
    return Scene(flashes, centres, at_rest, launch)


def ball(camera: str, x: float, y: float, r: float, brightness: float, **kw) -> BallObservation:
    values = dict(
        camera=camera,
        frame=0,
        x=x,
        y=y,
        r=r,
        confidence=0.9,
        centre_sigma_px=0.2,
        r_sigma_px=0.2,
        brightness=brightness,
        saturated_fraction=0.0,
        arc_deg=360.0,
        merged=False,
    )
    values.update(kw)
    return BallObservation(**values)


def observe(
    cal: CameraCalibration, sc: Scene, camera: str, drop: tuple[int, ...] = ()
) -> list[BallObservation]:
    """The ball observations of one camera: one for the ball at rest (its brightness from the
    number of flashes at rest), one for each moving image except the flashes in ``drop``."""
    rot = np.asarray(cal.R_unit_cam_b) if camera == "b" else np.eye(3)
    t = np.asarray(cal.t_unit_cam_b) if camera == "b" else np.zeros(3)
    out = []
    if sc.flashes_at_rest:
        p = rot.T @ (sc.centres[0] - t)
        x, y, r = sphere_circles(cal.cameras[camera], p[None, :], BALL_RADIUS_M)[0]
        out.append(ball(camera, x, y, r, MOVING_BRIGHTNESS * sc.flashes_at_rest))
    for k, f in enumerate(sc.flashes):
        if sc.at_rest[k] or f.flash in drop:
            continue
        p = rot.T @ (sc.centres[k] - t)
        x, y, r = sphere_circles(cal.cameras[camera], p[None, :], BALL_RADIUS_M)[0]
        out.append(ball(camera, x, y, r, MOVING_BRIGHTNESS * (1.0 - 0.03 * k)))
    return out


def detections(camera: str, balls, clubs=(), status: str = "ok") -> FrameDetections:
    return FrameDetections(camera, 0, status, tuple(balls), tuple(clubs), 8.0, "test", "0")


def labels(result, camera: str) -> dict[tuple[float, float], int | None]:
    return {(round(i.obs.x, 3), round(i.obs.y, 3)): i.flash for i in result.moving[camera]}


def expected(cal: CameraCalibration, sc: Scene, camera: str) -> dict[tuple[float, float], int]:
    rot = np.asarray(cal.R_unit_cam_b) if camera == "b" else np.eye(3)
    t = np.asarray(cal.t_unit_cam_b) if camera == "b" else np.zeros(3)
    out = {}
    for k, f in enumerate(sc.flashes):
        if not sc.at_rest[k]:
            p = rot.T @ (sc.centres[k] - t)
            x, y, _ = sphere_circles(cal.cameras[camera], p[None, :], BALL_RADIUS_M)[0]
            out[(round(float(x), 3), round(float(y), 3))] = f.flash
    return out


# ---------------------------------------------------------------- geometry


def test_the_sphere_inversion_gives_back_the_centre_and_the_distance():
    model = CameraModel(dist=(-0.12, 0.05, 0.0005, -0.0003, 0.0))
    pts = np.array([[-0.20, 0.10, 0.45], [0.0, 0.0, 0.7], [0.25, -0.15, 0.55]])
    circles = sphere_circles(model, pts, BALL_RADIUS_M)
    d, alpha = sphere_from_circles(model, circles[:, 0], circles[:, 1], circles[:, 2])
    dist = BALL_RADIUS_M / np.sin(alpha)
    back = d * dist[:, None]
    # The local scale of the distortion is an approximation: below 1 mm at these points.
    assert np.max(np.linalg.norm(back - pts, axis=1)) < 1e-3
    # The direction is much better than the depth.
    true_dir = pts / np.linalg.norm(pts, axis=1)[:, None]
    angle = np.arccos(np.clip(np.sum(d * true_dir, axis=1), -1, 1))
    assert np.max(angle) * model.fx_px < 0.2  # px


def test_the_sphere_correction_is_needed_for_the_epipolar_check():
    # The centre of the ellipse is not the image of the centre of the sphere (section 8.2
    # step 7): far from the image centre the difference is near 1 px or more.
    cal = calibration(toe_deg=8.0)
    p_a = np.array([0.18, -0.12, 0.5])
    rot, t = np.asarray(cal.R_unit_cam_b), np.asarray(cal.t_unit_cam_b)
    p_b = rot.T @ (p_a - t)
    ca = sphere_circles(cal.cameras["a"], p_a[None], BALL_RADIUS_M)
    cb = sphere_circles(cal.cameras["b"], p_b[None], BALL_RADIUS_M)
    da, _ = sphere_from_circles(cal.cameras["a"], ca[:, 0], ca[:, 1], ca[:, 2])
    db, _ = sphere_from_circles(cal.cameras["b"], cb[:, 0], cb[:, 1], cb[:, 2])
    assert epipolar_distance_px(cal, da, db)[0, 0] < 0.01
    # A wrong pair (the next flash, 60 mm further) is far from the epipolar line.
    p_next = p_a + np.array([0.06, -0.012, 0.0])
    cn = sphere_circles(cal.cameras["b"], (rot.T @ (p_next - t))[None], BALL_RADIUS_M)
    dn, _ = sphere_from_circles(cal.cameras["b"], cn[:, 0], cn[:, 1], cn[:, 2])
    assert epipolar_distance_px(cal, da, dn)[0, 0] > 5.0


# ---------------------------------------------------------------- the association


@pytest.mark.parametrize(
    ("name", "count", "period", "launch_after", "fraction", "speed", "toe", "distance"),
    [
        ("default fast driver", 3, 1500, 0, 0.25, 70.0, 0.0, 0.5),
        # A slow ball: an early launch, else the first image touches the ball at rest. (With
        # the launch at the time of the first flash, the ball at rest and the two images have
        # equal spaces: then the ball at rest fits as the image of flash 0.)
        ("default slow wedge", 3, 1500, 0, 0.15, 35.0, 0.0, 0.7),
        ("study fast driver", 7, 2000, 1, 0.25, 70.0, 8.0, 0.7),
        ("study slow wedge", 7, 2000, 1, 0.25, 30.0, 8.0, 0.5),
    ],
)
def test_the_flash_numbers_the_ball_at_rest_and_the_pairs_are_correct(
    name, count, period, launch_after, fraction, speed, toe, distance
):
    cal = calibration(toe)
    # The ball at rest in the middle between the two cameras, to the left.
    rest = (BASELINE_M / 2 - 0.12 * distance / 0.5, 0.05, distance)
    sc = scene(count, period, launch_after, speed, launch_fraction=fraction, rest=rest)
    dets = [detections(c, observe(cal, sc, c)) for c in ("a", "b")]
    result = associate(dets, sc.flashes, cal)
    for cam in ("a", "b"):
        assert labels(result, cam) == expected(cal, sc, cam), (name, cam)
        assert result.at_rest[cam] is not None and result.at_rest[cam].at_rest
        assert result.at_rest[cam].flash is None
    assert result.flashes_at_rest == sc.flashes_at_rest
    n_moving = count - sc.flashes_at_rest
    assert len(result.pairs) == n_moving
    for p in result.pairs:
        assert p.a.flash == p.b.flash == p.flash
        assert p.epipolar_px < 0.1
    assert not result.ambiguous
    assert result.rejected == ()
    assert [i.t_us for i in result.moving["a"]] == sorted(i.t_us for i in result.moving["a"])


def test_a_missing_image_in_one_camera_is_reported_and_does_not_stop_the_step():
    cal = calibration(8.0)
    sc = scene(7, 2000, 1, 45.0, rest=(-0.07, 0.05, 0.6))
    a = observe(cal, sc, "a")
    b = observe(cal, sc, "b", drop=(4,))
    result = associate([detections("a", a), detections("b", b)], sc.flashes, cal)
    assert labels(result, "a") == expected(cal, sc, "a")
    want_b = {k: v for k, v in expected(cal, sc, "b").items() if v != 4}
    assert labels(result, "b") == want_b
    # The output says which flash has no pair: no pair for flash 4.
    assert sorted(p.flash for p in result.pairs) == [2, 3, 5, 6]
    assert not result.ambiguous


def test_a_camera_without_a_frame_gives_the_other_camera_alone():
    cal = calibration(8.0)
    sc = scene(7, 2000, 1, 45.0, rest=(-0.07, 0.05, 0.6))
    dets = [detections("a", observe(cal, sc, "a")), detections("b", (), status="no_image")]
    result = associate(dets, sc.flashes, cal)
    assert labels(result, "a") == expected(cal, sc, "a")
    assert result.moving["b"] == ()
    assert result.at_rest["b"] is None
    assert result.pairs == ()
    assert result.flashes_at_rest == 2


def test_a_round_bright_static_object_is_rejected():
    cal = calibration(0.0)
    sc = scene(3, 1500, 0, 55.0, rest=(-0.07, 0.05, 0.5))
    static_a = ball("a", 900.0, 150.0, 55.0, MOVING_BRIGHTNESS * 1.1)
    static_b = ball("b", 640.0, 150.0, 55.0, MOVING_BRIGHTNESS * 1.1)
    a = [*observe(cal, sc, "a"), static_a]
    b = [*observe(cal, sc, "b"), static_b]
    result = associate([detections("a", a), detections("b", b)], sc.flashes, cal)
    assert labels(result, "a") == expected(cal, sc, "a")
    assert labels(result, "b") == expected(cal, sc, "b")
    assert any(o is static_a for o in result.rejected)
    assert any(o is static_b for o in result.rejected)


def test_without_a_calibration_the_step_uses_the_nominal_lens_and_makes_no_pairs():
    cal = calibration(0.0)
    sc = scene(3, 1500, 0, 55.0, rest=(-0.07, 0.05, 0.5))
    dets = [detections(c, observe(cal, sc, c)) for c in ("a", "b")]
    result = associate(dets, sc.flashes, None)
    assert labels(result, "a") == expected(cal, sc, "a")
    assert labels(result, "b") == expected(cal, sc, "b")
    assert result.pairs == ()


def test_without_the_ball_at_rest_the_numbers_are_ambiguous_and_the_impact_time_decides():
    cal = calibration(8.0)
    sc = scene(7, 2000, 1, 33.0, launch_fraction=0.25, rest=(-0.10, 0.05, 0.5))
    a = [o for o in observe(cal, sc, "a") if o.brightness < 1.5 * MOVING_BRIGHTNESS]
    dets = [detections("a", a), detections("b", (), status="no_image")]
    result = associate(dets, sc.flashes, cal)
    # Five images and seven flashes: the geometry does not give the first flash number.
    assert result.ambiguous
    assert result.at_rest["a"] is None
    nums = sorted(i.flash for i in result.moving["a"])
    assert nums == list(range(nums[0], nums[0] + 5))
    # The impact time from the microphone gives the launch time.
    hinted = associate(dets, sc.flashes, cal, impact_us=sc.launch_us)
    assert labels(hinted, "a") == expected(cal, sc, "a")
    assert not hinted.ambiguous


def test_the_count_of_flashes_at_rest_comes_from_the_brightness():
    cal = calibration(8.0)
    for launch_after in (0, 1, 2):
        sc = scene(7, 2000, launch_after, 30.0, rest=(-0.07, 0.05, 0.6))
        dets = [detections(c, observe(cal, sc, c)) for c in ("a", "b")]
        result = associate(dets, sc.flashes, cal)
        assert result.flashes_at_rest == launch_after + 1
        assert labels(result, "a") == expected(cal, sc, "a")


def test_a_ball_that_moves_steeply_down_is_not_a_line():
    # Right-handed players only (section 13): the images go to the right, within 45 degrees
    # (step 4). The images of a ball that goes down at 60 degrees are not a line in either
    # order.
    cal = calibration(0.0)
    sc = scene(3, 1500, 0, 40.0, rest=(0.0, -0.12, 0.5), vla_deg=-60.0)
    dets = [detections(c, observe(cal, sc, c)) for c in ("a", "b")]
    result = associate(dets, sc.flashes, cal)
    assert result.moving == {"a": (), "b": ()}


def test_images_with_the_wrong_spaces_are_not_a_line():
    # Three images at the right places for the times 0, 1, 3 intervals in a pattern with equal
    # intervals and three flashes after the launch: no assignment fits them as flashes 1 to 3.
    cal = calibration(0.0)
    sc = scene(4, 1500, 0, 40.0, rest=(-0.12, 0.05, 0.5))
    obs = observe(cal, sc, "a")
    moved = scene(5, 1500, 0, 40.0, rest=(-0.12, 0.05, 0.5))
    wrong = observe(cal, moved, "a", drop=(3,))
    result = associate([detections("a", wrong)], sc.flashes, cal)
    got = sorted(i.flash for i in result.moving["a"])
    # At most two of the three images can be in one line with the flashes 1 to 3.
    assert len(got) <= 2 or got != [1, 2, 3]
    assert len(obs) == 4


def test_the_club_images_get_the_last_flashes():
    cal = calibration(0.0)
    sc = scene(3, 1500, 0, 55.0, rest=(-0.07, 0.05, 0.5))
    clubs = [
        ClubObservation("a", 0, 200.0, 600.0, 150.0, 560.0, 250.0, 640.0, 0.8),
        ClubObservation("a", 0, 320.0, 600.0, 270.0, 560.0, 370.0, 640.0, 0.8),
    ]
    dets = [detections("a", observe(cal, sc, "a"), clubs), detections("b", observe(cal, sc, "b"))]
    result = associate(dets, sc.flashes, cal)
    assert [c.flash for c in result.club["a"]] == [1, 2]
    assert result.club["b"] == ()
    # Two boxes that overlap: no flash numbers.
    overlap = [clubs[0], ClubObservation("a", 0, 230.0, 600.0, 180.0, 560.0, 280.0, 640.0, 0.8)]
    dets[0] = detections("a", observe(cal, sc, "a"), overlap)
    assert [c.flash for c in associate(dets, sc.flashes, cal).club["a"]] == [None, None]


def test_merged_regions_are_not_moving_images():
    cal = calibration(0.0)
    sc = scene(3, 1500, 0, 55.0, rest=(-0.07, 0.05, 0.5))
    a = observe(cal, sc, "a")
    blob = ball("a", 300.0, 700.0, 60.0, 200.0, merged=True)
    result = associate([detections("a", [*a, blob])], sc.flashes, cal)
    assert all(i.obs is not blob for i in result.moving["a"])
    assert labels(result, "a") == expected(cal, sc, "a")


# ---------------------------------------------------------------- the flashes of a record


def record(flash_a, flash_b, controller=None, settings=None) -> ShotRecord:
    def cam(flash_us):
        if flash_us is None:
            return CameraRecord("missing", None, [FrameRecord(0, "missing")])
        return CameraRecord("ok", None, [FrameRecord(0, "ok", flash_us=list(flash_us))])

    return ShotRecord(
        number=7,
        session_id="s",
        created_utc="2026-12-10T10:00:00Z",
        app=AppInfo(""),
        controller=ControllerInfo(None, None, None, None),
        trigger="radar",
        clock=None,
        controller_record=controller,
        controller_settings=settings,
        cameras={"a": cam(flash_a), "b": cam(flash_b)},
    )


def test_the_flashes_come_from_the_frame_of_camera_a_with_the_width_of_the_record():
    rec = record([100, 1600, 3100], [100, 1600, 3100], {FLASH_KEY: {"width_us": 10}})
    flashes = record_flashes(rec)
    assert [(f.frame, f.flash, f.start_us, f.t_us, f.width_us) for f in flashes] == [
        (0, 0, 100, 105.0, 10),
        (0, 1, 1600, 1605.0, 10),
        (0, 2, 3100, 3105.0, 10),
    ]


def test_the_flashes_come_from_camera_b_if_the_frame_of_camera_a_is_missing(caplog):
    rec = record(None, [100, 2100], settings={"flash_width_us": 14})
    flashes = record_flashes(rec)
    assert [(f.start_us, f.t_us, f.width_us) for f in flashes] == [
        (100, 107.0, 14),
        (2100, 2107.0, 14),
    ]


def test_different_flash_lists_use_the_controller_list_with_a_warning(caplog):
    controller = {"frame_flash_us": [[100, 1600, 3100]]}
    rec = record([100, 1600, 3100], [100, 1600], controller)
    with caplog.at_level(logging.WARNING, logger="flopshot.analysis.associate"):
        flashes = record_flashes(rec)
    assert [f.start_us for f in flashes] == [100, 1600, 3100]
    assert any("differ" in r.getMessage() for r in caplog.records)
    # No width in the record: the firmware default, with a warning.
    assert flashes[0].width_us == 12
    assert any("width" in r.getMessage() for r in caplog.records)


def test_the_intervals_of_the_flashes_can_be_different():
    rec = record([0, 1000, 3000, 6000], [0, 1000, 3000, 6000], {FLASH_KEY: {"width_us": 12}})
    assert [f.t_us for f in record_flashes(rec)] == [6.0, 1006.0, 3006.0, 6006.0]


def test_the_impact_time_is_the_microphone_time_minus_the_sound_delay():
    rec = record([0], [0], {"mic_us": 5000})
    assert impact_from_microphone(rec, 2900.0) == pytest.approx(2100.0)
    assert impact_from_microphone(rec, None) is None
    assert impact_from_microphone(record([0], [0], {}), 2900.0) is None


# ---------------------------------------------------------------- the input types


def test_the_analysis_input_has_the_defaults_of_section_6_4():
    rec = record([0], [0])
    inp = AnalysisInput(rec, None, Labels())
    assert inp.movement == MovementStatus("not_run")
    assert inp.settings.version == SETTINGS_VERSION
    assert inp.tee_zones == {}
    assert inp.radar is None and inp.sound_delay_us is None
    with pytest.raises(ValueError):
        MovementStatus("shaken")  # type: ignore[arg-type]


def test_the_settings_have_the_benchmark_fields():
    s = AnalysisSettings()
    assert s.centre_sigma_floor_px > 0.0
    assert s.ambiguity_score > s.missing_rest_penalty
    assert s.ambiguity_score > s.first_missing_penalty


def test_the_new_modules_do_not_import_qt():
    code = (
        "import sys\n"
        "import flopshot.analysis.associate, flopshot.analysis.settings\n"
        "import flopshot.analysis.geometry, flopshot.analysis.types\n"
        "bad = [m for m in sys.modules if m.startswith(('PySide', 'PyQt', 'shiboken'))]\n"
        "assert not bad, bad\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
