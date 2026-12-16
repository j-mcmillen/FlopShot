"""How much does a dark mark cut the image of the ball into pieces? (issue #102, for #135)

The marking pattern study (issue #102) compares candidate patterns of the ball. This module
answers one question of the study: do the finders of the capture app and the first detector of
the analysis still find a marked ball, and how much do the dark marks cut its bright image?
Issue #135 (marked balls in the capture app) needs the answer: the ball finder of the checks
(``ball_seen_a``, ``ball_seen_b``: they decide the automatic extension of the arm time) and the
tee watcher can fail when a dark mark cuts the ball image (vision-plan.md, the risks table,
"Marked balls in the capture app").

Scenes
------

For each pattern, each distance (``DISTANCES_M``), each camera and each orientation of the
ball, the unit of the profile ``measured``:

- ``tee``: the ball at rest on the tee, as the tee watcher sees it: watch frames with one watch
  flash of 12 us on each second frame (``flopshot.synth.objects.watch``), unlit frames between
  them. The tee watcher gets ``TEE_FRAMES`` frames (more than ``still_s``).
- ``rest``: the ball at rest in a shot frame (the flashes before the impact).
- ``flight``: each ball image in flight in the same shot frame (one flash, with the motion
  blur) that is fully inside the image.
- ``frame``: the full shot frame for the check ``ball_seen`` (the result of the check).

The same scene with a plain ball (no marks) is the reference (the columns ``*_plain``).

The render: the plain scene (with the mat and the tee) is rendered once for each distance. A
marked scene is the plain scene plus the difference of two renders of the ball only (the marked
ball less the plain ball). The renderer has no shadows and no light between objects, thus the
difference is only on the pixels of the ball, and the sum is the render of the marked scene.
The noise of the sensor is added after the sum (``flopshot.synth.render.expose``).

Orientations
------------

- ``random-NN``: uniform on SO(3), from ``--seed``. The same orientations for each pattern.
- ``worst-centre``, ``worst-pieces``, ``worst-outline``: the orientations with the most mark
  area in the centre of the ball image, with the smallest largest bright piece, and with the
  most mark area on the outline. A search over ``WORST_CANDIDATES`` random orientations on an
  orthographic image of the ball (``worst_orientations``; ``BallPattern.marked`` only). For the
  scenes ``tee`` and ``rest``: the worst orientation at rest, seen from camera A. For the scene
  ``flight``: a second render in which the image ``FLIGHT_WORST_IMAGE`` of camera A has the
  worst orientation (only that image gives a row).

Patterns come only through ``BallPattern``: by the names of
``flopshot.synth.objects.marked.candidate_names`` (``candidate_pattern``), and the names
``line-<w>mm`` (the kind ``"line"``, a band of ``w`` mm) and ``dots``, ``line``, ``logo``
(the kinds with their default size).
"""

from __future__ import annotations

import math
import zlib
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache

import numpy as np

from flopshot.synth.camera import CAMERAS, Cam, StereoRig
from flopshot.synth.constants import BALL_RADIUS_M
from flopshot.synth.flash import Flash, FlashPattern
from flopshot.synth.flight import ShotSpec
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects import marked as marked_module
from flopshot.synth.objects.marked import BallPattern, MarkedBall, make_marked_ball
from flopshot.synth.objects.watch import WatchBall, WatchBallObject, watch_scene
from flopshot.synth.projection import BallProjection, outline_points, project_ball
from flopshot.synth.render import Renderer, RenderSettings
from flopshot.synth.scene import Ball, Scene, SceneObject
from flopshot.synth.session import strobe_latency_us
from flopshot.synth.sets import profiles
from flopshot.synth.sets.build import fully_inside
from flopshot.synth.shot import ShotTruth, build_scene, render_frames, shot_truth

# --------------------------------------------------------------------------- the scenes

#: The unit: the measured unit of the owner and its flash pattern (8 flashes, 2 before the
#: impact).
PROFILE = "measured"
DISTANCES_M: tuple[float, ...] = (0.5, 0.7)
#: The shot: a full iron shot with back spin. The time of the first flash after the impact is
#: ``FIRST_AFTER_PHASE`` x the period (the moving images are separate from the ball at rest).
LAUNCH_US = 1_000_000.0
SHOT_SPEED_MPS = 60.0
SHOT_VLA_DEG = 12.0
SHOT_HLA_DEG = 0.0
SHOT_SPIN_RPM = 3000.0
FIRST_AFTER_PHASE = 0.8
#: The watch frames of the tee watcher (controller-link.md section 8.1, the values of the app):
#: 19 frames each second, a watch flash of 12 us on each second frame (frames 0, 2, 4 ...).
WATCH_HZ = 19
WATCH_FLASH_DIV = 2
WATCH_FLASH_WIDTH_US = 12
WATCH_FLASH_DELAY_US = 200
#: Watch frames for the tee watcher: 13 lit frames, 1.26 s (``still_s`` is 1 s).
TEE_FRAMES = 26
#: The watch frames are long before the launch: the ball is at rest.
WATCH_START_US = 0
#: The search region of the tee watcher fits in the crop of the watch frames: the crop is
#: ``TEE_CROP_SIDE`` x the ball radius (px) left, right and above the ball centre, and
#: ``TEE_CROP_DOWN`` x the radius below it, plus ``TEE_CROP_ADD_PX``.
TEE_CROP_SIDE = 3.6
TEE_CROP_DOWN = 5.6
TEE_CROP_ADD_PX = 12

SCENES: tuple[str, ...] = ("tee", "rest", "flight", "frame")

#: The worst orientations: candidates and the image of the search.
WORST_CANDIDATES = 2000
WORST_GRID = 64
#: The centre of the image of the ball for ``worst-centre``, as a fraction of the radius.
WORST_CENTRE_FRACTION = 0.35
#: The outline band for ``worst-outline``, as a fraction of the radius.
WORST_OUTLINE_FRACTION = 0.85
WORST_NAMES: tuple[str, ...] = ("worst-centre", "worst-pieces", "worst-outline")
#: The moving image (index in the moving images of the shot, from 0) that gets the worst
#: orientation in the flight render of a worst orientation.
FLIGHT_WORST_IMAGE = 1
#: The samples on the outline for ``outline_dark_share``, and their distance inside the outline.
OUTLINE_SAMPLES = 360
OUTLINE_INSET_PX = 2.0


# --------------------------------------------------------------------------- patterns


def pattern_names() -> tuple[str, ...]:
    """The candidate names of ``flopshot.synth.objects.marked`` (all patterns of the study)."""
    return tuple(marked_module.candidate_names())


def make_pattern(name: str, mark_albedo: float) -> BallPattern:
    """The pattern of ``name`` (see the module text) with the albedo ``mark_albedo``."""
    if name in pattern_names():
        return marked_module.candidate_pattern(name, mark_albedo=mark_albedo)
    if name in ("dots", "line", "logo"):
        return BallPattern(name, mark_albedo=mark_albedo)  # type: ignore[arg-type]
    if name.startswith("line-") and name.endswith("mm"):
        width_mm = float(name[len("line-") : -len("mm")])
        return BallPattern("line", size_m=width_mm / 2000.0, mark_albedo=mark_albedo)
    raise ValueError(f"unknown pattern {name!r}")


def pattern_family(pattern: BallPattern) -> str:
    """``dots``, ``lines`` or ``logo``: for the comparison of dots with lines."""
    kind = str(pattern.kind)
    if kind in ("dots", "dotset"):
        return "dots"
    if kind in ("line", "bands"):
        return "lines"
    return kind


# --------------------------------------------------------------------------- orientations


def quaternion_matrix(q: np.ndarray) -> np.ndarray:
    """The rotation matrix of the unit quaternion ``q`` = (w, x, y, z)."""
    w, x, y, z = q / np.linalg.norm(q)
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def random_rotations(rng: np.random.Generator, n: int) -> np.ndarray:
    """``n`` rotations (n, 3, 3), uniform on SO(3) (normal 4-vectors as quaternions)."""
    q = rng.normal(size=(n, 4))
    return np.array([quaternion_matrix(v) for v in q]).reshape(n, 3, 3)


def view_basis(view: np.ndarray) -> np.ndarray:
    """A rotation ``Q`` (columns e1, e2, v): ``Q`` maps the canonical view (the camera looks
    along +z) to the view direction ``view`` (from the camera to the ball, unit frame)."""
    v = np.asarray(view, dtype=np.float64)
    v = v / np.linalg.norm(v)
    up = np.array([0.0, 0.0, 1.0]) if abs(v[2]) < 0.9 else np.array([0.0, 1.0, 0.0])
    e1 = np.cross(up, v)
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(v, e1)
    return np.column_stack([e1, e2, v])


@lru_cache(maxsize=4)
def _canonical_normals(grid: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The normals of the visible half of the ball in the canonical view (orthographic image of
    ``grid`` x ``grid`` pixels): the normals (N, 3), the pixel index (N,) and the radius (N,)."""
    c = (np.arange(grid) + 0.5) / grid * 2.0 - 1.0
    xx, yy = np.meshgrid(c, c)
    rr = np.hypot(xx, yy)
    inside = rr < 1.0
    n = np.column_stack([xx[inside], yy[inside], -np.sqrt(1.0 - rr[inside] ** 2)])
    return n, np.flatnonzero(inside.ravel()), rr[inside]


@dataclass(frozen=True, slots=True)
class ProxyScore:
    """The measures of the orthographic image of one orientation (``worst_orientations``)."""

    centre_marked: float
    largest_piece: float
    pieces: int
    outline_marked: float


def proxy_scores(
    pattern: BallPattern, rotations: np.ndarray, grid: int = WORST_GRID
) -> list[ProxyScore]:
    """The measures of the canonical orthographic image for each rotation ``R_rel`` (the ball
    frame to the canonical view frame)."""
    import cv2

    normals, index, radius = _canonical_normals(grid)
    centre = radius < WORST_CENTRE_FRACTION
    edge = radius >= WORST_OUTLINE_FRACTION
    radius_m = BALL_RADIUS_M
    out = []
    for rot in rotations:
        n_ball = normals @ rot  # rows: R^T n
        mk = pattern.marked(n_ball, radius_m)
        image = np.zeros(grid * grid, np.uint8)
        image[index[~mk]] = 1
        n, _, stats, _ = cv2.connectedComponentsWithStats(image.reshape(grid, grid), connectivity=8)
        areas = stats[1:, cv2.CC_STAT_AREA]
        largest = float(areas.max()) / index.size if n > 1 else 0.0
        out.append(
            ProxyScore(
                float(mk[centre].mean()),
                largest,
                int(n - 1),
                float(mk[edge].mean()),
            )
        )
    return out


def worst_orientations(
    pattern: BallPattern, seed: int, candidates: int = WORST_CANDIDATES
) -> dict[str, np.ndarray]:
    """The rotations ``R_rel`` of ``WORST_NAMES`` in the canonical view (see the module text).
    The same pattern and seed give the same rotations."""
    key = zlib.crc32(repr(pattern.json()).encode())
    rots = random_rotations(np.random.default_rng([int(seed), 2, key]), candidates)
    scores = proxy_scores(pattern, rots)
    centre = max(range(len(rots)), key=lambda i: (scores[i].centre_marked, -i))
    pieces = min(range(len(rots)), key=lambda i: (scores[i].largest_piece, -scores[i].pieces, i))
    outline = max(range(len(rots)), key=lambda i: (scores[i].outline_marked, -i))
    return {
        "worst-centre": rots[centre],
        "worst-pieces": rots[pieces],
        "worst-outline": rots[outline],
    }


def with_orientation(pattern: BallPattern, rot: np.ndarray) -> BallPattern:
    """The pattern with the orientation at rest ``rot`` (``R0_unit_ball``)."""
    r = np.asarray(rot, dtype=np.float64)
    return replace(pattern, R0_unit_ball=tuple(tuple(float(v) for v in row) for row in r))


# --------------------------------------------------------------------------- the unit


@dataclass(frozen=True, slots=True)
class TeeTruth:
    """The ball on the tee in the crop of the watch frames of one camera."""

    crop: tuple[int, int, int, int]  # x0, y0, x1, y1 in the full image
    projection: BallProjection  # full image coordinates


@dataclass(slots=True, eq=False)
class Unit:
    """The plain scenes of one distance: the renders without noise and the truth."""

    distance_m: float
    rig: StereoRig
    geometry: SessionGeometry
    renderer: Renderer
    shot: ShotSpec
    pattern: FlashPattern
    truth: ShotTruth
    watch_flash: Flash
    #: Electrons of the plain scenes (mat, tee, plain ball) and of the plain ball only.
    shot_plain: dict[Cam, np.ndarray] = field(default_factory=dict)
    shot_ball: dict[Cam, np.ndarray] = field(default_factory=dict)
    tee_plain: dict[Cam, np.ndarray] = field(default_factory=dict)
    tee_ball: dict[Cam, np.ndarray] = field(default_factory=dict)
    tee: dict[Cam, TeeTruth] = field(default_factory=dict)

    def flight_images(self, cam: Cam) -> list[tuple[int, BallProjection]]:
        """The moving ball images of the shot that are fully inside the image of ``cam``:
        (index in the moving images, projection)."""
        m = self.rig.model(cam)
        out = []
        for k, f in enumerate(self.truth.moving()):
            p = f.images[cam]
            if fully_inside(p, m.width_px, m.height_px):
                out.append((k, p))
        return out

    def view(self, cam: Cam, p_unit_m: np.ndarray) -> np.ndarray:
        """The view direction from camera ``cam`` to the point ``p_unit_m`` (unit frame)."""
        origin = self.rig.pose(cam)[1]
        v = np.asarray(p_unit_m, dtype=np.float64) - origin
        return v / np.linalg.norm(v)


def watch_flash() -> Flash:
    """The watch flash of the lit watch frame 0 (the model of ``flopshot.synth.objects.watch``)."""
    start = WATCH_START_US + strobe_latency_us(WATCH_FLASH_DELAY_US)
    return Flash(0, 0, start, start + WATCH_FLASH_WIDTH_US / 2.0, WATCH_FLASH_WIDTH_US)


def _electrons(
    renderer: Renderer, scene: Scene, flashes: tuple[Flash, ...]
) -> dict[Cam, np.ndarray]:
    frames = render_frames(scene, renderer.rig, flashes, seed=None, renderer=renderer)
    return {c: frames.electrons[c].astype(np.float64) for c in CAMERAS}


def _tee_crop(p: BallProjection, width: int, height: int) -> tuple[int, int, int, int]:
    r = p.outline_r_px
    side = TEE_CROP_SIDE * r + TEE_CROP_ADD_PX
    down = TEE_CROP_DOWN * r + TEE_CROP_ADD_PX
    x0 = max(0, math.floor(p.outline_x_px - side))
    x1 = min(width, math.ceil(p.outline_x_px + side) + 1)
    y0 = max(0, math.floor(p.outline_y_px - side))
    y1 = min(height, math.ceil(p.outline_y_px + down) + 1)
    return x0, y0, x1, y1


def make_unit(distance_m: float, settings: RenderSettings | None = None) -> Unit:
    """Render the plain scenes of one distance (``settings``: the render settings; None: the
    default of the renderer)."""
    prof = profiles.PROFILES[PROFILE]
    rig, geometry = profiles.unit(prof, distance_m)
    renderer = Renderer(rig, settings or RenderSettings())
    shot = ShotSpec(
        ball_speed_mps=SHOT_SPEED_MPS,
        vla_deg=SHOT_VLA_DEG,
        hla_deg=SHOT_HLA_DEG,
        launch_us=LAUNCH_US,
        spin_rate_rpm=SHOT_SPIN_RPM,
        spin_axis_deg=0.0,
    )
    pat = profiles.pattern(prof, shot.impact_us, FIRST_AFTER_PHASE * prof.period_us)
    truth = shot_truth(shot, geometry, rig, pat)
    unit = Unit(distance_m, rig, geometry, renderer, shot, pat, truth, watch_flash())
    flashes = pat.flashes()
    unit.shot_plain = _electrons(renderer, build_scene(shot, geometry), flashes)
    plain_ball: SceneObject = Ball(shot.flight(geometry), radius_m=shot.ball_radius_m)
    unit.shot_ball = _electrons(renderer, Scene((plain_ball,)), flashes)
    wball = WatchBall(ball_fixture_m=shot.ball_fixture_m, radius_m=shot.ball_radius_m)
    wflash = (unit.watch_flash,)
    unit.tee_plain = _electrons(renderer, watch_scene(geometry, wball), wflash)
    unit.tee_ball = _electrons(renderer, Scene((WatchBallObject(geometry, wball),)), wflash)
    for cam in CAMERAS:
        m = rig.model(cam)
        p = project_ball(rig, cam, truth.p0_unit_m, shot.ball_radius_m)
        unit.tee[cam] = TeeTruth(_tee_crop(p, m.width_px, m.height_px), p)
    return unit


def marked_ball(unit: Unit, pattern: BallPattern) -> MarkedBall:
    return make_marked_ball(unit.shot, unit.geometry, pattern)


def marked_shot(unit: Unit, pattern: BallPattern) -> dict[Cam, np.ndarray]:
    """Electrons of the shot frames with the marked ball (see the module text)."""
    ball = _electrons(unit.renderer, Scene((marked_ball(unit, pattern),)), unit.pattern.flashes())
    return {c: unit.shot_plain[c] + ball[c] - unit.shot_ball[c] for c in CAMERAS}


def marked_tee(unit: Unit, pattern: BallPattern) -> dict[Cam, np.ndarray]:
    """Electrons of the lit watch frame with the marked ball on the tee."""
    ball = _electrons(unit.renderer, Scene((marked_ball(unit, pattern),)), (unit.watch_flash,))
    return {c: unit.tee_plain[c] + ball[c] - unit.tee_ball[c] for c in CAMERAS}


def rest_orientation(unit: Unit, rel: np.ndarray, cam: Cam = "a") -> np.ndarray:
    """``R0_unit_ball`` that shows the canonical orientation ``rel`` to camera ``cam`` at rest."""
    return view_basis(unit.view(cam, unit.truth.p0_unit_m)) @ rel


def flight_orientation(
    unit: Unit, pattern: BallPattern, rel: np.ndarray, image: int, cam: Cam = "a"
) -> np.ndarray:
    """``R0_unit_ball`` that shows the canonical orientation ``rel`` to camera ``cam`` in the
    moving image ``image`` (index in the moving images)."""
    f = unit.truth.moving()[image]
    target = view_basis(unit.view(cam, f.p_unit_m)) @ rel
    spin_only = marked_ball(unit, with_orientation(pattern, np.eye(3))).orientation(
        float(f.flash.t_us)
    )
    return spin_only.T @ target


def orientation_set(
    pattern: BallPattern, seed: int, count: int, worst: bool = True
) -> list[tuple[str, np.ndarray]]:
    """The orientations of the study: ``random-NN`` (absolute ``R0_unit_ball``) and the worst
    orientations (canonical ``R_rel``, see ``rest_orientation`` and ``flight_orientation``)."""
    rots = random_rotations(np.random.default_rng([int(seed), 1]), count) if count else []
    out = [(f"random-{i:02d}", r) for i, r in enumerate(rots)]
    if worst:
        out.extend(worst_orientations(pattern, seed).items())
    return out


def crop(image: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    x0, y0, x1, y1 = box
    return image[y0:y1, x0:x1]


def disc_mask(
    rig: StereoRig,
    cam: Cam,
    p_unit_m: np.ndarray,
    shape: tuple[int, int],
    offset: Sequence[int] = (0, 0),
) -> np.ndarray:
    """The true image of the ball with its centre at ``p_unit_m`` (bool, ``shape``): the exact
    distorted outline, filled. ``offset``: the (x, y) of the pixel (0, 0) of ``shape`` in the
    full image."""
    import cv2

    pts = outline_points(rig.model(cam), rig.to_cam(cam, p_unit_m)[0], BALL_RADIUS_M, 256)
    pts = pts - np.asarray(offset, dtype=np.float64)[None, :]
    mask = np.zeros(shape, np.uint8)
    # Pixel centres are at integer coordinates; shift 4: 1/16 pixel.
    cv2.fillPoly(mask, [np.rint(pts * 16).astype(np.int32)], 1, lineType=cv2.LINE_8, shift=4)
    return mask.astype(bool)


def outline_samples(
    rig: StereoRig, cam: Cam, p_unit_m: np.ndarray, inset_px: float, offset: Sequence[int] = (0, 0)
) -> np.ndarray:
    """``OUTLINE_SAMPLES`` points (n, 2) on the exact outline, moved ``inset_px`` toward the
    centre of the outline circle: the edge of the disc."""
    pts = outline_points(
        rig.model(cam), rig.to_cam(cam, p_unit_m)[0], BALL_RADIUS_M, OUTLINE_SAMPLES
    )
    centre = pts.mean(axis=0)
    d = pts - centre
    d /= np.linalg.norm(d, axis=1)[:, None]
    return pts - inset_px * d - np.asarray(offset, dtype=np.float64)[None, :]
