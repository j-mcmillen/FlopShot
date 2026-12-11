"""One synthetic shot: the truth and the two frames.

``shot_truth`` gives all the truth values without a render (cheap): the shot data, the session
geometry, the flashes, and for each flash the ball position (unit and target frame) and the
exact image of the ball in each camera (``BallProjection``). ``render_shot`` gives the two
8-bit frames and the same truth.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from flopshot.synth.camera import CAMERAS, Cam, StereoRig
from flopshot.synth.flash import Flash, FlashPattern
from flopshot.synth.flight import ShotData, ShotSpec, shot_data
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.projection import BallProjection, project_ball
from flopshot.synth.render import Renderer, RenderSettings, camera_rng, expose
from flopshot.synth.scene import Ball, Mat, Scene, SceneObject, Strobe, Tee


@dataclass(frozen=True, slots=True, eq=False)
class FlashTruth:
    """The ball at the image time of one flash (``flash.t_us``)."""

    flash: Flash
    at_rest: bool
    p_unit_m: np.ndarray
    p_target_m: np.ndarray
    v_unit_mps: np.ndarray
    images: dict[Cam, BallProjection]
    #: The image time is in the contact phase (the ball on the club face, not on the line of
    #: the free flight): from ``impact_us`` to ``separation_us``. False without a contact phase.
    in_contact: bool = False


@dataclass(frozen=True, slots=True, eq=False)
class ShotTruth:
    """All the truth values of one synthetic shot (input for ``truth.json``, task V2-T2)."""

    shot: ShotSpec
    data: ShotData
    v_target_mps: np.ndarray
    omega_target_radps: np.ndarray
    geometry: SessionGeometry
    rig: StereoRig
    pattern: FlashPattern
    p0_unit_m: np.ndarray
    p0_fixture_m: np.ndarray
    at_rest_images: dict[Cam, BallProjection]
    flashes: tuple[FlashTruth, ...]

    @property
    def launch_us(self) -> float:
        return float(self.shot.launch_us)

    @property
    def flash_us(self) -> list[int]:
        return self.pattern.flash_us()

    @property
    def impact_us(self) -> float:
        """The start of the contact (``launch_us`` without a contact phase)."""
        return float(self.shot.impact_us)

    def moving(self) -> tuple[FlashTruth, ...]:
        """The flashes with a moving ball image (the flash ends after the impact)."""
        return tuple(f for f in self.flashes if not f.at_rest)


def in_contact_phase(shot: ShotSpec, t_us: float) -> bool:
    """True if ``t_us`` is in the contact phase of the shot (``impact_us`` to
    ``separation_us``; never for a shot without a contact phase)."""
    return shot.contact_time_us > 0.0 and shot.impact_us <= t_us < shot.separation_us


def shot_truth(
    shot: ShotSpec, geometry: SessionGeometry, rig: StereoRig, pattern: FlashPattern
) -> ShotTruth:
    flight = shot.flight(geometry)
    p0 = flight.p0_unit_m
    radius = shot.ball_radius_m
    flashes = pattern.flashes()
    pos, vel = flight.state_unit(np.array([f.t_us for f in flashes]))
    truths = []
    for f, p, v in zip(flashes, pos, vel, strict=True):
        truths.append(
            FlashTruth(
                flash=f,
                at_rest=f.end_us <= shot.impact_us,
                in_contact=in_contact_phase(shot, f.t_us),
                p_unit_m=p,
                p_target_m=geometry.unit_to_target(p, p0),
                v_unit_mps=v,
                images={c: project_ball(rig, c, p, radius) for c in CAMERAS},
            )
        )
    v_t = shot.v_target_mps()
    w_t = shot.omega_target_radps()
    return ShotTruth(
        shot=shot,
        data=shot_data(v_t, w_t),
        v_target_mps=v_t,
        omega_target_radps=w_t,
        geometry=geometry,
        rig=rig,
        pattern=pattern,
        p0_unit_m=p0,
        p0_fixture_m=np.asarray(shot.ball_fixture_m, dtype=np.float64),
        at_rest_images={c: project_ball(rig, c, p0, radius) for c in CAMERAS},
        flashes=tuple(truths),
    )


def build_scene(
    shot: ShotSpec,
    geometry: SessionGeometry,
    *,
    strobe: Strobe | None = None,
    tee: bool = True,
    mat: bool = True,
    extra: tuple[SceneObject, ...] = (),
    ball: SceneObject | None = None,
) -> Scene:
    """The scene of task V2-T1: the ball, a simple tee and the mat, plus ``extra`` objects.

    ``ball``: the object of the ball of the shot. None: ``Ball`` (a plain white ball). A
    different ball object (for example a marked ball of task V2-T3) must have the flight of
    ``shot``: the truth comes from ``shot``.
    """
    objects: list[SceneObject] = [
        Ball(shot.flight(geometry), radius_m=shot.ball_radius_m) if ball is None else ball,
    ]
    bx, by, bz = shot.ball_fixture_m
    tee_radius = 0.0025
    if tee and bz - shot.ball_radius_m > 0.0:
        top = bz - math.sqrt(shot.ball_radius_m**2 - tee_radius**2)
        objects.append(Tee(geometry, bx, by, top, radius_m=tee_radius))
    if mat:
        objects.append(Mat(geometry))
    objects.extend(extra)
    return Scene(tuple(objects), strobe or Strobe())


@dataclass(frozen=True, slots=True, eq=False)
class SynthFrames:
    """The two frames of a shot: 8-bit images, the signal without noise, and the truth."""

    images: dict[Cam, np.ndarray]
    electrons: dict[Cam, np.ndarray]
    truth: ShotTruth | None = None
    flashes: tuple[Flash, ...] = field(default_factory=tuple)


def render_frames(
    scene: Scene,
    rig: StereoRig,
    flashes: tuple[Flash, ...],
    *,
    seed: int | None,
    settings: RenderSettings | None = None,
    renderer: Renderer | None = None,
) -> SynthFrames:
    """Render the two frames of any scene. ``seed=None``: no noise.

    ``renderer``: give the same renderer for many shots of one rig (it keeps the rays of the
    pixels). ``settings`` applies only when ``renderer`` is ``None``.
    """
    if renderer is not None and renderer.rig is not rig:
        raise ValueError("the renderer was made for a different rig")
    r = renderer or Renderer(rig, settings or RenderSettings())
    images: dict[Cam, np.ndarray] = {}
    electrons: dict[Cam, np.ndarray] = {}
    for cam in CAMERAS:
        e = r.render_electrons(scene, cam, flashes)
        electrons[cam] = e
        images[cam] = expose(e, rig.sensor(cam), None if seed is None else camera_rng(seed, cam))
    return SynthFrames(images, electrons, None, flashes)


def render_shot(
    shot: ShotSpec,
    geometry: SessionGeometry,
    rig: StereoRig,
    pattern: FlashPattern,
    *,
    seed: int | None,
    strobe: Strobe | None = None,
    tee: bool = True,
    mat: bool = True,
    extra: tuple[SceneObject, ...] = (),
    ball: SceneObject | None = None,
    settings: RenderSettings | None = None,
    renderer: Renderer | None = None,
) -> SynthFrames:
    """The two frames of a shot with the ball, the tee and the mat, and the truth.
    ``ball``: see ``build_scene``."""
    scene = build_scene(shot, geometry, strobe=strobe, tee=tee, mat=mat, extra=extra, ball=ball)
    flashes = pattern.flashes()
    frames = render_frames(scene, rig, flashes, seed=seed, settings=settings, renderer=renderer)
    return SynthFrames(
        frames.images, frames.electrons, shot_truth(shot, geometry, rig, pattern), flashes
    )
