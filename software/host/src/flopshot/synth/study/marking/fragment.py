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


# --------------------------------------------------------------------------- the measures

#: A connected piece of the bright image inside the true disc counts if it has this many
#: pixels or more (single noise pixels in a dark mark do not count).
PIECE_MIN_PX = 4
#: A finder found the ball if one of its results is within this fraction of the true radius of
#: the true centre (the centre of the outline circle, ``BallProjection.outline_*``).
MATCH_FRACTION = 0.25
#: ``positions_near``: the results of a finder within this fraction of the true radius of the
#: true centre (more than 1: the pieces of one ball image became more than one position).
NEAR_FRACTION = 1.0


@dataclass(frozen=True, slots=True)
class Pieces:
    """How the bright mask of a finder covers the true disc of one ball image.

    ``pieces``: the connected pieces (8-connected) of the mask inside the disc with
    ``PIECE_MIN_PX`` pixels or more. ``largest_piece_share``: the pixels of the largest piece /
    the pixels of the disc. ``dark_share``: the pixels of the disc that are not in the mask /
    the pixels of the disc. ``outline_dark_share``: the outline samples (in the image) that are
    not in the mask / the outline samples.

    With a reference mask (the same finder on the plain ball): ``dark_share`` and
    ``outline_dark_share`` count only the pixels and samples that the reference has bright,
    that is the dark part that the marks make. The outline share is then a share of the
    outline samples that are bright in the reference (the lit part of the outline). Without a
    reference: all dark pixels and samples (for the plain ball: the dark part that the light
    makes, the side of the ball away from the strobe)."""

    pieces: int
    largest_piece_share: float
    dark_share: float
    outline_dark_share: float


def piece_measures(
    bright: np.ndarray,
    disc: np.ndarray,
    outline_xy: np.ndarray,
    reference: np.ndarray | None = None,
) -> Pieces:
    """The measures of ``Pieces`` for a bright mask and a true disc (bool arrays of the same
    shape), the outline samples (n, 2) in the pixel coordinates of the arrays, and the mask of
    the reference (``None``: no reference)."""
    import cv2

    if bright.shape != disc.shape or (reference is not None and reference.shape != disc.shape):
        raise ValueError("the masks and the disc must have the same shape")
    area = int(np.count_nonzero(disc))
    if area == 0:
        raise ValueError("the disc has no pixels")
    inside = (bright & disc).astype(np.uint8)
    n, _, stats, _ = cv2.connectedComponentsWithStats(inside, connectivity=8)
    sizes = stats[1:, cv2.CC_STAT_AREA]
    kept = sizes[sizes >= PIECE_MIN_PX]
    largest = float(sizes.max()) / area if sizes.size else 0.0
    lit = disc if reference is None else disc & reference
    dark = float(np.count_nonzero(lit & ~bright)) / area
    h, w = bright.shape
    xs = np.rint(outline_xy[:, 0]).astype(np.int64)
    ys = np.rint(outline_xy[:, 1]).astype(np.int64)
    ok = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
    xs, ys = xs[ok], ys[ok]
    if reference is not None:
        on = reference[ys, xs]
        xs, ys = xs[on], ys[on]
    outline = 1.0 - float(np.count_nonzero(bright[ys, xs])) / xs.size if xs.size else 0.0
    return Pieces(int(kept.size), largest, dark, outline)


@dataclass(frozen=True, slots=True)
class FinderResult:
    """The result of one finder for one ball image (one row of ``fragment.csv`` without the
    reference). ``centre_err_px`` and ``radius_err_px``: None if not found (and the radius for
    a finder that gives no radius). ``state``: the view state of the tee watcher, or the text of
    the check ``ball_seen``."""

    found: bool
    centre_err_px: float | None
    radius_err_px: float | None
    positions_near: int
    pieces: Pieces | None
    state: str = ""


def match(
    results: Sequence[tuple[float, float, float | None]], truth: BallProjection, offset=(0, 0)
) -> tuple[bool, float | None, float | None, int]:
    """Compare the results (x, y, r or None) of a finder with the true ball image: found, the
    error of the centre and of the radius (px) of the nearest result, and ``positions_near``.
    ``offset``: the (x, y) of the coordinates of the results in the full image."""
    cx = truth.outline_x_px - offset[0]
    cy = truth.outline_y_px - offset[1]
    r = truth.outline_r_px
    dists = [math.dist((x, y), (cx, cy)) for x, y, _ in results]
    near = sum(1 for d in dists if d <= NEAR_FRACTION * r)
    if not dists:
        return False, None, None, 0
    k = int(np.argmin(dists))
    if dists[k] > MATCH_FRACTION * r:
        return False, None, None, near
    rr = results[k][2]
    return True, dists[k], None if rr is None else rr - r, near


# --------------------------------------------------------------------------- the finders

FINDERS: dict[str, tuple[str, ...]] = {
    "tee": ("teewatch",),
    "rest": ("ballfind", "classic"),
    "flight": ("ballfind", "classic"),
    "frame": ("ball_seen",),
}
#: The tee zone of the tee watcher: a circle at the true ball centre with this radius, as a
#: fraction of the ball radius (a zone of about 30 mm diameter on the mat).
TEE_ZONE_FRACTION = 0.75


def ballfind_bright(
    image: np.ndarray,
) -> tuple[list[tuple[float, float, float | None]], np.ndarray]:
    """The ball finder of the checks (``flopshot.core.ballfind.find_balls``): its positions
    and its bright mask (the box filter of ``BALL_BLUR_PX`` and its threshold)."""
    import cv2

    from flopshot.core.ballfind import BALL_BLUR_PX, find_balls

    res = find_balls(image)
    smooth = cv2.blur(image, (BALL_BLUR_PX, BALL_BLUR_PX))
    return [(x, y, None) for x, y in res.positions], smooth >= res.threshold


def classic_context(unit: Unit, cam: Cam):  # -> DetectContext
    """The detect context of the analysis for ``cam``: the calibration of the synthetic unit
    (as the tests of the detector make it, ``tests/test_analysis_detect_synth.py``)."""
    from flopshot.analysis.calibration import ball_radius_range_px
    from flopshot.analysis.detect import DetectContext
    from flopshot.synth.calibration import (
        synthetic_camera_calibration,
        synthetic_session_calibration,
    )

    cameras = synthetic_camera_calibration(unit.rig)
    session = synthetic_session_calibration(unit.geometry, unit.rig)
    lo, hi = ball_radius_range_px(session, cameras, cam)
    flashes = len(unit.pattern.flashes())
    return DetectContext(cam, 0, flashes, lo, hi, camera_model=cameras.cameras[cam])


def classic_bright(
    image: np.ndarray, context
) -> tuple[list[tuple[float, float, float | None]], np.ndarray]:
    """The first detector of the analysis (``ClassicDetector.detect``): its ball circles and
    its bright mask (the regions of ``find_regions``: the threshold and the close of 3 px)."""
    from flopshot.analysis.detect import ClassicDetector, find_regions

    det = ClassicDetector().detect(image, context)
    rs = find_regions(image, context)
    bright = np.zeros(image.shape, bool) if rs.labels is None else rs.labels != 0
    return [(b.x, b.y, b.r) for b in det.balls], bright


def ball_seen(image: np.ndarray, cam: Cam) -> FinderResult:
    """The check ``ball_seen_<cam>`` (``flopshot.core.checks.check_ball_seen``) on one frame."""
    from flopshot.core.checks import FrameInput, check_ball_seen

    r = check_ball_seen(cam, [FrameInput("ok", image)])
    value = r["value"]
    count = int(value) if isinstance(value, (int, float)) else -1
    return FinderResult(bool(r["pass"]), None, None, count, None, r["text"])


Key = tuple[str, Cam, str, int]
"""(scene, camera, finder, image): image is the index of a moving image for the scene
``flight``, else -1."""
Masks = dict[tuple[str, Cam, str], np.ndarray]
"""The bright masks of the finders: (``shot`` or ``tee``, camera, finder)."""


def shot_results(
    unit: Unit,
    electrons: dict[Cam, np.ndarray],
    rng_key: Sequence[int],
    *,
    rest: bool = True,
    flight: Sequence[int] | None = None,
    reference: Masks | None = None,
) -> tuple[dict[Key, FinderResult], Masks]:
    """The finders on the shot frames of ``electrons`` (with the noise of ``rng_key``).
    ``rest``: the rows of the ball at rest and of the check. ``flight``: the moving images
    (indices) to measure; None: all that are fully inside. ``reference``: the masks of the
    plain ball (``piece_measures``). Returns the results and the bright masks."""
    from flopshot.synth.render import expose

    out: dict[Key, FinderResult] = {}
    masks: Masks = {}
    moving = unit.truth.moving()
    for ci, cam in enumerate(CAMERAS):
        rng = np.random.default_rng([*map(int, rng_key), 0, ci])
        image = expose(electrons[cam], unit.rig.sensor(cam), rng)
        finders = {
            "ballfind": ballfind_bright(image),
            "classic": classic_bright(image, classic_context(unit, cam)),
        }
        targets: list[tuple[str, int, BallProjection, np.ndarray]] = []
        if rest:
            targets.append(("rest", -1, unit.truth.at_rest_images[cam], unit.truth.p0_unit_m))
            out[("frame", cam, "ball_seen", -1)] = ball_seen(image, cam)
        for k, p in unit.flight_images(cam):
            if flight is None or k in flight:
                targets.append(("flight", k, p, moving[k].p_unit_m))
        for finder, (_, bright) in finders.items():
            masks[("shot", cam, finder)] = bright
        for scene, k, p, centre in targets:
            disc = disc_mask(unit.rig, cam, centre, image.shape)
            edge = outline_samples(unit.rig, cam, centre, OUTLINE_INSET_PX)
            for finder, (results, bright) in finders.items():
                ref = None if reference is None else reference[("shot", cam, finder)]
                ok, ce, re, near = match(results, p)
                out[(scene, cam, finder, k)] = FinderResult(
                    ok, ce, re, near, piece_measures(bright, disc, edge, ref)
                )
    return out, masks


def tee_results(
    unit: Unit,
    electrons: dict[Cam, np.ndarray],
    rng_key: Sequence[int],
    *,
    reference: Masks | None = None,
) -> tuple[dict[Key, FinderResult], Masks]:
    """The tee watcher (``flopshot.teewatch.TeeWatcher.feed``) on ``TEE_FRAMES`` watch frames
    of each camera: lit frames from ``electrons`` (the lit watch frame), unlit frames dark,
    each with its own noise. The view of the last lit frame gives the result: found if it is
    ``still`` with the ball at the true centre. The mask: the difference image of the last lit
    frame and the unlit frame before it (what the watcher searches), with the box filter and
    the threshold of ``flopshot.teewatch.finder.find_spots``. ``reference``: as
    ``shot_results``."""
    import cv2

    from flopshot.synth.render import expose
    from flopshot.teewatch import TeeWatchConfig, TeeWatcher, TeeZone
    from flopshot.teewatch.finder import TEE_BLUR_PX, find_spots

    out: dict[Key, FinderResult] = {}
    masks: Masks = {}
    period_s = (1_000_000 // WATCH_HZ) * 1e-6
    for ci, cam in enumerate(CAMERAS):
        tee = unit.tee[cam]
        x0, y0, _, _ = tee.crop
        p = tee.projection
        r = p.outline_r_px
        zone = TeeZone(p.outline_x_px - x0, p.outline_y_px - y0, TEE_ZONE_FRACTION * r)
        watcher = TeeWatcher(TeeWatchConfig(zones={cam: zone}, ball_r_ref_px={cam: r}))
        lit_e = crop(electrons[cam], tee.crop)
        dark_e = np.zeros_like(lit_e)
        sensor = unit.rig.sensor(cam)
        view = None
        last_unlit: np.ndarray | None = None
        search: np.ndarray | None = None
        for i in range(TEE_FRAMES):
            lit = i % WATCH_FLASH_DIV == 0
            rng = np.random.default_rng([*map(int, rng_key), 1, ci, i])
            image = expose(lit_e if lit else dark_e, sensor, rng)
            v = watcher.feed(cam, i * period_s, image, lit)
            if lit:
                view = v
                search = image if last_unlit is None else cv2.subtract(image, last_unlit)
            else:
                last_unlit = image
        assert view is not None and search is not None
        results = [] if view.ball is None else [(view.ball.x, view.ball.y, view.ball.r)]
        ok, ce, re, near = match(results, p, (x0, y0))
        r_min, r_max = watcher.radius_range(cam)
        fs = find_spots(search, r_min, r_max)
        bright = cv2.blur(search, (TEE_BLUR_PX, TEE_BLUR_PX)) >= fs.threshold
        masks[("tee", cam, "teewatch")] = bright
        ref = None if reference is None else reference[("tee", cam, "teewatch")]
        disc = disc_mask(unit.rig, cam, unit.truth.p0_unit_m, search.shape, (x0, y0))
        edge = outline_samples(unit.rig, cam, unit.truth.p0_unit_m, OUTLINE_INSET_PX, (x0, y0))
        out[("tee", cam, "teewatch", -1)] = FinderResult(
            ok and view.state == "still",
            ce if ok else None,
            re if ok else None,
            near,
            piece_measures(bright, disc, edge, ref),
            view.state,
        )
    return out, masks
