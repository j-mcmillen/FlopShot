"""Tests of the renderer of the synthetic camera and scene model (task V2-T1, #69)."""

from __future__ import annotations

import dataclasses
import math
import time

import numpy as np
import pytest

from flopshot.synth import (
    BALL_RADIUS_M,
    Ball,
    CameraModel,
    Flash,
    FlashPattern,
    Hit,
    Renderer,
    RenderSettings,
    Scene,
    SceneObject,
    SensorModel,
    ShotSpec,
    Strobe,
    expose,
    pattern_around_launch,
    place_unit,
    project_ball,
    render_frames,
    render_shot,
    stereo_rig,
)
from flopshot.synth.projection import outline_points
from flopshot.synth.scene import rect_of_points_3d, sphere_hit

FLAT = RenderSettings(shading="flat")
E_REF = Strobe().e_per_us_at_ref


def _moments(img: np.ndarray) -> tuple[float, float, float, np.ndarray]:
    ys, xs = np.mgrid[0 : img.shape[0], 0 : img.shape[1]]
    w = img.astype(np.float64)
    area = float(w.sum())
    cx = float((w * xs).sum() / area)
    cy = float((w * ys).sum() / area)
    dx, dy = xs - cx, ys - cy
    cov = (
        np.array(
            [[(w * dx * dx).sum(), (w * dx * dy).sum()], [(w * dx * dy).sum(), (w * dy * dy).sum()]]
        )
        / area
    )
    return area, cx, cy, cov


def _ball_only(shot: ShotSpec, geometry, strobe: Strobe | None = None) -> Scene:
    return Scene((Ball(shot.flight(geometry)),), strobe or Strobe())


@pytest.mark.parametrize(
    ("fixture_m", "cams"),
    [
        ((0.0, 0.0, 0.05), "ab"),
        ((-0.10, 0.03, 0.05), "a"),
        ((0.24, -0.04, 0.05), "ab"),
        ((0.15, 0.02, 0.14), "ab"),
    ],
    ids=["centre", "left", "right", "high"],
)
def test_anti_aliased_silhouette_matches_the_exact_projection(fixture_m, cams) -> None:
    """Flat shading, no noise: the rendered coverage of the ball at rest has the area, the
    centroid and the second moments of the exact silhouette ellipse (sub-pixel check)."""
    rig = stereo_rig(0.10)
    g = place_unit(0.5)
    launch = 10_000.0
    shot = ShotSpec(60.0, 12.0, 0.0, launch, ball_fixture_m=fixture_m)
    flashes = FlashPattern(first_us=5_000, count=1).flashes()
    frames = render_frames(_ball_only(shot, g), rig, flashes, seed=None, settings=FLAT)
    for cam in cams:
        cover = frames.electrons[cam] / (0.90 * E_REF * 12)
        assert float(cover.max()) == pytest.approx(1.0, abs=1e-5)
        proj = project_ball(rig, cam, shot.p0_unit_m(g))
        e = proj.ellipse
        area, cx, cy, cov = _moments(cover)
        assert area == pytest.approx(math.pi * e.semi_major_px * e.semi_minor_px, rel=2e-4)
        assert cx == pytest.approx(e.x_px, abs=0.005)
        assert cy == pytest.approx(e.y_px, abs=0.005)
        # Uniform ellipse: the covariance eigenvalues are a^2 / 4 and b^2 / 4.
        lam = np.sort(np.linalg.eigvalsh(cov))
        b_px, a_px = 2 * math.sqrt(lam[0]), 2 * math.sqrt(lam[1])
        assert a_px == pytest.approx(e.semi_major_px, abs=0.01)
        assert b_px == pytest.approx(e.semi_minor_px, abs=0.01)
        # The centroid is the ellipse centre, not the image of the sphere centre.
        assert math.hypot(cx - proj.x_px, cy - proj.y_px) > 0.05


def test_silhouette_with_lens_distortion() -> None:
    """With distortion the outline is not an ellipse: compare with the polygon of exact
    outline points."""
    model = CameraModel(dist=(-0.25, 0.10, 0.001, -0.0005, -0.02))
    sensor = SensorModel()
    rig = stereo_rig(0.10, camera=model, sensor=sensor)
    g = place_unit(0.5)
    shot = ShotSpec(60.0, 12.0, 0.0, 10_000.0, ball_fixture_m=(0.25, 0.0, 0.05))
    flashes = FlashPattern(first_us=5_000, count=1).flashes()
    frames = render_frames(_ball_only(shot, g), rig, flashes, seed=None, settings=FLAT)
    cover = frames.electrons["a"] / (0.90 * E_REF * 12)
    area, cx, cy, _ = _moments(cover)
    pts = outline_points(model, rig.to_cam("a", shot.p0_unit_m(g))[0], BALL_RADIUS_M, 4096)
    x, y = pts[:, 0], pts[:, 1]
    xn, yn = np.roll(x, -1), np.roll(y, -1)
    cross = x * yn - xn * y
    a_poly = 0.5 * cross.sum()
    px = ((x + xn) * cross).sum() / (6 * a_poly)
    py = ((y + yn) * cross).sum() / (6 * a_poly)
    assert area == pytest.approx(abs(a_poly), rel=3e-4)
    assert cx == pytest.approx(px, abs=0.01)
    assert cy == pytest.approx(py, abs=0.01)
    proj = project_ball(rig, "a", shot.p0_unit_m(g))
    assert (proj.outline_x_px, proj.outline_y_px) == pytest.approx((px, py), abs=0.05)


def test_motion_blur_over_the_flash_width() -> None:
    """A ball at 60 m/s moves 0.72 mm in a 12 us flash (vision-design.md section 5). The image
    is longer along the movement; its centroid is the silhouette at the image time."""
    rig = stereo_rig(0.10)
    g = place_unit(0.5)
    launch = 0.0
    shot = ShotSpec(60.0, 0.0, 0.0, launch, gravity=False)
    flash = FlashPattern(first_us=1000, count=1, width_us=12)
    frames = render_frames(_ball_only(shot, g), rig, flash.flashes(), seed=None, settings=FLAT)
    cover = frames.electrons["a"] / (0.90 * E_REF * 12)
    area, cx, cy, cov = _moments(cover)
    t_img = flash.flashes()[0].t_us
    centre = shot.flight(g).position_unit(t_img)[0]
    proj = project_ball(rig, "a", centre)
    e = proj.ellipse
    assert cx == pytest.approx(e.x_px, abs=0.01)
    assert cy == pytest.approx(e.y_px, abs=0.01)
    assert area == pytest.approx(math.pi * e.semi_major_px * e.semi_minor_px, rel=5e-4)
    # The blur length in the image (1.9 px at 0.5 m and 60 m/s, vision-design.md section 5).
    p_start = rig.project("a", shot.flight(g).position_unit(1000.0))[0]
    p_end = rig.project("a", shot.flight(g).position_unit(1012.0))[0]
    assert 1.8 < float(np.linalg.norm(p_end - p_start)) < 2.0
    # The blurred image is the mean of sharp images at times over the flash width.
    n = 32
    mean = np.zeros_like(cover, dtype=np.float64)
    sharp_settings = dataclasses.replace(FLAT, blur_samples=1, supersample=16)
    for i in range(n):
        t = 1000.0 + 12.0 * (i + 0.5) / n
        one = (Flash(frame=0, flash=0, start_us=1000, t_us=t, width_us=12),)
        fr = render_frames(_ball_only(shot, g), rig, one, seed=None, settings=sharp_settings)
        mean += fr.electrons["a"] / (0.90 * E_REF * 12) / n
    sharp_mid = render_frames(
        _ball_only(shot, g), rig, flash.flashes(), seed=None, settings=sharp_settings
    ).electrons["a"] / (0.90 * E_REF * 12)
    band = (mean > 1e-3) & (mean < 1 - 1e-3)
    rms_blur = float(np.sqrt(np.mean((cover[band] - mean[band]) ** 2)))
    rms_sharp = float(np.sqrt(np.mean((sharp_mid[band] - mean[band]) ** 2)))
    assert rms_blur < 0.04
    assert rms_sharp > 0.07


def test_static_objects_get_the_light_of_all_the_flashes() -> None:
    """The ball at rest gets k flashes before the launch, the tee and the mat get all the
    flashes (vision-design.md section 5, fact 1). They saturate; a moving image does not."""
    rig = stereo_rig(0.10)
    g = place_unit(0.6)
    launch = 100_000.0
    shot = ShotSpec(60.0, 12.0, 0.0, launch)
    p1 = pattern_around_launch(launch, before=1, after=2)
    p2 = pattern_around_launch(launch, before=2, after=2)
    p3 = pattern_around_launch(launch, before=3, after=2)
    r = Renderer(rig)
    f1 = render_shot(shot, g, rig, p1, seed=None, renderer=r)
    f2 = render_shot(shot, g, rig, p2, seed=None, renderer=r)
    f3 = render_shot(shot, g, rig, p3, seed=None, renderer=r)
    rest = f1.truth.at_rest_images["a"]
    # A pixel of the ball at rest on the side away from the moving images.
    x, y = round(rest.x_px - 0.7 * rest.outline_r_px), round(rest.y_px + 0.3 * rest.outline_r_px)
    for ft in f2.truth.moving():
        im = ft.images["a"]
        assert math.hypot(x - im.x_px, y - im.y_px) > im.outline_r_px + 3
    e1, e2, e3 = (float(f.electrons["a"][y, x]) for f in (f1, f2, f3))
    # Each flash before the launch adds the same light of the ball at rest. After the launch
    # the mat behind the ball at rest is visible (2 flashes in each pattern).
    one_flash = e2 - e1
    assert e3 - e2 == pytest.approx(one_flash, rel=1e-5)
    mat_two_flashes = e1 - one_flash
    assert 0 < mat_two_flashes < 0.2 * one_flash
    e2 = 2 * one_flash
    # The tee: 3 and 4 flashes.
    tee_y = round(rest.y_px + rest.outline_r_px + 6)
    tee_x = round(rest.x_px)
    t1, t2 = float(f1.electrons["a"][tee_y, tee_x]), float(f2.electrons["a"][tee_y, tee_x])
    assert t1 > 0 and t2 / t1 == pytest.approx(4 / 3, rel=1e-6)
    # A moving ball image: one flash only.
    mv = f2.truth.moving()[-1].images["a"]
    peak_moving = float(
        f2.electrons["a"][
            int(mv.y_px) - 30 : int(mv.y_px) + 30, int(mv.x_px) - 30 : int(mv.x_px) + 30
        ].max()
    )
    # The brightest part of the ball at rest (toward the strobe) with 3 flashes.
    r_ = rest.outline_r_px
    win = f3.electrons["a"][
        int(rest.y_px - 0.9 * r_) : int(rest.y_px + 0.5 * r_),
        int(rest.x_px - 0.9 * r_) : int(rest.x_px - 0.4 * r_),
    ]
    assert float(win.max()) > 2.5 * peak_moving
    img = f2.images["a"]
    # With 2 flashes before the launch the ball at rest is saturated (a part of it).
    assert (
        int(
            img[
                int(rest.y_px - 0.9 * r_) : int(rest.y_px + 0.5 * r_),
                int(rest.x_px - 0.9 * r_) : int(rest.x_px - 0.4 * r_),
            ].max()
        )
        == 255
    )
    assert img[tee_y, tee_x] == 255
    assert (
        int(img[int(mv.y_px) - 30 : int(mv.y_px) + 30, int(mv.x_px) - 30 : int(mv.x_px) + 30].max())
        < 255
    )


def test_strobe_light_falls_off_with_the_square_of_the_distance() -> None:
    """A ball at 0.7 m gets about one half of the light of a ball at 0.5 m."""
    rig = stereo_rig(0.10)
    strobe = Strobe(position_unit_m=np.zeros(3))
    peaks = {}
    for d in (0.5, 0.7):
        g = place_unit(d, height_m=0.03, look_at_fixture_m=(0.0, 0.0, 0.03))
        shot = ShotSpec(60.0, 12.0, 0.0, 10_000.0)
        flashes = FlashPattern(first_us=1_000, count=1).flashes()
        fr = render_frames(_ball_only(shot, g, strobe), rig, flashes, seed=None)
        peaks[d] = float(fr.electrons["a"].max())
        c = float(np.linalg.norm(shot.p0_unit_m(g)))
        expected = 0.9 * E_REF * 12 * (0.5 / (c - BALL_RADIUS_M)) ** 2
        assert peaks[d] == pytest.approx(expected, rel=2e-3)
    assert peaks[0.7] / peaks[0.5] == pytest.approx(0.5, abs=0.03)


def test_strobe_at_one_side_shades_the_ball() -> None:
    """The side of the ball toward the strobe is brighter; the far edge is dark."""
    rig = stereo_rig(0.10)
    g = place_unit(0.6)
    shot = ShotSpec(60.0, 12.0, 0.0, 10_000.0)
    strobe = Strobe(position_unit_m=np.array([-0.25, -0.05, 0.0]))  # to the left of camera A
    flashes = FlashPattern(first_us=1_000, count=1).flashes()
    fr = render_frames(_ball_only(shot, g, strobe), rig, flashes, seed=None)
    proj = project_ball(rig, "a", shot.p0_unit_m(g))
    img = fr.electrons["a"]
    cx, cy, r = round(proj.x_px), round(proj.y_px), proj.outline_r_px
    left = img[cy - 5 : cy + 5, int(cx - 0.8 * r) : int(cx - 0.6 * r)].mean()
    right = img[cy - 5 : cy + 5, int(cx + 0.6 * r) : int(cx + 0.8 * r)].mean()
    assert left > 1.5 * right > 0


def test_occlusion_by_depth_and_new_objects_through_the_interface() -> None:
    """A new object needs only the object interface. The nearest object hides the others,
    in any order of the list."""

    @dataclasses.dataclass(frozen=True)
    class Disc:
        """A static sphere (for example a second ball) between the camera and the ball."""

        centre: np.ndarray
        radius_m: float = 0.01
        albedo: float = 0.3
        name: str = "disc"
        static: bool = True

        def moves(self, t0_us: float, t1_us: float) -> bool:
            return False

        def bounds(self, rig, cam, t0_us, t1_us):
            pts = (
                self.centre
                + np.array([[s1, s2, s3] for s1 in (-1, 1) for s2 in (-1, 1) for s3 in (-1, 1)])
                * self.radius_m
            )
            return rect_of_points_3d(rig, cam, pts)

        def intersect(self, origin, dirs, t_us) -> Hit:
            d, n = sphere_hit(origin, dirs, self.centre[None, :], self.radius_m)
            return Hit(d, n, np.full(dirs.shape[0], self.albedo))

    rig = stereo_rig(0.10)
    g = place_unit(0.6)
    shot = ShotSpec(60.0, 12.0, 0.0, 10_000.0)
    p0 = shot.p0_unit_m(g)
    disc = Disc(p0 * 0.8)  # on the line of sight of camera A, nearer
    assert isinstance(disc, SceneObject)
    flashes = FlashPattern(first_us=1_000, count=1).flashes()
    ball = Ball(shot.flight(g))
    proj = project_ball(rig, "a", p0)
    for objects in ((ball, disc), (disc, ball)):
        fr = render_frames(Scene(objects), rig, flashes, seed=None, settings=FLAT)
        v = float(fr.electrons["a"][round(proj.y_px), round(proj.x_px)])
        assert v == pytest.approx(0.3 * E_REF * 12, rel=1e-6)


def test_expose_noise_saturation_and_bits() -> None:
    sensor = SensorModel()
    rng = np.random.default_rng(7)
    e = np.full((200, 200), 4000.0, dtype=np.float32)
    dn = expose(e, sensor, rng).astype(np.float64)
    assert dn.mean() == pytest.approx(4000 * sensor.gain_dn_per_e, abs=0.05)
    expected_sd = math.sqrt(4000 + sensor.read_noise_e**2) * sensor.gain_dn_per_e
    # Rounding to whole grey levels adds 1/12 DN^2.
    assert dn.std() == pytest.approx(math.sqrt(expected_sd**2 + 1 / 12), rel=0.05)
    assert expose(np.full((4, 4), 50_000.0), sensor, rng).max() == 255
    assert expose(np.zeros((4, 4)), sensor, None).max() == 0
    assert expose(e, sensor, None).dtype == np.uint8
    assert sensor.saturation_e == pytest.approx(9000.0)
    with pytest.raises(ValueError):
        SensorModel(bit_depth=10)


def test_same_seed_same_bytes() -> None:
    rig = stereo_rig(
        0.10,
        camera=CameraModel(cx_px=319.5, cy_px=199.5, width_px=640, height_px=400),
        sensor=SensorModel(width_px=640, height_px=400),
    )
    g = place_unit(0.6)
    shot = ShotSpec(55.0, 14.0, 1.0, 50_000.0)
    pattern = pattern_around_launch(shot.launch_us, before=1, after=2, period_us=1000)
    a = render_shot(shot, g, rig, pattern, seed=42)
    b = render_shot(shot, g, rig, pattern, seed=42, renderer=Renderer(rig))
    c = render_shot(shot, g, rig, pattern, seed=43)
    for cam in ("a", "b"):
        assert a.images[cam].tobytes() == b.images[cam].tobytes()
        assert a.images[cam].tobytes() != c.images[cam].tobytes()
    assert a.images["a"].tobytes() != a.images["b"].tobytes()


def test_full_stereo_shot_and_speed() -> None:
    """One 1280 x 800 stereo shot with the ball, the tee and the mat: two 8-bit frames with a
    ball image for each flash, and the render time. The time is the best of up to 3 renders
    (the next render is made only when the time is above the limit): on a busy computer one
    render can be slow."""
    rig = stereo_rig(0.10)
    g = place_unit(0.6)
    shot = ShotSpec(60.0, 12.0, 2.5, 48_213_000.0, spin_rate_rpm=3000.0, spin_axis_deg=5.0)
    pattern = pattern_around_launch(shot.launch_us, before=1, after=3)
    renderer = Renderer(rig)
    render_shot(shot, g, rig, pattern, seed=1, renderer=renderer)  # fills the ray cache
    elapsed = math.inf
    for _ in range(3):
        t0 = time.perf_counter()
        frames = render_shot(shot, g, rig, pattern, seed=1, renderer=renderer)
        elapsed = min(elapsed, time.perf_counter() - t0)
        if elapsed < 3.0:
            break
    print(f"render time of one 1280 x 800 stereo shot: {elapsed:.3f} s")
    assert elapsed < 3.0  # about 0.5 s on the development machine
    assert frames.truth is not None
    assert frames.truth.data.spin_rate_rpm == pytest.approx(3000.0)
    for cam in ("a", "b"):
        img = frames.images[cam]
        assert img.shape == (800, 1280) and img.dtype == np.uint8
        for ft in frames.truth.moving():
            p = ft.images[cam]
            # Each moving image is visible and bright at its centre.
            assert p.visible
            assert img[round(p.y_px), round(p.x_px)] > 60
        # The sky above the ball is dark: the cameras see only the strobe light.
        assert img[:40].mean() < 5
