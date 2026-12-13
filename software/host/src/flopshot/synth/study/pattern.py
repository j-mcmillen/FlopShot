"""The flash pattern for the fixed camera arrangement (follow-up task F1 of the study).

The owner decided on 10 December 2026 (docs/critical-path.md): 0.25 m between the cameras,
each camera turned toward the other, the mount bar prints in one piece on a Bambu Lab P1S, and
a maximum of 8 flashes. docs/safety.md section 2.4 gives the exposure and bank calculation for
7 or 8 flashes that are 1500 us or more apart. This module gives the parts of the comparison
of the candidate patterns that are not the Monte Carlo of ``montecarlo``:

- the timing of each candidate: the sequence, the lead of the first flash before the impact
  (vision-design.md section 5.1), the camera exposure, the impact sound against the blank
  window of the firmware (issue #162),
- the fastest ball whose images after the impact all stay in the common view,
- the brightness of the objects that do not move (vision-design.md section 5, fact 1) on frames
  of the renderer of ``flopshot.synth``,
- the length of the mount bar against the bed of the printer.

All numbers are calculations on a model. They are not measurements.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from flopshot.synth.camera import CAMERAS
from flopshot.synth.constants import (
    BALL_RADIUS_M,
    FLASH_GAP_MIN_US,
    GRAVITY_MPS2,
    IMAGE_HEIGHT_PX,
    IMAGE_WIDTH_PX,
)
from flopshot.synth.flash import pattern_around_launch
from flopshot.synth.flight import ShotSpec, launch_velocity_target
from flopshot.synth.render import Renderer
from flopshot.synth.scene import Strobe
from flopshot.synth.shot import render_shot
from flopshot.synth.study import rendered, stereo
from flopshot.synth.study.arrangement import BALL_HEIGHT_M, CONVERGE_M, Placement
from flopshot.synth.study.estimator import (
    THRESHOLD_ABOVE_BG,
    THRESHOLD_MIN,
    CentreEstimator,
    background_level,
    estimate_circle,
)
from flopshot.synth.study.montecarlo import FlashPlan, ShotClass

#: docs/safety.md section 2.4: the calculation covers 7 or 8 flashes, 1500 us or more apart.
SAFETY_2_4_COUNTS = (7, 8)
SAFETY_2_4_PERIOD_MIN_US = 1500
#: docs/safety.md section 2.4, flashes of 12 us: the current of the last flash against the
#: first flash (typical, worst case). 7 flashes: table of the bank (95 %, worst 94 %).
#: 8 flashes: the item for 8 flashes (94 %, worst 93 %). The light follows the current.
LAST_FLASH_LIGHT_2_4 = {7: (0.95, 0.94), 8: (0.94, 0.93)}
#: The candidates of the comparison (owner decision of 10 December 2026, safety 2.4).
CANDIDATE_COUNTS = (7, 8)
CANDIDATE_BEFORE = (1, 2)
CANDIDATE_PERIODS_US = (1500, 1750, 2000)
#: Firmware first value of ``flash_delay_us`` (software/firmware/README.md, settings).
FLASH_DELAY_US = 200
#: The firmware blanks the microphone and the radar from the first flash to the end of the
#: last flash plus this time (software/firmware/main/blank.h; issue #162).
BLANK_AFTER_FLASH_US = 1500
#: As ``flopshot.core.checks.SPEED_OF_SOUND_M_S``.
SPEED_OF_SOUND_M_S = 343.0
#: The first detector: threshold = background + 40 grey levels, not below 30
#: (vision-design.md section 7.3 step 2).
DETECTOR_STEP_DN = 40
DETECTOR_MIN_DN = 30
#: vision-design.md section 10.1, flag ``saturated``: a moving ball image with a
#: ``saturated_fraction`` of more than 0.1.
SATURATED_FLAG_FRACTION = 0.1


def candidate_plans() -> tuple[FlashPlan, ...]:
    """All candidates: 7 or 8 flashes, 1 or 2 before the impact, 1500 / 1750 / 2000 us."""
    out = []
    for n in CANDIDATE_COUNTS:
        for b in CANDIDATE_BEFORE:
            for dt in CANDIDATE_PERIODS_US:
                out.append(FlashPlan(b, n - b, dt))
    return tuple(out)


def in_safety_2_4(plan: FlashPlan) -> bool:
    """True if docs/safety.md section 2.4 covers the pattern (7 or 8 flashes, 1500 us or more
    apart). The flash width of the calculation is up to 52 us."""
    return plan.total in SAFETY_2_4_COUNTS and plan.period_us >= SAFETY_2_4_PERIOD_MIN_US


def meets_5_1(plan: FlashPlan) -> bool:
    """vision-design.md section 5.1: 2 club images or more before the impact (thus 2 flashes
    before it), 3 moving images and 1 more that the club head can cover; strobe rules of
    controller-link.md section 7.7 (400 us or more between two flashes)."""
    return (
        plan.before >= 2 and plan.after >= 4 and plan.period_us - plan.width_us >= FLASH_GAP_MIN_US
    )


@dataclass(frozen=True, slots=True)
class Timing:
    """What a pattern needs from the trigger and the cameras (microseconds)."""

    sequence_us: int
    lead_us: int
    lead_min_us: int
    exposure_us: int
    blank_end_us: int
    sound_min_us: float
    sound_max_us: float

    @property
    def sound_in_blank(self) -> bool:
        return self.sound_max_us < self.blank_end_us


def timing(plan: FlashPlan, distance_min_m: float = 0.5, distance_max_m: float = 0.7) -> Timing:
    """The timing of one candidate.

    - ``sequence_us``: the start of the first flash to the end of the last flash.
    - ``lead_us``: the first flash before the impact, ``before x dt`` (vision-design.md 5.1).
      The trigger must come this time, plus the camera delay, plus ``flash_delay_us``, before
      the impact. The image time of the first flash after the impact is then 0 to dt after it.
      ``lead_min_us``: the lead if that image comes at the end of the interval.
    - ``exposure_us``: the shortest camera exposure, ``flash_delay_us`` + the sequence.
    - ``blank_end_us``: the end of the blank window of the firmware after the first flash.
    - ``sound_*_us``: the impact sound at the microphone after the first flash (lead + the
      distance from the ball to the unit / the speed of sound; issue #162).
    """
    seq = (plan.total - 1) * plan.period_us + plan.width_us
    lead = plan.before * plan.period_us
    lead_min = (plan.before - 1) * plan.period_us
    d_min = distance_min_m / SPEED_OF_SOUND_M_S * 1e6
    d_max = distance_max_m / SPEED_OF_SOUND_M_S * 1e6
    return Timing(
        sequence_us=seq,
        lead_us=lead,
        lead_min_us=lead_min,
        exposure_us=FLASH_DELAY_US + seq,
        blank_end_us=seq + BLANK_AFTER_FLASH_US,
        sound_min_us=lead_min + d_min,
        sound_max_us=lead + d_max,
    )


# ----------------------------------------------------------------- common view, fastest ball


def _in_common_view(placement: Placement, p_unit: np.ndarray) -> np.ndarray:
    rig = placement.rig
    ok = np.ones(p_unit.shape[0], dtype=bool)
    for cam in CAMERAS:
        pc = rig.to_cam(cam, p_unit)
        uv = rig.model(cam).project_cam(pc)
        r = rig.model(cam).fx_px * BALL_RADIUS_M / pc[:, 2]
        ok &= (
            (pc[:, 2] > 0.05)
            & (uv[:, 0] >= r - 0.5)
            & (uv[:, 0] <= IMAGE_WIDTH_PX - 0.5 - r)
            & (uv[:, 1] >= r - 0.5)
            & (uv[:, 1] <= IMAGE_HEIGHT_PX - 0.5 - r)
        )
    return ok


def images_in_view(
    placement: Placement, plan: FlashPlan, shot_class: ShotClass, speed_mps: float | None = None
) -> int:
    """The number of images after the impact in the common view for the worst shot of the
    class: the four corners of the launch angles, and the first image a full interval after
    the impact (the last image ``after x dt`` after it; the Monte Carlo draws this time
    uniformly in one interval, assumption S5). The smallest number of the corners."""
    geom = placement.geometry
    v = shot_class.speed_mps if speed_mps is None else speed_mps
    t = (np.arange(plan.after) + 1.0) * plan.dt_s
    p0 = geom.fixture_to_unit(np.array([0.0, 0.0, BALL_HEIGHT_M]))
    g = geom.dir_to_unit(np.array([0.0, 0.0, -GRAVITY_MPS2]))
    worst = plan.after
    for vla in shot_class.vla_deg:
        for hla in shot_class.hla_deg:
            vu = geom.dir_to_unit(launch_velocity_target(v, vla, hla))
            pos = p0 + vu * t[:, None] + 0.5 * g * (t * t)[:, None]
            ok = _in_common_view(placement, pos)
            n = int(np.argmin(ok)) if not ok.all() else plan.after
            worst = min(worst, n)
    return worst


def fastest_all_in_view_mps(
    placement: Placement, plan: FlashPlan, shot_class: ShotClass, *, hi_mps: float = 120.0
) -> float:
    """The largest ball speed (launch angles of the class) at which all the images after the
    impact stay in the common view in the worst case of ``images_in_view`` (bisection, 0.1 m/s).
    """
    lo, hi = 1.0, hi_mps
    if images_in_view(placement, plan, shot_class, lo) < plan.after:
        return math.nan
    if images_in_view(placement, plan, shot_class, hi) == plan.after:
        return hi
    while hi - lo > 0.05:
        mid = 0.5 * (lo + hi)
        if images_in_view(placement, plan, shot_class, mid) == plan.after:
            lo = mid
        else:
            hi = mid
    return lo


def separate_above_mps(plan: FlashPlan) -> float:
    """Two consecutive moving ball images do not touch above this speed (2 R / dt)."""
    return 2.0 * BALL_RADIUS_M / plan.dt_s


# ----------------------------------------------------------------- brightness (renderer)


@dataclass(frozen=True, slots=True)
class Brightness:
    """Grey levels (8 bits) of one camera frame of the renderer, without noise."""

    camera: str
    background_dn: float
    threshold_dn: float
    rest_peak_dn: int
    rest_saturated_fraction: float
    tee_peak_dn: int
    tee_saturated_fraction: float
    mat_at_tee_dn: float
    mat_near_path_dn: float
    mat_over_threshold_fraction: float
    moving_images: int
    moving_min_peak_dn: int
    moving_max_saturated_fraction: float
    moving_min_contrast_dn: float
    last_contrast_dn: float


def _disc(shape: tuple[int, int], x: float, y: float, r: float) -> np.ndarray:
    yy, xx = np.mgrid[0 : shape[0], 0 : shape[1]]
    return (xx - x) ** 2 + (yy - y) ** 2 <= r * r


def brightness(
    placement: Placement,
    plan: FlashPlan,
    strobe: Strobe,
    *,
    shot: ShotSpec,
    first_after_frac: float = 0.75,
    renderer: Renderer | None = None,
) -> list[Brightness]:
    """Render one shot with the ball, the tee and the mat (``render_shot``, no noise, no lens
    blur) with the flashes of ``plan`` and measure, in each camera:

    - the background and the threshold of the first detector (vision-design.md 7.3 steps 1
      and 2: the median of each 8th pixel and row, + 40, not below 30),
    - the ball at rest (inside its circle): the brightest pixel and the part at 255,
    - the tee (its box, without the ball at rest): the brightest pixel and the part at 255,
    - the mat beside the foot of the tee (the median): above the threshold, the region of the
      ball at rest joins the tee and the mat,
    - the mat near the path: the median in a ring of 1.3 to 1.6 radii around each moving ball
      image (the largest of the images); the part of the pixels that are not ball or tee that
      is above the threshold,
    - the moving ball images in the full view: the smallest brightest pixel, the largest part at
      255 (``saturated_fraction``), the smallest contrast (mean inside 0.8 radii minus the
      median of the ring), and the contrast of the last image.

    The image time of the first flash after the impact is ``first_after_frac x dt`` after it.
    """
    pattern = pattern_around_launch(
        shot.launch_us,
        before=plan.before,
        after=plan.after,
        period_us=plan.period_us,
        width_us=plan.width_us,
        first_after_us=first_after_frac * plan.period_us,
    )
    fr = render_shot(
        shot,
        placement.geometry,
        placement.rig,
        pattern,
        seed=None,
        strobe=strobe,
        renderer=renderer,
    )
    truth = fr.truth
    assert truth is not None
    out = []
    for cam in CAMERAS:
        img = fr.images[cam].astype(np.float64)
        shape = img.shape
        bg = float(np.median(img[::8, ::8]))
        thr = max(bg + DETECTOR_STEP_DN, DETECTOR_MIN_DN)
        rest = truth.at_rest_images[cam]
        rest_in = _disc(shape, rest.ellipse.x_px, rest.ellipse.y_px, rest.nominal_r_px)
        objects = _disc(shape, rest.ellipse.x_px, rest.ellipse.y_px, rest.nominal_r_px + 3)
        moving = []
        for ft in truth.moving():
            pr = ft.images[cam]
            e = pr.ellipse
            r = pr.nominal_r_px
            objects |= _disc(shape, e.x_px, e.y_px, r + 3)
            if r - 0.5 <= e.x_px <= shape[1] - 0.5 - r and r - 0.5 <= e.y_px <= shape[0] - 0.5 - r:
                moving.append((e.x_px, e.y_px, r))
        # The tee: the box of the cylinder from the mat to the ball, without the ball at rest.
        tee_box = np.zeros(shape, dtype=bool)
        top = rest.ellipse.y_px + rest.nominal_r_px
        bottom_pt = placement.geometry.fixture_to_unit(np.array([0.0, 0.0, 0.0]))
        bottom = float(placement.rig.project(cam, bottom_pt[None])[0][1])
        half = max(3, int(round(0.0025 * placement.rig.model(cam).fx_px / rest.depth_m)) + 2)
        x0 = int(round(rest.ellipse.x_px)) - half
        y0, y1 = int(math.floor(min(top, bottom))) - 1, int(math.ceil(max(top, bottom))) + 2
        tee_box[max(0, y0) : max(0, y1), max(0, x0) : max(0, x0 + 2 * half + 1)] = True
        tee_px = img[tee_box & ~rest_in]
        objects |= tee_box
        # The mat beside the foot of the tee (4 rows, 4 tee widths on each side).
        foot = np.zeros(shape, dtype=bool)
        yb = int(round(bottom))
        xc = int(round(rest.ellipse.x_px))
        foot[max(0, yb - 1) : yb + 3, max(0, xc - 4 * half) : xc + 4 * half + 1] = True
        foot &= ~tee_box & ~rest_in
        mat_foot = float(np.median(img[foot])) if foot.any() else math.nan
        rings = []
        mov_stats = []
        for x, y, r in moving:
            ring = _disc(shape, x, y, 1.6 * r) & ~_disc(shape, x, y, 1.3 * r) & ~objects
            ring_med = float(np.median(img[ring])) if ring.any() else math.nan
            rings.append(ring_med)
            inner = _disc(shape, x, y, 0.8 * r)
            circle = _disc(shape, x, y, r)
            mov_stats.append(
                (
                    int(img[circle].max()),
                    float(np.mean(img[circle] >= 255)),
                    float(img[inner].mean()) - ring_med,
                )
            )
        free = ~objects
        out.append(
            Brightness(
                camera=cam,
                background_dn=bg,
                threshold_dn=thr,
                rest_peak_dn=int(img[rest_in].max()),
                rest_saturated_fraction=float(np.mean(img[rest_in] >= 255)),
                tee_peak_dn=int(tee_px.max()) if tee_px.size else 0,
                tee_saturated_fraction=float(np.mean(tee_px >= 255)) if tee_px.size else 0.0,
                mat_at_tee_dn=mat_foot,
                mat_near_path_dn=float(np.nanmax(rings)) if rings else math.nan,
                mat_over_threshold_fraction=float(np.mean(img[free] > thr)),
                moving_images=len(moving),
                moving_min_peak_dn=min((s[0] for s in mov_stats), default=0),
                moving_max_saturated_fraction=max((s[1] for s in mov_stats), default=0.0),
                moving_min_contrast_dn=min((s[2] for s in mov_stats), default=math.nan),
                last_contrast_dn=mov_stats[-1][2] if mov_stats else math.nan,
            )
        )
    return out


# ----------------------------------------------------------------- mount bar

#: Bambu Lab P1S build plate (owner decision of 10 December 2026: one piece on the P1S).
BED_SIDE_MM = 256.0
#: First values of the study for the mount bar (the bar is not designed):
#: a clear edge of the bed on each side, the end wall of the bar beyond each camera board, the
#: distance from the optical centre back to the rear face of the camera board (lens and board).
BED_EDGE_MARGIN_MM = 5.0
BAR_END_WALL_MM = 5.0
OPTICAL_CENTRE_DEPTH_MM = 10.0
BOARD_WIDTHS_MM = (30.0, 38.0, 45.0)
BAR_WIDTHS_MM = (30.0, 40.0)


def toe_deg(baseline_m: float, converge_m: float = CONVERGE_M) -> float:
    return math.degrees(math.atan(baseline_m / 2.0 / converge_m))


def bar_length_mm(
    baseline_m: float,
    board_width_mm: float,
    *,
    converge_m: float = CONVERGE_M,
    depth_mm: float = OPTICAL_CENTRE_DEPTH_MM,
    end_wall_mm: float = BAR_END_WALL_MM,
) -> float:
    """The length of the mount bar along the baseline. Each camera board is centred on its
    optical centre (study section 13, E9) and turned by the toe angle. Its outer rear corner is
    ``w / 2 x cos(toe) + depth x sin(toe)`` from the optical centre along the bar. Then the end
    wall of the bar."""
    t = math.radians(toe_deg(baseline_m, converge_m))
    half = 0.5 * board_width_mm * math.cos(t) + depth_mm * math.sin(t) + end_wall_mm
    return 1000.0 * baseline_m + 2.0 * half


def bed_diagonal_max_mm(
    bar_width_mm: float, *, side_mm: float = BED_SIDE_MM, margin_mm: float = BED_EDGE_MARGIN_MM
) -> float:
    """The longest bar of width ``bar_width_mm`` on the diagonal of a square bed: a rectangle
    L x W at 45 degrees has a box of (L + W) / sqrt(2) on each side. Thus
    L = sqrt(2) x (side - 2 x margin) - W."""
    return math.sqrt(2.0) * (side_mm - 2.0 * margin_mm) - bar_width_mm


def largest_baseline_m(board_width_mm: float, bar_width_mm: float, **kw: float) -> float:
    """The largest baseline (axes that cross at ``CONVERGE_M``) whose bar fits on the bed
    diagonal (bisection, 0.1 mm)."""
    limit = bed_diagonal_max_mm(bar_width_mm)
    lo, hi = 0.0, 0.5
    if bar_length_mm(lo, board_width_mm, **kw) > limit:
        return math.nan
    while hi - lo > 1e-4:
        mid = 0.5 * (lo + hi)
        if bar_length_mm(mid, board_width_mm, **kw) <= limit:
            lo = mid
        else:
            hi = mid
    return lo


# ----------------------------------------------------------------- ball at rest (renderer)


@dataclass(frozen=True, slots=True)
class RestError:
    """The ball at rest of one rendered shot, measured with the reference estimator.

    ``dx_px``, ``dy_px``, ``dr_px``: the circle of the estimator minus the ellipse of the
    outline (as table rendered_images). ``ok``: the estimator gave a circle.
    ``saturated_fraction``: the part of the pixels inside the true circle at 255.
    ``region_ratio``: the area of the region above the threshold that contains the ball at rest
    / the area of the ball image (1: the region is the ball only)."""

    camera: str
    exclude: bool
    ok: bool
    dx_px: float
    dy_px: float
    dr_px: float
    saturated_fraction: float
    region_ratio: float


def _region_ratio(image: np.ndarray, x: float, y: float, r: float) -> float:
    thr = max(background_level(image) + THRESHOLD_ABOVE_BG, THRESHOLD_MIN)
    mask = (image > thr).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    _, labels = cv2.connectedComponents(mask, connectivity=8)
    lab = labels[int(round(y)), int(round(x))]
    if lab == 0:
        return 0.0
    return float(np.count_nonzero(labels == lab)) / (math.pi * r * r)


def rest_errors(
    placement: Placement,
    plan: FlashPlan,
    strobe: Strobe,
    *,
    shot: ShotSpec,
    psf_sigma_px: float,
    noise_seed: int,
    renderer: Renderer | None = None,
    estimator: CentreEstimator | None = None,
) -> tuple[list[RestError], dict[bool, np.ndarray | None]]:
    """Render one shot with the ball, the tee and the mat (the flashes of ``plan``, the first
    image after the impact 0.75 dt after it), add the lens blur and the noise, and measure the
    ball at rest in each camera with the reference estimator: with all the radial lines, and
    without the lines in a sector of 120 degrees around the down direction (the tee, as the
    seat of a fixture ball, calibration-fixture-spec.md 14.2 step 3).

    Second result: for each case, the error of the triangulated position of the ball at rest
    (vision-design.md 8.3: the correction of the sphere image, then the triangulation) in the
    fixture frame, in metres (None if a camera gave no circle).

    ``estimator``: in place of the reference estimator (``None``), with the same arguments
    (issue #188). An estimator without a sector rule gives the same circle for the two cases."""
    pattern = pattern_around_launch(
        shot.launch_us,
        before=plan.before,
        after=plan.after,
        period_us=plan.period_us,
        width_us=plan.width_us,
        first_after_us=0.75 * plan.period_us,
    )
    fr = render_shot(
        shot,
        placement.geometry,
        placement.rig,
        pattern,
        seed=None,
        strobe=strobe,
        renderer=renderer,
    )
    truth = fr.truth
    assert truth is not None
    rig, geom = placement.rig, placement.geometry
    out: list[RestError] = []
    pts: dict[bool, dict[str, tuple[float, float]]] = {False: {}, True: {}}
    for cam in CAMERAS:
        img = rendered.blur_and_expose(fr.electrons[cam], psf_sigma_px, placement, cam, noise_seed)
        pr = truth.at_rest_images[cam]
        e, r = pr.ellipse, pr.nominal_r_px
        inside = _disc(img.shape, e.x_px, e.y_px, r)
        sat = float(np.mean(img[inside] >= 255))
        ratio = _region_ratio(img, e.x_px, e.y_px, r)
        down = geom.dir_to_unit(np.array([0.0, 0.0, -0.02]))
        a = rig.project(cam, truth.p0_unit_m[None])[0]
        b = rig.project(cam, (truth.p0_unit_m + down)[None])[0]
        down_deg = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
        for exclude in (False, True):
            kwargs = {"exclude_dir_deg": down_deg if exclude else None, "exclude_half_deg": 60.0}
            if estimator is None:
                est = estimate_circle(img, (e.x_px, e.y_px), r, **kwargs)
            else:
                est = estimator(img, (e.x_px, e.y_px), r, camera=cam, flashes=plan.total, **kwargs)
            out.append(
                RestError(
                    cam,
                    exclude,
                    est.ok,
                    est.x_px - e.x_px if est.ok else math.nan,
                    est.y_px - e.y_px if est.ok else math.nan,
                    est.r_px - r if est.ok else math.nan,
                    sat,
                    ratio,
                )
            )
            if est.ok:
                cx, cy = stereo.sphere_corrected_centre(rig, cam, est.x_px, est.y_px, est.r_px)
                pts[exclude][cam] = (float(cx), float(cy))
    pos: dict[bool, np.ndarray | None] = {}
    for exclude in (False, True):
        if len(pts[exclude]) == 2:
            p = stereo.triangulate(
                rig, np.array([pts[exclude]["a"]]), np.array([pts[exclude]["b"]])
            )
            pos[exclude] = geom.dir_to_fixture(p[0] - truth.p0_unit_m)
        else:
            pos[exclude] = None
    return out, pos
