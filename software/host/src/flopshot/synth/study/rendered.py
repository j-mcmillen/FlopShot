"""Centre errors on RENDERED images, and the shot values from them (study only).

The renderer of ``flopshot.synth`` makes the frames (motion blur over the flash, Lambert light
from one strobe at the side of each line of sight, shot noise and read noise, 8 bits). The
study adds a Gaussian blur of the lens (``optics.psf_sigma_px``) to the signal before the noise.
The REFERENCE estimator of ``estimator`` (not the first detector) measures each ball image.

Truth of a centre: the centre of the ellipse of the outline at the image time of the flash
(``BallProjection.ellipse``). For a rig with lens distortion (the measured unit) the truth is
the circle of the distorted outline in the raw image (``BallProjection.outline_x_px``,
``outline_y_px``, ``outline_r_px``; function ``true_circle``). The estimator gives the circle
of the outline; vision-design.md
section 8.3 step 1 then corrects the difference between the ellipse centre and the image of
the centre of the sphere. Thus "the centre error" is the estimated circle centre minus the
ellipse centre. The end-to-end values (``E2E``) use the corrected centres, the triangulation
and the fit of ``stereo`` and compare the shot values with the truth.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from flopshot.synth.camera import CAMERAS, Cam, CameraModel
from flopshot.synth.constants import GRAVITY_MPS2, IMAGE_HEIGHT_PX, IMAGE_WIDTH_PX
from flopshot.synth.flash import FlashPattern
from flopshot.synth.flight import ShotSpec
from flopshot.synth.objects import make_fixture, render_calibration_frames
from flopshot.synth.projection import BallProjection, project_ball
from flopshot.synth.render import Renderer, RenderSettings, camera_rng, expose
from flopshot.synth.scene import Strobe
from flopshot.synth.shot import build_scene, render_frames, shot_truth
from flopshot.synth.study import stereo
from flopshot.synth.study.arrangement import Placement
from flopshot.synth.study.estimator import CentreEstimator, estimate_circle
from flopshot.synth.study.montecarlo import FlashPlan, ShotClass

#: The brightest pixel of a moving ball image at 0.5 m (first value of the study: no
#: saturation of a moving ball image at the near end of the range, vision-design.md 10.1 flag
#: ``saturated``).
PEAK_TARGET_DN = 220.0
#: The strobe between the two cameras, this distance above the optical centres (first value).
STROBE_ABOVE_M = 0.05
#: The strobe of the enclosure (camera bar of pull request #183, hardware/enclosure/README.md):
#: approximately this distance below the centre of the baseline (issue #188).
STROBE_BELOW_M = 0.10
LAUNCH_US = 1_000_000.0


def strobe_position(placement: Placement, mode: str) -> np.ndarray:
    """``"centre"``: at the centre of the baseline, ``STROBE_ABOVE_M`` above it. ``"side"``:
    0.10 m from camera A away from camera B and 0.08 m above it (the default of
    ``flopshot.synth.scene.Strobe``). ``"enclosure"``: at the centre of the baseline,
    ``STROBE_BELOW_M`` below it (in the plane of the optical centres)."""
    # The cameras of an arrangement are level: up is -y of camera A.
    level = placement.up_unit_m is None
    up = np.array([0.0, -1.0, 0.0]) if level else placement.up_unit_m
    if mode == "centre":
        return 0.5 * placement.rig.t_unit_cam_b + STROBE_ABOVE_M * up
    if mode == "enclosure":
        return 0.5 * placement.rig.t_unit_cam_b - STROBE_BELOW_M * up
    if mode == "side":
        return np.array([-0.10, -0.08, 0.0])
    raise ValueError(f"unknown strobe mode {mode!r}")


def calibrate_strobe(placement: Placement, mode: str, plan: FlashPlan) -> Strobe:
    """A strobe whose brightest moving ball pixel is ``PEAK_TARGET_DN`` for a ball on the
    target line at the centre of the common view of ``placement`` (no noise)."""
    pos = strobe_position(placement, mode)
    base = Strobe(position_unit_m=pos, e_per_us_at_ref=700.0)
    shot = ShotSpec(ball_speed_mps=35.0, vla_deg=0.0, hla_deg=0.0, launch_us=LAUNCH_US)
    x_c = placement.view_centre_x_m
    t_us = LAUNCH_US + x_c / 35.0 * 1e6
    pattern = FlashPattern(first_us=int(round(t_us)), count=1, width_us=plan.width_us)
    scene = build_scene(shot, placement.geometry, strobe=base, tee=False, mat=False)
    fr = render_frames(scene, placement.rig, pattern.flashes(), seed=None)
    sensor = placement.rig.sensor("a")
    peak = max(float(fr.electrons[c].max()) for c in CAMERAS)
    target_e = PEAK_TARGET_DN / sensor.gain_dn_per_e
    return Strobe(position_unit_m=pos, e_per_us_at_ref=700.0 * target_e / peak)


def blur_and_expose(
    electrons: np.ndarray, sigma_px: float, placement: Placement, cam: Cam, seed: int
) -> np.ndarray:
    e = electrons.astype(np.float64)
    if sigma_px > 0.0:
        e = cv2.GaussianBlur(e, (0, 0), sigmaX=sigma_px, sigmaY=sigma_px)
    return expose(e, placement.rig.sensor(cam), camera_rng(seed, cam))


@dataclass(frozen=True, slots=True)
class TrueCircle:
    """The true circle of a ball image in the raw image (pixels)."""

    x_px: float
    y_px: float
    r_px: float


def true_circle(pr: BallProjection, model: CameraModel) -> TrueCircle:
    """The truth of the circle of a ball image. Without lens distortion: the centre of the
    ellipse of the outline and ``nominal_r_px``. With lens distortion: the circle of the
    distorted outline (the definition of the synthetic truth, ``flopshot.synth.projection``)."""
    if model.has_distortion:
        return TrueCircle(pr.outline_x_px, pr.outline_y_px, pr.outline_r_px)
    return TrueCircle(pr.ellipse.x_px, pr.ellipse.y_px, pr.nominal_r_px)


def _in_view(x: float, y: float, r: float) -> bool:
    return r - 0.5 <= x <= IMAGE_WIDTH_PX - 0.5 - r and r - 0.5 <= y <= IMAGE_HEIGHT_PX - 0.5 - r


@dataclass(frozen=True, slots=True)
class ImageError:
    camera: str
    true_x_px: float
    true_y_px: float
    true_r_px: float
    dx_px: float
    dy_px: float
    dr_px: float
    rms_px: float
    n_points: int
    peak_dn: int
    mean_dn: float


@dataclass(frozen=True, slots=True)
class ShotError:
    n_used: int
    speed_pct: float
    vla_deg: float
    hla_deg: float


def moving_ball(
    placement: Placement,
    shot_class: ShotClass,
    plan: FlashPlan,
    *,
    shots: int,
    seed: int,
    strobe: Strobe,
    psf_sigma_px: float,
    settings: RenderSettings | None = None,
    estimator: CentreEstimator | None = None,
) -> tuple[list[ImageError], list[ShotError]]:
    """Render ``shots`` shots of the class with the moving images of ``plan`` (only the
    flashes after the launch: no ball at rest in the frame, no tee) and measure each ball
    image that is fully in the image. The mat is in the scene. ``estimator``: in place of the
    reference estimator (``None``), for example the first detector (issue #188)."""
    rng = np.random.default_rng(seed)
    renderer = Renderer(placement.rig, settings or RenderSettings())
    rig, geom = placement.rig, placement.geometry
    g_u = geom.dir_to_unit(np.array([0.0, 0.0, -GRAVITY_MPS2]))
    img_err: list[ImageError] = []
    shot_err: list[ShotError] = []
    for _ in range(shots):
        shot = ShotSpec(
            ball_speed_mps=shot_class.speed_mps,
            vla_deg=float(rng.uniform(*shot_class.vla_deg)),
            hla_deg=float(rng.uniform(*shot_class.hla_deg)),
            launch_us=LAUNCH_US,
        )
        phase_us = float(rng.uniform(0.05, 0.95)) * plan.period_us
        first = int(round(LAUNCH_US + phase_us - plan.width_us / 2.0))
        pattern = FlashPattern(
            first_us=first, count=plan.after, period_us=plan.period_us, width_us=plan.width_us
        )
        scene = build_scene(shot, geom, strobe=strobe, tee=False, mat=True)
        fr = render_frames(scene, rig, pattern.flashes(), seed=None, renderer=renderer)
        noise_seed = int(rng.integers(0, 2**31 - 1))
        images = {
            c: blur_and_expose(fr.electrons[c], psf_sigma_px, placement, c, noise_seed)
            for c in CAMERAS
        }
        truth = shot_truth(shot, geom, rig, pattern)
        pts: dict[str, list[tuple[float, float]]] = {"a": [], "b": []}
        times = []
        for ft in truth.flashes:
            got = {}
            for c in CAMERAS:
                pr = ft.images[c]
                e_true = true_circle(pr, rig.model(c))
                r_true = e_true.r_px
                if not _in_view(e_true.x_px, e_true.y_px, r_true + 2.0):
                    continue
                if estimator is None:
                    est = estimate_circle(images[c], (e_true.x_px, e_true.y_px), r_true)
                else:
                    est = estimator(
                        images[c],
                        (e_true.x_px, e_true.y_px),
                        r_true,
                        camera=c,
                        flashes=plan.after,
                    )
                if not est.ok:
                    continue
                y0, y1 = int(max(0, e_true.y_px - r_true)), int(e_true.y_px + r_true + 1)
                x0, x1 = int(max(0, e_true.x_px - r_true)), int(e_true.x_px + r_true + 1)
                sub = images[c][y0:y1, x0:x1].astype(np.float64)
                yy, xx = np.mgrid[y0:y1, x0:x1]
                inside = (xx - e_true.x_px) ** 2 + (yy - e_true.y_px) ** 2 <= (0.8 * r_true) ** 2
                img_err.append(
                    ImageError(
                        c,
                        e_true.x_px,
                        e_true.y_px,
                        r_true,
                        est.x_px - e_true.x_px,
                        est.y_px - e_true.y_px,
                        est.r_px - r_true,
                        est.rms_px,
                        est.n_points,
                        int(sub.max()),
                        float(sub[inside].mean()),
                    )
                )
                got[c] = stereo.sphere_corrected_centre(rig, c, est.x_px, est.y_px, est.r_px)
            if len(got) == 2:
                for c in CAMERAS:
                    pts[c].append((float(got[c][0]), float(got[c][1])))
                times.append((ft.flash.t_us - LAUNCH_US) * 1e-6)
        if len(times) >= 2:
            xa = np.array(pts["a"])
            xb = np.array(pts["b"])
            p = stereo.triangulate(rig, xa, xb)
            cov = stereo.position_cov(rig, p, 0.25)
            _, v, _ = stereo.fit_velocity(
                np.array([times]), p[None], cov[None], np.ones((1, len(times)), bool), g_u
            )
            s_e, a_e, h_e = stereo.shot_values(v @ geom.R_unit_fixture)
            s_0, a_0, h_0 = stereo.shot_values(shot.v_target_mps()[None])
            shot_err.append(
                ShotError(
                    len(times),
                    float(100.0 * (s_e[0] - s_0[0]) / s_0[0]),
                    float(a_e[0] - a_0[0]),
                    float(h_e[0] - h_0[0]),
                )
            )
    return img_err, shot_err


def _down_direction_deg(placement: Placement, cam: Cam, p_unit: np.ndarray) -> float:
    """The image direction of the scene down direction (fixture -Z) at a ball."""
    down = placement.geometry.dir_to_unit(np.array([0.0, 0.0, -0.02]))
    a = placement.rig.project(cam, p_unit[None])[0]
    b = placement.rig.project(cam, (p_unit + down)[None])[0]
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))


@dataclass(frozen=True, slots=True)
class FixtureBallError:
    camera: str
    ball: str
    frames: int
    dx_px: float
    dy_px: float
    dr_px: float
    dx_corr_px: float
    dy_corr_px: float
    peak_dn: int


def fixture_balls(
    placement: Placement,
    strobe: Strobe,
    *,
    frames: int,
    seed: int,
    psf_sigma_px: float,
    width_us: int,
    settings: RenderSettings | None = None,
    estimator: CentreEstimator | None = None,
) -> list[FixtureBallError]:
    """Render the calibration fixture (``make_fixture``, the example definition of
    calibration-fixture-spec.md section 13.3) and measure each ball in the mean of ``frames``
    calibration frames (section 14.2 step 1) with the reference estimator. The sector of 120
    degrees around the scene down direction gives no edge points (section 14.2 step 3).

    ``dx_px``, ``dy_px``: circle centre minus ellipse centre (the fit part). ``dx_corr_px``,
    ``dy_corr_px``: the centre after the correction of the sphere image (vision-design.md 8.3
    step 1, calibration-fixture-spec.md 14.2 step 4) minus the image of the true centre: the
    "total" error of requirement FX-1 (without the errors of the camera calibration).

    ``estimator``: in place of the reference estimator (``None``), with the same arguments
    (issue #188). It gets the mean of the frames (float values)."""
    fixture = make_fixture(placement.geometry)
    renderer = Renderer(placement.rig, settings or RenderSettings())
    cal = render_calibration_frames(
        fixture,
        placement.rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=width_us,
        seed=None,
        strobe=strobe,
        renderer=renderer,
    )[0]
    out: list[FixtureBallError] = []
    for cam in CAMERAS:
        acc = np.zeros((IMAGE_HEIGHT_PX, IMAGE_WIDTH_PX))
        for k in range(frames):
            acc += blur_and_expose(cal.electrons[cam], psf_sigma_px, placement, cam, seed + k)
        mean = acc / frames
        for name in fixture.definition.ball_names:
            p_u = fixture.ball_unit_m(name)
            pr = project_ball(placement.rig, cam, p_u, fixture.radii_m[name])
            e = true_circle(pr, placement.rig.model(cam))
            if not _in_view(e.x_px, e.y_px, e.r_px + 2.0):
                continue
            kwargs = {
                "n_rays": 128,
                "exclude_dir_deg": _down_direction_deg(placement, cam, p_u),
                "exclude_half_deg": 60.0,
            }
            if estimator is None:
                est = estimate_circle(mean, (e.x_px, e.y_px), e.r_px, **kwargs)
            else:
                est = estimator(mean, (e.x_px, e.y_px), e.r_px, camera=cam, flashes=1, **kwargs)
            if not est.ok:
                continue
            cx, cy = stereo.sphere_corrected_centre(
                placement.rig, cam, est.x_px, est.y_px, est.r_px
            )
            y0, y1 = int(max(0, e.y_px - 10)), int(e.y_px + 11)
            x0, x1 = int(max(0, e.x_px - 10)), int(e.x_px + 11)
            out.append(
                FixtureBallError(
                    cam,
                    name,
                    frames,
                    est.x_px - e.x_px,
                    est.y_px - e.y_px,
                    est.r_px - e.r_px,
                    float(cx) - pr.x_px,
                    float(cy) - pr.y_px,
                    int(mean[y0:y1, x0:x1].max()),
                )
            )
    return out
