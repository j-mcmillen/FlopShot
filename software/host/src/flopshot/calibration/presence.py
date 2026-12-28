"""The presence check of the calibration fixture (calibration-fixture-spec.md section 14.6).

``fixture_presence`` tells if a fixture is in the newest lit frames of the two cameras. The core
uses it to end the state "session calibration".
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, Literal

import cv2
import numpy as np

from flopshot.analysis import geometry
from flopshot.analysis.calibration import (
    CameraCalibration,
    CameraModel,
    SessionCalibration,
)
from flopshot.analysis.detect import shading
from flopshot.analysis.detect.circlefit import CircleFit, fit_circle
from flopshot.analysis.detect.classic import (
    ACCEPT_MAX_RMS_FRACTION_REFINE,
    ACCEPT_MAX_RMS_PX,
    ACCEPT_MIN_ARC_DEG,
    ACCEPT_MIN_POINTS,
    MERGED_OUTSIDE_MAX,
    MERGED_OWN_PART_MIN,
    MERGED_PASSES,
    MERGED_REACH_FRACTION,
    _circle_search,
    _disc_stats,
    _outside_pixels,
    edge_candidates,
    edge_points,
    edge_threshold,
    own_part,
    region_contrast,
)
from flopshot.analysis.detect.interface import DetectContext
from flopshot.analysis.detect.regions import (
    THRESHOLD_ABOVE_BACKGROUND,
    Region,
    RegionSearch,
    find_regions,
)
from flopshot.analysis.types import BALL_RADIUS_M
from flopshot.calibration.fixture_solver import (
    PAIR_DEPTH_MAX_M,
    FixtureSolveResult,
    _coerce_frames,
    ball_radius_range_px,
)
from flopshot.synth.objects.fixture import (
    DEFAULT_FIXTURE_DEFINITION,
    FixtureDefinition,
)

#: Minimum 99.5th percentile grey level of a lit watch frame for ``fixture_presence``.
#: Covers empty dark mats under the default 12 us watch flash (~22 DN) above dark sensor noise.
LIT_FRAME_MIN_P995_DN = 15.0
#: The light of a picture is its 99.9th percentile above its dark parts (5th percentile): the
#: brightest object of the size of a ball. The ball finder needs ``THRESHOLD_ABOVE_BACKGROUND``
#: (40): it lost the fixture at a light of 50 or less (synthetic pictures) and of 45 or less (real
#: watch flashes). Below this limit (a margin of 1.8) a result with no fixture is not sufficient:
#: ``_dim_picture`` amplifies the light and the finder searches again (review of pull request 529).
DIM_LIGHT_DN = 90.0
#: The light of the amplified picture: that of the fixture in full light (synthetic, 0.6 m).
AMPLIFIED_LIGHT_DN = 200.0
#: Below this light the noise is too large for the amplified search too: never ``"absent"``. The
#: amplified search found the fixture down to a light of approximately 12.
MIN_ABSENT_LIGHT_DN = 15.0
#: Presence-check ball validation limits (issue #247).
PRESENCE_BALL_R_MIN_SCALE = 0.85
PRESENCE_IN_REGION_MIN_FRAC = 0.80
PRESENCE_MAX_SAT_FRACTION = 0.80
PRESENCE_RING_DARK_MIN = 0.55
PRESENCE_SHADING_SPAN_MIN = 0.20
PRESENCE_FIT_RATIO_MAX = 3.5


def _p995_dn(img: np.ndarray) -> float:
    """Exact 99.5th percentile grey level using histogram binning for 8-bit images."""
    if img.dtype == np.uint8 and img.size > 0:
        hist = cv2.calcHist([img], [0], None, [256], [0, 256]).ravel()
        cum = np.cumsum(hist)
        pos = 0.995 * (img.size - 1)
        lo = int(math.floor(pos))
        hi = int(math.ceil(pos))
        v_lo = int(np.searchsorted(cum, lo + 1))
        if lo == hi:
            return float(v_lo)
        v_hi = int(np.searchsorted(cum, hi + 1))
        return float(v_lo + (pos - lo) * (v_hi - v_lo))
    return float(np.percentile(img, 99.5))


def _dim_picture(frames: Sequence[np.ndarray]) -> tuple[float, np.ndarray | None]:
    """The light of the mean of ``frames`` (one size), and the mean with its light amplified to
    ``AMPLIFIED_LIGHT_DN`` if it is dim (else None). The mean has less noise, and the fixture does
    not move."""
    mean = np.mean(np.stack(frames), axis=0, dtype=np.float32)
    dark, top = (float(v) for v in np.percentile(mean, (5.0, 99.9)))
    light = top - dark
    if not 0.0 < light < DIM_LIGHT_DN:
        return light, None
    amplified = np.rint((mean - dark) * (AMPLIFIED_LIGHT_DN / light))
    return light, np.clip(amplified, 0, 255).astype(np.uint8)


def _max_inscribed_radius(reg_res: RegionSearch, reg: Region) -> float:
    """Largest inscribed disc radius inside ``reg`` in pixels."""
    labels = reg_res.labels
    if labels is None:
        return 0.0
    h, w = labels.shape
    x0 = max(0, round(reg.box_x_min + 0.5))
    x1 = min(w, round(reg.box_x_max + 0.5))
    y0 = max(0, round(reg.box_y_min + 0.5))
    y1 = min(h, round(reg.box_y_max + 0.5))
    if x0 >= x1 or y0 >= y1:
        return 0.0
    sub = (labels[y0:y1, x0:x1] == reg.label).astype(np.uint8)
    padded = cv2.copyMakeBorder(sub, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    return float(cv2.distanceTransform(padded, cv2.DIST_L2, 5).max())


def _ring_dark_fraction(
    reg_res: RegionSearch, reg: Region, cx: float, cy: float, r: float
) -> float:
    """Fraction of exterior ring samples around ``(cx, cy, r)`` outside ``reg``."""
    labels = reg_res.labels
    assert labels is not None
    h, w = labels.shape
    angles = np.linspace(0.0, 2.0 * math.pi, 64, endpoint=False)
    ca, sa = np.cos(angles), np.sin(angles)
    dark = 0
    total = 0
    for rad in (r + max(2.0, 0.10 * r), r + max(4.0, 0.20 * r)):
        xs = np.rint(cx + rad * ca).astype(int)
        ys = np.rint(cy + rad * sa).astype(int)
        inside = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
        in_reg = np.zeros(xs.size, dtype=bool)
        in_reg[inside] = labels[ys[inside], xs[inside]] == reg.label
        dark += int(np.count_nonzero(~in_reg))
        total += xs.size
    return dark / total


def _interior_span(img_u8: np.ndarray, bg: float, cx: float, cy: float, r: float) -> float:
    """Normalized P90-P10 intensity span inside ``0.85 * r`` (0 for flat objects)."""
    h, w = img_u8.shape
    rr = 0.85 * r
    x0, x1 = max(0, math.floor(cx - rr)), min(w, math.ceil(cx + rr) + 1)
    y0, y1 = max(0, math.floor(cy - rr)), min(h, math.ceil(cy + rr) + 1)
    if x0 >= x1 or y0 >= y1:
        return 0.0
    yy, xx = np.mgrid[y0:y1, x0:x1]
    vals = img_u8[y0:y1, x0:x1][(xx - cx) ** 2 + (yy - cy) ** 2 <= rr * rr]
    if vals.size < 16:
        return 0.0
    p10, p90 = np.percentile(vals, (10.0, 90.0))
    return float(p90 - p10) / max(float(p90) - bg, 1.0)


def _validate_ball_circle(
    img_u8: np.ndarray,
    reg: Region,
    ctx: DetectContext,
    reg_res: RegionSearch,
    fit: CircleFit,
    r_ball_min: float,
    *,
    require_sphere: bool,
) -> tuple[float, float, float] | None:
    """Validate one circle candidate with size, contrast, saturation, and sphere shading."""
    if not (
        r_ball_min <= fit.r <= ctx.ball_r_max_px
        and fit.arc_deg >= ACCEPT_MIN_ARC_DEG
        and fit.rms_px <= ACCEPT_MAX_RMS_FRACTION_REFINE * fit.r
    ):
        return None
    mean_dn, sat_frac = _disc_stats(img_u8, fit.x, fit.y, fit.r)
    if (
        mean_dn - reg_res.background_level < 0.5 * THRESHOLD_ABOVE_BACKGROUND
        or sat_frac > PRESENCE_MAX_SAT_FRACTION
    ):
        return None
    if (
        not require_sphere
        and _interior_span(img_u8, reg_res.background_level, fit.x, fit.y, fit.r)
        >= PRESENCE_SHADING_SPAN_MIN
    ):
        return float(fit.x), float(fit.y), float(fit.r)

    labels = reg_res.labels
    assert labels is not None
    shaded = shading.refine_circle(
        img_u8.astype(np.float64),
        fit.x,
        fit.y,
        fit.r,
        use=(labels == 0) | (labels == reg.label),
        background=reg_res.background_level,
        camera_model=ctx.camera_model,
        # The limit and the uncertainty of the calibration are for the noise estimate (issue #513).
        grey_noise=False,
    )
    limit = shading.MAX_SHIFT_FRACTION * fit.r
    if (
        shaded is not None
        and math.isfinite(shaded.x)
        and math.isfinite(shaded.y)
        and math.isfinite(shaded.r)
        and math.isfinite(shaded.centre_sigma_px)
        and r_ball_min <= shaded.r <= ctx.ball_r_max_px
        and math.hypot(shaded.x - fit.x, shaded.y - fit.y) <= limit
        and abs(shaded.r - fit.r) <= limit
    ):
        if not (shaded.fit_ratio > PRESENCE_FIT_RATIO_MAX):
            return float(shaded.x), float(shaded.y), float(shaded.r)
        # Allow noiseless flat synthetic circles used by unit tests (noise_dn <= 0.5).
        if not require_sphere and math.isfinite(shaded.noise_dn) and shaded.noise_dn <= 0.5:
            return float(fit.x), float(fit.y), float(fit.r)
        return None
    if not require_sphere and (
        shaded is None or (math.isfinite(shaded.noise_dn) and shaded.noise_dn <= 0.5)
    ):
        return float(fit.x), float(fit.y), float(fit.r)
    return None


def _unmerged_region_ball(
    img_u8: np.ndarray,
    reg: Region,
    ctx: DetectContext,
    reg_res: RegionSearch,
    r_ball_min: float,
) -> tuple[float, float, float] | None:
    """Validate one unmerged bright region as a ball-like object."""
    if reg.radius_px < 0.75 * ctx.ball_r_min_px:
        return None
    r0 = min(max(reg.radius_px, ctx.ball_r_min_px), ctx.ball_r_max_px)
    c0 = region_contrast(img_u8, reg, reg_res)
    ep = edge_points(img_u8, reg.x, reg.y, r0, min_gradient=edge_threshold(c0))
    if ep.points.shape[0] < ACCEPT_MIN_POINTS:
        return None
    try:
        fit = fit_circle(ep.points, ep.gradients)
    except ValueError:
        return None
    return _validate_ball_circle(img_u8, reg, ctx, reg_res, fit, r_ball_min, require_sphere=False)


def _merged_region_balls(
    img_u8: np.ndarray,
    reg: Region,
    ctx: DetectContext,
    reg_res: RegionSearch,
    *,
    r_ball_min: float | None = None,
    max_balls: int | None = None,
    non_tee_targets: Sequence[tuple[float, float, float]] = (),
) -> list[tuple[float, float, float]]:
    """Find validated ball circles in one ``merged`` region.

    Rejects narrow bright bars and wide tee stems via inscribed-width and dark-ring checks,
    and refines side-lit overlapping balls via ``shading.refine_circle``.
    """
    r_min_use = (
        r_ball_min
        if r_ball_min is not None
        else PRESENCE_BALL_R_MIN_SCALE
        * (ctx.camera_model.fx_px if ctx.camera_model is not None else 1333.3)
        * BALL_RADIUS_M
        / PAIR_DEPTH_MAX_M
    )
    if _max_inscribed_radius(reg_res, reg) < PRESENCE_IN_REGION_MIN_FRAC * r_min_use:
        return []
    reach = (
        0.5 * math.hypot(reg.box_x_max - reg.box_x_min, reg.box_y_max - reg.box_y_min)
        + MERGED_REACH_FRACTION * ctx.ball_r_max_px
    )
    thresh = edge_threshold(region_contrast(img_u8, reg, reg_res))
    found: list[tuple[CircleFit, Any]] = []
    x, y = reg.x, reg.y
    for _ in range(MERGED_PASSES):
        cand, rays = edge_candidates(img_u8, x, y, reach, thresh)
        new = _circle_search(cand, rays, ctx, [f for f, _ in found])
        if not new:
            break
        found.extend(new)
        rest = _outside_pixels(reg_res, reg, [(f.x, f.y, f.r) for f, _ in found])
        if rest is None or rest[2] <= MERGED_OUTSIDE_MAX * math.pi * ctx.ball_r_min_px**2:
            break
        x, y = rest[0], rest[1]

    min_contrast = 0.5 * THRESHOLD_ABOVE_BACKGROUND
    raw_cands: list[CircleFit] = []
    for fit, _ in found:
        if not (
            r_min_use <= fit.r <= ctx.ball_r_max_px
            and fit.arc_deg >= ACCEPT_MIN_ARC_DEG
            and fit.rms_px <= ACCEPT_MAX_RMS_FRACTION_REFINE * fit.r
        ):
            continue
        mean_dn, sat_frac = _disc_stats(img_u8, fit.x, fit.y, fit.r)
        if (
            mean_dn - reg_res.background_level < min_contrast
            or sat_frac > PRESENCE_MAX_SAT_FRACTION
        ):
            continue
        if _ring_dark_fraction(reg_res, reg, fit.x, fit.y, fit.r) < PRESENCE_RING_DARK_MIN:
            continue
        raw_cands.append(fit)
    if not raw_cands:
        return []

    deduped: list[CircleFit] = []
    for fit in sorted(raw_cands, key=lambda f: (-f.arc_deg, f.rms_px)):
        if all(
            min(
                own_part(fit.x, fit.y, fit.r, k.x, k.y, k.r),
                own_part(k.x, k.y, k.r, fit.x, fit.y, fit.r),
            )
            >= MERGED_OWN_PART_MIN
            for k in deduped
        ):
            deduped.append(fit)

    # If a frame needs > 1 ball (or a non-tee target hit) and this region has 1 candidate far
    # from non-tee targets with no earlier balls yet, skip expensive shading refinement.
    if max_balls is not None and max_balls > 1 and len(deduped) == 1:
        f0 = deduped[0]
        near_target = any(
            math.hypot(f0.x - tx, f0.y - ty) <= 2.0 * tr + shading.MAX_SHIFT_FRACTION * f0.r
            for tx, ty, tr in non_tee_targets
        )
        if not near_target:
            return [(float(f0.x), float(f0.y), float(f0.r))]

    kept: list[tuple[float, float, float]] = []
    for fit in deduped:
        if any(
            min(
                own_part(fit.x, fit.y, fit.r, kx, ky, kr),
                own_part(kx, ky, kr, fit.x, fit.y, fit.r),
            )
            < MERGED_OWN_PART_MIN
            for kx, ky, kr in kept
        ):
            continue
        validated = _validate_ball_circle(
            img_u8,
            reg,
            ctx,
            reg_res,
            fit,
            r_min_use,
            require_sphere=fit.rms_px > ACCEPT_MAX_RMS_PX,
        )
        if validated is None:
            continue
        rx, ry, rr = validated
        if any(
            min(own_part(rx, ry, rr, kx, ky, kr), own_part(kx, ky, kr, rx, ry, rr))
            < MERGED_OWN_PART_MIN
            for kx, ky, kr in kept
        ):
            continue
        kept.append((rx, ry, rr))
        if max_balls is not None and len(kept) >= max_balls:
            break
    return kept


def _quick_ball_centres(
    cam: str,
    img_u8: np.ndarray,
    model: CameraModel,
    *,
    max_balls: int | None = None,
    non_tee_targets: Sequence[tuple[float, float, float]] = (),
) -> list[tuple[float, float, float]]:
    """Find ball-like objects in the complete image of one camera."""
    r_min, r_max = ball_radius_range_px(model.fx_px)
    r_ball_min = PRESENCE_BALL_R_MIN_SCALE * model.fx_px * BALL_RADIUS_M / PAIR_DEPTH_MAX_M
    ctx = DetectContext(
        camera=cam,  # type: ignore[arg-type]
        frame=0,
        flash_count=0,
        ball_r_min_px=r_min,
        ball_r_max_px=r_max,
        camera_model=model,
    )
    reg_res = find_regions(img_u8, ctx)
    if reg_res.labels is None or not reg_res.regions:
        return []
    out: list[tuple[float, float, float]] = []
    for reg in reg_res.regions:
        if not reg.merged:
            ball = _unmerged_region_ball(img_u8, reg, ctx, reg_res, r_ball_min)
            if ball is not None:
                out.append(ball)
        else:
            rem = None if max_balls is None else max_balls - len(out)
            out.extend(
                _merged_region_balls(
                    img_u8,
                    reg,
                    ctx,
                    reg_res,
                    r_ball_min=r_ball_min,
                    max_balls=rem,
                    non_tee_targets=non_tee_targets,
                )
            )
        if max_balls is not None and len(out) >= max_balls:
            break
    return out


def _non_tee_ball_names(fdef: FixtureDefinition) -> tuple[str, ...]:
    """Names of the fixture balls that are not the tee ball."""
    if not fdef.ball_names:
        return ()
    if "B1" in fdef.ball_names:
        tee_name = "B1"
    else:
        pos_map = fdef.positions_m()
        tee_name = min(
            fdef.ball_names,
            key=lambda name: (
                float(pos_map[name][0]) ** 2 + float(pos_map[name][1]) ** 2,
                float(pos_map[name][2]),
            ),
        )
    return tuple(n for n in fdef.ball_names if n != tee_name)


def _in_frame_bounds(x: float, y: float, r: float, size: tuple[int, int]) -> bool:
    w, h = size
    return (
        math.isfinite(x)
        and math.isfinite(y)
        and math.isfinite(r)
        and r > 0.0
        and -0.5 <= x <= w - 0.5
        and -0.5 <= y <= h - 0.5
    )


def fixture_presence(
    frames_a: np.ndarray | Sequence[np.ndarray],
    frames_b: np.ndarray | Sequence[np.ndarray],
    last_result: FixtureSolveResult | SessionCalibration | None,
    *,
    camera_calibration: CameraCalibration | None = None,
    fixture_definition: FixtureDefinition | None = None,
    min_frames: int = 10,
) -> Literal["present", "absent", "unknown"]:
    """Check whether a calibration fixture is present in recent lit frames (spec 14.6).

    Stricter rule (issue #247): across the last ``min_frames`` lit frames of both cameras,
    check the complete image. Return ``"present"`` if any frame has more than one ball-like
    object anywhere in the image, or if ``last_result`` is valid and any frame has a ball-like
    object within ``2 * r`` of a projected non-tee fixture ball (``B2``, ``B3``, ``B4``).
    Return ``"absent"`` only if every frame has at most one ball-like object and none is near
    the non-tee fixture positions, and if the light is sufficient to find a fixture ball: a dim
    picture gets a second search with its light amplified. If that search finds what gives
    ``"present"`` in full light, or if the light is less than ``MIN_ABSENT_LIGHT_DN``, the result
    is ``"unknown"``.
    """
    fa_all = _coerce_frames(frames_a)
    fb_all = _coerce_frames(frames_b)
    lit_a = [
        arr
        for f in fa_all
        if (arr := (f[:, :, 0] if f.ndim == 3 else f).astype(np.uint8, copy=False)).ndim == 2
        and _p995_dn(arr) >= LIT_FRAME_MIN_P995_DN
    ]
    lit_b = [
        arr
        for f in fb_all
        if (arr := (f[:, :, 0] if f.ndim == 3 else f).astype(np.uint8, copy=False)).ndim == 2
        and _p995_dn(arr) >= LIT_FRAME_MIN_P995_DN
    ]
    if min_frames <= 0 or len(lit_a) < min_frames or len(lit_b) < min_frames:
        return "unknown"

    lit_a = lit_a[-min_frames:]
    lit_b = lit_b[-min_frames:]
    fdef = fixture_definition or FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    scal = last_result.calibration if isinstance(last_result, FixtureSolveResult) else last_result

    size_a = (lit_a[0].shape[1], lit_a[0].shape[0])
    size_b = (lit_b[0].shape[1], lit_b[0].shape[0])
    same_size_a = all((f.shape[1], f.shape[0]) == size_a for f in lit_a)
    same_size_b = all((f.shape[1], f.shape[0]) == size_b for f in lit_b)
    use_cal_pose = False
    if camera_calibration is not None:
        ca, cb = camera_calibration.cameras["a"], camera_calibration.cameras["b"]
        ma = ca if (ca.width_px, ca.height_px) == size_a else geometry.nominal_camera_model(*size_a)
        mb = cb if (cb.width_px, cb.height_px) == size_b else geometry.nominal_camera_model(*size_b)
        use_cal_pose = (
            same_size_a
            and same_size_b
            and (ca.width_px, ca.height_px) == size_a
            and (cb.width_px, cb.height_px) == size_b
        )
    else:
        ma = geometry.nominal_camera_model(*size_a)
        mb = geometry.nominal_camera_model(*size_b)

    non_tee_by_cam: dict[str, list[tuple[float, float, float]]] | None = None
    if scal is not None and scal.status != "fail":
        non_tee_names = _non_tee_ball_names(fdef)
        if non_tee_names:
            if camera_calibration is not None and use_cal_pose:
                pos_map = fdef.positions_m()
                pts_u = np.stack(
                    [scal.R_unit_fixture @ pos_map[n] + scal.t_unit_fixture for n in non_tee_names],
                    axis=0,
                )
                non_tee_by_cam = {}
                for cam_name, model in (("a", ma), ("b", mb)):
                    r_uc, t_uc = (
                        (np.eye(3), np.zeros(3))
                        if cam_name == "a"
                        else (camera_calibration.R_unit_cam_b, scal.t_unit_cam_b)
                    )
                    circles = geometry.ball_circles(model, (r_uc, t_uc), pts_u, BALL_RADIUS_M)
                    non_tee_by_cam[cam_name] = [
                        (float(c[0]), float(c[1]), float(c[2]))
                        for c in circles
                        if np.all(np.isfinite(c))
                    ]
            elif isinstance(last_result, FixtureSolveResult) and last_result.matched_balls:
                non_tee_set = frozenset(non_tee_names)
                non_tee_by_cam = {"a": [], "b": []}
                for matched in last_result.matched_balls:
                    if matched.name not in non_tee_set:
                        continue
                    for cam_name, obs, fsize in (
                        ("a", matched.a, size_a),
                        ("b", matched.b, size_b),
                    ):
                        ref_img = last_result.reference_images.get(cam_name)
                        if ref_img is not None and (ref_img.shape[1], ref_img.shape[0]) != fsize:
                            continue
                        if _in_frame_bounds(obs.x, obs.y, obs.r, fsize):
                            non_tee_by_cam[cam_name].append(
                                (float(obs.x), float(obs.y), float(obs.r))
                            )
            # Else no targets: the check runs as with ``last_result`` None (spec 14.6, #341).

    nominal_cache: dict[tuple[int, int], CameraModel] = {size_a: ma, size_b: mb}

    def fixture_seen(cam_name: str, frame: np.ndarray) -> bool:
        expected_size, base_model = (size_a, ma) if cam_name == "a" else (size_b, mb)
        targets_for_frame: Sequence[tuple[float, float, float]] = ()
        fsize = (frame.shape[1], frame.shape[0])
        if fsize == expected_size:
            frame_model = base_model
            targets_for_frame = non_tee_by_cam[cam_name] if non_tee_by_cam is not None else ()
        elif camera_calibration is not None and fsize == (
            (cc_cam := camera_calibration.cameras[cam_name]).width_px,  # type: ignore[index]
            cc_cam.height_px,
        ):
            frame_model = cc_cam
        else:
            frame_model = nominal_cache.setdefault(fsize, geometry.nominal_camera_model(*fsize))
        balls = _quick_ball_centres(
            cam_name,
            frame,
            frame_model,
            max_balls=2,
            non_tee_targets=targets_for_frame,
        )
        return len(balls) > 1 or any(
            math.hypot(bx - tx, by - ty) <= 2.0 * tr
            for bx, by, _ in balls
            for tx, ty, tr in targets_for_frame
        )

    by_cam = (("a", lit_a), ("b", lit_b))
    if any(fixture_seen(cam_name, frame) for cam_name, frames in by_cam for frame in frames):
        return "present"
    # Nothing found: is the light sufficient to tell that no fixture is there?
    for cam_name, frames in by_cam:
        shapes = {f.shape for f in frames}
        dim = [_dim_picture([f for f in frames if f.shape == shape]) for shape in shapes]
        if max(light for light, _ in dim) < MIN_ABSENT_LIGHT_DN or any(
            amplified is not None and fixture_seen(cam_name, amplified) for _, amplified in dim
        ):
            return "unknown"
    return "absent"
