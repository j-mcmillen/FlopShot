"""Synthetic camera and scene model: the two frames of a shot with known shot data.

Task V2-T1 (issue #69) of vision-plan.md, milestone "Vision 2". Later tasks build on it:
the session writer (V2-T2, #70), more objects (V2-T3, #71), shot sets (V2-T4, #72), the
benchmark (V2-T5, #73), the camera geometry study (V2-T6, #74) and the session player
(V2-T7, #131). The package does not import Qt. It uses NumPy only (OpenCV is not necessary).

Frames, signs and names: vision-frames.md (binding) and vision-design.md section 6.

Modules
-------

``constants``
    The constants of vision-design.md section 6.2 and the strobe rules of controller-link.md
    section 7.7.
``camera``
    ``CameraModel`` (lens: the fields of vision-design.md section 6.5; distortion in the order
    of OpenCV k1, k2, p1, p2, k3), ``SensorModel`` (size, pixel pitch, full well, gain, read
    noise, 8 bits), ``StereoRig`` (two cameras; ``R_unit_cam_b``, ``t_unit_cam_b`` of
    vision-frames.md section 5.2; unit frame = camera frame A), ``stereo_rig()``.
``geometry``
    ``SessionGeometry`` (``R_unit_fixture``, ``t_unit_fixture``: vision-frames.md sections 6
    and 7) and ``place_unit()`` (distance 0.5 m to 0.7 m, height, position along the target
    line, hand of the player).
``flash``
    ``Flash`` (vision-design.md section 6.3) and ``FlashPattern`` (1 to 16 flashes, equal
    period or offsets, width; controller time in microseconds), ``pattern_around_launch()``.
``flight``
    ``ShotSpec`` (ball speed, launch angles, spin, ball position, launch time, gravity, drag),
    ``BallFlight`` (positions in the unit frame), ``shot_data()`` (the formulas of
    vision-frames.md section 8), ``launch_velocity_target()``, ``spin_vector_target()``.
``projection``
    ``project_ball()``: the exact image of the ball without a render (the truth in image
    coordinates): the image of the centre and the silhouette (ellipse, outline circle).
``scene``
    The object interface ``SceneObject``, ``Hit``, ``Strobe``, ``Scene`` and the objects of
    this task: ``Ball``, ``Tee``, ``Mat``.
``render``
    ``Renderer`` (the renderer core), ``RenderSettings``, ``expose()`` (noise and 8 bits).
``shot``
    ``shot_truth()``, ``build_scene()``, ``render_frames()``, ``render_shot()``.

Time line of a shot
-------------------

Times are microseconds of the controller clock. The flashes of the frame come from a
``FlashPattern``. The image time of a flash is ``start_us + width_us / 2``. Before
``ShotSpec.launch_us`` the ball is at rest at ``p0_unit``. Thus the ball at rest gets the light
of each flash before the launch (vision-design.md section 5). After the launch the ball moves;
each flash gives one ball image with motion blur over the flash width.

Object interface (for task V2-T3)
---------------------------------

A scene is a list of objects and one strobe. Each object has these members (``SceneObject``
in ``scene``):

- ``name: str``, ``static: bool`` (the same position for the full exposure, for example the
  mat, the tee and a background),
- ``moves(t0_us, t1_us) -> bool`` (motion blur is necessary in this time),
- ``bounds(rig, cam, t0_us, t1_us) -> Rect | None`` (the pixel rectangle of the object in this
  time),
- ``intersect(origin, dirs, t_us) -> Hit`` (distance, normal and albedo for each ray at the
  time of each ray).

Light: each flash lights each object at the time of the flash. A static object gets the light
of all the flashes. An object that is not static is cast again for each flash, at the times of
that flash. Occlusion: for each ray, the nearest hit of all the objects. A new object (club
head, legs and shoes, a marked ball, the calibration fixture, a flat target, a background)
needs only a new class with these members, in ``Scene.objects`` (or ``extra=`` of
``render_shot``; a different ball object goes in ``ball=``). See the text of ``scene`` and
``render``. Task V2-T3 put these objects in the package ``flopshot.synth.objects``.

Example::

    from flopshot.synth import (ShotSpec, pattern_around_launch, place_unit, render_shot,
                                stereo_rig)

    rig = stereo_rig(baseline_m=0.10)
    geometry = place_unit(0.6)
    shot = ShotSpec(ball_speed_mps=60.0, vla_deg=12.0, hla_deg=2.5, launch_us=48_213_000.0)
    pattern = pattern_around_launch(shot.launch_us, before=1, after=3)
    frames = render_shot(shot, geometry, rig, pattern, seed=1)
    frames.images["a"]                 # uint8 (800, 1280)
    frames.truth.flashes[1].images["a"].x_px   # the true ball centre in camera A
"""

from __future__ import annotations

from flopshot.synth.camera import (
    CAMERAS,
    Cam,
    CameraModel,
    SensorModel,
    StereoRig,
    stereo_rig,
)
from flopshot.synth.constants import (
    BALL_RADIUS_M,
    DISTANCE_MAX_M,
    DISTANCE_MIN_M,
    FOCAL_NOMINAL_PX,
    GRAVITY_MPS2,
    IMAGE_HEIGHT_PX,
    IMAGE_WIDTH_PX,
)
from flopshot.synth.flash import Flash, FlashPattern, pattern_around_launch
from flopshot.synth.flight import (
    BallFlight,
    DragModel,
    ShotData,
    ShotSpec,
    launch_velocity_target,
    shot_data,
    spin_vector_target,
)
from flopshot.synth.geometry import (
    SessionGeometry,
    nominal_R_unit_fixture,
    place_unit,
)
from flopshot.synth.projection import BallProjection, Ellipse, project_ball, project_sphere
from flopshot.synth.render import Renderer, RenderSettings, camera_rng, expose
from flopshot.synth.scene import Ball, Hit, Mat, Rect, Scene, SceneObject, Strobe, Tee
from flopshot.synth.shot import (
    FlashTruth,
    ShotTruth,
    SynthFrames,
    build_scene,
    render_frames,
    render_shot,
    shot_truth,
)

__all__ = [
    "BALL_RADIUS_M",
    "CAMERAS",
    "DISTANCE_MAX_M",
    "DISTANCE_MIN_M",
    "FOCAL_NOMINAL_PX",
    "GRAVITY_MPS2",
    "IMAGE_HEIGHT_PX",
    "IMAGE_WIDTH_PX",
    "Ball",
    "BallFlight",
    "BallProjection",
    "Cam",
    "CameraModel",
    "DragModel",
    "Ellipse",
    "Flash",
    "FlashPattern",
    "FlashTruth",
    "Hit",
    "Mat",
    "Rect",
    "RenderSettings",
    "Renderer",
    "Scene",
    "SceneObject",
    "SensorModel",
    "SessionGeometry",
    "ShotData",
    "ShotSpec",
    "ShotTruth",
    "StereoRig",
    "Strobe",
    "SynthFrames",
    "Tee",
    "build_scene",
    "camera_rng",
    "expose",
    "launch_velocity_target",
    "nominal_R_unit_fixture",
    "pattern_around_launch",
    "place_unit",
    "project_ball",
    "project_sphere",
    "render_frames",
    "render_shot",
    "shot_data",
    "shot_truth",
    "spin_vector_target",
    "stereo_rig",
]
