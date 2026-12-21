"""The image crop of one flying marked ball for one flash (marking pattern study, issue #102).

The crop comes from the renderer of ``flopshot.synth`` (``Renderer.render_electrons``) with a
scene that has only the marked ball (``MarkedBall``): no mat, no tee, no club. The renderer
gives the motion blur over the flash width (12 us: the ball moves AND turns during the flash)
and the anti-aliasing of the edges of the marks. The study then adds, as the camera geometry
study does (``flopshot.synth.lens_blur.blur_and_expose``), the Gaussian blur of the lens
(``lens_blur.psf_sigma_px`` for one focus at 0.583 m and F2.0: approximately 0.31 px) and the
shot noise and the read noise (8 bits).

Unit and light: the profile ``measured`` (the measured unit of the owner, with the lens
distortion) at the session distance. The strobe is the strobe of the enclosure (0.10 m below
the centre of the baseline, ``strobe_position(..., "enclosure")``) with the energy
of the rule of the camera geometry study: the brightest pixel of a moving WHITE ball image at
0.5 m is 220 grey levels without noise (``rendered.calibrate_strobe``). The same energy is
used at 0.7 m (the ball image is then darker, vision-design.md section 5).

Each flash is rendered alone: the images of the other flashes of the frame are not in the
crop. Two images of one frame touch below 2 R / dt (24.4 m/s at 1750 us); the study does not
include this overlap.

The truth of each image: ``R_unit_ball`` at the image time of the flash (the centre of the
flash) and the true circle of the ball image (``rendered.true_circle``: the circle of the
distorted outline).
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from flopshot.synth import lens_blur
from flopshot.synth.arrangement import strobe_position
from flopshot.synth.camera import Cam, StereoRig
from flopshot.synth.constants import IMAGE_HEIGHT_PX, IMAGE_WIDTH_PX
from flopshot.synth.flash import Flash, FlashPattern
from flopshot.synth.flight import ShotSpec
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects.marked import BallPattern, MarkedBall, make_marked_ball
from flopshot.synth.projection import project_ball
from flopshot.synth.render import Renderer, RenderSettings, camera_rng, expose
from flopshot.synth.scene import Scene, Strobe
from flopshot.synth.sets.profiles import PROFILES, Profile, pattern, unit
from flopshot.synth.study import optics, rendered
from flopshot.synth.study.montecarlo import FlashPlan
from flopshot.synth.study.unit import get_unit

PROFILE: Profile = PROFILES["measured"]
LAUNCH_US = 1_000_000.0
#: Pixels around the true circle in the crop.
CROP_MARGIN_PX = 8
#: The time between the flashes of the profile and the later values of issue #98 / #290.
DT_DEFAULT_US = PROFILE.period_us
DT_CHOICES_US = (1750, 3500, 4400, 8500)


@dataclass(frozen=True, slots=True, eq=False)
class Setup:
    """The unit at one distance: the rig, the session geometry, the strobe, the lens blur and a
    renderer (it keeps the rays of the pixels)."""

    distance_m: float
    rig: StereoRig
    geometry: SessionGeometry
    strobe: Strobe
    psf_sigma_px: float
    renderer: Renderer


@cache
def strobe_energy() -> float:
    """``e_per_us_at_ref`` of the enclosure strobe (the rule of the geometry study at 0.5 m)."""
    plan = FlashPlan(PROFILE.before, PROFILE.after, PROFILE.period_us, PROFILE.width_us)
    strobe = rendered.calibrate_strobe(get_unit("measured").placement(0.5), "enclosure", plan)
    return float(strobe.e_per_us_at_ref)


@cache
def setup(distance_m: float, supersample: int = 8, blur_samples: int = 8) -> Setup:
    rig, geometry = unit(PROFILE, distance_m)
    placement = get_unit("measured").placement(distance_m)
    pos = strobe_position(placement, "enclosure")
    strobe = Strobe(position_unit_m=pos, e_per_us_at_ref=strobe_energy())
    psf = lens_blur.psf_sigma_px(
        distance_m, optics.best_focus_m(0.5, 0.7), lens_blur.F_NUMBER_SELLER
    )
    settings = RenderSettings(supersample=supersample, blur_samples=blur_samples)
    return Setup(distance_m, rig, geometry, strobe, psf, Renderer(rig, settings))


@dataclass(frozen=True, slots=True)
class Circle:
    """A circle of a ball image in FULL image coordinates (pixels)."""

    x_px: float
    y_px: float
    r_px: float


@dataclass(frozen=True, slots=True, eq=False)
class BallImage:
    """The crop of one ball image and its truth.

    ``image``: 8-bit crop; pixel ``(row, col)`` of the crop is pixel ``(y0 + row, x0 + col)`` of
    the full image. ``circle``: the true circle (full image coordinates). ``R_unit_ball``: the
    true orientation at the image time of the flash. ``omega_unit_radps``: the true spin vector
    (unit frame). ``v_unit_mps``: the true velocity at the flash."""

    camera: Cam
    flash: int
    t_us: float
    image: np.ndarray
    x0: int
    y0: int
    circle: Circle
    R_unit_ball: np.ndarray
    omega_unit_radps: np.ndarray
    v_unit_mps: np.ndarray
    p_unit_m: np.ndarray


def in_view(c: Circle, margin_px: float = 2.0) -> bool:
    r = c.r_px + margin_px
    return (
        r - 0.5 <= c.x_px <= IMAGE_WIDTH_PX - 0.5 - r
        and r - 0.5 <= c.y_px <= IMAGE_HEIGHT_PX - 0.5 - r
    )


def with_r0(pat: BallPattern, r0: np.ndarray) -> BallPattern:
    """The pattern with the orientation at rest ``r0`` (3, 3)."""
    rows = tuple(tuple(float(v) for v in row) for row in np.asarray(r0, dtype=np.float64))
    return dataclasses.replace(pat, R0_unit_ball=rows)


def flash_pattern(first_after_us: float, after: int, dt_us: int) -> FlashPattern:
    """``after`` flashes after the launch (no flash before it: the ball at rest is not used),
    ``dt_us`` apart, the first at ``first_after_us`` after the launch (image time)."""
    return pattern(PROFILE, LAUNCH_US, first_after_us, before=0, after=after, period_us=dt_us)


def render_flash(
    su: Setup,
    ball: MarkedBall,
    cam: Cam,
    flash: Flash,
    *,
    noise_seed: int | None,
) -> BallImage | None:
    """The crop of the ball image of one flash, or None if the ball image is not fully in the
    image (with 2 px)."""
    p, v = ball.flight.state_unit(np.array([float(flash.t_us)]))
    p, v = p[0], v[0]
    pr = project_ball(su.rig, cam, p, ball.radius_m)
    tc = rendered.true_circle(pr, su.rig.model(cam))
    circle = Circle(tc.x_px, tc.y_px, tc.r_px)
    if not in_view(circle):
        return None
    scene = Scene((ball,), su.strobe)
    e = su.renderer.render_electrons(scene, cam, (flash,))
    half = int(np.ceil(circle.r_px)) + CROP_MARGIN_PX
    x0 = max(0, int(round(circle.x_px)) - half)
    y0 = max(0, int(round(circle.y_px)) - half)
    x1 = min(IMAGE_WIDTH_PX, int(round(circle.x_px)) + half + 1)
    y1 = min(IMAGE_HEIGHT_PX, int(round(circle.y_px)) + half + 1)
    crop_e = e[y0:y1, x0:x1].astype(np.float64)
    if su.psf_sigma_px > 0.0:
        crop_e = cv2.GaussianBlur(crop_e, (0, 0), sigmaX=su.psf_sigma_px, sigmaY=su.psf_sigma_px)
    rng = None if noise_seed is None else camera_rng(noise_seed, cam)
    img = expose(crop_e, su.rig.sensor(cam), rng)
    return BallImage(
        cam,
        int(flash.flash),
        float(flash.t_us),
        img,
        x0,
        y0,
        circle,
        ball.orientation(float(flash.t_us)),
        np.asarray(ball.omega_unit_radps, dtype=np.float64),
        v,
        p,
    )


@dataclass(frozen=True, slots=True, eq=False)
class ShotImages:
    """The ball images of one shot in one camera (the flashes in the view, in time order)."""

    shot: ShotSpec
    ball: MarkedBall
    camera: Cam
    dt_us: int
    images: tuple[BallImage, ...]


def render_shot(
    su: Setup,
    shot: ShotSpec,
    pat: BallPattern,
    r0: np.ndarray,
    cam: Cam,
    *,
    first_after_us: float,
    dt_us: int = DT_DEFAULT_US,
    after: int | None = None,
    noise_seed: int | None,
) -> ShotImages:
    """The consecutive flashes of one shot after the launch (``after``: the number of flashes,
    None: the profile, 6), ``dt_us`` apart. ``pat``: the pattern of the RENDERED ball (it can be
    a moved copy of the nominal pattern); ``r0``: ``R0_unit_ball``. Only the ball images that
    are fully in the image are returned. ``noise_seed``: None for no noise; else each flash has
    its own noise (seed + flash index)."""
    n_after = PROFILE.after if after is None else after
    ball = make_marked_ball(shot, su.geometry, with_r0(pat, r0))
    fp = flash_pattern(first_after_us, n_after, dt_us)
    out = []
    for k, f in enumerate(fp.flashes()):
        seed = None if noise_seed is None else noise_seed + 7919 * k
        bi = render_flash(su, ball, cam, f, noise_seed=seed)
        if bi is not None:
            out.append(bi)
    return ShotImages(shot, ball, cam, int(dt_us), tuple(out))
