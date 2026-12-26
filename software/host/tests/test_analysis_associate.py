"""Tests of the associate step (vision-design.md section 8.2, task V4-T2, issue #84) without
images: the ball observations come from the projection of known 3D positions
(``geometry.sphere_circles``). The tests with rendered images are in
``test_analysis_associate_synth.py``.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, replace

import associate_rig as rig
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
    Circle,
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


def _points(rng: np.random.Generator, n: int, model: CameraModel) -> np.ndarray:
    """Ball centres over the whole image, 0.45 to 0.75 m from the camera."""
    z = rng.uniform(0.45, 0.75, n)
    x = rng.uniform(-0.5, 0.5, n) * z * 1280 / model.fx_px
    y = rng.uniform(-0.5, 0.5, n) * z * 800 / model.fy_px
    return np.column_stack([x, y, z])


@pytest.mark.parametrize("k1", [0.0, -0.12, -0.3])
def test_the_sphere_inversion_is_exact_with_a_strong_lens_distortion(k1):
    # F4 of the review: the inversion was an approximation with distortion (0.36 px at
    # k1 = -0.12, 1.27 px at k1 = -0.3). Now it is the inverse of sphere_circles.
    dist = (k1, 0.05, 0.0005, -0.0003, 0.0) if k1 else (0.0, 0.0, 0.0, 0.0, 0.0)
    model = CameraModel(dist=dist)
    pts = _points(np.random.default_rng(3), 200, model)
    circles = sphere_circles(model, pts, BALL_RADIUS_M)
    d, alpha = sphere_from_circles(model, circles[:, 0], circles[:, 1], circles[:, 2])
    back = d * (BALL_RADIUS_M / np.sin(alpha))[:, None]
    assert np.max(np.linalg.norm(back - pts, axis=1)) < 1e-6  # m
    again = sphere_circles(model, back, BALL_RADIUS_M)
    assert np.max(np.abs(again - circles)) < 1e-3  # px


@pytest.mark.parametrize("k1", [0.0, -0.12, -0.3])
def test_the_circle_of_sphere_circles_is_the_circle_of_the_synthetic_truth(k1):
    # The definition of the circle is the definition of the synthetic truth (the image label).
    from flopshot.synth.camera import CameraModel as SynthModel
    from flopshot.synth.projection import project_sphere

    dist = (k1, 0.05, 0.0005, -0.0003, 0.0) if k1 else (0.0, 0.0, 0.0, 0.0, 0.0)
    model = CameraModel(dist=dist)
    synth = SynthModel(
        fx_px=model.fx_px,
        fy_px=model.fy_px,
        cx_px=model.cx_px,
        cy_px=model.cy_px,
        dist=dist,
        width_px=1280,
        height_px=800,
    )
    pts = _points(np.random.default_rng(4), 50, model)
    truth = [project_sphere(synth, p, BALL_RADIUS_M) for p in pts]
    want = np.array([[t.outline_x_px, t.outline_y_px, t.outline_r_px] for t in truth])
    assert np.max(np.abs(sphere_circles(model, pts, BALL_RADIUS_M) - want)) < 1e-6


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
        # The two flash patterns of the study (vision-design.md section 5.1): 8 flashes 1750
        # us apart (profile ``study``) and 7 flashes 2000 us apart (``study-7``), 2 at rest.
        ("study fast driver", 8, 1750, 1, 0.25, 70.0, 8.0, 0.7),
        ("study slow wedge", 8, 1750, 1, 0.25, 30.0, 8.0, 0.5),
        ("study-7 fast driver", 7, 2000, 1, 0.25, 70.0, 8.0, 0.7),
        ("study-7 slow wedge", 7, 2000, 1, 0.25, 30.0, 8.0, 0.5),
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
    # The name is from the time of the nominal lens: the step now uses the default lens
    # (section 11.4, issue #230). The name stays because it is in ``light_tests.txt``. The
    # flash numbers of these images of the nominal lens do not depend on the lens.
    cal = calibration(0.0)
    sc = scene(3, 1500, 0, 55.0, rest=(-0.07, 0.05, 0.5))
    dets = [detections(c, observe(cal, sc, c)) for c in ("a", "b")]
    result = associate(dets, sc.flashes, None)
    assert labels(result, "a") == expected(cal, sc, "a")
    assert labels(result, "b") == expected(cal, sc, "b")
    assert result.pairs == ()


@pytest.mark.parametrize("error_us", [-300.0, 0.0, 300.0])
def test_without_the_ball_at_rest_the_numbers_are_ambiguous_and_the_impact_time_decides(
    error_us,
):
    cal = calibration(8.0)
    # The launch in the middle between two flashes (1000 us from each).
    sc = scene(7, 2000, 1, 33.0, launch_fraction=0.5, rest=(-0.10, 0.05, 0.5))
    a = [o for o in observe(cal, sc, "a") if o.brightness < 1.5 * MOVING_BRIGHTNESS]
    dets = [detections("a", a), detections("b", (), status="no_image")]
    result = associate(dets, sc.flashes, cal)
    # Five images and seven flashes: the geometry does not give the first flash number.
    assert result.ambiguous
    assert result.at_rest["a"] is None
    nums = sorted(i.flash for i in result.moving["a"])
    assert nums == list(range(nums[0], nums[0] + 5))
    # The impact time from the microphone gives the launch time. A realistic microphone time
    # (F3 of the review): the impact is half the contact time (225 us) before the launch, with
    # an error of up to 300 us. The window of the launch is +-600 us (2 sigma).
    impact = sc.launch_us - 225.0 + error_us
    hinted = associate(dets, sc.flashes, cal, impact_us=impact)
    assert labels(hinted, "a") == expected(cal, sc, "a")
    assert not hinted.ambiguous


def test_a_flash_in_the_window_of_the_microphone_gives_ambiguous():
    # The launch 500 us after a flash: the window of the microphone (+-600 us) contains that
    # flash, thus the impact time cannot tell if that flash was before the launch.
    cal = calibration(8.0)
    sc = scene(7, 2000, 1, 33.0, launch_fraction=0.25, rest=(-0.10, 0.05, 0.5))
    a = [o for o in observe(cal, sc, "a") if o.brightness < 1.5 * MOVING_BRIGHTNESS]
    dets = [detections("a", a), detections("b", (), status="no_image")]
    hinted = associate(dets, sc.flashes, cal, impact_us=sc.launch_us - 225.0)
    wrong = {k: v for k, v in labels(hinted, "a").items() if v != expected(cal, sc, "a")[k]}
    assert hinted.ambiguous or not wrong


def test_the_count_of_flashes_at_rest_comes_from_the_brightness():
    cal = calibration(8.0)
    for launch_after in (0, 1, 2):
        sc = scene(7, 2000, launch_after, 30.0, rest=(-0.07, 0.05, 0.6))
        dets = [detections(c, observe(cal, sc, c)) for c in ("a", "b")]
        result = associate(dets, sc.flashes, cal)
        assert result.flashes_at_rest == launch_after + 1
        assert result.flashes_at_rest_range == (launch_after + 1, launch_after + 1)
        assert labels(result, "a") == expected(cal, sc, "a")


def _relit(obs: list[BallObservation], rest_brightness: float, fall: float, **rest_kw):
    """The observations with the light of the strobe that falls along the path: the moving
    image n (in the order of x) has ``MOVING_BRIGHTNESS * (1 - fall * n)``."""
    rest, *moving = obs
    moving = sorted(moving, key=lambda o: o.x)
    out = [replace(rest, brightness=rest_brightness, **rest_kw)]
    out += [
        replace(o, brightness=MOVING_BRIGHTNESS * (1.0 - fall * n)) for n, o in enumerate(moving)
    ]
    return out


def test_the_count_of_flashes_at_rest_uses_the_nearest_moving_image():
    # Rendered study frames at 0.7 m with the 7-flash pattern (full driver records 6 and 19,
    # full woods 8; now the profile ``study-7``): the moving images had 80, 70, 60, 50 and the
    # ball at rest 164 (2 flashes). The median gave 2.53, thus 3; the first (nearest) moving
    # image gives 2.05. The scene below is a hand-made scene, not a profile.
    cal = calibration(8.0)
    sc = scene(6, 2000, 1, 30.0, rest=(-0.07, 0.05, 0.6))
    dets = [
        detections(c, _relit(observe(cal, sc, c), 2.05 * MOVING_BRIGHTNESS, 0.125))
        for c in ("a", "b")
    ]
    result = associate(dets, sc.flashes, cal)
    assert result.flashes_at_rest == 2
    assert result.flashes_at_rest_range == (2, 2)
    assert labels(result, "a") == expected(cal, sc, "a")


def test_a_count_of_flashes_at_rest_that_is_not_exact_is_a_range():
    cal = calibration(8.0)
    sc = scene(6, 2000, 1, 30.0, rest=(-0.07, 0.05, 0.6))
    for rest_brightness, kw, want in (
        # A ratio between two integers: both are possible.
        (2.5 * MOVING_BRIGHTNESS, {}, (2, 3)),
        # A saturated ball at rest: a lower limit only (up to all the flashes without an image).
        (2.1 * MOVING_BRIGHTNESS, {"saturated_fraction": 0.4}, (2, 2)),
        # Rendered study frames at 0.5 m (the 7-flash pattern): 2 flashes, saturated, ratio
        # 1.4 to 1.9. One flash does not saturate the moving images, thus 2 or more (round(1.5)
        # gave 1 or 2).
        (1.45 * MOVING_BRIGHTNESS, {"saturated_fraction": 0.7}, (2, 2)),
    ):
        # The last image is out of the frame: the count is not limited to 2 by the flashes
        # without an image.
        last = sc.flashes[-1].flash
        dets = [
            detections(c, _relit(observe(cal, sc, c, drop=(last,)), rest_brightness, 0.0, **kw))
            for c in ("a", "b")
        ]
        result = associate(dets, sc.flashes, cal)
        assert result.flashes_at_rest is not None
        lo, hi = result.flashes_at_rest_range
        assert lo <= result.flashes_at_rest <= hi
        if kw:
            n_moving = len(result.moving["a"])
            assert result.flashes_at_rest == want[0]
            assert lo == want[0]
            assert hi == len(sc.flashes) - n_moving
        else:
            assert (lo, hi) == want


def test_a_count_from_the_brightness_is_independent_of_the_flash_numbers():
    # Issue #415: ``flashes_at_rest_independent``. A ball at rest that is not merged gives the
    # count from its brightness: exact, between two integers, or a lower limit (saturated).
    cal = calibration(8.0)
    sc = scene(6, 2000, 1, 30.0, rest=(-0.07, 0.05, 0.6))
    obs = {c: observe(cal, sc, c) for c in ("a", "b")}
    for ratio, kw in ((2.0, {}), (2.5, {}), (2.1, {"saturated_fraction": 0.4})):
        dets = [
            detections(c, _relit(obs[c], ratio * MOVING_BRIGHTNESS, 0.0, **kw)) for c in ("a", "b")
        ]
        result = associate(dets, sc.flashes, cal)
        assert result.at_rest["a"] is not None and not result.at_rest["a"].obs.merged
        assert result.flashes_at_rest is not None
        assert result.flashes_at_rest_independent is True
    # One camera gave a count: only this camera decides.
    alone = associate([detections("b", obs["b"])], sc.flashes, cal)
    assert alone.at_rest["a"] is None and alone.at_rest["b"] is not None
    assert alone.flashes_at_rest_independent is True


def test_a_brightness_that_is_not_usable_is_not_evidence_of_the_count():
    # Issue #415: moving images with a brightness that is not a number give no ratio: the range
    # is then all the possible counts, and the count is not evidence. The tee zone selects the
    # ball at rest.
    cal = calibration(8.0)
    sc = scene(6, 2000, 1, 30.0, rest=(-0.07, 0.05, 0.6))
    dets, zones = [], {}
    for c in ("a", "b"):
        rest, *moving = observe(cal, sc, c)
        dets.append(detections(c, [rest, *(replace(o, brightness=math.nan) for o in moving)]))
        zones[c] = Circle(rest.x, rest.y, 1.5 * rest.r)
    result = associate(dets, sc.flashes, cal, tee_zones=zones)
    assert result.at_rest["a"] is not None and not result.at_rest["a"].obs.merged
    assert result.flashes_at_rest_range[0] == 0
    assert result.flashes_at_rest_independent is False


def _merged_rest(obs: list[BallObservation], n_moving: int) -> list[BallObservation]:
    """The ball at rest as a merged region, and the last ``n_moving`` moving images."""
    rest, *moving = obs
    moving = sorted(moving, key=lambda o: o.x)
    return [replace(rest, merged=True), *moving[len(moving) - n_moving :]]


def test_a_count_from_the_flash_numbers_is_not_independent():
    # Issue #415: a merged ball at rest. Two or more moving images: the count comes from the
    # launch time of the line. One moving image: from its flash number. The two use the flash
    # numbers of the moving images.
    cal = calibration(8.0)
    sc = scene(6, 2000, 1, 30.0, rest=(-0.07, 0.05, 0.6))
    for n_moving in (3, 2, 1):
        dets = [detections("a", _merged_rest(observe(cal, sc, "a"), n_moving))]
        result = associate(dets, sc.flashes, cal)
        assert result.at_rest["a"] is not None and result.at_rest["a"].obs.merged
        assert len(result.moving["a"]) == n_moving
        assert result.flashes_at_rest is not None
        assert result.flashes_at_rest_independent is False, n_moving


def test_the_count_is_independent_only_if_each_camera_with_a_count_is():
    # Issue #415: the range covers the two cameras, thus one camera with a merged ball at rest
    # is sufficient for False, also if camera A gives the count from the brightness.
    cal = calibration(8.0)
    sc = scene(6, 2000, 1, 30.0, rest=(-0.07, 0.05, 0.6))
    for merged in ("a", "b"):
        dets = []
        for c in ("a", "b"):
            obs = observe(cal, sc, c)
            dets.append(detections(c, _merged_rest(obs, len(obs) - 1) if c == merged else obs))
        result = associate(dets, sc.flashes, cal)
        assert all(result.at_rest[c] is not None for c in ("a", "b"))
        assert result.flashes_at_rest_independent is False, merged


def test_without_a_ball_at_rest_the_count_is_not_independent():
    # Issue #415: the count of the hint window (the microphone, the session calibration) and a
    # result without a count.
    shot = rig.Shot("study", 0.6, 40.0, 15.0, 2.0, 900.0, 2)
    t, flashes, cal, session = rig.truth(shot)
    dets, _ = rig.perfect(t, cal, rest=False)
    sizes = {c: (cal.cameras[c].width_px, cal.cameras[c].height_px) for c in ("a", "b")}
    counts = []
    for kw in ({"impact_us": rig.LAUNCH_US - 225.0}, {"session_calibration": session}, {}):
        result = associate(dets, flashes, cal, image_sizes=sizes, **kw)
        assert result.flashes_at_rest_independent is False, kw
        counts.append(result.flashes_at_rest)
    assert counts[0] is not None and counts[-1] is None
    assert associate([], flashes, cal).flashes_at_rest_independent is False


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


def test_a_merged_observation_off_the_path_is_not_a_moving_image():
    # A merged observation is a candidate for a moving image (detector 1.2.0), but a large
    # bright blob off the path does not fit a line.
    cal = calibration(0.0)
    sc = scene(3, 1500, 0, 55.0, rest=(-0.07, 0.05, 0.5))
    a = observe(cal, sc, "a")
    blob = ball("a", 300.0, 700.0, 60.0, 200.0, merged=True)
    result = associate([detections("a", [*a, blob])], sc.flashes, cal)
    assert all(i.obs is not blob for i in result.moving["a"])
    assert labels(result, "a") == expected(cal, sc, "a")


# ---------------------------------------------------------------- the review of PR #174


def _rig_run(shot, drop=None, *, decline=0.02, **kw):
    t, flashes, cal, _ = rig.truth(shot)
    dets, want = rig.perfect(t, cal, drop=drop, decline=decline)
    sizes = {c: (cal.cameras[c].width_px, cal.cameras[c].height_px) for c in ("a", "b")}
    result = associate(dets, flashes, cal, image_sizes=sizes, **kw)
    return rig.classify(result, dets, want), result


@pytest.mark.parametrize(
    ("name", "shot", "drop"),
    [
        # The cases of the review were found with the 7-flash pattern of the study (2000 us).
        # Since pull request #170 that pattern is the profile ``study-7``; ``study`` has 8
        # flashes, 1750 us apart. The cases keep their pattern: the same scenes as the review.
        # The rows ``study`` are the same scenes on the 8-flash pattern (the review of pull
        # request #187): the same speed, angles, distance and missed flashes, the launch time
        # after the first flash scaled by 1750 / 2000.
        # F1 of the review: two times the speed (the old step gave 2 x 35 m/s, no flag).
        ("factor-2", rig.Shot("study-7", 0.675, 35.3, 31.8, 1.8, 1794.0, 2), {"a": {3}, "b": {5}}),
        (
            "factor-2",
            rig.Shot("study", 0.675, 35.3, 31.8, 1.8, 1794.0 * 0.875, 2),
            {"a": {3}, "b": {5}},
        ),
        # F1: the flash numbers shifted by one (the old margin was exactly 1.0, no flag).
        ("shift", rig.Shot("study-7", 0.503, 35.8, 3.6, 2.9, 1164.0, 2), {"b": {6}}),
        ("shift", rig.Shot("study", 0.503, 35.8, 3.6, 2.9, 1164.0 * 0.875, 2), {"b": {6}}),
        # The same flash missed in the two cameras: the old step took an image as the ball at
        # rest and the true ball at rest (behind it on the path) was not used.
        (
            "rest-behind",
            rig.Shot("study-7", 0.547, 34.6, 33.5, 0.8, 968.0, 2),
            {"a": {5}, "b": {5}},
        ),
        (
            "rest-behind",
            rig.Shot("study", 0.547, 34.6, 33.5, 0.8, 968.0 * 0.875, 2),
            {"a": {5}, "b": {5}},
        ),
    ],
    ids=["factor-2-study-7", "factor-2-study", "shift-study-7", "shift-study"]
    + ["rest-behind-study-7", "rest-behind-study"],
)
def test_the_cases_of_the_review_get_the_true_flash_numbers(name, shot, drop):
    for decline in (0.0, 0.02):
        (kind, wrong), _ = _rig_run(shot, drop, decline=decline)
        assert (kind, wrong) == ("correct", []), (name, decline)


def test_the_fuzz_gives_no_wrong_flash_number_without_the_flag():
    # F1 of the review: a deterministic fuzz over the range of the design (the three profiles:
    # ``study`` with 8 flashes 1750 us apart and ``study-7`` with 7 flashes 2000 us apart since
    # pull request #170; 0.5 to 0.7 m, 20 to 80 m/s, VLA 0 to 40, HLA -8 to 8 degrees, 1 to 3
    # flashes at rest, the launch at any time and at a flash, 0.25 px noise, 0, 1 or 2 missed
    # images in one or both cameras, without the ball at rest with each hint). A wrong flash
    # number must have ``ambiguous``. The larger run by hand: see the pull request.
    silent = []
    for profile, trials in (("default", 12), ("study", 3), ("study-7", 3)):
        for mode in rig.MODES:
            _, s = rig.fuzz(trials, 7, profile, mode)
            silent += s
        for hint in rig.HINTS:
            _, s = rig.fuzz(trials, 7, profile, "none", hint=hint)
            silent += s
    assert silent == []


@pytest.mark.parametrize("profile", ["study", "study-7"])
@pytest.mark.parametrize("split_radii", [rig.SPLIT_RADII, None])
def test_a_merged_moving_image_beside_the_ball_at_rest_gets_its_flash_number(split_radii, profile):
    # Detector 1.2.0 (section 7.3 step 10): the region of the ball at rest and the first image
    # after the impact (0.65 radii apart) gives a merged circle for each. The merged image is a
    # moving image with its larger uncertainty; the light of the overlap in the brightness of
    # the ball at rest does not count as one more flash at rest (the old step shifted the flash
    # numbers by one with the flag ``rival``). ``None``: one circle for the region (detector
    # 1.1.0, or two centres too near). The case of the review, on the two flash patterns (the
    # first image after the impact is 285 us after the launch in the two: the same place).
    shot = rig.Shot(profile, 0.5, 48.28, 23.19, -4.99, 285.0, 2)
    t, flashes, cal, _ = rig.truth(shot)
    dets, want = rig.perfect(t, cal, split_radii=split_radii)
    sizes = {c: (cal.cameras[c].width_px, cal.cameras[c].height_px) for c in ("a", "b")}
    result = associate(dets, flashes, cal, image_sizes=sizes)
    assert rig.classify(result, dets, want) == ("correct", [])
    merged = [i for c in ("a", "b") for i in result.moving[c] if i.obs.merged]
    assert len(merged) == (2 if split_radii else 0)
    assert all(i.flash == 2 and i.obs.centre_sigma_px > 1.0 for i in merged)
    assert result.flashes_at_rest == 2


def test_one_flash_at_rest_at_the_launch_is_not_a_silent_moving_image():
    # Finding (1) of the fit build: default profile (1 flash at rest), the launch 7 us after
    # the flash at rest, the session calibration as the only hint. The image of the ball at
    # rest is also the image of flash 0 at the launch; the old step gave it flash 0 without
    # the flag. Now the launch window of the hint contains flash 0: ``launch-at-flash``.
    shot = rig.Shot("default", 0.5, 38.06, 13.51, 3.06, 1493.0, 1)
    t, flashes, cal, session = rig.truth(shot)
    dets, want = rig.perfect(t, cal, rng=np.random.default_rng(1), noise=0.25)
    sizes = {c: (cal.cameras[c].width_px, cal.cameras[c].height_px) for c in ("a", "b")}
    result = associate(dets, flashes, cal, image_sizes=sizes, session_calibration=session)
    kind, wrong = rig.classify(result, dets, want)
    assert kind in ("correct", "flagged"), wrong
    if wrong:
        assert "launch-at-flash" in result.reasons


@pytest.mark.parametrize("profile", ["study", "study-7"])
def test_with_a_tee_zone_the_ball_at_rest_is_in_the_zone(profile):
    # Finding (2) of the fit build: a moving image some radii along the path was the ball at
    # rest. With a tee zone the ball at rest is in the zone (half a radius of margin); with
    # the session calibration its height above the mat permits a ball at rest. The two study
    # patterns at 0.5 m, with and without the ball at rest found.
    rng = np.random.default_rng(5)
    for _ in range(12):
        shot = rig.draw_shot(rng, profile)
        shot = rig.Shot(profile, 0.5, shot.speed_mps, shot.vla_deg, shot.hla_deg,
                        shot.first_after_us, shot.before)  # fmt: skip
        t, flashes, cal, session = rig.truth(shot)
        zones = rig.tee_zones(t, rng)
        sizes = {c: (cal.cameras[c].width_px, cal.cameras[c].height_px) for c in ("a", "b")}
        for rest in (True, False):
            dets, want = rig.perfect(t, cal, rest=rest, rng=rng, noise=0.25)
            result = associate(dets, flashes, cal, image_sizes=sizes, tee_zones=zones)
            for c in ("a", "b"):
                r = result.at_rest[c]
                if r is not None:
                    z = zones[c]
                    assert math.hypot(r.obs.x - z.x, r.obs.y - z.y) <= z.r + 0.5 * r.obs.r
                    # A moving image inside the zone (the zone is 1.5 radii) can still be
                    # taken: then with the flag.
                    assert want[id(r.obs)] == "rest" or result.ambiguous, shot
            assert rig.classify(result, dets, want)[0] != "silent", shot


@pytest.mark.parametrize("profile", ["study", "study-7"])
def test_the_step_is_correct_with_a_strong_lens_distortion(profile):
    # F4 of the review: the pairs and the lines use the exact inversion with distortion. The
    # review found it with the 7-flash pattern; the property holds for the two patterns.
    for k1, dist_m in ((-0.12, 0.5), (-0.3, 0.7)):
        shot = rig.Shot(profile, dist_m, 45.0, 15.0, 3.0, 700.0, 2, dist=(k1, 0.05, 0.0, 0.0, 0.0))
        (kind, wrong), result = _rig_run(shot)
        assert (kind, wrong) == ("correct", []), k1
        assert result.pairs and max(p.epipolar_px for p in result.pairs) < 0.05


def test_without_the_ball_at_rest_and_without_a_hint_the_step_sets_ambiguous():
    # F6 of the review: the old step took the first flash after the first flash at rest
    # without a flag. Now the hints give the launch window; without a hint: ambiguous.
    shot = rig.Shot("study", 0.6, 40.0, 15.0, 2.0, 900.0, 2)
    t, flashes, cal, session = rig.truth(shot)
    dets, want = rig.perfect(t, cal, rest=False)
    sizes = {c: (cal.cameras[c].width_px, cal.cameras[c].height_px) for c in ("a", "b")}
    alone = associate(dets, flashes, cal, image_sizes=sizes)
    assert rig.classify(alone, dets, want)[0] == "flagged"
    zones = rig.tee_zones(t, np.random.default_rng(0), radius_radii=1.0)
    for kw in (
        {"impact_us": rig.LAUNCH_US - 225.0},
        {"tee_zones": zones},
        {"session_calibration": session},
    ):
        result = associate(dets, flashes, cal, image_sizes=sizes, **kw)
        kind, wrong = rig.classify(result, dets, want)
        assert wrong == [] or kind == "flagged", kw


def test_the_radar_speed_never_clears_ambiguous_and_needs_its_uncertainty():
    # F6 of the review: the side radar measures a part of the speed: a lower limit only, with
    # its uncertainty; without the uncertainty the step does not use it.
    cal = calibration(8.0)
    sc = scene(7, 2000, 1, 33.0, launch_fraction=0.25, rest=(-0.10, 0.05, 0.5))
    a = [o for o in observe(cal, sc, "a") if o.brightness < 1.5 * MOVING_BRIGHTNESS]
    dets = [detections("a", a), detections("b", (), status="no_image")]
    base = associate(dets, sc.flashes, cal)
    no_sigma = associate(dets, sc.flashes, cal, radar_ball_speed_mps=33.0)
    assert labels(no_sigma, "a") == labels(base, "a")
    with_sigma = associate(
        dets, sc.flashes, cal, radar_ball_speed_mps=30.0, radar_ball_speed_sigma_mps=1.0
    )
    assert base.ambiguous and no_sigma.ambiguous and with_sigma.ambiguous


def test_degenerate_observations_give_no_exception():
    # The reviewer's safety fuzz: NaN brightness and sigma, zero sigma, far and tiny circles.
    cal = calibration(8.0)
    sc = scene(7, 2000, 1, 45.0, rest=(-0.07, 0.05, 0.6))
    bad = [
        ball("a", 500.0, 400.0, 40.0, math.nan),
        ball("a", 600.0, 380.0, 40.0, 60.0, centre_sigma_px=math.nan, r_sigma_px=0.0),
        ball("a", 1e9, 400.0, 40.0, 60.0),
        ball("a", 700.0, 360.0, 1e-12, 60.0),
        ball("a", 800.0, 340.0, 40.0, 60.0, centre_sigma_px=0.0),
    ]
    dets = [detections("a", [*observe(cal, sc, "a"), *bad]), detections("b", observe(cal, sc, "b"))]
    result = associate(dets, sc.flashes, cal, radar_ball_speed_mps=math.nan, impact_us=math.inf)
    assert isinstance(result.ambiguous, bool)


@pytest.mark.parametrize("count", [8, 16])
def test_the_worst_case_of_the_search_is_fast_and_flagged(count):
    # F5 of the review: 16 equal images on one image line and 8 or 16 flashes took up to
    # minutes. The search budget limits the time; then the result is ambiguous. (Measured:
    # 0.35 s to 0.38 s on the development PC with settings 0.5.2; the limit has a margin for
    # slow test machines. The time is the best of up to 3 runs: a run on a busy computer is
    # repeated, a slow search is slow in each run.) This is not the slowest input: see the test
    # below.
    cal = calibration(8.0)
    flashes = tuple(Flash(0, k, k * 2000, k * 2000 + 6.0, 12) for k in range(count))
    dets = [
        detections(
            c,
            [ball(c, 100 + 60.0 * k, 500 - 12.0 * k, 45.0, MOVING_BRIGHTNESS) for k in range(16)],
        )
        for c in ("a", "b")
    ]
    result, seconds = _best_time(lambda: associate(dets, flashes, cal), 2.0)
    assert seconds < 2.0
    assert result.ambiguous


def _best_time(run, limit_s: float, tries: int = 3):
    """The result of ``run()`` and the shortest time of up to ``tries`` runs. A run that is
    inside ``limit_s`` stops the repetition (a busy computer can make one run slow)."""
    best = math.inf
    for _ in range(tries):
        start = time.perf_counter()
        result = run()
        best = min(best, time.perf_counter() - start)
        if best < limit_s:
            break
    return result, best


def _crowded_frame(layout: str, n: int, seed: int, profile: str = "study"):
    """``n`` equal ball images between the ball at rest and the last image of a study shot at
    0.5 m (``study``: 8 flashes; ``study-7``: 7 flashes), in each camera, and the ball at rest:
    on the image line of the path (``line``), or scattered 2 radii across it (``cloud``)."""
    t, flashes, cal, session = rig.truth(rig.Shot(profile, 0.5, 40.0, 15.0, 0.0, 700.0, 2))
    rng = np.random.default_rng(seed)
    dets = []
    for cam in ("a", "b"):
        rest = t.at_rest_images[cam]
        last = [f.images[cam] for f in t.flashes if not f.at_rest][-1]
        r, x0, y0 = rest.outline_r_px, rest.outline_x_px, rest.outline_y_px
        dx, dy = last.outline_x_px - x0, last.outline_y_px - y0
        balls = []
        for k in range(n):
            if layout == "line":
                u = (k + 1) / (n + 1)
                o = rig.observation(
                    cam, x0 + u * dx, y0 + u * dy, r * (1 + 0.002 * k), 60.0, rng=rng, noise=0.25
                )
            else:
                u = rng.uniform(0, 1)
                y = y0 + u * dy + rng.normal(0, 2 * r)
                o = rig.observation(cam, x0 + u * dx, y, r * rng.uniform(0.95, 1.05), 60.0)
            balls.append(o)
        balls.append(rig.observation(cam, x0, y0, r, 120.0))
        dets.append(rig.FrameDetections(cam, 0, "ok", tuple(balls), (), 8.0, "test", "0"))
    sizes = {c: (cal.cameras[c].width_px, cal.cameras[c].height_px) for c in ("a", "b")}
    return dets, flashes, cal, session, sizes


@pytest.mark.parametrize("profile", ["study", "study-7"])
@pytest.mark.parametrize(("layout", "n", "seed"), [("line", 9, 0), ("cloud", 9, 0)])
def test_the_slowest_input_of_the_search_is_flagged_inside_its_time(layout, n, seed, profile):
    # The review of pull request #187 (probe ``adv2``): with the limits of settings 0.5.2 (900
    # nodes, 500 lines) the slowest input is not 16 images (the search stops at its limit
    # early) but 8 to 10 images on the image line or in a cloud near the path: the search
    # completes under 900 nodes and step 5 evaluates up to 500 lines. Measured on the
    # development PC with the session calibration: 1.03 s to 1.11 s (line, 9 images) and
    # 1.00 s to 1.02 s (cloud, 9 images); 0.2 s with the limits 400 and 300 of settings
    # 0.5.1. The live target of the whole analysis is 2 s (vision-design.md section 8.2 step
    # 3). The bound is 4 s of CPU time of this process (``time.process_time``, not wall time:
    # the load of other processes changes it less). Issue #190 measured these four cases on
    # the development PC at 100 % load (5 runs each, CPU time): study 2.45 s to 2.89 s,
    # study-7 2.14 s to 2.72 s. Thus the bound is a guard against a very large regression
    # only: on a free computer it lets a slowdown of about 3.6 times through, and it would not
    # have found the change from settings 0.5.1 to 0.5.2 (0.34 s to 0.52 s of CPU time at
    # load with the limits of 0.5.1, the review of pull request #228). The result is flagged.
    # The same input on the 7-flash pattern (``study-7``) is flagged too; on the line its
    # reasons are ``launch-at-flash`` and ``unused-on-path``, not ``rival``.
    dets, flashes, cal, session, sizes = _crowded_frame(layout, n, seed, profile)
    start = time.process_time()
    result = associate(dets, flashes, cal, image_sizes=sizes, session_calibration=session)
    assert time.process_time() - start < 4.0
    assert result.ambiguous and result.reasons
    if profile == "study":
        assert "rival" in result.reasons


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
    # F8 of the review: a negative or not finite sound delay is not a delay.
    assert impact_from_microphone(rec, -10.0) is None
    assert impact_from_microphone(rec, math.nan) is None
    assert impact_from_microphone(record([0], [0], {"mic_us": "5000"}), 2900.0) is None


def test_an_empty_list_of_camera_a_does_not_win_over_the_list_of_camera_b(caplog):
    # F8 of the review: an empty list of camera A gave a frame without flashes.
    rec = record([], [100, 2100, 4100], {FLASH_KEY: {"width_us": 12}})
    with caplog.at_level(logging.WARNING, logger="flopshot.analysis.associate"):
        flashes = record_flashes(rec)
    assert [f.start_us for f in flashes] == [100, 2100, 4100]
    messages = [r.getMessage() for r in caplog.records]
    assert any("one list is empty" in m and "camera B is used" in m for m in messages)


def test_different_lists_without_a_controller_list_give_no_flashes_with_a_warning(caplog):
    # F8 of the review: the old warning said that the controller list was used, also when the
    # record had no controller list.
    rec = record([100, 1600], [100, 1700], {FLASH_KEY: {"width_us": 12}})
    with caplog.at_level(logging.WARNING, logger="flopshot.analysis.associate"):
        flashes = record_flashes(rec)
    assert flashes == ()
    messages = [r.getMessage() for r in caplog.records]
    assert any("no controller list" in m for m in messages)
    assert not any("controller record is used" in m for m in messages)


@pytest.mark.parametrize(
    "controller",
    [
        {"frame_flash_us": "abc"},
        {"frame_flash_us": [["x", 1]]},
        {"frame_flash_us": [None]},
        {"frame_flash_us": [[100, math.inf]]},
        {"flash_us": {"a": 1}},
        {FLASH_KEY: {"width_us": "wide"}},
        "not a mapping",
    ],
)
def test_a_malformed_controller_record_gives_no_exception(controller):
    rec = record([100, 1600], [100, 1700], controller)
    assert record_flashes(rec) == ()


def test_a_malformed_or_decreasing_frame_list_is_not_used(caplog):
    rec = record(["a", "b"], [100, 1600], {FLASH_KEY: {"width_us": 12}})
    with caplog.at_level(logging.WARNING, logger="flopshot.analysis.associate"):
        assert [f.start_us for f in record_flashes(rec)] == [100, 1600]
    assert any("not a list of numbers" in r.getMessage() for r in caplog.records)
    rec = record([1600, 100], [1600, 100], {FLASH_KEY: {"width_us": 12}})
    assert record_flashes(rec) == ()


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
    assert SETTINGS_VERSION == "0.11.0"
    assert s.mic_hint is False  # until the check with real shots (issues #122 and #221)
    assert s.centre_sigma_floor_px > 0.0
    assert s.ambiguity_score > s.first_missing_penalty
    # A missed image and one more flash at rest are equally probable: equal penalties, thus
    # the two assignments are ambiguous (F1 of the review).
    assert s.rest_count_penalty == s.missing_image_penalty
    # An unused image on the path is evidence against the line: more than one image of the
    # line is worth (F1 of the review: the penalty 3 > the image weight 2).
    assert s.unused_on_path_penalty > s.image_weight
    assert s.missing_image_penalty > s.image_weight
    assert s.search_budget > 0 and s.lines_evaluated_max > 0
