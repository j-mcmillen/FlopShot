"""Calibration fixture solver (calibration-fixture-spec.md sections 14.1 to 14.5).

The presence check of section 14.6 is in ``flopshot.calibration.presence``.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np

from flopshot.analysis import geometry
from flopshot.analysis.calibration import (
    CameraCalibration,
    CameraModel,
    SessionCalibration,
    SessionCalibrationStatus,
)
from flopshot.analysis.detect import shading
from flopshot.analysis.detect.circlefit import CircleFit, fit_circle
from flopshot.analysis.detect.classic import edge_points, edge_threshold, region_contrast
from flopshot.analysis.detect.interface import DetectContext
from flopshot.analysis.detect.regions import (
    CLOSE_PX,
    MERGED_AREA_FACTOR,
    REGION_MAX_AREA_FACTOR,
    REGION_MIN_RADIUS_FACTOR,
    ROUND_MIN_MOMENT_RATIO,
    Region,
    RegionSearch,
    find_regions,
    moment_ratio,
)
from flopshot.analysis.lenses import nominal_r_unit_fixture
from flopshot.analysis.levenberg import Normal, Rules, Step, minimise
from flopshot.analysis.types import BALL_RADIUS_M, BallObservation
from flopshot.calibration.marked_ball import fit_marked_balls
from flopshot.rotation import exp_so3, rigid_fit
from flopshot.synth.objects.fixture import (
    BASE_TOP_M,
    SEAT_CONTACT_RADIUS_M,
    SEAT_OUTER_RADIUS_M,
    FixtureDefinition,
)

if TYPE_CHECKING:
    from flopshot.calibration.presence import fixture_presence as fixture_presence

SOLVER_VERSION = "0.6.0"
FIXTURE_DISTANCE_MIN_M = 0.50
#: It was 0.70 m, the range of the old unit. On enclosure version 2 (350 mm between the cameras) the
#: fixture at the design place of the ball is 0.703 m from camera A, and that limit refused it
#: (issue #693). Synthetic pictures of that unit give the same accuracy from 0.60 m to 0.79 m; the
#: farthest real fixture (version 1, 0.772 m) has a fit error of 0.54 mm. The limits of the
#: uncertainty refuse a picture that is not accurate. First value, a decision for the owner.
FIXTURE_DISTANCE_MAX_M = 0.78
#: Tolerance of the distance check at the two limits (calibration-fixture-spec.md section
#: 14.3, first value; review F12 of #202): a fixture placed at 0.50 m or 0.78 m passes with
#: the fit noise of the distance. Decision for the owner.
FIXTURE_DISTANCE_TOL_M = 0.002
PAIR_DEPTH_MIN_M = 0.40
PAIR_DEPTH_MAX_M = 0.90
#: The margin of the radius range of a ball image (``ball_radius_range_px``).
BALL_RADIUS_MIN_FACTOR = 0.65
BALL_RADIUS_MAX_FACTOR = 1.35
FIXTURE_SCALE_FREE_MAX = 0.003
FIXTURE_SCALE_FAIL_MAX = 0.020
FIXTURE_SIGMA_FLOOR_PX = 0.10
EPIPOLAR_WARN_PX = 0.50
EPIPOLAR_FAIL_PX = 1.50
EPIPOLAR_PAIR_MAX_PX = 3.0
AIM_WARN_DEG = 0.10
AIM_FAIL_DEG = 0.25
LEVEL_WARN_DEG = 0.10
LEVEL_FAIL_DEG = 0.15
FIT_RMS_FAIL_PX = 0.50
BALL_RESIDUAL_FAIL_M = 0.001
#: The name of the reason that tells the scale factor of the print (``print_scale_reason``).
PRINT_SCALE_REASON = "print_scale"
SATURATED_OUTLINE_LIMIT = 0.50
SEAT_EXCLUDE_MARGIN_PX = 2.0
POINTING_SIGMA_FIRST_DEG = 0.4

# --- The ball finder (section 14.2, steps 2 and 3; issue #530). First values: they were selected
# --- on the real pictures of one scene. ----------------------------------------------------------

#: Step 2: each region is split again at the background + this x its contrast.
SPLIT_FRACTION = 0.5
#: Step 3: half the angle of the sector of the seat, around the down direction of the image.
SEAT_SECTOR_HALF_DEG = 60.0
#: Step 3: the radial lines of the outline, and the times that the lines are read again.
OUTLINE_RAYS = 256
OUTLINE_PASSES = 4
#: Step 3: the outline is searched at this distance or less from the circle of the last pass (px).
OUTLINE_REACH_PX = 8.0
OUTLINE_STEP_PX = 0.25
#: Step 3: the parts of a line that give the level of the limb and of the local background are
#: this far or more from the circle (px).
OUTLINE_SIDE_PX = 4.5
#: Step 3: the outline is at the local background + this x (limb - local background).
OUTLINE_LEVEL = 0.2
#: Step 3: a line counts if the limb is this part of the contrast of the region above the local
#: background, not below ``OUTLINE_MIN_STEP_DN`` (grey levels).
OUTLINE_MIN_STEP_FRACTION = 0.15
OUTLINE_MIN_STEP_DN = 8.0
#: Step 3: the limits of the outline circle.
OUTLINE_MIN_POINTS = 32
OUTLINE_MIN_ARC_DEG = 120.0
OUTLINE_RMS_MAX_PX = 1.0
#: Step 3: an outline circle with an RMS between the limit and this value (px) is a ball only if
#: the fit for balls with marks explains it: a ball at 0.5 m with light from far below or above
#: has up to 1.4 px (issue #535), and an octagon has 1.04 px.
OUTLINE_RMS_WIDE_PX = 1.5
#: Step 3: the sharpness of a line is the part of its step (limb - local background) that is at
#: this distance or less from its outline point (px). The sharpest quarter of the lines must have
#: this value or more. A soft light spot without an edge has 0.36 or less on synthetic pictures,
#: the real balls 0.50 or more (single frames), synthetic balls 0.49 or more.
OUTLINE_EDGE_PX = 2.0
OUTLINE_MIN_SHARPNESS = 0.42
#: Step 3: the uncertainty (1 sigma) of the centre and of the radius of an outline circle: this x
#: r. The outline of a ball that is lit from one side is not a circle around its centre: on the
#: side away from the light the grey level goes to zero inside the true outline. On synthetic
#: matt balls at 0.5 m to 0.7 m with a strobe between the cameras (centre or enclosure), the
#: error is 2.3 px at most in one axis and 2.8 px at most in the two axes together, in opposite x
#: directions in the two cameras, and the aim and level errors of the solver agree with 0.017 x r
#: to 0.022 x r. It is a systematic error: the small scatter between frames does not show it.
#: The value is only for a strobe between the cameras, as on the unit. With a strobe beside one
#: camera, the error in the other camera is up to 4.4 px (one axis) and 5.9 px (two axes).
OUTLINE_SIGMA_FRACTION = 0.02
#: Step 3: the shading fit is a result up to this ``fit_ratio``.
SHADING_RATIO_MAX = 3.5
#: Steps 3 and 9: a shading circle is refused if it does not agree with the outline circle of the
#: same candidate (px). A mark with strong edges gives a small circle inside the ball. An outline
#: circle is not much larger than the ball. On synthetic balls, correct shading circles have a
#: centre distance of 5.9 px or less and a radius that is 0.5 px or less below the outline (for a
#: strobe between the cameras: 4.8 px); wrong ones have 7.1 px or more and 5.6 px or more.
SHADING_OUTLINE_SHIFT_MAX_PX = 6.5
SHADING_OUTLINE_SMALLER_MAX_PX = 3.0
#: Step 6: the fit of balls with marks (``marked_ball``). Its uncertainty (px) is the root of the
#: sum of the squares of the floor, of this factor x the uncertainty that the fit itself gives, and
#: of the difference between two fits with different starts (``_marked_circles``).
#: The two values come from synthetic balls with marks and dimples (issue #535): the fit does not
#: see the error of its model.
MARKED_SIGMA_FACTOR = 3.5
MARKED_SIGMA_FLOOR_PX = 0.12
#: Step 6: the second start is not farther than this from the first result (px).
MARKED_START_SHIFT_PX = 1.5
#: Step 6: the limits of that fit: the scale of its residuals (grey levels), the part of the
#: pixels that it explains, and the increase of its grey curve from half of the brightest
#: light to the brightest light that the fit uses, relative to the grey level there. Synthetic flat
#: shapes have 0.006 or less, synthetic balls 0.04 or more, the real balls 0.16 or more.
MARKED_SCALE_MAX_DN = 8.0
MARKED_EXPLAINED_MIN = 0.70
#: Step 6: a ball that the fit explains worse than the best ball of the same camera by more than
#: this part of its pixels, or whose outline has a dark arc of this length or more
#: (``MarkedFit.dark_arc_deg``), is refused. A shadow on one side of a ball gets no weight, as a
#: mark, and the sphere moves to the lit part: an error of 0.5 px to 1.9 px, and neither the fit nor
#: the pose shows it. The real balls: 0.12 worse and an arc of 22.5 degrees at most.
MARKED_EXPLAINED_WORSE_MAX = 0.13
MARKED_DARK_ARC_MAX_DEG = 45.0
MARKED_CURVE_RISE_MIN = 0.02
#: Step 6: that fit is used only if the grey level of the brightest light is this or more. The value
#: was 180: then each fixture at 0.665 m or more failed on 1 January 2027, because camera B had 171
#: to 173 there (issue #693). Real balls at 140 to 180 have centres that are 0.4 px or less from
#: those of the same balls at 190 to 220. There is no real picture with less light than 140.
MARKED_BRIGHT_MIN_DN = 135.0
#: Step 3: the shading fit of a piece also uses the pixels of the unsplit region up to this far
#: outside its start circle (px).
SHADING_OWN_MARGIN_PX = 2.0


def ball_radius_range_px(fx_px: float) -> tuple[float, float]:
    """The smallest and the largest radius of a ball image (px) of the region search.

    The range comes from the depth limits ``PAIR_DEPTH_MAX_M`` and ``PAIR_DEPTH_MIN_M``, with
    a margin (calibration-fixture-spec.md section 6.2)."""
    return (
        BALL_RADIUS_MIN_FACTOR * fx_px * BALL_RADIUS_M / PAIR_DEPTH_MAX_M,
        BALL_RADIUS_MAX_FACTOR * fx_px * BALL_RADIUS_M / PAIR_DEPTH_MIN_M,
    )


@dataclass(frozen=True, slots=True)
class FixtureBallObservation:
    """Refined sphere image observation of one fixture ball in both cameras."""

    name: str
    a: BallObservation
    b: BallObservation
    p_unit_m: np.ndarray
    reprojection_err_px: float


@dataclass(frozen=True, slots=True)
class FixtureSolveResult:
    """Complete result of ``solve_fixture`` including diagnostics and reference frames."""

    calibration: SessionCalibration
    matched_balls: tuple[FixtureBallObservation, ...]
    rms_px: float
    max_error_px: float
    rms_rigid_px: float
    scale_factor: float
    epipolar_rms_px: float
    ball_residual_max_m: float
    centre_sigma_px: float
    distance_sigma_m: float
    frames_used: Mapping[str, int]
    reference_images: Mapping[str, np.ndarray]

    def result_fields(self, fixture_definition: FixtureDefinition | None) -> dict[str, Any]:
        """The fields of spec section 14.5 that ``SessionCalibration`` does not have (review
        F4 of #202): ``solver_version``, ``ball_diameter_m``, ``distance_sigma_m``,
        ``centre_sigma_px``, ``epipolar_rms_px``, ``fit_rms_px``, ``ball_residual_max_m``,
        ``frames_used`` and ``balls``. A number that is not finite (a failed result) is None
        (JSON ``null``)."""

        def num(value: float) -> float | None:
            v = float(value)
            return v if math.isfinite(v) else None

        fdef = fixture_definition
        names = () if fdef is None else fdef.ball_names
        diam = None if fdef is None else fdef.ball_diameter_m
        n_frames = {c: int(n) for c, n in self.frames_used.items()}
        balls: list[dict[str, Any]] = []
        for ball in self.matched_balls:
            for cam, obs in (("a", ball.a), ("b", ball.b)):
                balls.append(
                    {
                        "name": ball.name,
                        "camera": cam,
                        "x": num(obs.x),
                        "y": num(obs.y),
                        "r": num(obs.r),
                        "n_frames": n_frames.get(cam, 0),
                    }
                )
        return {
            "solver_version": SOLVER_VERSION,
            "ball_diameter_m": {n: (None if diam is None else float(diam[n])) for n in names},
            "distance_sigma_m": num(self.distance_sigma_m),
            "centre_sigma_px": num(self.centre_sigma_px),
            "epipolar_rms_px": num(self.epipolar_rms_px),
            "fit_rms_px": num(self.rms_px),
            "ball_residual_max_m": num(self.ball_residual_max_m),
            "frames_used": n_frames,
            "balls": balls,
        }


def _coerce_frames(frames: np.ndarray | Sequence[np.ndarray]) -> list[np.ndarray]:
    if isinstance(frames, np.ndarray):
        return [frames] if frames.size > 0 else []
    return [f for f in frames if isinstance(f, np.ndarray) and f.size > 0]


def _mean_frames(frames: Sequence[np.ndarray]) -> tuple[np.ndarray | None, np.ndarray | None]:
    """Return ``(mean_float64, mean_uint8)`` across frames of one camera."""
    if not frames:
        return None, None
    grays = [(f[:, :, 0] if f.ndim == 3 else f).astype(np.float64) for f in frames]
    mean_f = grays[0] if len(grays) == 1 else np.mean(np.stack(grays, axis=0), axis=0)
    mean_u8 = np.clip(np.rint(mean_f), 0, 255).astype(np.uint8)
    return mean_f, mean_u8


def _exclude_sector_mask(
    shape: tuple[int, ...],
    cx: float,
    cy: float,
    r: float,
    dir_rad: float,
    half_rad: float,
) -> np.ndarray:
    """Boolean mask of pixels strictly excluded in the seat sector outside inner disc."""
    h, w = shape[:2]
    mask = np.zeros((h, w), dtype=bool)
    reach = r + shading.WINDOW_OUT_PX + 2.0
    x0, x1 = max(0, math.floor(cx - reach)), min(w, math.ceil(cx + reach) + 1)
    y0, y1 = max(0, math.floor(cy - reach)), min(h, math.ceil(cy + reach) + 1)
    if x0 >= x1 or y0 >= y1:
        return mask
    yy, xx = np.mgrid[y0:y1, x0:x1]
    dx = xx - cx
    dy = yy - cy
    rad = np.hypot(dx, dy)
    ang_diff = np.arctan2(
        np.sin(np.arctan2(dy, dx) - dir_rad), np.cos(np.arctan2(dy, dx) - dir_rad)
    )
    mask[y0:y1, x0:x1] = (rad >= shading.SECTOR_INNER * r) & (np.abs(ang_diff) <= half_rad)
    return mask


def _exclude_points_mask(
    shape: tuple[int, ...],
    cx: float,
    cy: float,
    r: float,
    pts: np.ndarray,
    margin_px: float,
) -> np.ndarray:
    """Boolean mask of pixels within ``margin_px`` of projected seat points outside core disc."""
    h, w = shape[:2]
    mask = np.zeros((h, w), dtype=bool)
    if pts.size == 0:
        return mask
    reach = r + shading.WINDOW_OUT_PX + 2.0
    x0, x1 = max(0, math.floor(cx - reach)), min(w, math.ceil(cx + reach) + 1)
    y0, y1 = max(0, math.floor(cy - reach)), min(h, math.ceil(cy + reach) + 1)
    if x0 >= x1 or y0 >= y1:
        return mask
    yy, xx = np.mgrid[y0:y1, x0:x1]
    rad = np.hypot(xx - cx, yy - cy)
    # Bounding check before broadcasting against seat points.
    d2 = (xx[:, :, None] - pts[None, None, :, 0]) ** 2 + (
        yy[:, :, None] - pts[None, None, :, 1]
    ) ** 2
    near = np.min(d2, axis=2) <= margin_px * margin_px
    mask[y0:y1, x0:x1] = near & (rad >= shading.SECTOR_INNER * r)
    return mask


def _outline_saturated_fraction(mean_f: np.ndarray, x: float, y: float, r: float) -> float:
    angles = np.linspace(0.0, 2.0 * math.pi, 64, endpoint=False)
    h, w = mean_f.shape
    px = np.clip(np.rint(x + r * np.cos(angles)).astype(int), 0, w - 1)
    py = np.clip(np.rint(y + r * np.sin(angles)).astype(int), 0, h - 1)
    return float(np.mean(mean_f[py, px] >= 254.5))


@dataclass(frozen=True, slots=True)
class _BallCandidate:
    region: Region
    search: RegionSearch
    #: The label of the region that contained ``region`` before the split.
    parent: int
    obs: BallObservation
    sat_outline_frac: float
    #: The outline circle of the region: the same object as ``obs`` if it is the result.
    outline: BallObservation | None
    #: True if ``obs`` is the circle of the shading fit.
    shaded: bool


def _split_regions(
    image: np.ndarray, search: RegionSearch, r_min: float, r_max: float, done: Collection[int]
) -> list[tuple[Region, RegionSearch, int]]:
    """Step 2: split each region again at the background + ``SPLIT_FRACTION`` x its contrast.

    The threshold of ``find_regions`` is low (background + 40). A lit object behind a ball is
    frequently above it, and the ball and the object are then one region. Some balls and an
    object can be one region that is larger than the area limit, and ``find_regions`` does not
    keep it. Thus the split uses each region of the label image that is not too small and not in
    ``done`` (the labels of the regions that are one ball).

    Returns each piece in the area limits of ``find_regions``, the label image of the pieces (a
    pixel of a region that is in no piece keeps its label) and the label of the region of the
    piece."""
    assert search.labels is not None
    labels = search.labels.copy()
    next_label = int(labels.max()) + 1
    area_min = math.pi * (REGION_MIN_RADIUS_FACTOR * r_min) ** 2
    area_max = REGION_MAX_AREA_FACTOR * math.pi * r_max * r_max
    area_merged = MERGED_AREA_FACTOR * math.pi * r_max * r_max
    pieces: list[tuple[Region, int]] = []
    sizes = np.bincount(search.labels.ravel())
    for parent in (int(v) for v in np.flatnonzero(sizes[1:] >= area_min) + 1):
        if parent in done:
            continue
        mask = (search.labels == parent).astype(np.uint8)
        x0, y0, w, h = cv2.boundingRect(mask)
        x1, y1 = x0 + w, y0 + h
        own = mask[y0:y1, x0:x1] != 0
        contrast = float(np.percentile(image[y0:y1, x0:x1][own], 95)) - search.background_level
        level = search.background_level + SPLIT_FRACTION * contrast
        bright = (own & (image[y0:y1, x0:x1] >= level)).astype(np.uint8)
        kernel = np.ones((CLOSE_PX, CLOSE_PX), np.uint8)
        bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, kernel) & own.astype(np.uint8)
        n, parts, stats, centres = cv2.connectedComponentsWithStats(bright, connectivity=8)
        for k in range(1, n):
            left, top, width, height, area = (int(v) for v in stats[k])
            if not area_min <= area <= area_max:
                continue
            labels[y0:y1, x0:x1][parts == k] = next_label
            ratio = moment_ratio(parts, stats[k], k)
            piece = Region(
                x=x0 + float(centres[k][0]),
                y=y0 + float(centres[k][1]),
                area_px=area,
                box_x_min=x0 + left - 0.5,
                box_y_min=y0 + top - 0.5,
                box_x_max=x0 + left + width - 0.5,
                box_y_max=y0 + top + height - 0.5,
                moment_ratio=ratio,
                merged=bool(area > area_merged or ratio < ROUND_MIN_MOMENT_RATIO),
                label=next_label,
                piece=True,
            )
            pieces.append((piece, parent))
            next_label += 1
    pieces.sort(key=lambda p: -p[0].area_px)
    split = replace(search, regions=tuple(p for p, _ in pieces), labels=labels)
    return [(p, split, label) for p, label in pieces]


def _outside_seat(angles: np.ndarray, down_dir_rad: float) -> np.ndarray:
    """True for each direction that is not in the sector of the seat."""
    diff = np.arctan2(np.sin(angles - down_dir_rad), np.cos(angles - down_dir_rad))
    return np.abs(diff) > math.radians(SEAT_SECTOR_HALF_DEG)


def _outline_circle(
    mean_f: np.ndarray,
    reg: Region,
    search: RegionSearch,
    contrast: float,
    r_min: float,
    r_max: float,
    down_dir_rad: float,
) -> CircleFit | None:
    """Step 3: the circle through the outer outline of the ball, or None (not a ball).

    The first circle goes through the outer border of the region. Then, on each radial line, the
    outline is the outermost point where the grey level falls through a level between the limb
    and the local background, near the circle of the last pass. Thus a drawn line or a logo on
    the ball gives no point (the strongest edge of a line is frequently such a mark), and an
    object behind the ball changes only the level of its own lines."""
    assert search.labels is not None
    x0, y0 = round(reg.box_x_min + 0.5), round(reg.box_y_min + 0.5)
    x1, y1 = round(reg.box_x_max + 0.5), round(reg.box_y_max + 0.5)
    own = (search.labels[y0:y1, x0:x1] == reg.label).astype(np.uint8)
    borders, _ = cv2.findContours(own, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE, offset=(x0, y0))
    border = max(borders, key=len)[:, 0, :].astype(np.float64)
    keep = _outside_seat(np.arctan2(border[:, 1] - reg.y, border[:, 0] - reg.x), down_dir_rad)
    if int(np.count_nonzero(keep)) < OUTLINE_MIN_POINTS:
        return None

    angles = np.linspace(0.0, 2.0 * math.pi, OUTLINE_RAYS, endpoint=False)
    angles = angles[_outside_seat(angles, down_dir_rad)]
    ca, sa = np.cos(angles), np.sin(angles)
    steps = np.arange(-OUTLINE_REACH_PX, OUTLINE_REACH_PX + 0.01, OUTLINE_STEP_PX)
    min_step = max(OUTLINE_MIN_STEP_DN, OUTLINE_MIN_STEP_FRACTION * contrast)
    img = mean_f.astype(np.float32)
    try:
        fit = fit_circle(border[keep])
        for _ in range(OUTLINE_PASSES):
            if not r_min <= fit.r <= r_max:
                return None
            radii = fit.r + steps
            values = cv2.remap(
                img,
                (fit.x + np.outer(ca, radii)).astype(np.float32),
                (fit.y + np.outer(sa, radii)).astype(np.float32),
                cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REPLICATE,
            )
            limb = np.median(values[:, steps <= -OUTLINE_SIDE_PX], axis=1)
            around = np.median(values[:, steps >= OUTLINE_SIDE_PX], axis=1)
            level = (around + OUTLINE_LEVEL * (limb - around))[:, None]
            falls = (values[:, :-1] >= level) & (values[:, 1:] < level)
            line = np.flatnonzero(falls.any(axis=1) & (limb - around >= min_step))
            if line.size < OUTLINE_MIN_POINTS:
                return None
            # The outermost fall of each line, with a linear step between the two samples.
            last = falls.shape[1] - 1 - np.argmax(falls[line, ::-1], axis=1)
            v0, v1 = values[line, last], values[line, last + 1]
            near = round(OUTLINE_EDGE_PX / OUTLINE_STEP_PX)
            inner = values[line, np.maximum(last - near, 0)]
            outer = values[line, np.minimum(last + 1 + near, steps.size - 1)]
            sharpness = float(np.quantile((inner - outer) / (limb - around)[line], 0.75))
            r = radii[last] + OUTLINE_STEP_PX * (v0 - level[line, 0]) / (v0 - v1)
            fit = fit_circle(np.stack([fit.x + r * ca[line], fit.y + r * sa[line]], axis=1))
    except ValueError:
        return None
    if not (
        r_min <= fit.r <= r_max
        and fit.arc_deg >= OUTLINE_MIN_ARC_DEG
        and fit.rms_px <= OUTLINE_RMS_WIDE_PX
        and sharpness >= OUTLINE_MIN_SHARPNESS
    ):
        return None
    return fit


def _ball_pixels(labels: np.ndarray, label: int, circle: CircleFit) -> np.ndarray:
    """The pixels of the region ``label`` that are at the ball ``circle``: the darker part of the
    ball. The other pixels of the region are of an object behind the ball."""
    out = np.zeros(labels.shape, dtype=bool)
    reach = circle.r + SHADING_OWN_MARGIN_PX
    h, w = labels.shape
    x0, x1 = max(0, math.floor(circle.x - reach)), min(w, math.ceil(circle.x + reach) + 1)
    y0, y1 = max(0, math.floor(circle.y - reach)), min(h, math.ceil(circle.y + reach) + 1)
    if x0 < x1 and y0 < y1:
        yy, xx = np.mgrid[y0:y1, x0:x1]
        near = np.hypot(xx - circle.x, yy - circle.y) <= reach
        out[y0:y1, x0:x1] = near & (labels[y0:y1, x0:x1] == label)
    return out


def _observation(
    cam: str,
    mean_f: np.ndarray,
    reg: Region,
    contrast: float,
    circle: tuple[float, float, float],
    centre_sigma_px: float,
    r_sigma_px: float,
    arc_deg: float,
    fit_quality: float,
) -> tuple[BallObservation, float]:
    """The observation of one circle, and the part of its outline that is saturated."""
    x, y, r = circle
    sat_frac = _outline_saturated_fraction(mean_f, x, y, r)
    obs = BallObservation(
        camera=cam,  # type: ignore[arg-type]
        frame=0,
        x=float(x),
        y=float(y),
        r=float(r),
        confidence=float((arc_deg / 360.0) * fit_quality),
        centre_sigma_px=float(centre_sigma_px),
        r_sigma_px=float(r_sigma_px),
        brightness=float(contrast),
        saturated_fraction=sat_frac,
        arc_deg=float(arc_deg),
        merged=bool(reg.merged),
    )
    return obs, sat_frac


def _fit_shading(
    cam: str,
    mean_f: np.ndarray,
    mean_u8: np.ndarray,
    reg: Region,
    reg_res: RegionSearch,
    parent: int,
    model: CameraModel,
    r_min: float,
    r_max: float,
    *,
    down_dir_rad: float,
    seed_xyr: tuple[float, float, float] | None = None,
    seat_pts_px: np.ndarray | None = None,
) -> tuple[BallObservation, float] | None:
    """Steps 3 / 9: radial edges with seat removal, fit_circle, and the shading refinement.

    None if the shading model does not explain the image to its noise. ``parent``: the label of
    the region that contains ``reg`` (``_split_regions``), or the label of ``reg``."""
    sx, sy, sr = (
        seed_xyr
        if seed_xyr is not None
        else (
            reg.x,
            reg.y,
            min(max(reg.radius_px, r_min), r_max),
        )
    )
    contrast0 = region_contrast(mean_u8, reg, reg_res)
    ep = edge_points(mean_f, sx, sy, sr, rays=128, min_gradient=edge_threshold(contrast0))
    if ep.points.shape[0] < 16:
        return None

    if seat_pts_px is not None and seat_pts_px.size > 0:
        d2 = np.min(
            (ep.points[:, 0:1] - seat_pts_px[None, :, 0]) ** 2
            + (ep.points[:, 1:2] - seat_pts_px[None, :, 1]) ** 2,
            axis=1,
        )
        keep = d2 > (SEAT_EXCLUDE_MARGIN_PX * SEAT_EXCLUDE_MARGIN_PX)
    else:
        keep = _outside_seat(ep.angles, down_dir_rad)

    if int(np.count_nonzero(keep)) < 16:
        return None
    try:
        cfit: CircleFit = fit_circle(ep.points[keep], ep.gradients[keep])
    except ValueError:
        return None
    if not (r_min <= cfit.r <= r_max and cfit.arc_deg >= 120.0 and cfit.rms_px <= 0.15 * cfit.r):
        return None

    labels = reg_res.labels
    assert labels is not None
    use = (labels == 0) | (labels == reg.label)
    if parent != reg.label:
        use |= _ball_pixels(labels, parent, cfit)
    if seat_pts_px is not None and seat_pts_px.size > 0:
        use &= ~_exclude_points_mask(
            mean_f.shape, cfit.x, cfit.y, cfit.r, seat_pts_px, SEAT_EXCLUDE_MARGIN_PX
        )
    else:
        use &= ~_exclude_sector_mask(
            mean_f.shape, cfit.x, cfit.y, cfit.r, down_dir_rad, math.radians(SEAT_SECTOR_HALF_DEG)
        )
    # Exclude sectors of any edge-fit outliers as well.
    bad_ang = ep.angles[keep][~cfit.inliers]
    if bad_ang.size > 0:
        half_sect = math.radians(shading.SECTOR_HALF_DEG)
        for ang in bad_ang:
            use &= ~_exclude_sector_mask(
                mean_f.shape, cfit.x, cfit.y, cfit.r, float(ang), half_sect
            )

    shaded = shading.refine_circle(
        mean_f,
        cfit.x,
        cfit.y,
        cfit.r,
        use=use,
        background=reg_res.background_level,
        camera_model=model,
        # The limit and the uncertainty of the calibration are for the noise estimate (issue #513).
        grey_noise=False,
    )
    limit = shading.MAX_SHIFT_FRACTION * cfit.r
    if (
        shaded is None
        or not math.isfinite(shaded.centre_sigma_px)
        or not r_min <= shaded.r <= r_max
        or math.hypot(shaded.x - cfit.x, shaded.y - cfit.y) > limit
        or abs(shaded.r - cfit.r) > limit
        or shaded.fit_ratio > SHADING_RATIO_MAX
    ):
        return None
    ratio = shaded.fit_ratio if math.isfinite(shaded.fit_ratio) else 1.0
    return _observation(
        cam,
        mean_f,
        reg,
        contrast0,
        (shaded.x, shaded.y, shaded.r),
        max(FIXTURE_SIGMA_FLOOR_PX, float(shaded.centre_sigma_px) * max(1.0, ratio)),
        max(FIXTURE_SIGMA_FLOOR_PX, float(shaded.r_sigma_px)),
        cfit.arc_deg,
        math.exp(-max(0.0, ratio - 1.0)),
    )


def _marked_circles(
    cam: str,
    mean_f: np.ndarray,
    mean_u8: np.ndarray,
    regions: Sequence[tuple[Region, RegionSearch]],
    starts: Sequence[BallObservation],
    model: CameraModel,
    r_min: float,
    r_max: float,
    *,
    down_dir_rad: float,
) -> list[tuple[BallObservation, float] | None]:
    """Steps 3 and 6: the fit for balls that have marks (``marked_ball``), of the balls of one
    camera together, from their circles ``starts``.

    None for each ball that the fit does not explain, or whose circle is not at its start."""
    half = math.radians(SEAT_SECTOR_HALF_DEG)
    circles = [(o.x, o.y, o.r) for o in starts]
    uses = [~_exclude_sector_mask(mean_f.shape, *c, down_dir_rad, half) for c in circles]
    fits = fit_marked_balls(mean_f, circles, uses, model)
    if fits is None:
        return [None] * len(starts)
    # The robust fit can stop at more than one minimum. A second fit starts on the other side of
    # the first result. The better one is the result, and their difference is in the uncertainty.
    others = []
    for f, (x, y, _) in zip(fits, circles, strict=True):
        dx, dy = f.x - x, f.y - y
        part = min(1.0, MARKED_START_SHIFT_PX / max(math.hypot(dx, dy), 1e-9))
        others.append((f.x + part * dx, f.y + part * dy, f.r))
    again = fit_marked_balls(mean_f, others, uses, model)
    if again is None:
        return [None] * len(starts)
    apart = [
        (math.hypot(f.x - g.x, f.y - g.y) / math.sqrt(2.0), abs(f.r - g.r))
        for f, g in zip(fits, again, strict=True)
    ]
    if sum(f.scale_dn for f in again) < sum(f.scale_dn for f in fits):
        fits = again
    best = max(f.explained for f in fits)
    out: list[tuple[BallObservation, float] | None] = []
    for (reg, search), start, fit, (dc, dr) in zip(regions, starts, fits, apart, strict=True):
        found = _observation(
            cam,
            mean_f,
            reg,
            region_contrast(mean_u8, reg, search),
            (fit.x, fit.y, fit.r),
            math.hypot(MARKED_SIGMA_FLOOR_PX, MARKED_SIGMA_FACTOR * fit.centre_sigma_px, dc),
            math.hypot(MARKED_SIGMA_FLOOR_PX, MARKED_SIGMA_FACTOR * fit.r_sigma_px, dr),
            start.arc_deg,
            fit.explained,
        )
        good = (
            fit.scale_dn <= MARKED_SCALE_MAX_DN
            and fit.explained >= max(MARKED_EXPLAINED_MIN, best - MARKED_EXPLAINED_WORSE_MAX)
            and fit.dark_arc_deg < MARKED_DARK_ARC_MAX_DEG
            and fit.curve_rise >= MARKED_CURVE_RISE_MIN
            and fit.bright_dn >= MARKED_BRIGHT_MIN_DN
            and r_min <= fit.r <= r_max
            and _shading_agrees(found[0], start)
        )
        out.append(found if good else None)
    return out


def _fit_outline(
    cam: str,
    mean_f: np.ndarray,
    mean_u8: np.ndarray,
    reg: Region,
    reg_res: RegionSearch,
    model: CameraModel,
    r_min: float,
    r_max: float,
    *,
    down_dir_rad: float,
) -> tuple[BallObservation, float] | None:
    """Step 3: the outline circle as the result, with its larger uncertainty."""
    contrast0 = region_contrast(mean_u8, reg, reg_res)
    fit = _outline_circle(mean_f, reg, reg_res, contrast0, r_min, r_max, down_dir_rad)
    if fit is None:
        return None
    found = _observation(
        cam,
        mean_f,
        reg,
        contrast0,
        (fit.x, fit.y, fit.r),
        max(OUTLINE_SIGMA_FRACTION * fit.r, fit.centre_sigma_px),
        max(OUTLINE_SIGMA_FRACTION * fit.r, fit.r_sigma_px),
        fit.arc_deg,
        math.exp(-fit.rms_px),
    )
    if fit.rms_px > OUTLINE_RMS_MAX_PX:
        h, w = mean_f.shape
        if not (fit.r <= fit.x <= w - 1 - fit.r and fit.r <= fit.y <= h - 1 - fit.r):
            return None
        marked = _marked_circles(
            cam,
            mean_f,
            mean_u8,
            [(reg, reg_res)],
            [found[0]],
            model,
            r_min,
            r_max,
            down_dir_rad=down_dir_rad,
        )
        if marked[0] is None:
            return None
    return found


def _shading_agrees(shaded: BallObservation, outline: BallObservation | None) -> bool:
    """False if the shading circle is a wrong one: it is not at the outline circle of the ball.

    Without an outline circle there is nothing to compare, and the shading circle stays."""
    return outline is None or (
        math.hypot(shaded.x - outline.x, shaded.y - outline.y) <= SHADING_OUTLINE_SHIFT_MAX_PX
        and outline.r - shaded.r <= SHADING_OUTLINE_SMALLER_MAX_PX
    )


def _detect_pass1(
    cam: str,
    mean_f: np.ndarray,
    mean_u8: np.ndarray,
    model: CameraModel,
    cam_cal: CameraCalibration,
) -> list[_BallCandidate]:
    """Steps 2 & 3 on one camera mean image."""
    r_min, r_max = ball_radius_range_px(model.fx_px)
    ctx = DetectContext(
        camera=cam,  # type: ignore[arg-type]
        frame=0,
        flash_count=1,
        ball_r_min_px=r_min,
        ball_r_max_px=r_max,
        camera_model=model,
    )
    reg_res = find_regions(mean_u8, ctx)
    if reg_res.labels is None:
        return []
    down = geometry.down_cam(cam_cal, cam)  # type: ignore[arg-type]
    down_ang = math.atan2(float(down[1]), float(down[0]))
    out: list[_BallCandidate] = []
    done: set[int] = set()
    for reg in reg_res.regions:
        fitted = _fit_shading(
            cam,
            mean_f,
            mean_u8,
            reg,
            reg_res,
            reg.label,
            model,
            r_min,
            r_max,
            down_dir_rad=down_ang,
        )
        if fitted is None:
            continue
        outlined = _fit_outline(
            cam, mean_f, mean_u8, reg, reg_res, model, r_min, r_max, down_dir_rad=down_ang
        )
        outline = None if outlined is None else outlined[0]
        # A region with a wrong shading circle is split, as each other region that is refused.
        if _shading_agrees(fitted[0], outline):
            out.append(_BallCandidate(reg, reg_res, reg.label, *fitted, outline, True))
            done.add(reg.label)
    for reg, search, parent in _split_regions(mean_u8, reg_res, r_min, r_max, done):
        fitted = _fit_shading(
            cam, mean_f, mean_u8, reg, search, parent, model, r_min, r_max, down_dir_rad=down_ang
        )
        outlined = _fit_outline(
            cam, mean_f, mean_u8, reg, search, model, r_min, r_max, down_dir_rad=down_ang
        )
        outline = None if outlined is None else outlined[0]
        shaded = fitted is not None and _shading_agrees(fitted[0], outline)
        if not shaded:
            fitted = outlined
        if fitted is not None:
            out.append(_BallCandidate(reg, search, parent, *fitted, outline, shaded))
    return out


def _with_marks(
    cam: str,
    mean_f: np.ndarray,
    mean_u8: np.ndarray,
    cands: Sequence[_BallCandidate],
    model: CameraModel,
    cam_cal: CameraCalibration,
) -> list[_BallCandidate]:
    """Step 6: the four candidates of one camera, with the circle of the fit for balls with marks
    in place of each outline circle. A ball that this fit refuses keeps its outline circle."""
    if all(c.shaded for c in cands):
        return list(cands)
    down = geometry.down_cam(cam_cal, cam)  # type: ignore[arg-type]
    marked = _marked_circles(
        cam,
        mean_f,
        mean_u8,
        [(c.region, c.search) for c in cands],
        [c.obs if c.outline is None else c.outline for c in cands],
        model,
        *ball_radius_range_px(model.fx_px),
        down_dir_rad=math.atan2(float(down[1]), float(down[0])),
    )
    return [
        c if c.shaded or m is None else replace(c, obs=m[0], sat_outline_frac=m[1])
        for c, m in zip(cands, marked, strict=True)
    ]


def _project_seat_points(
    p_fix: np.ndarray,
    radius_m: float,
    r_uf: np.ndarray,
    t_uf: np.ndarray,
    cam_cal: CameraCalibration,
    cam: str,
) -> np.ndarray:
    """Step 9: project contact circle and pedestal post into ``cam`` image coordinates."""
    model = cam_cal.cameras[cam]  # type: ignore[index]
    r_uc, t_uc = geometry.pose_of(cam_cal, cam, cam_cal.t_unit_cam_b)  # type: ignore[arg-type]
    dz_top = math.sqrt(
        max(0.0, radius_m * radius_m - SEAT_CONTACT_RADIUS_M * SEAT_CONTACT_RADIUS_M)
    )
    z_top = float(p_fix[2]) - dz_top
    angs = np.linspace(0.0, 2.0 * math.pi, 24, endpoint=False)
    pts_fix: list[np.ndarray] = []
    for a in angs:
        ca, sa = math.cos(a), math.sin(a)
        pts_fix.append(
            p_fix + np.array([SEAT_CONTACT_RADIUS_M * ca, SEAT_CONTACT_RADIUS_M * sa, -dz_top])
        )
        pts_fix.append(
            p_fix + np.array([SEAT_OUTER_RADIUS_M * ca, SEAT_OUTER_RADIUS_M * sa, -dz_top])
        )
    for frac in (0.35, 0.70, 1.0):
        z = z_top - frac * max(0.002, z_top - BASE_TOP_M)
        for a in angs[::2]:
            pts_fix.append(
                np.array(
                    [
                        p_fix[0] + SEAT_OUTER_RADIUS_M * math.cos(a),
                        p_fix[1] + SEAT_OUTER_RADIUS_M * math.sin(a),
                        z,
                    ]
                )
            )
    arr = np.stack(pts_fix, axis=0)
    p_unit = arr @ r_uf.T + t_uf
    p_cam = (p_unit - t_uc) @ r_uc
    front = p_cam[:, 2] > 0.05
    if not np.any(front):
        return np.zeros((0, 2), dtype=np.float64)
    pc = p_cam[front]
    return geometry.to_pixels(model, pc[:, 0] / pc[:, 2], pc[:, 1] / pc[:, 2])


@dataclass(frozen=True, slots=True)
class _MatchedPair:
    idx_a: int
    idx_b: int
    p_unit: np.ndarray
    epi_px: float


def _match_pairs(
    cands_a: Sequence[_BallCandidate],
    cands_b: Sequence[_BallCandidate],
    cam_cal: CameraCalibration,
) -> list[_MatchedPair]:
    """Step 5: epipolar pairing and stereo triangulation."""
    if not cands_a or not cands_b:
        return []
    ma, mb = cam_cal.cameras["a"], cam_cal.cameras["b"]
    xa = np.array([c.obs.x for c in cands_a], dtype=np.float64)
    ya = np.array([c.obs.y for c in cands_a], dtype=np.float64)
    ra = np.array([c.obs.r for c in cands_a], dtype=np.float64)
    xb = np.array([c.obs.x for c in cands_b], dtype=np.float64)
    yb = np.array([c.obs.y for c in cands_b], dtype=np.float64)
    rb = np.array([c.obs.r for c in cands_b], dtype=np.float64)
    da, _ = geometry.sphere_from_circles(ma, xa, ya, ra)
    db, _ = geometry.sphere_from_circles(mb, xb, yb, rb)
    epi = geometry.epipolar_distance_px(cam_cal, da, db)

    pose_a = geometry.pose_of(cam_cal, "a", cam_cal.t_unit_cam_b)
    pose_b = geometry.pose_of(cam_cal, "b", cam_cal.t_unit_cam_b)

    pairs: list[tuple[int, int]] = []
    for i in range(len(cands_a)):
        for j in range(len(cands_b)):
            if epi[i, j] <= EPIPOLAR_PAIR_MAX_PX:
                pairs.append((i, j))
    if not pairs:
        return []

    ca_arr = np.array([[cands_a[i].obs.x, cands_a[i].obs.y, cands_a[i].obs.r] for i, _ in pairs])
    cb_arr = np.array([[cands_b[j].obs.x, cands_b[j].obs.y, cands_b[j].obs.r] for _, j in pairs])
    sa_arr = np.array([cands_a[i].obs.centre_sigma_px for i, _ in pairs])
    sb_arr = np.array([cands_b[j].obs.centre_sigma_px for _, j in pairs])
    sol = geometry.triangulate_circles(
        (ma, mb),
        (pose_a, pose_b),
        (ca_arr, cb_arr),
        (sa_arr, sb_arr),
        angle_min_rad=math.radians(1.0),
    )
    out: list[_MatchedPair] = []
    for k, (i, j) in enumerate(pairs):
        if sol.reason[k] != "":
            continue
        depth = float(sol.p_unit_m[k, 2])
        if PAIR_DEPTH_MIN_M <= depth <= PAIR_DEPTH_MAX_M:
            out.append(_MatchedPair(i, j, sol.p_unit_m[k], float(epi[i, j])))
    out.sort(key=lambda m: m.epi_px)
    return out


def _select_four_disjoint(pairs: Sequence[_MatchedPair]) -> list[list[_MatchedPair]]:
    """Generate distinct 4-tuples of matched pairs with disjoint A and B indices."""
    if len(pairs) < 4:
        return []
    combos: list[list[_MatchedPair]] = []
    for sub in itertools.combinations(pairs[:12], 4):
        ia = {p.idx_a for p in sub}
        ib = {p.idx_b for p in sub}
        if len(ia) == 4 and len(ib) == 4:
            combos.append(list(sub))
    return combos


def _handedness_sign(pts: np.ndarray) -> int:
    v = float(np.dot(np.cross(pts[1] - pts[0], pts[2] - pts[0]), pts[3] - pts[0]))
    return 1 if v >= 0.0 else -1


def _identify_fixture(
    combos: Sequence[list[_MatchedPair]],
    cands_a: Sequence[_BallCandidate],
    cands_b: Sequence[_BallCandidate],
    fdef: FixtureDefinition,
    cam_cal: CameraCalibration,
) -> tuple[
    list[_MatchedPair] | None,
    tuple[int, ...] | None,
    str | None,
    np.ndarray | None,
    np.ndarray | None,
]:
    """Steps 6 & 7: identify ball order against fixture definition and check chirality.

    The best set of four pairs is also in the result with ``fixture_not_found`` and
    ``ball_ambiguous``: more accurate circles can give it its names."""
    names = fdef.ball_names
    pos_map = fdef.positions_m()
    fix_pts = np.stack([pos_map[n] for n in names], axis=0)
    pair_idx = list(itertools.combinations(range(4), 2))
    d_def = np.array([np.linalg.norm(fix_pts[i] - fix_pts[j]) for i, j in pair_idx])
    d_def_sq = float(np.sum(d_def * d_def))

    f_mean = 0.5 * (cam_cal.cameras["a"].fx_px + cam_cal.cameras["b"].fx_px)
    baseline = float(np.linalg.norm(cam_cal.t_unit_cam_b))

    best: tuple[float, float, list[_MatchedPair], tuple[int, ...], float] | None = None
    second_rms = math.inf

    for four in combos:
        pts_u = np.stack([p.p_unit for p in four], axis=0)
        d_mean = float(np.mean(np.linalg.norm(pts_u, axis=1)))
        sig_c = max(
            FIXTURE_SIGMA_FLOOR_PX,
            max(
                max(cands_a[p.idx_a].obs.centre_sigma_px, cands_b[p.idx_b].obs.centre_sigma_px)
                for p in four
            ),
        )
        sig_d = 2.0 * d_mean * d_mean * sig_c / max(1e-6, f_mean * baseline)
        rms_lim = 4.0 * sig_d + 0.001

        for perm in itertools.permutations(range(4)):
            ordered = pts_u[list(perm)]
            d_obs = np.array([np.linalg.norm(ordered[i] - ordered[j]) for i, j in pair_idx])
            s = float(np.dot(d_obs, d_def)) / d_def_sq
            rms = float(np.sqrt(np.mean((d_obs / max(1e-6, s) - d_def) ** 2)))
            if best is None or rms < best[0]:
                if best is not None:
                    second_rms = min(second_rms, best[0])
                best = (rms, s, four, perm, rms_lim)
            elif rms < second_rms:
                second_rms = rms

    if best is None:
        return None, None, "fixture_not_found", None, None

    best_rms, best_s, best_four, best_perm, best_lim = best
    if not (0.95 <= best_s <= 1.05):
        return best_four, best_perm, "scale_error_high", None, None
    if best_rms >= best_lim:
        return best_four, best_perm, "fixture_not_found", None, None
    if second_rms <= best_lim or second_rms <= 3.0 * best_rms:
        return best_four, best_perm, "ball_ambiguous", None, None

    ordered_pts = np.stack([best_four[k].p_unit for k in best_perm], axis=0)
    if _handedness_sign(ordered_pts) != _handedness_sign(fix_pts):
        return best_four, best_perm, "mirror", None, None

    r0, t0 = rigid_fit(fix_pts * best_s, ordered_pts)
    return best_four, best_perm, None, r0, t0


#: One trial for each iteration: the limit of the iterations counts each trial.
_POSE_RULES = Rules(
    iterations=30,
    trials=1,
    lam_start=1e-4,
    lam_min=1e-9,
    accept="<=",
    singular="stop",
    no_decrease="continue",
)


def _fit_pose(
    r_init: np.ndarray,
    t_init: np.ndarray,
    fix_pts: np.ndarray,
    radii_m: np.ndarray,
    obs_a: np.ndarray,
    obs_b: np.ndarray,
    cam_cal: CameraCalibration,
    *,
    t_cam_b_base: np.ndarray,
    fit_scale: bool,
    eps_init: float = 0.0,
) -> tuple[np.ndarray, np.ndarray, float, np.ndarray, np.ndarray]:
    """Step 8: minimize image centre residuals over ``R = R0 @ exp(w)``, ``t``, and opt ``eps``."""
    ma, mb = cam_cal.cameras["a"], cam_cal.cameras["b"]
    pose_a = (np.eye(3), np.zeros(3))
    r_ub = np.asarray(cam_cal.R_unit_cam_b, dtype=np.float64)
    obs_all = np.vstack([obs_a, obs_b]).ravel()  # (16,)

    dof = 7 if fit_scale else 6
    p = np.zeros(dof, dtype=np.float64)
    p[3:6] = t_init
    if fit_scale:
        p[6] = eps_init
    r_base = r_init.copy()

    def residuals(vec: np.ndarray) -> np.ndarray:
        r_cur = r_base @ exp_so3(vec[:3])
        t_cur = vec[3:6]
        eps = float(vec[6]) if fit_scale else 0.0
        t_cb = t_cam_b_base / (1.0 + eps)
        pose_b = (r_ub, t_cb)
        p_u = fix_pts @ r_cur.T + t_cur
        pred_a = np.empty((len(fix_pts), 2), dtype=np.float64)
        pred_b = np.empty((len(fix_pts), 2), dtype=np.float64)
        for i in range(len(fix_pts)):
            ca = geometry.ball_circles(ma, pose_a, p_u[i : i + 1], float(radii_m[i]))[0]
            cb = geometry.ball_circles(mb, pose_b, p_u[i : i + 1], float(radii_m[i]))[0]
            pred_a[i] = ca[:2]
            pred_b[i] = cb[:2]
        return obs_all - np.vstack([pred_a, pred_b]).ravel()

    diff = 1e-6

    def jacobian(vec: np.ndarray) -> np.ndarray:
        jac = np.empty((obs_all.size, dof), dtype=np.float64)
        for k in range(dof):
            dp = np.zeros(dof, dtype=np.float64)
            dp[k] = diff
            jac[:, k] = (residuals(vec + dp) - residuals(vec - dp)) / (2.0 * diff)
        return jac

    # The state of the fit: the residuals and the cost.
    def linearise(vec: np.ndarray, state: tuple[np.ndarray, float]) -> Normal:
        nonlocal r_base
        # Refresh linearization base so w stays near 0 (exact right-perturbation Jacobian!).
        r_base = r_base @ exp_so3(vec[:3])
        vec[:3] = 0.0
        jac = jacobian(vec)
        jtj = jac.T @ jac
        # residuals = obs - pred, so d(res)/dp = -d(pred)/dp; Gauss-Newton step.
        return Normal(jtj, -jac.T @ state[0], np.diag(jtj) + 1e-12, state[1])

    def trial(vec: np.ndarray) -> tuple[float, tuple[np.ndarray, float]] | None:
        if fit_scale and (1.0 + vec[6]) <= 0.1:
            return None
        res = residuals(vec)
        if not np.all(np.isfinite(res)):
            return None
        cost = float(np.dot(res, res))
        return cost, (res, cost)

    def finished(s: Step) -> str | None:
        at_minimum = (
            abs(s.cost_before - s.cost) <= 1e-12 * max(1.0, s.cost_before)
            and float(np.max(np.abs(s.step))) < 1e-7
        )
        return "converged" if at_minimum else None

    res = residuals(p)
    start = (res, float(np.dot(res, res)))
    fit = minimise(p, start, linearise, trial, finished, _POSE_RULES)
    p, res = fit.p, fit.state[0]
    r_fin = r_base @ exp_so3(p[:3])
    t_fin = p[3:6].copy()
    eps_fin = float(p[6]) if fit_scale else 0.0
    p[:3] = 0.0
    r_base = r_fin
    return r_fin, t_fin, eps_fin, res, jacobian(p)


def _failed_result(
    cam_cal: CameraCalibration,
    fdef: FixtureDefinition | None,
    session_calibration_id: str,
    created_utc: datetime,
    reasons: tuple[str, ...],
    level_reference: str | None,
    ref_images: Mapping[str, np.ndarray],
    frames_used: Mapping[str, int],
) -> FixtureSolveResult:
    scal = SessionCalibration(
        session_calibration_id=session_calibration_id,
        calibration_id=cam_cal.calibration_id,
        fixture_id="" if fdef is None else fdef.fixture_id,
        created_utc=created_utc,
        status="fail",
        reasons=reasons,
        R_unit_fixture=nominal_r_unit_fixture(cam_cal.R_unit_cam_b, cam_cal.t_unit_cam_b),
        t_unit_fixture=np.array([0.0, 0.0, 0.6], dtype=np.float64),
        t_unit_cam_b=cam_cal.t_unit_cam_b,
        distance_m=0.6,
        aim_sigma_deg=5.0,
        level_sigma_deg=5.0,
        pointing_sigma_deg=POINTING_SIGMA_FIRST_DEG,
        level_reference=level_reference,
        scale_error_ratio=0.0,
        scale_error_ratio_sigma=None,
    )
    return FixtureSolveResult(
        calibration=scal,
        matched_balls=(),
        rms_px=float("inf"),
        max_error_px=float("inf"),
        rms_rigid_px=float("inf"),
        scale_factor=1.0,
        epipolar_rms_px=float("inf"),
        ball_residual_max_m=float("inf"),
        centre_sigma_px=float("inf"),
        distance_sigma_m=float("inf"),
        frames_used=frames_used,
        reference_images=ref_images,
    )


def print_scale_reason(factor: float) -> str:
    """The reason that tells the scale factor of the print, for example ``print_scale=0.9965``
    (spec section 14.3). The only reason with a value."""
    return f"{PRINT_SCALE_REASON}={factor:.6g}"


def solve_fixture(
    frames_a: np.ndarray | Sequence[np.ndarray],
    frames_b: np.ndarray | Sequence[np.ndarray],
    camera_calibration: CameraCalibration,
    fixture_definition: FixtureDefinition | None = None,
    *,
    session_calibration_id: str = "sc-1",
    created_utc: datetime | None = None,
    level_reference: str | None = "mat",
) -> FixtureSolveResult:
    """Solve session fixture pose, scale check, and uncertainties (spec section 14).

    ``fixture_definition`` None gives the result ``fail`` with the reason
    ``no_fixture_definition`` (spec section 14.3)."""
    now_dt = created_utc or datetime.now(UTC)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=UTC)

    fa_list = _coerce_frames(frames_a)
    fb_list = _coerce_frames(frames_b)
    frames_used = {"a": len(fa_list), "b": len(fb_list)}

    # Spec 14.3: no fixture definition gives the fail ``no_fixture_definition``. The example of
    # spec 13.3 is never used in its place (review F1 of #202).
    no_def = fixture_definition is None
    fdef = fixture_definition

    mean_fa, u8_a = _mean_frames(fa_list)
    mean_fb, u8_b = _mean_frames(fb_list)
    ref_images: dict[str, np.ndarray] = {}
    if u8_a is not None:
        ref_images["a"] = u8_a
    if u8_b is not None:
        ref_images["b"] = u8_b

    if no_def or fdef is None:
        return _failed_result(
            camera_calibration,
            fdef,
            session_calibration_id,
            now_dt,
            ("no_fixture_definition",),
            level_reference,
            ref_images,
            frames_used,
        )
    if mean_fa is None or mean_fb is None or u8_a is None or u8_b is None:
        return _failed_result(
            camera_calibration,
            fdef,
            session_calibration_id,
            now_dt,
            ("ball_missing",),
            level_reference,
            ref_images,
            frames_used,
        )

    ma = camera_calibration.cameras["a"]
    mb = camera_calibration.cameras["b"]
    cands_a = _detect_pass1("a", mean_fa, u8_a, ma, camera_calibration)
    cands_b = _detect_pass1("b", mean_fb, u8_b, mb, camera_calibration)
    if len(cands_a) < 4 or len(cands_b) < 4:
        return _failed_result(
            camera_calibration,
            fdef,
            session_calibration_id,
            now_dt,
            ("ball_missing",),
            level_reference,
            ref_images,
            frames_used,
        )

    pairs = _match_pairs(cands_a, cands_b, camera_calibration)
    combos = _select_four_disjoint(pairs)
    four, perm, id_err, r0, t0 = _identify_fixture(
        combos, cands_a, cands_b, fdef, camera_calibration
    )
    if four is not None and id_err in (None, "fixture_not_found", "ball_ambiguous"):
        # The outline circles are not accurate: with the fit for balls with marks, do the pairs and
        # the names of these four balls again. If that fails, the first result stays.
        better_a = _with_marks(
            "a", mean_fa, u8_a, [cands_a[p.idx_a] for p in four], ma, camera_calibration
        )
        better_b = _with_marks(
            "b", mean_fb, u8_b, [cands_b[p.idx_b] for p in four], mb, camera_calibration
        )
        again = _identify_fixture(
            _select_four_disjoint(_match_pairs(better_a, better_b, camera_calibration)),
            better_a,
            better_b,
            fdef,
            camera_calibration,
        )
        if again[2] is None:
            cands_a, cands_b = better_a, better_b
            four, perm, id_err, r0, t0 = again
    if id_err is not None or four is None or perm is None or r0 is None or t0 is None:
        return _failed_result(
            camera_calibration,
            fdef,
            session_calibration_id,
            now_dt,
            (id_err or "fixture_not_found",),
            level_reference,
            ref_images,
            frames_used,
        )

    names = fdef.ball_names
    pos_map = fdef.positions_m()
    fix_pts = np.stack([pos_map[n] for n in names], axis=0)
    radii_m = np.array([fdef.radius_m(n) for n in names], dtype=np.float64)

    # Step 8 (pass 1) before projecting exact seats for Step 9 (pass 2).
    ca_p1 = np.array([[cands_a[four[k].idx_a].obs.x, cands_a[four[k].idx_a].obs.y] for k in perm])
    cb_p1 = np.array([[cands_b[four[k].idx_b].obs.x, cands_b[four[k].idx_b].obs.y] for k in perm])
    r_p1, t_p1, _, _, _ = _fit_pose(
        r0,
        t0,
        fix_pts,
        radii_m,
        ca_p1,
        cb_p1,
        camera_calibration,
        t_cam_b_base=camera_calibration.t_unit_cam_b,
        fit_scale=False,
    )

    # Step 9: pass 2 shading refinement with projected seat removal. A ball that the shading
    # model does not explain, or whose shading circle is not at its outline circle, keeps its
    # circle of pass 1.
    r_min_a, r_max_a = ball_radius_range_px(ma.fx_px)
    r_min_b, r_max_b = ball_radius_range_px(mb.fx_px)
    down_a = math.atan2(
        float(geometry.down_cam(camera_calibration, "a")[1]),
        float(geometry.down_cam(camera_calibration, "a")[0]),
    )
    down_b = math.atan2(
        float(geometry.down_cam(camera_calibration, "b")[1]),
        float(geometry.down_cam(camera_calibration, "b")[0]),
    )

    obs_pairs: list[tuple[BallObservation, BallObservation]] = []
    saturated_any = False
    all_shaded, outline_used = True, False
    for idx, _ball_name in enumerate(names):
        cand_a = cands_a[four[perm[idx]].idx_a]
        cand_b = cands_b[four[perm[idx]].idx_b]
        seat_a = _project_seat_points(
            fix_pts[idx], float(radii_m[idx]), r_p1, t_p1, camera_calibration, "a"
        )
        seat_b = _project_seat_points(
            fix_pts[idx], float(radii_m[idx]), r_p1, t_p1, camera_calibration, "b"
        )

        fit_a = _fit_shading(
            "a",
            mean_fa,
            u8_a,
            cand_a.region,
            cand_a.search,
            cand_a.parent,
            ma,
            r_min_a,
            r_max_a,
            down_dir_rad=down_a,
            seed_xyr=(cand_a.obs.x, cand_a.obs.y, cand_a.obs.r),
            seat_pts_px=seat_a,
        )
        fit_b = _fit_shading(
            "b",
            mean_fb,
            u8_b,
            cand_b.region,
            cand_b.search,
            cand_b.parent,
            mb,
            r_min_b,
            r_max_b,
            down_dir_rad=down_b,
            seed_xyr=(cand_b.obs.x, cand_b.obs.y, cand_b.obs.r),
            seat_pts_px=seat_b,
        )
        if fit_a is None or not _shading_agrees(fit_a[0], cand_a.outline):
            fit_a = (cand_a.obs, cand_a.sat_outline_frac)
            all_shaded = all_shaded and cand_a.shaded
            outline_used = outline_used or cand_a.obs is cand_a.outline
        if fit_b is None or not _shading_agrees(fit_b[0], cand_b.outline):
            fit_b = (cand_b.obs, cand_b.sat_outline_frac)
            all_shaded = all_shaded and cand_b.shaded
            outline_used = outline_used or cand_b.obs is cand_b.outline
        (oa, sata), (ob, satb) = fit_a, fit_b
        if sata > SATURATED_OUTLINE_LIMIT or satb > SATURATED_OUTLINE_LIMIT:
            saturated_any = True
        obs_pairs.append((oa, ob))

    obs_a_xy = np.array([[oa.x, oa.y] for oa, _ in obs_pairs], dtype=np.float64)
    obs_b_xy = np.array([[ob.x, ob.y] for _, ob in obs_pairs], dtype=np.float64)

    # Check epipolar residuals after sphere outline correction.
    da_p2, _ = geometry.sphere_from_circles(
        ma, obs_a_xy[:, 0], obs_a_xy[:, 1], np.array([oa.r for oa, _ in obs_pairs])
    )
    db_p2, _ = geometry.sphere_from_circles(
        mb, obs_b_xy[:, 0], obs_b_xy[:, 1], np.array([ob.r for _, ob in obs_pairs])
    )
    epi_diag = np.diag(geometry.epipolar_distance_px(camera_calibration, da_p2, db_p2))
    epi_rms = float(np.sqrt(np.mean(epi_diag * epi_diag)))

    # Pass 2 fits: rigid (eps=0) and free scale (eps fitted).
    r_rig, t_rig, _, res_rig, jac_rig = _fit_pose(
        r_p1,
        t_p1,
        fix_pts,
        radii_m,
        obs_a_xy,
        obs_b_xy,
        camera_calibration,
        t_cam_b_base=camera_calibration.t_unit_cam_b,
        fit_scale=False,
    )
    rms_rig = float(np.sqrt(np.mean(res_rig * res_rig)))

    r_sc, t_sc, eps_sc, res_sc, jac_sc = _fit_pose(
        r_rig,
        t_rig,
        fix_pts,
        radii_m,
        obs_a_xy,
        obs_b_xy,
        camera_calibration,
        t_cam_b_base=camera_calibration.t_unit_cam_b,
        fit_scale=True,
        eps_init=0.0,
    )
    rms_sc = float(np.sqrt(np.mean(res_sc * res_sc)))

    # Step 10: uncertainty covariance from J^T J with floor and DOF scaling (spec 14.2.10).
    # The error of an outline circle is systematic and the fit gives each ball the same weight: a
    # mean with accurate circles hides it. Thus one such circle or more gives the largest
    # uncertainty to all the balls.
    ball_sigs = [0.5 * (oa.centre_sigma_px + ob.centre_sigma_px) for oa, ob in obs_pairs]
    ball_sig = float(np.mean(ball_sigs))
    sigmas = [o.centre_sigma_px for pair in obs_pairs for o in pair]
    if outline_used:
        ball_sig = max(sigmas)
    elif not all_shaded:
        # The root mean square. The errors of the balls of one camera have a common part, which is
        # larger than the part of each ball. It moves the fixture along the view, and almost does
        # not turn it: the stated aim and level contain their error, but the stated distance is
        # too small (specification, section 14.2, "Known limits of the fit for balls with marks").
        ball_sig = math.sqrt(float(np.mean(np.square(sigmas))))
    sigma_c = max(FIXTURE_SIGMA_FLOOR_PX, rms_sc * math.sqrt(16.0 / 9.0), ball_sig)
    try:
        cov_sc = (sigma_c * sigma_c) * np.linalg.inv(jac_sc.T @ jac_sc + 1e-12 * np.eye(7))
        scale_sigma = math.sqrt(max(0.0, float(cov_sc[6, 6])))
    except np.linalg.LinAlgError:
        cov_sc = np.eye(7)
        scale_sigma = math.inf

    # Check flags before deciding whether step 12 correction runs.
    not_measured = fdef.measured_positions_m is None
    scale_check_weak = not math.isfinite(scale_sigma) or (
        3.0 * scale_sigma > FIXTURE_SCALE_FREE_MAX
    )

    fail_reasons: list[str] = []
    warn_reasons: list[str] = []

    if saturated_any:
        fail_reasons.append("saturated")
    if not_measured:
        warn_reasons.append("fixture_not_measured")
    if scale_check_weak:
        warn_reasons.append("scale_check_weak")

    abs_eps = abs(eps_sc)
    do_correct = False
    if abs_eps > FIXTURE_SCALE_FAIL_MAX and not scale_check_weak and not not_measured:
        fail_reasons.append("scale_error_high")
    elif abs_eps > FIXTURE_SCALE_FREE_MAX and not scale_check_weak and not not_measured:
        warn_reasons.append("scale_corrected")
        do_correct = True

    if epi_rms > EPIPOLAR_FAIL_PX:
        fail_reasons.append("epipolar_error_high")
    elif epi_rms > EPIPOLAR_WARN_PX:
        warn_reasons.append("epipolar_warning")

    # Step 12: use corrected t_unit_cam_b if scale_corrected, else keep rig or fit.
    if do_correct:
        t_cam_b_use = camera_calibration.t_unit_cam_b / (1.0 + eps_sc)
        r_fin, t_fin, _, res_fin, jac_fin = _fit_pose(
            r_sc,
            t_sc,
            fix_pts,
            radii_m,
            obs_a_xy,
            obs_b_xy,
            camera_calibration,
            t_cam_b_base=t_cam_b_use,
            fit_scale=False,
        )
    elif abs_eps <= FIXTURE_SCALE_FREE_MAX or scale_check_weak or not_measured:
        t_cam_b_use = camera_calibration.t_unit_cam_b
        r_fin, t_fin, res_fin, jac_fin = r_rig, t_rig, res_rig, jac_rig
    else:
        t_cam_b_use = camera_calibration.t_unit_cam_b
        r_fin, t_fin, res_fin, jac_fin = r_sc, t_sc, res_sc[:,], jac_sc[:, :6]

    fit_rms_px = float(np.sqrt(np.mean(res_fin * res_fin)))
    max_err_px = float(np.max(np.abs(res_fin)))
    sigma_c_fin = max(FIXTURE_SIGMA_FLOOR_PX, fit_rms_px * math.sqrt(16.0 / 9.0), ball_sig)
    try:
        cov6 = (sigma_c_fin * sigma_c_fin) * np.linalg.inv(jac_fin.T @ jac_fin + 1e-12 * np.eye(6))
    except np.linalg.LinAlgError:
        cov6 = np.eye(6)

    aim_sigma_deg = math.degrees(math.sqrt(max(0.0, float(cov6[1, 1] + cov6[2, 2]))))
    level_sigma_deg = math.degrees(math.sqrt(max(0.0, float(cov6[0, 0] + cov6[1, 1]))))
    dist_sig_m = math.sqrt(max(0.0, float(cov6[3, 3] + cov6[4, 4] + cov6[5, 5])))

    distance_m = float(np.linalg.norm(t_fin))

    # Triangulate observed ball centres with t_cam_b_use to measure 3D fixture residual.
    pose_b_use = (camera_calibration.R_unit_cam_b, t_cam_b_use)
    ca_arr = np.array([[oa.x, oa.y, oa.r] for oa, _ in obs_pairs])
    cb_arr = np.array([[ob.x, ob.y, ob.r] for _, ob in obs_pairs])
    sa_arr = np.array([oa.centre_sigma_px for oa, _ in obs_pairs])
    sb_arr = np.array([ob.centre_sigma_px for _, ob in obs_pairs])
    sol3d = geometry.triangulate_circles(
        (ma, mb),
        ((np.eye(3), np.zeros(3)), pose_b_use),
        (ca_arr, cb_arr),
        (sa_arr, sb_arr),
        angle_min_rad=math.radians(1.0),
    )
    fitted_unit = fix_pts @ r_fin.T + t_fin
    ball_res_m = float(np.max(np.linalg.norm(sol3d.p_unit_m - fitted_unit, axis=1)))

    # Remaining spec 14.3 & vision-frames 6.5 checks.
    if aim_sigma_deg > AIM_FAIL_DEG or level_sigma_deg > LEVEL_FAIL_DEG:
        fail_reasons.append("uncertainty_high")
    elif aim_sigma_deg > AIM_WARN_DEG or level_sigma_deg > LEVEL_WARN_DEG:
        warn_reasons.append("accuracy_below_target")

    if float(r_fin[0, 0]) < 0.707:
        fail_reasons.append("fixture_direction")
    if float(r_fin[1, 2]) > -0.5:
        fail_reasons.append("not_upright")
    if float(-(r_fin.T @ t_fin)[1]) >= 0.0:
        fail_reasons.append("unit_side")

    if not (
        FIXTURE_DISTANCE_MIN_M - FIXTURE_DISTANCE_TOL_M
        <= distance_m
        <= FIXTURE_DISTANCE_MAX_M + FIXTURE_DISTANCE_TOL_M
    ):
        fail_reasons.append("distance_out_of_range")

    if fit_rms_px > FIT_RMS_FAIL_PX or ball_res_m > BALL_RESIDUAL_FAIL_M:
        fail_reasons.append("fit_residual_high")

    if not_measured and fdef.print_scale != 1.0:
        warn_reasons.append(print_scale_reason(fdef.print_scale))

    all_reasons = list(dict.fromkeys(fail_reasons + warn_reasons))
    status: SessionCalibrationStatus = (
        "fail" if fail_reasons else ("warning" if warn_reasons else "ok")
    )

    scal = SessionCalibration(
        session_calibration_id=session_calibration_id,
        calibration_id=camera_calibration.calibration_id,
        fixture_id=fdef.fixture_id,
        created_utc=now_dt,
        status=status,
        reasons=tuple(all_reasons),
        R_unit_fixture=r_fin,
        t_unit_fixture=t_fin,
        t_unit_cam_b=t_cam_b_use,
        distance_m=distance_m,
        aim_sigma_deg=aim_sigma_deg,
        level_sigma_deg=level_sigma_deg,
        pointing_sigma_deg=POINTING_SIGMA_FIRST_DEG,
        level_reference=level_reference,
        scale_error_ratio=eps_sc,
        scale_error_ratio_sigma=scale_sigma if math.isfinite(scale_sigma) else None,
    )

    res_pairs = res_fin.reshape(8, 2)
    matched_out: list[FixtureBallObservation] = []
    for idx, name in enumerate(names):
        err_a = float(np.hypot(res_pairs[idx, 0], res_pairs[idx, 1]))
        err_b = float(np.hypot(res_pairs[4 + idx, 0], res_pairs[4 + idx, 1]))
        matched_out.append(
            FixtureBallObservation(
                name=name,
                a=obs_pairs[idx][0],
                b=obs_pairs[idx][1],
                p_unit_m=fitted_unit[idx].copy(),
                reprojection_err_px=max(err_a, err_b),
            )
        )

    return FixtureSolveResult(
        calibration=scal,
        matched_balls=tuple(matched_out),
        rms_px=fit_rms_px,
        max_error_px=max_err_px,
        rms_rigid_px=rms_rig,
        scale_factor=1.0 + eps_sc,
        epipolar_rms_px=epi_rms,
        ball_residual_max_m=ball_res_m,
        centre_sigma_px=sigma_c_fin,
        distance_sigma_m=dist_sig_m,
        frames_used=frames_used,
        reference_images=ref_images,
    )


def __getattr__(name: str) -> Any:
    """``fixture_presence`` is in ``flopshot.calibration.presence``, and it stays available here.

    That module imports this one, thus the import is at the first use (no import cycle)."""
    if name != "fixture_presence":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from flopshot.calibration.presence import fixture_presence

    return fixture_presence
