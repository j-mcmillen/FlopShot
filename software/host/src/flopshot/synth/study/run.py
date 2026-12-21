"""The camera geometry study: all the steps and all the result tables (task V2-T6, #74).

``run_study(out_dir, quick=False)`` makes the tables of ``camera-geometry-study.md`` and writes
them to ``out_dir`` (one CSV file for each table and ``results.md``). All random values come from
fixed seeds. ``quick=True`` runs a small subset (for the tests); its numbers are not the results.

Targets (vision-plan.md, Vision 4 "Complete when", first targets): for 95 of 100 shots, the
error of the ball speed is less than 1 percent and the error of each launch angle is less than
0.5 degrees. The study gives a target a pass when the 95th percentile of the absolute error of
the Monte Carlo is less than the target, for each shot class, with and without a covered first
image.
"""

from __future__ import annotations

import math
import pickle
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from flopshot.analysis import errors as E
from flopshot.synth import lens_blur
from flopshot.synth.arrangement import (
    CONVERGE_M,
    HEIGHT_M,
    TEE_MARGIN_M,
    Arrangement,
    common_view_x,
    place,
    strobe_position,
)
from flopshot.synth.constants import BALL_RADIUS_M, FLASH_GAP_MIN_US
from flopshot.synth.flight import ShotSpec, launch_velocity_target
from flopshot.synth.projection import project_ball
from flopshot.synth.render import Renderer, RenderSettings
from flopshot.synth.scene import Strobe
from flopshot.synth.study import fixture as fx
from flopshot.synth.study import optics, rendered, stereo
from flopshot.synth.study import pattern as pt
from flopshot.synth.study.montecarlo import (
    SHOT_CLASSES,
    FlashPlan,
    MCResult,
    ShotClass,
    config_seed,
    simulate,
)
from flopshot.synth.study.printed import printed_checks
from flopshot.synth.study.tables import Table, write_all

TARGET_SPEED_PCT = 1.0
TARGET_VLA_DEG = 0.5
TARGET_HLA_DEG = 0.5
#: The recommendation needs this part of each target (a margin for the statistical error of
#: the Monte Carlo and for the parts of the error that the model does not include).
SELECT_MARGIN = 0.9
DESIGN_SIGMA_C = 0.25
AIM_SIGMA_DEG = 0.1
LEVEL_SIGMA_DEG = 0.1

A4_PLAN = FlashPlan(0, 3, 1500)


@dataclass(frozen=True, slots=True)
class StudyConfig:
    baselines: tuple[float, ...]
    orientations: tuple[str, ...]
    distances: tuple[float, ...]
    plans: tuple[FlashPlan, ...]
    sigmas: tuple[float, ...]
    trials: int
    final_trials: int
    dmax_distances: tuple[float, ...]
    sigma_search: tuple[float, ...]
    render_distances: tuple[float, ...]
    render_shots: int
    render_strobes: tuple[str, ...]
    fixture_frames: tuple[int, ...]
    fixture_distances: tuple[float, ...]
    fixture_offsets: tuple[float, ...]
    fx1_baselines: tuple[float, ...]
    classes: tuple[ShotClass, ...] = SHOT_CLASSES
    quick: bool = False
    # The flash pattern for the owner's arrangement (follow-up task F1, step_pattern).
    pattern_plans: tuple[FlashPlan, ...] = pt.candidate_plans()
    pattern_distances: tuple[float, ...] = (0.50, 0.55, 0.60, 0.65, 0.70)
    pattern_sigma_search: tuple[float, ...] = tuple(round(0.05 * k, 2) for k in range(1, 13))
    pattern_converge: tuple[float, ...] = (0.45, 0.50, 0.60, 0.70, 0.80, 1.00)
    pattern_render_distances: tuple[float, ...] = (0.5, 0.6, 0.7)


def _plans() -> tuple[FlashPlan, ...]:
    out = [A4_PLAN]
    for after in (3, 4, 5, 6):
        for dt in (1500, 1750, 2000, 2250, 2500):
            out.append(FlashPlan(2, after, dt))
    return tuple(out)


FULL = StudyConfig(
    baselines=(0.06, 0.10, 0.15, 0.20, 0.25, 0.30),
    orientations=("parallel", "toed"),
    distances=(0.50, 0.55, 0.60, 0.65, 0.70),
    plans=_plans(),
    sigmas=(0.10, 0.25, 0.50),
    trials=1000,
    final_trials=10000,
    dmax_distances=tuple(round(0.50 + 0.05 * k, 2) for k in range(11)),
    sigma_search=tuple(round(0.05 * k, 2) for k in range(1, 13)),
    render_distances=(0.5, 0.6, 0.7),
    render_shots=16,
    render_strobes=("centre", "side"),
    fixture_frames=(1, 8),
    fixture_distances=(0.5, 0.6, 0.7),
    fixture_offsets=(-0.02, 0.0, 0.02),
    fx1_baselines=(0.06, 0.10, 0.15, 0.20, 0.25, 0.30),
)

QUICK = StudyConfig(
    baselines=(0.25,),
    orientations=("toed",),
    distances=(0.50, 0.70),
    plans=(A4_PLAN, FlashPlan(2, 4, 2000), FlashPlan(2, 5, 2000)),
    sigmas=(0.25,),
    trials=200,
    final_trials=400,
    dmax_distances=(0.50, 0.60, 0.70),
    sigma_search=(0.15, 0.25),
    render_distances=(0.7,),
    render_shots=1,
    render_strobes=("centre",),
    fixture_frames=(1,),
    fixture_distances=(0.7,),
    fixture_offsets=(0.0,),
    fx1_baselines=(0.10, 0.25),
    classes=SHOT_CLASSES,
    quick=True,
    pattern_plans=(FlashPlan(2, 5, 2000), FlashPlan(2, 6, 1750), FlashPlan(1, 6, 2000)),
    pattern_distances=(0.50, 0.70),
    pattern_sigma_search=(0.20, 0.25, 0.30),
    pattern_converge=(0.60, 0.80),
    pattern_render_distances=(0.7,),
)


@dataclass(slots=True)
class Context:
    cfg: StudyConfig
    log: Callable[[str], None]
    tables: list[Table] = field(default_factory=list)
    placements: dict = field(default_factory=dict)

    def placement(self, arr: Arrangement, d: float):
        key = (arr, round(d, 4))
        if key not in self.placements:
            self.placements[key] = place(arr, d)
        return self.placements[key]


def _passes(r: MCResult, margin: float = 1.0) -> tuple[bool, bool, bool]:
    return (
        r.speed_p95_pct < TARGET_SPEED_PCT * margin,
        r.vla_cal_p95_deg < TARGET_VLA_DEG * margin,
        r.hla_cal_p95_deg < TARGET_HLA_DEG * margin,
    )


def _sim(ctx: Context, arr: Arrangement, d: float, plan: FlashPlan, cls, sc, cov, trials):
    return simulate(
        ctx.placement(arr, d),
        plan,
        cls,
        sc,
        covered=cov,
        trials=trials,
        aim_sigma_deg=AIM_SIGMA_DEG,
        level_sigma_deg=LEVEL_SIGMA_DEG,
    )


# ----------------------------------------------------------------- step 1: printed numbers


def step_printed(ctx: Context) -> None:
    t = Table(
        "printed_check",
        "Printed numbers of the Vision 1 documents, calculated again",
        ["document", "section", "item", "kind", "printed", "calculated", "agrees"],
        note=(
            "kind `check`: the calculation that the document tells. kind `comparison`: a "
            "different calculation of the same value (not expected to agree)."
        ),
        formats={"printed": "g", "calculated": ".4f"},
        markdown=False,
    )
    for c in printed_checks():
        t.add(
            document=c.document,
            section=c.section,
            item=c.item,
            kind=c.kind,
            printed=c.printed,
            calculated=c.calculated,
            agrees=c.agrees,
        )
    ctx.tables.append(t)
    bad = [r for r in t.rows if r["kind"] == "check" and not r["agrees"]]
    t2 = Table(
        "printed_disagree",
        "Printed numbers that do not agree (kind check)",
        ["document", "section", "item", "printed", "calculated"],
        formats={"printed": "g", "calculated": ".4f"},
    )
    for r in bad:
        t2.add(**{k: r[k] for k in t2.columns})
    ctx.tables.append(t2)


# ----------------------------------------------------------------- step 2: views


def step_views(ctx: Context) -> None:
    t = Table(
        "views",
        "Placement and common view of each arrangement",
        [
            "arrangement",
            "toe_deg",
            "distance_m",
            "view_centre_x_m",
            "cam_a_x_m",
            "cam_a_y_m",
            "one_camera_width_m",
            "common_x_min_m",
            "common_x_max_m",
            "common_width_m",
            "common_z_min_m",
            "common_z_max_m",
        ],
        note=(
            "Common view: the interval of the target line (fixture X, 30 mm above the mat) in "
            "which the full ball is in the two images. Vertical: the interval of heights at the "
            "view centre. Camera A position in the fixture frame. "
            f"Cameras {HEIGHT_M} m above the mat, level; toed cameras cross at "
            f"{CONVERGE_M} m; the tee {TEE_MARGIN_M} m from the left edge of the common view."
        ),
        formats={c: ".3f" for c in ("view_centre_x_m", "cam_a_x_m", "cam_a_y_m")}
        | {"toe_deg": ".1f"},
    )
    for b in ctx.cfg.baselines:
        for o in ctx.cfg.orientations:
            arr = Arrangement(b, o)
            for d in ctx.cfg.distances:
                p = ctx.placement(arr, d)
                lo, hi = common_view_x(p.rig, p.geometry)
                zs = np.linspace(-0.3, 0.6, 1801)
                okz = []
                for z in zs:
                    pu = p.geometry.fixture_to_unit(np.array([p.view_centre_x_m, 0.0, z]))
                    ok = True
                    for cam in ("a", "b"):
                        pc = p.rig.to_cam(cam, pu[None])[0]
                        uv = p.rig.model(cam).project_cam(pc[None])[0]
                        r = p.rig.model(cam).fx_px * BALL_RADIUS_M / pc[2]
                        ok &= r - 0.5 <= uv[1] <= 799.5 - r and r - 0.5 <= uv[0] <= 1279.5 - r
                    okz.append(ok)
                zz = zs[np.array(okz)]
                t.add(
                    arrangement=arr.label,
                    toe_deg=arr.toe_deg,
                    distance_m=d,
                    view_centre_x_m=p.view_centre_x_m,
                    cam_a_x_m=float(p.cam_a_fixture_m[0]),
                    cam_a_y_m=float(p.cam_a_fixture_m[1]),
                    one_camera_width_m=E.view_m(abs(p.cam_a_fixture_m[1]), 1280),
                    common_x_min_m=lo,
                    common_x_max_m=hi,
                    common_width_m=hi - lo,
                    common_z_min_m=float(zz.min()) if zz.size else math.nan,
                    common_z_max_m=float(zz.max()) if zz.size else math.nan,
                )
    ctx.tables.append(t)


# ----------------------------------------------------------------- step 3: flash plans


def step_plans(ctx: Context) -> None:
    t = Table(
        "flash_plans",
        "Flash plans",
        [
            "plan",
            "flashes",
            "period_us",
            "sequence_us",
            "spin_limit_rpm",
            "separate_above_mps",
            "span_60_m",
            "span_35_m",
            "first_flash_before_impact_us",
            "meets_5_1",
        ],
        note=(
            "plan `B+A@P`: B flashes before the launch, A after it, P microseconds apart. "
            "sequence: first flash start to last flash end. spin limit: 30 / dt "
            "(vision-design 8.7.1). separate above: the speed at which two ball images do not "
            "touch (2 R / dt). span: the largest distance from the ball at rest to the last "
            "image (A x dt x v). first flash before impact: B x dt (vision-design 5.1). meets "
            "5.1: 2 flashes or more before and 3 or more after (vision-design 5.1)."
        ),
        formats={"span_60_m": ".3f", "span_35_m": ".3f", "separate_above_mps": ".1f"},
    )
    for pl in ctx.cfg.plans:
        t.add(
            plan=pl.label,
            flashes=pl.total,
            period_us=pl.period_us,
            sequence_us=(pl.total - 1) * pl.period_us + pl.width_us,
            spin_limit_rpm=pl.spin_limit_rpm,
            separate_above_mps=2 * BALL_RADIUS_M / pl.dt_s,
            span_60_m=pl.after * pl.dt_s * 60.0,
            span_35_m=pl.after * pl.dt_s * 35.0,
            first_flash_before_impact_us=pl.before * pl.period_us,
            meets_5_1=pl.before >= 2
            and pl.after >= 3
            and pl.period_us - pl.width_us >= FLASH_GAP_MIN_US,
        )
    ctx.tables.append(t)


# ----------------------------------------------------------------- step 4: Monte Carlo sweep


SWEEP_COLUMNS = [
    "arrangement",
    "baseline_m",
    "orientation",
    "distance_m",
    "plan",
    "flashes",
    "sigma_c_px",
    "shot_class",
    "covered",
    "trials",
    "valid",
    "mean_used",
    "frac_lost",
    "speed_std_pct",
    "speed_p95_pct",
    "vla_std_deg",
    "vla_p95_deg",
    "vla_cal_p95_deg",
    "hla_mean_deg",
    "hla_std_deg",
    "hla_p95_deg",
    "hla_cal_p95_deg",
    "speed_lin_pct",
    "vla_lin_deg",
    "hla_lin_deg",
    "hla_norm_std",
    "hla_first_order_deg",
]


def _row(arr, d, plan, sc, cls, cov, r: MCResult) -> dict:
    n_fit = max(plan.after - (1 if cov else 0), 2)
    vla_mid = 0.5 * sum(cls.vla_deg)
    return dict(
        arrangement=arr.label,
        baseline_m=arr.baseline_m,
        orientation=arr.orientation,
        distance_m=d,
        plan=plan.label,
        flashes=plan.total,
        sigma_c_px=sc,
        shot_class=cls.name,
        covered=cov,
        trials=r.trials,
        valid=r.valid,
        mean_used=r.mean_used,
        frac_lost=r.frac_lost,
        speed_std_pct=r.speed_std_pct,
        speed_p95_pct=r.speed_p95_pct,
        vla_std_deg=r.vla_std_deg,
        vla_p95_deg=r.vla_p95_deg,
        vla_cal_p95_deg=r.vla_cal_p95_deg,
        hla_mean_deg=r.hla_mean_deg,
        hla_std_deg=r.hla_std_deg,
        hla_p95_deg=r.hla_p95_deg,
        hla_cal_p95_deg=r.hla_cal_p95_deg,
        speed_lin_pct=r.speed_lin_pct,
        vla_lin_deg=r.vla_lin_deg,
        hla_lin_deg=r.hla_lin_deg,
        hla_norm_std=r.hla_norm_std,
        hla_first_order_deg=E.sigma_hla_fit_deg(
            d, arr.baseline_m, sc, plan.dt_s, n_fit, cls.speed_mps, vla_mid
        ),
    )


def step_sweep(ctx: Context) -> dict:
    cfg = ctx.cfg
    t = Table(
        "sweep",
        "Monte Carlo sweep (all configurations)",
        SWEEP_COLUMNS,
        note=(
            "One row for each arrangement, distance, flash plan, centre error, shot class and "
            "covered first image. Errors: speed in percent, angles in degrees. p95: 95th "
            "percentile of the absolute error. cal: with the aim and the level of the session "
            f"calibration ({AIM_SIGMA_DEG} and {LEVEL_SIGMA_DEG} degrees, vision-design 8.5). "
            "lin: the linear model of the same trials. first_order: the formula of "
            "vision-design 9.4 (parallel cameras) with N = the planned number of images."
        ),
        markdown=False,
    )
    results: dict = {}
    t0 = time.time()
    for b in cfg.baselines:
        for o in cfg.orientations:
            arr = Arrangement(b, o)
            for d in cfg.distances:
                for plan in cfg.plans:
                    for sc in cfg.sigmas:
                        for cls in cfg.classes:
                            for cov in (False, True):
                                r = _sim(ctx, arr, d, plan, cls, sc, cov, cfg.trials)
                                results[(arr, d, plan, sc, cls.name, cov)] = r
                                t.add(**_row(arr, d, plan, sc, cls, cov, r))
            ctx.log(f"sweep {arr.label}: {len(results)} configurations, {time.time() - t0:.0f} s")
    ctx.tables.append(t)
    return results


def _worst(results, arr, d, plan, sc, classes) -> tuple[float, float, float, float]:
    rs = [results[(arr, d, plan, sc, c.name, cov)] for c in classes for cov in (False, True)]

    def worst(values) -> float:
        # No valid trial (NaN) counts as a fail.
        return max(math.inf if math.isnan(v) else v for v in values)

    return (
        worst(r.speed_p95_pct for r in rs),
        worst(r.vla_cal_p95_deg for r in rs),
        worst(r.hla_cal_p95_deg for r in rs),
        max(r.frac_lost for r in rs),
    )


def step_select(ctx: Context, results: dict) -> tuple[Arrangement, FlashPlan, dict]:
    """The recommendation rule (see the module text and the document): the configurations
    that pass all three targets with ``SELECT_MARGIN`` at each distance of the sweep, for the
    design centre error, for each shot class, with and without a covered first image. Order:
    the fewest flashes, then the smallest baseline, then the shortest interval, then toed
    before parallel."""
    cfg = ctx.cfg
    sc = DESIGN_SIGMA_C if DESIGN_SIGMA_C in cfg.sigmas else cfg.sigmas[0]
    t = Table(
        "smallest_baseline",
        f"Smallest baseline that passes all targets at all distances (sigma_c = {sc} px)",
        [
            "plan",
            "flashes",
            "orientation",
            "baseline_m",
            "worst_speed_p95_pct",
            "worst_vla_p95_deg",
            "worst_hla_p95_deg",
            "margin",
        ],
        note=(
            "For each flash plan and orientation: the smallest baseline of the sweep whose "
            "worst 95th percentile (all distances 0.5 m to 0.7 m, both shot classes, with and "
            f"without a covered first image) is less than {SELECT_MARGIN} x the target "
            "(margin 0.9), or else less than the target (margin 1.0). '-': no baseline of the "
            "sweep passes."
        ),
        formats={
            "worst_speed_p95_pct": ".2f",
            "worst_vla_p95_deg": ".2f",
            "worst_hla_p95_deg": ".2f",
            "baseline_m": ".2f",
        },
    )
    candidates = []
    for plan in cfg.plans:
        for o in cfg.orientations:
            found = None
            for margin in (SELECT_MARGIN, 1.0):
                for b in cfg.baselines:
                    arr = Arrangement(b, o)
                    ws = [_worst(results, arr, d, plan, sc, cfg.classes) for d in cfg.distances]
                    worst = tuple(max(w[i] for w in ws) for i in range(3))
                    if (
                        worst[0] < TARGET_SPEED_PCT * margin
                        and worst[1] < TARGET_VLA_DEG * margin
                        and worst[2] < TARGET_HLA_DEG * margin
                    ):
                        found = (b, worst, margin)
                        break
                if found:
                    break
            if found:
                b, worst, margin = found
                t.add(
                    plan=plan.label,
                    flashes=plan.total,
                    orientation=o,
                    baseline_m=b,
                    worst_speed_p95_pct=worst[0],
                    worst_vla_p95_deg=worst[1],
                    worst_hla_p95_deg=worst[2],
                    margin=margin,
                )
                if margin == SELECT_MARGIN and plan.before >= 2:
                    candidates.append((plan.total, b, plan.period_us, o != "toed", o, plan))
            else:
                t.add(
                    plan=plan.label,
                    flashes=plan.total,
                    orientation=o,
                    baseline_m=math.nan,
                    worst_speed_p95_pct=math.nan,
                    worst_vla_p95_deg=math.nan,
                    worst_hla_p95_deg=math.nan,
                    margin="-",
                )
    ctx.tables.append(t)
    if not candidates:
        # No configuration passes: take the largest baseline, toed, the plan with most images.
        arr = Arrangement(max(cfg.baselines), "toed" if "toed" in cfg.orientations else "parallel")
        plan = max(cfg.plans, key=lambda p: (p.after, p.period_us))
        return arr, plan, {"passes": False}
    candidates.sort(key=lambda c: c[:4])
    total, b, _, _, o, plan = candidates[0]
    return Arrangement(b, o), plan, {"passes": True}


def step_tradeoff(ctx: Context, results: dict, arr: Arrangement, plan: FlashPlan) -> None:
    cfg = ctx.cfg
    sc = DESIGN_SIGMA_C if DESIGN_SIGMA_C in cfg.sigmas else cfg.sigmas[0]
    t = Table(
        "tradeoff",
        f"Worst 95th percentile at 0.5 m and 0.7 m for each arrangement (sigma_c = {sc} px)",
        [
            "plan",
            "arrangement",
            "distance_m",
            "speed_p95_pct",
            "vla_p95_deg",
            "hla_p95_deg",
            "frac_lost",
            "passes",
        ],
        note=(
            "Worst of both shot classes, with and without a covered first image, with the "
            "calibration terms. frac_lost: the largest part of the trials in which an image "
            "is not in the common view. Plans: the recommended plan, the plan of assumption "
            "A4 and the 6-flash plans."
        ),
        formats={
            "speed_p95_pct": ".2f",
            "vla_p95_deg": ".2f",
            "hla_p95_deg": ".2f",
            "frac_lost": ".2f",
        },
    )
    plans = [plan, A4_PLAN] + [p for p in cfg.plans if p.total == 6 and p != plan]
    for pl in plans:
        if pl not in cfg.plans:
            continue
        for b in cfg.baselines:
            for o in cfg.orientations:
                a = Arrangement(b, o)
                for d in (cfg.distances[0], cfg.distances[-1]):
                    w = _worst(results, a, d, pl, sc, cfg.classes)
                    t.add(
                        plan=pl.label,
                        arrangement=a.label,
                        distance_m=d,
                        speed_p95_pct=w[0],
                        vla_p95_deg=w[1],
                        hla_p95_deg=w[2],
                        frac_lost=w[3],
                        passes=w[0] < TARGET_SPEED_PCT
                        and w[1] < TARGET_VLA_DEG
                        and w[2] < TARGET_HLA_DEG,
                    )
    ctx.tables.append(t)


# ----------------------------------------------------------------- step 5: rendered images


def step_rendered(ctx: Context, arr: Arrangement, plan: FlashPlan) -> dict:
    cfg = ctx.cfg
    focus = optics.best_focus_m(0.5, 0.7)
    p_ref = ctx.placement(arr, 0.5)
    imgs = Table(
        "rendered_images",
        "Rendered moving ball images: the error of each centre (reference estimator)",
        [
            "strobe",
            "distance_m",
            "shot_class",
            "camera",
            "true_x_px",
            "true_y_px",
            "true_r_px",
            "dx_px",
            "dy_px",
            "dr_px",
            "fit_rms_px",
            "n_points",
            "peak_dn",
            "mean_dn",
        ],
        markdown=False,
    )
    summ = Table(
        "rendered_summary",
        "Rendered moving ball images: bias and spread of the centre (reference estimator)",
        [
            "strobe",
            "distance_m",
            "shot_class",
            "camera",
            "n",
            "bias_x_px",
            "bias_y_px",
            "bias_r_px",
            "std_x_px",
            "std_y_px",
            "std_r_px",
            "peak_dn",
            "mean_dn",
            "psf_px",
        ],
        note=(
            "bias: the mean error (estimated circle centre minus the true ellipse centre). "
            "std: the standard deviation about the bias. peak_dn: the brightest pixel of a "
            "ball image. mean_dn: the mean grey level inside 0.8 x the radius. psf: the lens "
            f"blur (Gaussian sigma) for one focus at {focus:.3f} m and F2.0. The strobe "
            "energy is the same at all distances: the brightest moving ball pixel is "
            f"{rendered.PEAK_TARGET_DN:.0f} DN at 0.5 m without noise. 'centre-wide': the "
            "same strobe with a flash width of 12 us x (D / 0.5)^2 (24 us at 0.7 m): the same "
            "light as at 0.5 m, and more motion blur."
        ),
        formats={
            k: ".2f"
            for k in (
                "bias_x_px",
                "bias_y_px",
                "bias_r_px",
                "std_x_px",
                "std_y_px",
                "std_r_px",
                "psf_px",
            )
        }
        | {"mean_dn": ".0f"},
    )
    e2e = Table(
        "rendered_e2e",
        "Rendered shots: shot values from the reference estimator (end to end)",
        [
            "strobe",
            "distance_m",
            "shot_class",
            "shots",
            "mean_used",
            "speed_mean_pct",
            "speed_std_pct",
            "speed_p95_pct",
            "vla_mean_deg",
            "vla_std_deg",
            "vla_p95_deg",
            "hla_mean_deg",
            "hla_std_deg",
            "hla_p95_deg",
        ],
        note=(
            f"Plan {plan.label} (only the {plan.after} flashes after the launch are rendered), "
            f"arrangement {arr.label}. The centres of the reference estimator, the correction "
            "of the sphere image (vision-design 8.3 step 1), the triangulation and the fit. "
            "No calibration terms (the true aim and level)."
        ),
        formats={
            k: ".3f"
            for k in (
                "speed_mean_pct",
                "speed_std_pct",
                "speed_p95_pct",
                "vla_mean_deg",
                "vla_std_deg",
                "vla_p95_deg",
                "hla_mean_deg",
                "hla_std_deg",
                "hla_p95_deg",
            )
        }
        | {"mean_used": ".1f"},
    )
    strobes = {}
    for mode in cfg.render_strobes:
        strobes[mode] = rendered.calibrate_strobe(p_ref, mode, plan)
    cells = [(m, d, 1.0) for m in cfg.render_strobes for d in cfg.render_distances]
    if not cfg.quick:
        cells.append(("centre-wide", cfg.render_distances[-1], 1.0))
    spreads = []
    biases = []
    light: dict[float, list] = {}
    for mode, d, _ in cells:
        p = ctx.placement(arr, d)
        base_mode = "centre" if mode == "centre-wide" else mode
        e = strobes[base_mode].e_per_us_at_ref
        plan_r = plan
        if mode == "centre-wide":
            plan_r = FlashPlan(
                plan.before, plan.after, plan.period_us, round(plan.width_us * (d / 0.5) ** 2)
            )
        strobe = Strobe(position_unit_m=strobe_position(p, base_mode), e_per_us_at_ref=e)
        psf = lens_blur.psf_sigma_px(d, focus, lens_blur.F_NUMBER_SELLER)
        for cls in cfg.classes:
            seed = config_seed("rendered", mode, d, cls.name)
            ie, se = rendered.moving_ball(
                p, cls, plan_r, shots=cfg.render_shots, seed=seed, strobe=strobe, psf_sigma_px=psf
            )
            for x in ie:
                imgs.add(
                    strobe=mode,
                    distance_m=d,
                    shot_class=cls.name,
                    camera=x.camera,
                    true_x_px=x.true_x_px,
                    true_y_px=x.true_y_px,
                    true_r_px=x.true_r_px,
                    dx_px=x.dx_px,
                    dy_px=x.dy_px,
                    dr_px=x.dr_px,
                    fit_rms_px=x.rms_px,
                    n_points=x.n_points,
                    peak_dn=x.peak_dn,
                    mean_dn=x.mean_dn,
                )
            for cam in ("a", "b"):
                a = np.array(
                    [
                        (x.dx_px, x.dy_px, x.dr_px, x.peak_dn, x.mean_dn)
                        for x in ie
                        if x.camera == cam
                    ]
                )
                if a.size == 0:
                    continue
                std = a[:, :3].std(axis=0, ddof=1) if len(a) > 1 else np.full(3, math.nan)
                summ.add(
                    strobe=mode,
                    distance_m=d,
                    shot_class=cls.name,
                    camera=cam,
                    n=len(a),
                    bias_x_px=a[:, 0].mean(),
                    bias_y_px=a[:, 1].mean(),
                    bias_r_px=a[:, 2].mean(),
                    std_x_px=std[0],
                    std_y_px=std[1],
                    std_r_px=std[2],
                    peak_dn=int(a[:, 3].max()),
                    mean_dn=a[:, 4].mean(),
                    psf_px=psf,
                )
                if mode == "centre":
                    light.setdefault(d, []).append((len(a), a[:, 4].mean(), a[:, 3].max()))
                if mode == "centre" and len(a) > 1:
                    spreads.append((len(a), std[0], std[1]))
                    biases.append((len(a), a[:, 0].mean(), a[:, 1].mean(), a[:, 2].mean()))
            if se:
                s = np.array([(x.speed_pct, x.vla_deg, x.hla_deg, x.n_used) for x in se])

                def sd(v):
                    return float(v.std(ddof=1)) if v.size > 1 else math.nan

                e2e.add(
                    strobe=mode,
                    distance_m=d,
                    shot_class=cls.name,
                    shots=len(s),
                    mean_used=float(s[:, 3].mean()),
                    speed_mean_pct=float(s[:, 0].mean()),
                    speed_std_pct=sd(s[:, 0]),
                    speed_p95_pct=float(np.percentile(np.abs(s[:, 0]), 95)),
                    vla_mean_deg=float(s[:, 1].mean()),
                    vla_std_deg=sd(s[:, 1]),
                    vla_p95_deg=float(np.percentile(np.abs(s[:, 1]), 95)),
                    hla_mean_deg=float(s[:, 2].mean()),
                    hla_std_deg=sd(s[:, 2]),
                    hla_p95_deg=float(np.percentile(np.abs(s[:, 2]), 95)),
                )
        ctx.log(f"rendered {mode} {d} m")
    tl = Table(
        "light",
        "Light on the ball against the distance (rendered, one strobe setting)",
        ["distance_m", "mean_dn", "peak_dn", "ratio_to_0_5", "inverse_square"],
        note="Strobe between the cameras, the same energy at all distances. mean_dn: the mean "
        "grey level inside 0.8 x the radius of all moving ball images (both cameras, both "
        "classes). ratio_to_0_5: mean_dn / mean_dn at 0.5 m. inverse_square: (0.5 / D)^2.",
        formats={"mean_dn": ".1f", "ratio_to_0_5": ".3f", "inverse_square": ".3f"},
    )
    ref = None
    for d in sorted(light):
        v = light[d]
        mean = sum(n * m for n, m, _ in v) / sum(n for n, _, _ in v)
        ref = mean if ref is None else ref
        tl.add(
            distance_m=d,
            mean_dn=mean,
            peak_dn=int(max(pk for _, _, pk in v)),
            ratio_to_0_5=mean / ref,
            inverse_square=(0.5 / d) ** 2,
        )
    ctx.tables += [summ, e2e, tl, imgs]
    # Pooled spread (one value for x and y): the "measured" random centre error.
    if spreads:
        n = np.array([s[0] for s in spreads], dtype=float)
        var = np.array([0.5 * (s[1] ** 2 + s[2] ** 2) for s in spreads])
        measured = float(math.sqrt(np.sum((n - 1) * var) / np.sum(n - 1)))
        bx = float(np.sqrt(np.mean([b[1] ** 2 for b in biases])))
        br = float(np.mean([b[3] for b in biases]))
    else:
        measured, bx, br = math.nan, math.nan, math.nan
    return {
        "measured_sigma_c": measured,
        "bias_x_rms": bx,
        "bias_r_mean": br,
        "strobes": strobes,
        "focus_m": focus,
    }


# ----------------------------------------------------------------- step 6: fixture


def step_fixture(ctx: Context, arr: Arrangement, plan: FlashPlan, rinfo: dict) -> dict:
    cfg = ctx.cfg
    t = Table(
        "fixture_fx1",
        "Requirement FX-1 for each arrangement (method of calibration-fixture-spec appendix A)",
        ["arrangement", "distance_m", "aim_deg", "level_deg", "scale_pct", "fx1_px", "limited_by"],
        note="aim, level and scale (1 sigma) for sigma_c = 0.1 px. FX-1: the largest sigma_c "
        "that gives aim and level of 0.1 degree or less and 3 x the scale uncertainty of 0.3 % "
        "or less. The placement of this study (not of the specification).",
        formats={"aim_deg": ".3f", "level_deg": ".3f", "scale_pct": ".3f", "fx1_px": ".3f"},
    )
    out = {}
    for b in cfg.fx1_baselines:
        for o in cfg.orientations:
            a = Arrangement(b, o)
            for d in (0.5, 0.7):
                p = ctx.placement(a, d)
                acc = fx.fixture_accuracy(p.rig, p.geometry)
                lim = {
                    "aim": fx.AIM_LIMIT_DEG / acc.aim_deg,
                    "level": fx.LEVEL_LIMIT_DEG / acc.level_deg,
                    "scale": fx.SCALE_LIMIT / 3.0 / acc.scale,
                }
                t.add(
                    arrangement=a.label,
                    distance_m=d,
                    aim_deg=0.1 * acc.aim_deg,
                    level_deg=0.1 * acc.level_deg,
                    scale_pct=100 * 0.1 * acc.scale,
                    fx1_px=acc.fx1_px(),
                    limited_by=min(lim, key=lim.get),
                )
                out[(a, d)] = acc.fx1_px()
    ctx.tables.append(t)
    tv = Table(
        "fixture_view",
        f"Fixture in the view of the two cameras ({arr.label})",
        ["distance_m", "height_m", "shift_m", "all_in_view", "min_gap_ratio", "min_edge_px"],
        note="The four balls of the fixture (design positions). height: the camera height. "
        "shift: the unit along the target line from its nominal place. min_gap_ratio: the "
        "smallest gap between two ball outlines / the smaller radius (requirement 0.20, "
        "calibration-fixture-spec 6.3). min_edge_px: the smallest distance of a ball outline "
        "from the edge of an image.",
        formats={"min_gap_ratio": ".2f", "min_edge_px": ".0f"},
    )
    dists = (0.5, 0.6, 0.7) if not cfg.quick else (0.7,)
    for d, h, s, v in fx.arrangement_view_check(arr, distances_m=dists):
        tv.add(
            distance_m=d,
            height_m=h,
            shift_m=s,
            all_in_view=v.all_in_view,
            min_gap_ratio=v.min_gap_ratio,
            min_edge_px=v.min_edge_px,
        )
    ctx.tables.append(tv)
    # Rendered fixture balls.
    tr = Table(
        "fixture_rendered",
        f"Rendered fixture balls: centre error (reference estimator, {arr.label})",
        [
            "distance_m",
            "frames",
            "n",
            "bias_x_px",
            "bias_y_px",
            "std_x_px",
            "std_y_px",
            "rms_total_px",
            "max_abs_px",
            "bias_r_px",
            "fit_rms_x_px",
            "peak_dn",
            "fx1_px",
            "aim_err_deg",
            "level_err_deg",
            "scale_err_pct",
        ],
        note="Calibration frames with one flash of the shot width, the same strobe as the "
        "shots. The mean of `frames` frames. After the correction of the sphere image. "
        "rms_total: sqrt(mean(dx^2 + dy^2) / 2) of all balls and cameras: the value that "
        "requirement FX-1 limits. fit_rms_x: the same without the correction (circle centre "
        "minus ellipse centre, x only). aim_err, level_err: the largest error of the aim and "
        "of the level, and scale_err the mean scale error, that these centre errors give "
        "through the linear fit of the fixture solver (one value for each placement; the "
        "limits of the specification 14.3 are 0.1 degree and 0.3 %).",
        formats={
            k: ".3f"
            for k in (
                "bias_x_px",
                "bias_y_px",
                "std_x_px",
                "std_y_px",
                "rms_total_px",
                "max_abs_px",
                "bias_r_px",
                "fit_rms_x_px",
                "fx1_px",
                "aim_err_deg",
                "level_err_deg",
                "scale_err_pct",
            )
        },
    )
    strobe0 = rinfo["strobes"]["centre"]
    for d in cfg.fixture_distances:
        for frames in cfg.fixture_frames:
            errs = []
            fits = []
            for k, off in enumerate(cfg.fixture_offsets):
                p0 = ctx.placement(arr, d)
                p = place(arr, d, view_centre_x_m=p0.view_centre_x_m + off)
                st = Strobe(
                    position_unit_m=strobe_position(p, "centre"),
                    e_per_us_at_ref=strobe0.e_per_us_at_ref,
                )
                psf = lens_blur.psf_sigma_px(d, rinfo["focus_m"], lens_blur.F_NUMBER_SELLER)
                one = rendered.fixture_balls(
                    p,
                    st,
                    frames=frames,
                    seed=config_seed("fixture", d, frames, k),
                    psf_sigma_px=psf,
                    width_us=plan.width_us,
                )
                errs += one
                got = {(e.camera, e.ball): (e.dx_corr_px, e.dy_corr_px) for e in one}
                names = list(fx.design_balls())
                if all((c, n) in got for n in names for c in ("a", "b")):
                    delta = np.array([v for n in names for c in ("a", "b") for v in got[(c, n)]])
                    fits.append(fx.fit_error(p.rig, p.geometry, delta))
            a = np.array([(e.dx_corr_px, e.dy_corr_px, e.dr_px, e.dx_px, e.peak_dn) for e in errs])
            tr.add(
                distance_m=d,
                frames=frames,
                n=len(a),
                bias_x_px=a[:, 0].mean(),
                bias_y_px=a[:, 1].mean(),
                std_x_px=a[:, 0].std(ddof=1) if len(a) > 1 else math.nan,
                std_y_px=a[:, 1].std(ddof=1) if len(a) > 1 else math.nan,
                rms_total_px=float(np.sqrt(np.mean(a[:, 0] ** 2 + a[:, 1] ** 2) / 2.0)),
                max_abs_px=float(np.abs(a[:, :2]).max()),
                bias_r_px=a[:, 2].mean(),
                fit_rms_x_px=float(np.sqrt(np.mean(a[:, 3] ** 2))),
                peak_dn=int(a[:, 4].max()),
                fx1_px=out.get((arr, 0.7), math.nan),
                aim_err_deg=max((f.aim_deg for f in fits), default=math.nan),
                level_err_deg=max((f.level_deg for f in fits), default=math.nan),
                scale_err_pct=100 * float(np.mean([f.scale for f in fits])) if fits else math.nan,
            )
        ctx.log(f"fixture {d} m")
    ctx.tables.append(tr)
    return out


# ----------------------------------------------------------------- step 7: recommendation


def step_recommended(ctx: Context, arr: Arrangement, plan: FlashPlan, rinfo: dict) -> None:
    cfg = ctx.cfg
    measured = rinfo["measured_sigma_c"]
    sigmas = [0.10, DESIGN_SIGMA_C, 0.50]
    if math.isfinite(measured):
        sigmas.insert(2, round(measured, 3))
    t = Table(
        "recommended",
        f"Pass or fail of the first targets: {arr.label}, plan {plan.label}",
        [
            "sigma_c_px",
            "distance_m",
            "shot_class",
            "covered",
            "mean_used",
            "speed_p95_pct",
            "vla_p95_deg",
            "hla_p95_deg",
            "speed_pass",
            "vla_pass",
            "hla_pass",
        ],
        note=(
            f"{cfg.final_trials} trials each. p95 with the calibration terms (aim and level "
            f"{AIM_SIGMA_DEG} degree). Targets (Vision 4): speed 1 %, VLA 0.5 degree, HLA 0.5 "
            f"degree for 95 of 100 shots. sigma_c {measured:.3f} px: the spread that the "
            "rendered images give with the reference estimator (bias not included)."
        ),
        formats={
            "speed_p95_pct": ".2f",
            "vla_p95_deg": ".2f",
            "hla_p95_deg": ".2f",
            "mean_used": ".2f",
        },
    )
    for sc in sigmas:
        for d in sorted({0.5, 0.6, 0.7} & set(cfg.dmax_distances) | {0.5, 0.7}):
            for cls in cfg.classes:
                for cov in (False, True):
                    r = _sim(ctx, arr, d, plan, cls, sc, cov, cfg.final_trials)
                    ps = _passes(r)
                    t.add(
                        sigma_c_px=sc,
                        distance_m=d,
                        shot_class=cls.name,
                        covered=cov,
                        mean_used=r.mean_used,
                        speed_p95_pct=r.speed_p95_pct,
                        vla_p95_deg=r.vla_cal_p95_deg,
                        hla_p95_deg=r.hla_cal_p95_deg,
                        speed_pass=ps[0],
                        vla_pass=ps[1],
                        hla_pass=ps[2],
                    )
    ctx.tables.append(t)
    # Largest distance for each target.
    td = Table(
        "dmax",
        "Largest session distance at which each first target passes",
        ["arrangement", "plan", "sigma_c_px", "speed_dmax_m", "vla_dmax_m", "hla_dmax_m"],
        note=(
            "The largest distance of the grid "
            f"{cfg.dmax_distances[0]:.2f} m to {cfg.dmax_distances[-1]:.2f} m (steps of 0.05 m) "
            "at which the target passes, with all the smaller distances of the grid, for both "
            "shot classes, with and without a covered first image. A value at the end of the "
            "grid means 'this value or more'. The range of the product is 0.5 m to 0.7 m "
            "(owner decision): a larger value shows the margin only. '<0.50': fails at 0.5 m."
        ),
    )
    combos = [(arr, plan)]
    if plan != A4_PLAN:
        combos.append((arr, A4_PLAN))
    for a, pl in combos:
        for sc in sigmas:
            last = [None, None, None]
            stopped = [False, False, False]
            for d in cfg.dmax_distances:
                ok = [True, True, True]
                for cls in cfg.classes:
                    for cov in (False, True):
                        r = simulate(
                            ctx.placement(a, d),
                            pl,
                            cls,
                            sc,
                            covered=cov,
                            trials=cfg.trials,
                            aim_sigma_deg=AIM_SIGMA_DEG,
                            level_sigma_deg=LEVEL_SIGMA_DEG,
                        )
                        ps = _passes(r)
                        ok = [ok[i] and ps[i] for i in range(3)]
                for i in range(3):
                    if not stopped[i]:
                        if ok[i]:
                            last[i] = d
                        else:
                            stopped[i] = True
            vals = ["<0.50" if v is None else f"{v:.2f}" for v in last]
            td.add(
                arrangement=a.label,
                plan=pl.label,
                sigma_c_px=sc,
                speed_dmax_m=vals[0],
                vla_dmax_m=vals[1],
                hla_dmax_m=vals[2],
            )
    ctx.tables.append(td)
    # Required centre error for each plan.
    tr = Table(
        "required_sigma_c",
        f"Largest centre error that passes all targets at 0.5 m and 0.7 m ({arr.label})",
        ["plan", "flashes", "spin_limit_rpm", "sigma_c_max_px"],
        note=(
            "The largest value of the grid "
            f"{cfg.sigma_search[0]} px to {cfg.sigma_search[-1]} px (steps of 0.05 px) at which "
            "all three targets pass at 0.5 m and at 0.7 m for both shot classes, with and "
            "without a covered first image. '<' the first value of the grid: no value passes."
        ),
        formats={"spin_limit_rpm": ".0f"},
    )
    for pl in cfg.plans:
        best = None
        for sc in cfg.sigma_search:
            ok = True
            for d in (0.5, 0.7):
                for cls in cfg.classes:
                    for cov in (False, True):
                        r = simulate(
                            ctx.placement(arr, d),
                            pl,
                            cls,
                            sc,
                            covered=cov,
                            trials=cfg.trials,
                            aim_sigma_deg=AIM_SIGMA_DEG,
                            level_sigma_deg=LEVEL_SIGMA_DEG,
                        )
                        ok &= all(_passes(r))
            if ok:
                best = sc
            else:
                break
        tr.add(
            plan=pl.label,
            flashes=pl.total,
            spin_limit_rpm=pl.spin_limit_rpm,
            sigma_c_max_px=f"<{cfg.sigma_search[0]}" if best is None else f"{best:.2f}",
        )
    ctx.tables.append(tr)


# ----------------------------------------------------------------- step 8: optics, light


def step_optics(ctx: Context, rinfo: dict) -> None:
    t = Table(
        "ball_size",
        "Ball image size",
        [
            "distance_m",
            "radius_px",
            "diameter_px",
            "one_px_mm",
            "motion_60_px",
            "motion_35_px",
            "motion_60_wide_px",
        ],
        note="Pinhole radius f R / D (f = 1333.3 px). motion: the movement during one flash "
        "of 12 us. motion_60_wide: at 60 m/s during a flash of 12 us x (D / 0.5)^2 (the "
        "'centre-wide' option of table rendered_summary).",
        formats={
            "radius_px": ".1f",
            "diameter_px": ".1f",
            "one_px_mm": ".3f",
            "motion_60_px": ".2f",
            "motion_35_px": ".2f",
            "motion_60_wide_px": ".2f",
        },
    )
    for d in (0.5, 0.6, 0.7):
        t.add(
            distance_m=d,
            radius_px=E.ball_radius_px(d),
            diameter_px=2 * E.ball_radius_px(d),
            one_px_mm=1e3 * E.pixel_size_m(d),
            motion_60_px=E.motion_during_flash_px(60, 12, d),
            motion_35_px=E.motion_during_flash_px(35, 12, d),
            motion_60_wide_px=E.motion_during_flash_px(60, round(12 * (d / 0.5) ** 2), d),
        )
    ctx.tables.append(t)
    tl = Table(
        "lens_view",
        "Field of view of one camera (nominal lens)",
        ["direction", "half_angle_deg", "full_angle_deg"],
        note="atan(half the image size / f), f = 1333.3 px. The window of the enclosure must "
        "not cut these angles; with toed cameras, add the toe angle on the inner side.",
        formats={"half_angle_deg": ".1f", "full_angle_deg": ".1f"},
    )
    for name, half_px in (
        ("horizontal", 640.0),
        ("vertical", 400.0),
        ("diagonal", math.hypot(640.0, 400.0)),
    ):
        a = math.degrees(math.atan(half_px / E.FOCAL_NOMINAL_PX))
        tl.add(direction=name, half_angle_deg=a, full_angle_deg=2 * a)
    ctx.tables.append(tl)
    tsc = Table(
        "sphere_correction",
        "Correction of the sphere image (vision-design 8.3 step 1): what remains",
        [
            "distance_m",
            "offset_px",
            "ellipse_minus_centre_px",
            "residual_circle_r_px",
            "residual_major_axis_px",
        ],
        note="A ball at the depth D, offset_px from the image centre along x (camera without "
        "distortion). ellipse_minus_centre: the difference that the step corrects (9.6). "
        "residual: the corrected centre minus the image of the sphere centre, with r = "
        "sqrt(a b) (the radius of a circle fit) and with r = the semi-major axis a (the "
        "radial extent of the ellipse).",
        formats={
            "ellipse_minus_centre_px": ".3f",
            "residual_circle_r_px": ".3f",
            "residual_major_axis_px": ".4f",
        },
    )
    rig0 = ctx.placement(Arrangement(0.1, "parallel"), 0.6).rig
    for d in (0.5, 0.7):
        for off in (0.0, 160.0, 320.0, 480.0, 640.0):
            pr = project_ball(rig0, "a", np.array([off * d / E.FOCAL_NOMINAL_PX, 0.0, d]))
            e = pr.ellipse
            c1, _ = stereo.sphere_corrected_centre(rig0, "a", e.x_px, e.y_px, pr.nominal_r_px)
            c2, _ = stereo.sphere_corrected_centre(rig0, "a", e.x_px, e.y_px, e.semi_major_px)
            tsc.add(
                distance_m=d,
                offset_px=off,
                ellipse_minus_centre_px=e.x_px - pr.x_px,
                residual_circle_r_px=float(c1) - pr.x_px,
                residual_major_axis_px=float(c2) - pr.x_px,
            )
    ctx.tables.append(tsc)
    focus = optics.best_focus_m(0.5, 0.7)
    tf = Table(
        "focus",
        f"Focus: one setting at {focus:.3f} m (the same blur at 0.5 m and 0.7 m)",
        [
            "f_number",
            "blur_0_45_px",
            "blur_0_5_px",
            "blur_0_7_px",
            "blur_0_8_px",
            "airy_px",
            "psf_sigma_0_5_px",
            "psf_sigma_0_7_px",
            "dof_1px_near_m",
            "dof_1px_far_m",
            "dof_2px_near_m",
            "dof_2px_far_m",
        ],
        note="blur: the geometric blur diameter (thin lens, f = 4 mm). 0.45 m and 0.8 m: a "
        "ball nearer than the range (HLA toward the unit) and the far row of the fixture at "
        "0.7 m. airy: the diameter of the first dark ring at 850 nm. dof: the near and far "
        "limits for a blur of 1 px (3 um) and 2 px. F2.0 is the value of the seller (not "
        "measured).",
        formats={
            k: ".2f"
            for k in (
                "blur_0_45_px",
                "blur_0_5_px",
                "blur_0_7_px",
                "blur_0_8_px",
                "airy_px",
                "psf_sigma_0_5_px",
                "psf_sigma_0_7_px",
            )
        }
        | {
            k: ".3f" for k in ("dof_1px_near_m", "dof_1px_far_m", "dof_2px_near_m", "dof_2px_far_m")
        },
    )
    for n in (1.4, 2.0, 2.8, 4.0):
        n1, f1 = optics.depth_of_field_m(focus, n, lens_blur.PIXEL_UM)
        n2, f2 = optics.depth_of_field_m(focus, n, 2 * lens_blur.PIXEL_UM)
        tf.add(
            f_number=n,
            blur_0_45_px=lens_blur.blur_diameter_um(0.45, focus, n) / lens_blur.PIXEL_UM,
            blur_0_5_px=lens_blur.blur_diameter_um(0.5, focus, n) / lens_blur.PIXEL_UM,
            blur_0_7_px=lens_blur.blur_diameter_um(0.7, focus, n) / lens_blur.PIXEL_UM,
            blur_0_8_px=lens_blur.blur_diameter_um(0.8, focus, n) / lens_blur.PIXEL_UM,
            airy_px=optics.airy_diameter_um(n) / lens_blur.PIXEL_UM,
            psf_sigma_0_5_px=lens_blur.psf_sigma_px(0.5, focus, n),
            psf_sigma_0_7_px=lens_blur.psf_sigma_px(0.7, focus, n),
            dof_1px_near_m=n1,
            dof_1px_far_m=f1,
            dof_2px_near_m=n2,
            dof_2px_far_m=f2,
        )
    ctx.tables.append(tf)
    # Spin and club speed (first order).
    ts = Table(
        "spin_club",
        "Spin and club speed: first-order estimates",
        [
            "distance_m",
            "period_us",
            "orientation_needed_3000_deg",
            "orientation_needed_8000_deg",
            "orientation_from_marks_deg",
            "club_stereo_pct",
            "club_ball_depth_pct",
            "club_point_px_for_3pct",
        ],
        note="orientation_needed: the orientation error of one image (1 sigma) that gives a "
        "spin rate error of 10 % for 95 of 100 shots (2 sigma) with 3 images (vision-design "
        "8.7.1). from_marks: ASSUMPTION of the study: 4 marks, 0.25 px each, an angle of "
        "sigma / r. club: 1 sigma of the club speed from 2 club images, 3 px each "
        "(vision-design 8.6), at 43 m/s; ball_depth adds 20 mm of depth (assumption A8). "
        "club_point_px_for_3pct: the error of the club point (stereo) that gives 3 % for 95 "
        "of 100 shots (1.5 % for 1 sigma).",
        formats={
            k: ".2f"
            for k in (
                "orientation_needed_3000_deg",
                "orientation_needed_8000_deg",
                "orientation_from_marks_deg",
                "club_stereo_pct",
                "club_ball_depth_pct",
                "club_point_px_for_3pct",
            )
        },
    )
    for d in (0.5, 0.7):
        for dt in (1500, 2000, 2500):
            ts.add(
                distance_m=d,
                period_us=dt,
                orientation_needed_3000_deg=optics.spin_orientation_sigma_needed_deg(
                    3000, 0.10, dt * 1e-6, 3
                ),
                orientation_needed_8000_deg=optics.spin_orientation_sigma_needed_deg(
                    8000, 0.10, dt * 1e-6, 3
                ),
                orientation_from_marks_deg=optics.orientation_sigma_from_marks_deg(d, 0.25, 4),
                club_stereo_pct=100 * optics.club_speed_rel_sigma(d, dt * 1e-6, 43.0),
                club_ball_depth_pct=100
                * optics.club_speed_rel_sigma(d, dt * 1e-6, 43.0, depth_sigma_m=0.020),
                club_point_px_for_3pct=3.0
                * 0.015
                / optics.club_speed_rel_sigma(d, dt * 1e-6, 43.0),
            )
    ctx.tables.append(ts)


# ----------------------------------------------------------------- step 9: flash pattern (F1)

#: The camera arrangement that the owner decided on 10 December 2026 (docs/critical-path.md):
#: 0.25 m between the cameras, each camera turned toward the other (axes cross at 0.60 m).
OWNER_ARRANGEMENT = Arrangement(0.25, "toed")


def _ratio(w: tuple[float, float, float, float]) -> float:
    """The largest part of a target that the worst 95th percentile uses (1.0: at the target)."""
    return max(w[0] / TARGET_SPEED_PCT, w[1] / TARGET_VLA_DEG, w[2] / TARGET_HLA_DEG)


def select_pattern(rows: list[dict]) -> tuple[dict | None, dict | None]:
    """The rule of the pattern selection (study section 7.4).

    A candidate is eligible if docs/safety.md section 2.4 covers it, it meets vision-design.md
    section 5.1 (2 flashes before the impact) and it passes the three targets with the margin
    (``SELECT_MARGIN``) at each distance of the comparison. Order: the largest centre error at
    which it passes (the real detector is the largest unknown), then the smallest part of the
    targets that it uses, then the fewest flashes, then the shortest sequence. The alternative:
    the first eligible candidate with the other number of flashes (else the second one)."""
    ok = [r for r in rows if r["in_safety_2_4"] and r["meets_5_1"] and r["passes_margin"]]

    def key(r: dict) -> tuple:
        return (-r["sigma_c_max_value"], r["worst_ratio"], r["flashes"], r["sequence_us"])

    ok.sort(key=key)
    if not ok:
        return None, None
    sel = ok[0]
    other = [r for r in ok[1:] if r["flashes"] != sel["flashes"]] or ok[1:]
    return sel, (other[0] if other else None)


def step_pattern(ctx: Context) -> dict:
    """The comparison of the flash patterns for the owner's arrangement (follow-up task F1):
    7 or 8 flashes, 1 or 2 before the impact, 1500 to 2000 us apart (docs/safety.md 2.4)."""
    cfg = ctx.cfg
    arr = OWNER_ARRANGEMENT
    sc0 = DESIGN_SIGMA_C
    fastest = max(cfg.classes, key=lambda c: c.speed_mps)
    acc = Table(
        "pattern_accuracy",
        f"Flash pattern candidates: Monte Carlo at {arr.label} (sigma_c = {sc0} px)",
        [
            "plan",
            "distance_m",
            "shot_class",
            "covered",
            "trials",
            "valid",
            "mean_used",
            "frac_lost",
            "speed_p95_pct",
            "vla_p95_deg",
            "hla_p95_deg",
        ],
        note=(
            f"{cfg.final_trials} trials each, with the calibration terms (aim and level "
            f"{AIM_SIGMA_DEG} degree). mean_used: the mean number of images in the fit."
        ),
        markdown=False,
    )
    worst_t = Table(
        "pattern_worst",
        f"Flash pattern candidates: worst 95th percentile at each distance ({arr.label}, "
        f"sigma_c = {sc0} px)",
        [
            "plan",
            "distance_m",
            "speed_p95_pct",
            "vla_p95_deg",
            "hla_p95_deg",
            "worst_ratio",
            "margin_pct",
            "passes",
            "passes_margin",
            "min_mean_used",
            "images_in_view_fastest",
            "images_in_view_35",
            "all_in_view_up_to_mps",
        ],
        note=(
            "Worst of the two shot classes, with and without a covered first image. "
            "worst_ratio: the largest part of a target that the worst 95th percentile uses "
            "(speed / 1 %, VLA / 0.5 degree, HLA / 0.5 degree). margin_pct: 100 x (1 - "
            f"worst_ratio). passes_margin: worst_ratio less than {SELECT_MARGIN}. "
            f"images_in_view: the images after the impact in the common view for the worst "
            f"shot of the class ({fastest.name} {fastest.speed_mps:.0f} m/s, and the short iron "
            "35 m/s): the corners of the launch angles, the last image after x dt after the "
            "impact. all_in_view_up_to: the largest ball speed (driver launch angles) at "
            "which all the images after the impact stay in the common view."
        ),
        formats={
            "speed_p95_pct": ".2f",
            "vla_p95_deg": ".2f",
            "hla_p95_deg": ".2f",
            "worst_ratio": ".2f",
            "margin_pct": ".0f",
            "min_mean_used": ".2f",
            "all_in_view_up_to_mps": ".1f",
        },
    )
    rows: list[dict] = []
    t0 = time.time()
    for plan in cfg.pattern_plans:
        ratios = []
        all_ok = True
        all_margin = True
        for d in cfg.pattern_distances:
            rs = []
            for cls in cfg.classes:
                for cov in (False, True):
                    r = _sim(ctx, arr, d, plan, cls, sc0, cov, cfg.final_trials)
                    rs.append(r)
                    acc.add(
                        plan=plan.label,
                        distance_m=d,
                        shot_class=cls.name,
                        covered=cov,
                        trials=r.trials,
                        valid=r.valid,
                        mean_used=r.mean_used,
                        frac_lost=r.frac_lost,
                        speed_p95_pct=r.speed_p95_pct,
                        vla_p95_deg=r.vla_cal_p95_deg,
                        hla_p95_deg=r.hla_cal_p95_deg,
                    )

            def worst(vals) -> float:
                return max(math.inf if math.isnan(v) else v for v in vals)

            w = (
                worst(r.speed_p95_pct for r in rs),
                worst(r.vla_cal_p95_deg for r in rs),
                worst(r.hla_cal_p95_deg for r in rs),
                max(r.frac_lost for r in rs),
            )
            ratio = _ratio(w)
            ratios.append(ratio)
            all_ok &= ratio < 1.0
            all_margin &= ratio < SELECT_MARGIN
            p = ctx.placement(arr, d)
            short = min(cfg.classes, key=lambda c: c.speed_mps)
            worst_t.add(
                plan=plan.label,
                distance_m=d,
                speed_p95_pct=w[0],
                vla_p95_deg=w[1],
                hla_p95_deg=w[2],
                worst_ratio=ratio,
                margin_pct=100.0 * (1.0 - ratio),
                passes=ratio < 1.0,
                passes_margin=ratio < SELECT_MARGIN,
                min_mean_used=min(r.mean_used for r in rs),
                images_in_view_fastest=pt.images_in_view(p, plan, fastest),
                images_in_view_35=pt.images_in_view(p, plan, short),
                all_in_view_up_to_mps=pt.fastest_all_in_view_mps(p, plan, fastest),
            )
        # The largest centre error at which all targets pass at all distances.
        best = None
        for sc in cfg.pattern_sigma_search:
            ok = True
            for d in cfg.pattern_distances:
                for cls in cfg.classes:
                    for cov in (False, True):
                        ok &= all(_passes(_sim(ctx, arr, d, plan, cls, sc, cov, cfg.trials)))
                        if not ok:
                            break
            if not ok:
                break
            best = sc
        tm = pt.timing(plan)
        light = pt.LAST_FLASH_LIGHT_2_4.get(plan.total, (math.nan, math.nan))
        rows.append(
            dict(
                plan=plan.label,
                flashes=plan.total,
                before=plan.before,
                after=plan.after,
                period_us=plan.period_us,
                in_safety_2_4=pt.in_safety_2_4(plan),
                meets_5_1=pt.meets_5_1(plan),
                worst_ratio=max(ratios),
                passes=all_ok,
                passes_margin=all_margin,
                sigma_c_max_px=f"<{cfg.pattern_sigma_search[0]}" if best is None else f"{best:.2f}",
                sigma_c_max_value=0.0 if best is None else best,
                spin_limit_rpm=plan.spin_limit_rpm,
                separate_above_mps=pt.separate_above_mps(plan),
                sequence_us=tm.sequence_us,
                lead_us=tm.lead_us,
                lead_min_us=tm.lead_min_us,
                exposure_us=tm.exposure_us,
                exposure_ratio_default=tm.exposure_us / pt.timing(A4_PLAN).exposure_us,
                blank_end_us=tm.blank_end_us,
                sound_min_us=tm.sound_min_us,
                sound_max_us=tm.sound_max_us,
                sound_in_blank=tm.sound_in_blank,
                last_flash_light=light[0],
                last_flash_light_worst=light[1],
            )
        )
        ctx.log(f"pattern {plan.label}: {time.time() - t0:.0f} s")
    sel, alt = select_pattern(rows)
    cand = Table(
        "pattern_candidates",
        f"Flash pattern candidates for {arr.label}: requirements and selection",
        [
            "plan",
            "flashes",
            "before",
            "after",
            "period_us",
            "in_safety_2_4",
            "meets_5_1",
            "worst_ratio",
            "passes",
            "passes_margin",
            "sigma_c_max_px",
            "spin_limit_rpm",
            "separate_above_mps",
            "sequence_us",
            "lead_us",
            "lead_min_us",
            "exposure_us",
            "exposure_ratio_default",
            "blank_end_us",
            "sound_min_us",
            "sound_max_us",
            "sound_in_blank",
            "last_flash_light",
            "last_flash_light_worst",
            "choice",
        ],
        note=(
            "plan `B+A@P`. in_safety_2_4: 7 or 8 flashes, 1500 us or more apart (docs/safety.md "
            "2.4). meets_5_1: 2 flashes before the impact and 4 or more after it "
            "(vision-design 5.1). worst_ratio: the largest value of table pattern_worst (all "
            "distances). sigma_c_max: the largest centre error of the grid at which all "
            f"targets pass at all distances ({cfg.trials} trials). spin limit: 30 / dt. "
            "separate_above: two moving images do not touch above this speed (2 R / dt). "
            "sequence: the first flash start to the last flash end. lead: the first flash "
            "before the impact (before x dt; lead_min if the first image after the impact "
            "comes a full interval after it). exposure: flash_delay_us "
            f"({pt.FLASH_DELAY_US} us) + sequence. exposure_ratio_default: exposure / the exposure "
            f"of the firmware default ({A4_PLAN.total} flashes, {A4_PLAN.period_us} us: "
            f"{pt.timing(A4_PLAN).exposure_us} us); the light that is not from the strobe "
            "increases in the same ratio. blank_end: the end of the blank window of "
            f"the firmware after the first flash (sequence + {pt.BLANK_AFTER_FLASH_US} us, "
            "issue #162). sound: the impact sound at the unit after the first flash (lead + "
            f"0.5 m to 0.7 m at {pt.SPEED_OF_SOUND_M_S:.0f} m/s). last_flash_light: the "
            "current of the last flash / the first flash with flashes of 12 us (docs/safety.md "
            "2.4, typical and worst case). choice: the rule of `select_pattern`."
        ),
        formats={
            "worst_ratio": ".2f",
            "spin_limit_rpm": ".0f",
            "separate_above_mps": ".1f",
            "exposure_ratio_default": ".2f",
            "sound_min_us": ".0f",
            "sound_max_us": ".0f",
            "last_flash_light": ".2f",
            "last_flash_light_worst": ".2f",
        },
    )
    for r in rows:
        choice = "selected" if r is sel else "alternative" if r is alt else ""
        cand.add(**{k: r[k] for k in cand.columns if k != "choice"}, choice=choice)
    sel_plan = next((p for p in cfg.pattern_plans if sel and p.label == sel["plan"]), None)
    alt_plan = next((p for p in cfg.pattern_plans if alt and p.label == alt["plan"]), None)
    ctx.tables += [cand, worst_t, acc]
    ctx.log(f"pattern selected {sel and sel['plan']}, alternative {alt and alt['plan']}")

    # The turn angle: the distance at which the two optical axes cross.
    toe_t = Table(
        "pattern_toe",
        "The turn of the cameras for the baseline of 0.25 m: common view and accuracy",
        [
            "converge_m",
            "toe_deg",
            "distance_m",
            "common_x_min_m",
            "common_x_max_m",
            "common_width_m",
            "plan",
            "speed_p95_pct",
            "vla_p95_deg",
            "hla_p95_deg",
            "worst_ratio",
            "passes_margin",
        ],
        note=(
            "converge: the distance from the centre of the baseline at which the two optical "
            "axes cross (the toe of each camera is atan(b / 2 / converge)). Common view along "
            "the target line as table views (the tee 0.08 m from its left edge). The worst "
            f"95th percentile of the selected and the alternative pattern, sigma_c = {sc0} px, "
            f"{cfg.final_trials} trials."
        ),
        formats={
            "converge_m": ".2f",
            "toe_deg": ".1f",
            "speed_p95_pct": ".2f",
            "vla_p95_deg": ".2f",
            "hla_p95_deg": ".2f",
            "worst_ratio": ".2f",
        },
    )
    toe_plans = [p for p in (sel_plan, alt_plan) if p is not None]
    for conv in cfg.pattern_converge:
        a = Arrangement(arr.baseline_m, "toed", converge_m=conv)
        for d in sorted({0.5, 0.6, 0.7} & set(cfg.pattern_distances) | {0.5, 0.7}):
            p = ctx.placement(a, d)
            lo, hi = common_view_x(p.rig, p.geometry)
            for pl in toe_plans:
                rs = [
                    _sim(ctx, a, d, pl, cls, sc0, cov, cfg.final_trials)
                    for cls in cfg.classes
                    for cov in (False, True)
                ]
                w = (
                    max(r.speed_p95_pct for r in rs),
                    max(r.vla_cal_p95_deg for r in rs),
                    max(r.hla_cal_p95_deg for r in rs),
                    0.0,
                )
                toe_t.add(
                    converge_m=conv,
                    toe_deg=a.toe_deg,
                    distance_m=d,
                    common_x_min_m=lo,
                    common_x_max_m=hi,
                    common_width_m=hi - lo,
                    plan=pl.label,
                    speed_p95_pct=w[0],
                    vla_p95_deg=w[1],
                    hla_p95_deg=w[2],
                    worst_ratio=_ratio(w),
                    passes_margin=_ratio(w) < SELECT_MARGIN,
                )
    ctx.tables.append(toe_t)
    ctx.log(f"pattern toe: {time.time() - t0:.0f} s")

    # Brightness of the objects that do not move (renderer, no noise).
    light_t = Table(
        "pattern_light",
        f"Rendered frames of each candidate ({arr.label}): brightness (grey levels)",
        [
            "plan",
            "distance_m",
            "shot_class",
            "camera",
            "threshold_dn",
            "rest_peak_dn",
            "rest_saturated_fraction",
            "tee_peak_dn",
            "tee_saturated_fraction",
            "mat_at_tee_dn",
            "mat_near_path_dn",
            "mat_over_threshold_fraction",
            "moving_images",
            "moving_min_peak_dn",
            "moving_max_saturated_fraction",
            "moving_min_contrast_dn",
            "last_contrast_dn",
        ],
        markdown=False,
    )
    summ = Table(
        "pattern_light_summary",
        f"Rendered frames of each candidate ({arr.label}): worst values of the two cameras "
        "and the two shot classes",
        [
            "plan",
            "distance_m",
            "threshold_dn",
            "rest_saturated_fraction",
            "tee_saturated_fraction",
            "mat_at_tee_dn",
            "tee_joins_mat",
            "mat_near_path_dn",
            "mat_over_threshold_pct",
            "moving_max_saturated_fraction",
            "moving_min_contrast_dn",
            "last_contrast_droop_dn",
        ],
        note=(
            "One shot of each class (driver 60 m/s, VLA 12 degrees; short iron 35 m/s, VLA 20 "
            "degrees; HLA 0), the first image after the impact 0.75 dt after it, the ball, the "
            "tee and the mat of the renderer of flopshot.synth (mat albedo 0.12, tee 0.80, ball "
            "0.90), no noise, the strobe between the cameras with the energy of table "
            "rendered_summary (a moving ball image at 0.5 m: 220 DN). Objects that do not move "
            "get the light of each flash (vision-design 5, fact 1); the ball at rest gets the "
            "flashes before the impact. threshold: the first detector (vision-design 7.3 step "
            "2: the median of each 8th pixel + 40 DN, not below 30). saturated_fraction: the "
            "part of the pixels inside the circle at 255. tee: its box without the ball. "
            "mat_at_tee: the mat beside the foot of the tee; tee_joins_mat: mat_at_tee more "
            "than the threshold (the region of the ball at rest then joins the tee and the "
            "mat). mat_near_path: the largest median in a ring of 1.3 to 1.6 radii around the "
            "moving images. mat_over_threshold_pct: the part of the frame (without balls and "
            "tee) above the threshold. moving_*: the moving images fully in the view; "
            "contrast: the mean inside 0.8 radii minus the median of the ring. "
            "last_contrast_droop: the contrast of the last moving image x the worst-case "
            "light of the last flash (docs/safety.md 2.4); an estimate: the renderer gives "
            "each flash the same energy."
        ),
        formats={
            "threshold_dn": ".0f",
            "rest_saturated_fraction": ".2f",
            "tee_saturated_fraction": ".2f",
            "mat_at_tee_dn": ".0f",
            "mat_near_path_dn": ".0f",
            "mat_over_threshold_pct": ".1f",
            "moving_max_saturated_fraction": ".2f",
            "moving_min_contrast_dn": ".0f",
            "last_contrast_droop_dn": ".0f",
        },
    )
    strobe0 = rendered.calibrate_strobe(ctx.placement(arr, 0.5), "centre", cfg.pattern_plans[0])
    shots = {"driver": (60.0, 12.0), "short_iron": (35.0, 20.0)}
    for d in cfg.pattern_render_distances:
        p = ctx.placement(arr, d)
        strobe = Strobe(
            position_unit_m=strobe_position(p, "centre"),
            e_per_us_at_ref=strobe0.e_per_us_at_ref,
        )
        renderer = Renderer(p.rig, RenderSettings())
        for plan in cfg.pattern_plans:
            bs = []
            for cls in cfg.classes:
                v, vla = shots.get(cls.name, (cls.speed_mps, 0.5 * sum(cls.vla_deg)))
                shot = ShotSpec(ball_speed_mps=v, vla_deg=vla, hla_deg=0.0, launch_us=1e6)
                for b in pt.brightness(p, plan, strobe, shot=shot, renderer=renderer):
                    bs.append(b)
                    light_t.add(
                        plan=plan.label,
                        distance_m=d,
                        shot_class=cls.name,
                        **{k: getattr(b, k) for k in light_t.columns[3:]},
                    )
            droop = pt.LAST_FLASH_LIGHT_2_4.get(plan.total, (math.nan, math.nan))[1]
            mat_tee = max(b.mat_at_tee_dn for b in bs)
            thr = min(b.threshold_dn for b in bs)
            summ.add(
                plan=plan.label,
                distance_m=d,
                threshold_dn=thr,
                rest_saturated_fraction=max(b.rest_saturated_fraction for b in bs),
                tee_saturated_fraction=max(b.tee_saturated_fraction for b in bs),
                mat_at_tee_dn=mat_tee,
                tee_joins_mat=mat_tee > thr,
                mat_near_path_dn=max(b.mat_near_path_dn for b in bs),
                mat_over_threshold_pct=100.0 * max(b.mat_over_threshold_fraction for b in bs),
                moving_max_saturated_fraction=max(b.moving_max_saturated_fraction for b in bs),
                moving_min_contrast_dn=min(b.moving_min_contrast_dn for b in bs),
                last_contrast_droop_dn=min(b.last_contrast_dn for b in bs) * droop,
            )
        ctx.log(f"pattern light {d} m: {time.time() - t0:.0f} s")
    ctx.tables += [summ, light_t]

    # The mount bar on the bed of the printer.
    bar = Table(
        "mount_bar",
        "Mount bar: length for the baseline of 0.25 m and the largest baseline that prints in "
        "one piece on the diagonal of the bed",
        [
            "board_width_mm",
            "bar_width_mm",
            "toe_deg",
            "bar_length_mm",
            "bed_limit_mm",
            "spare_mm",
            "fits",
            "largest_baseline_m",
        ],
        note=(
            f"Bed {pt.BED_SIDE_MM:.0f} x {pt.BED_SIDE_MM:.0f} mm (Bambu Lab P1S), the bar on "
            f"the diagonal, {pt.BED_EDGE_MARGIN_MM:.0f} mm clear at each edge of the bed: "
            "bed_limit = sqrt(2) x (256 - 2 x 5) - bar width. bar_length = b + w cos(toe) + 2 x "
            f"{pt.OPTICAL_CENTRE_DEPTH_MM:.0f} mm x sin(toe) + 2 x {pt.BAR_END_WALL_MM:.0f} mm "
            "(each board centred on its optical centre and turned by the toe; the rear of the "
            f"board {pt.OPTICAL_CENTRE_DEPTH_MM:.0f} mm behind the optical centre; an end wall "
            f"of {pt.BAR_END_WALL_MM:.0f} mm). The axes cross at {CONVERGE_M} m. The board "
            "width, the bar width, the depth and the end wall are first values: the camera "
            "board and the bar are not designed."
        ),
        formats={
            "toe_deg": ".1f",
            "bar_length_mm": ".1f",
            "bed_limit_mm": ".1f",
            "spare_mm": ".1f",
            "largest_baseline_m": ".3f",
        },
    )
    for w in pt.BOARD_WIDTHS_MM:
        for bw in pt.BAR_WIDTHS_MM:
            length = pt.bar_length_mm(arr.baseline_m, w)
            lim = pt.bed_diagonal_max_mm(bw)
            bar.add(
                board_width_mm=w,
                bar_width_mm=bw,
                toe_deg=pt.toe_deg(arr.baseline_m),
                bar_length_mm=length,
                bed_limit_mm=lim,
                spare_mm=lim - length,
                fits=length <= lim,
                largest_baseline_m=pt.largest_baseline_m(w, bw),
            )
    ctx.tables.append(bar)
    return {"selected": sel, "alternative": alt}


def _plan_of(cfg: StudyConfig, row: dict | None) -> FlashPlan | None:
    if row is None:
        return None
    return next((p for p in cfg.pattern_plans if p.label == row["plan"]), None)


def step_pattern_rendered(ctx: Context, pinfo: dict) -> None:
    """Rendered moving ball images and end-to-end shot values (as step_rendered, strobe
    between the cameras) for the selected and the alternative pattern of step_pattern."""
    cfg = ctx.cfg
    arr = OWNER_ARRANGEMENT
    plans = [p for p in (_plan_of(cfg, pinfo["selected"]), _plan_of(cfg, pinfo["alternative"]))]
    plans = [p for p in plans if p is not None]
    focus = optics.best_focus_m(0.5, 0.7)
    e2e = Table(
        "pattern_rendered_e2e",
        f"Rendered shots of the selected and the alternative pattern ({arr.label}): shot values "
        "from the reference estimator (end to end)",
        [
            "plan",
            "distance_m",
            "shot_class",
            "shots",
            "mean_used",
            "speed_mean_pct",
            "speed_p95_pct",
            "vla_p95_deg",
            "hla_mean_deg",
            "hla_p95_deg",
        ],
        note=(
            "As table rendered_e2e (strobe between the cameras, the same strobe energy, the "
            "flashes after the launch only, the lens blur, the noise), with the flashes after "
            f"the impact of each pattern. {cfg.render_shots} shots for each row. No calibration "
            "terms. mean_used: the images in the two cameras that the fit used."
        ),
        formats={
            k: ".3f"
            for k in (
                "speed_mean_pct",
                "speed_p95_pct",
                "vla_p95_deg",
                "hla_mean_deg",
                "hla_p95_deg",
            )
        }
        | {"mean_used": ".1f"},
    )
    cen = Table(
        "pattern_rendered_centres",
        f"Rendered moving ball images of the selected and the alternative pattern ({arr.label}): "
        "centre error of the reference estimator",
        [
            "plan",
            "distance_m",
            "images",
            "spread_px",
            "bias_x_a_px",
            "bias_x_b_px",
            "bias_r_px",
        ],
        note=(
            "spread: the pooled standard deviation of the x and y errors about the mean of each "
            "camera and shot class (as the summary value of table rendered_summary). bias_x: the "
            "mean x error of each camera (both classes). bias_r: the mean radius error."
        ),
        formats={k: ".3f" for k in ("spread_px", "bias_x_a_px", "bias_x_b_px", "bias_r_px")},
    )
    for pl in plans:
        strobe0 = rendered.calibrate_strobe(ctx.placement(arr, 0.5), "centre", pl)
        for d in cfg.pattern_render_distances:
            p = ctx.placement(arr, d)
            strobe = Strobe(
                position_unit_m=strobe_position(p, "centre"),
                e_per_us_at_ref=strobe0.e_per_us_at_ref,
            )
            psf = lens_blur.psf_sigma_px(d, focus, lens_blur.F_NUMBER_SELLER)
            groups = []
            allx = {"a": [], "b": []}
            radii = []
            for cls in cfg.classes:
                ie, se = rendered.moving_ball(
                    p,
                    cls,
                    pl,
                    shots=cfg.render_shots,
                    seed=config_seed("pattern-rendered", pl.label, d, cls.name),
                    strobe=strobe,
                    psf_sigma_px=psf,
                )
                for cam in ("a", "b"):
                    a = np.array([(x.dx_px, x.dy_px) for x in ie if x.camera == cam])
                    if len(a) > 1:
                        groups.append((len(a), a.std(axis=0, ddof=1)))
                    allx[cam] += [x.dx_px for x in ie if x.camera == cam]
                radii += [x.dr_px for x in ie]
                if se:
                    s = np.array([(x.speed_pct, x.vla_deg, x.hla_deg, x.n_used) for x in se])
                    e2e.add(
                        plan=pl.label,
                        distance_m=d,
                        shot_class=cls.name,
                        shots=len(s),
                        mean_used=float(s[:, 3].mean()),
                        speed_mean_pct=float(s[:, 0].mean()),
                        speed_p95_pct=float(np.percentile(np.abs(s[:, 0]), 95)),
                        vla_p95_deg=float(np.percentile(np.abs(s[:, 1]), 95)),
                        hla_mean_deg=float(s[:, 2].mean()),
                        hla_p95_deg=float(np.percentile(np.abs(s[:, 2]), 95)),
                    )
            if groups:
                n = np.array([g[0] for g in groups], dtype=float)
                var = np.array([0.5 * (g[1][0] ** 2 + g[1][1] ** 2) for g in groups])
                spread = float(math.sqrt(np.sum((n - 1) * var) / np.sum(n - 1)))
            else:
                spread = math.nan
            cen.add(
                plan=pl.label,
                distance_m=d,
                images=len(allx["a"]) + len(allx["b"]),
                spread_px=spread,
                bias_x_a_px=float(np.mean(allx["a"])) if allx["a"] else math.nan,
                bias_x_b_px=float(np.mean(allx["b"])) if allx["b"] else math.nan,
                bias_r_px=float(np.mean(radii)) if radii else math.nan,
            )
            ctx.log(f"pattern rendered {pl.label} {d} m")
    ctx.tables += [cen, e2e]


def step_rest(ctx: Context, pinfo: dict) -> None:
    """The centre of the ball at rest on rendered frames with the tee and the mat, with the
    reference estimator: the selected pattern (2 flashes before the impact) and the same
    number of flashes with 1 flash before the impact."""
    cfg = ctx.cfg
    arr = OWNER_ARRANGEMENT
    sel = _plan_of(cfg, pinfo["selected"])
    if sel is None:
        return
    plans = [sel]
    if sel.before > 1:
        plans.append(FlashPlan(1, sel.total - 1, sel.period_us, sel.width_us))
    focus = optics.best_focus_m(0.5, 0.7)
    speed, vla = 60.0, 12.0
    v_hat = launch_velocity_target(speed, vla, 0.0) / speed
    seeds = max(1, cfg.render_shots // 4)
    tc = Table(
        "rest_centre",
        f"Ball at rest with the tee and the mat ({arr.label}): reference estimator",
        [
            "plan",
            "distance_m",
            "camera",
            "tee_sector_excluded",
            "frames",
            "found",
            "saturated_fraction",
            "region_ratio",
            "dx_px",
            "dy_px",
            "dr_px",
        ],
        note=(
            f"{seeds} frames (noise seeds) for each row: one driver shot ({speed:.0f} m/s, VLA "
            f"{vla:.0f} degrees), the first image after the impact 0.75 dt after it, the ball, "
            "the tee and the mat, the lens blur and the noise, the strobe of table "
            "rendered_summary. found: the part of the frames in which the estimator gave a "
            "circle. saturated_fraction: the part of the pixels of the ball at rest at 255. "
            "region_ratio: the area of the region above the threshold that contains the ball / "
            "the area of the ball image (more than 1: the region joins the tee and the mat). "
            "dx, dy, dr: the mean error of the circle (estimator minus the true ellipse) of the "
            "frames with a circle. tee_sector_excluded: no radial lines in 120 degrees around "
            "the down direction (as the seat of a fixture ball)."
        ),
        formats={
            "found": ".2f",
            "saturated_fraction": ".2f",
            "region_ratio": ".1f",
            "dx_px": ".2f",
            "dy_px": ".2f",
            "dr_px": ".2f",
        },
    )
    tp = Table(
        "rest_position",
        f"Ball at rest with the tee and the mat ({arr.label}): error of the position",
        [
            "plan",
            "distance_m",
            "tee_sector_excluded",
            "frames",
            "found",
            "err_x_mm",
            "err_y_mm",
            "err_z_mm",
            "launch_us_err_60",
        ],
        note=(
            "The corrected centres of the two cameras, triangulated (vision-design 8.3), minus "
            "the true centre, in the fixture frame (X along the target line, Y toward the unit "
            "side is negative, Z up), the mean of the frames in which both cameras gave a "
            "circle. launch_us_err_60: the error of the launch time that this position gives "
            f"for a ball of {speed:.0f} m/s (the error along the path / the speed, vision-design "
            "8.4 step 5)."
        ),
        formats={
            "found": ".2f",
            "err_x_mm": ".2f",
            "err_y_mm": ".2f",
            "err_z_mm": ".2f",
            "launch_us_err_60": ".0f",
        },
    )
    for d in cfg.pattern_render_distances:
        p = ctx.placement(arr, d)
        strobe0 = rendered.calibrate_strobe(ctx.placement(arr, 0.5), "centre", sel)
        strobe = Strobe(
            position_unit_m=strobe_position(p, "centre"),
            e_per_us_at_ref=strobe0.e_per_us_at_ref,
        )
        psf = lens_blur.psf_sigma_px(d, focus, lens_blur.F_NUMBER_SELLER)
        renderer = Renderer(p.rig, RenderSettings())
        shot = ShotSpec(ball_speed_mps=speed, vla_deg=vla, hla_deg=0.0, launch_us=1e6)
        for pl in plans:
            errs: list = []
            pos: dict[bool, list] = {False: [], True: []}
            for k in range(seeds):
                e, ps = pt.rest_errors(
                    p,
                    pl,
                    strobe,
                    shot=shot,
                    psf_sigma_px=psf,
                    noise_seed=config_seed("rest", pl.label, d, k),
                    renderer=renderer,
                )
                errs += e
                for ex, v in ps.items():
                    if v is not None:
                        pos[ex].append(v)
            for cam in ("a", "b"):
                for ex in (False, True):
                    rs = [x for x in errs if x.camera == cam and x.exclude == ex]
                    ok = [x for x in rs if x.ok]
                    tc.add(
                        plan=pl.label,
                        distance_m=d,
                        camera=cam,
                        tee_sector_excluded=ex,
                        frames=len(rs),
                        found=len(ok) / len(rs) if rs else math.nan,
                        saturated_fraction=float(np.mean([x.saturated_fraction for x in rs])),
                        region_ratio=float(np.mean([x.region_ratio for x in rs])),
                        dx_px=float(np.mean([x.dx_px for x in ok])) if ok else math.nan,
                        dy_px=float(np.mean([x.dy_px for x in ok])) if ok else math.nan,
                        dr_px=float(np.mean([x.dr_px for x in ok])) if ok else math.nan,
                    )
            for ex in (False, True):
                v = np.array(pos[ex]) if pos[ex] else None
                m = v.mean(axis=0) if v is not None else np.full(3, math.nan)
                tp.add(
                    plan=pl.label,
                    distance_m=d,
                    tee_sector_excluded=ex,
                    frames=seeds,
                    found=len(pos[ex]) / seeds,
                    err_x_mm=1e3 * float(m[0]),
                    err_y_mm=1e3 * float(m[1]),
                    err_z_mm=1e3 * float(m[2]),
                    launch_us_err_60=float(m @ v_hat) / speed * 1e6,
                )
        ctx.log(f"rest {d} m")
    ctx.tables += [tc, tp]


HEADER = """# Camera geometry study: result tables

Made by `python -m flopshot.synth.study` (task V2-T6, issue #74). Do not edit: run the command
again. The document `software/docs/camera-geometry-study.md` explains the tables.

All numbers are calculations on a model and on synthetic images. They are not measurements.
"""


def run_study(
    out_dir: Path,
    *,
    quick: bool = False,
    log: Callable[[str], None] | None = None,
    cache_dir: Path | None = None,
) -> dict:
    """Run all the steps and write the tables to ``out_dir``.

    ``cache_dir``: after each stage, keep the tables and the result of the stage in this folder
    (pickle files of this study only). A run with the same folder takes the stages that are
    in it and continues with the next stage. Thus a run that stops (for example a time limit)
    can continue. The files are the same with and without the cache. Delete the folder after a
    change of the code or of the configuration."""
    cfg = QUICK if quick else FULL
    ctx = Context(cfg, log or (lambda s: None))
    t0 = time.time()

    def stage(name: str, fn: Callable[[], object]):
        path = None
        if cache_dir is not None:
            path = Path(cache_dir) / f"{'quick' if quick else 'full'}-{name}.pkl"
            if path.exists():
                with path.open("rb") as fh:
                    tables, out = pickle.load(fh)
                ctx.tables[:] = tables
                ctx.log(f"{name}: from the cache")
                return out
        out = fn()
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            with tmp.open("wb") as fh:
                pickle.dump((list(ctx.tables), out), fh, protocol=pickle.HIGHEST_PROTOCOL)
            tmp.replace(path)
        ctx.log(f"{name}: {time.time() - t0:.0f} s")
        return out

    def first() -> None:
        step_printed(ctx)
        step_plans(ctx)
        step_views(ctx)

    stage("views", first)
    results = stage("sweep", lambda: step_sweep(ctx))

    def select():
        arr, plan, sel = step_select(ctx, results)
        ctx.log(f"selected {arr.label} {plan.label} ({sel})")
        step_tradeoff(ctx, results, arr, plan)
        return arr, plan, sel

    arr, plan, sel = stage("select", select)
    rinfo = stage("rendered", lambda: step_rendered(ctx, arr, plan))
    ctx.log(f"measured spread {rinfo['measured_sigma_c']:.3f} px")
    stage("fixture", lambda: step_fixture(ctx, arr, plan, rinfo))
    stage("recommended", lambda: step_recommended(ctx, arr, plan, rinfo))
    stage("optics", lambda: step_optics(ctx, rinfo))
    pinfo = stage("pattern", lambda: step_pattern(ctx))
    stage("pattern_rendered", lambda: step_pattern_rendered(ctx, pinfo))
    stage("rest", lambda: step_rest(ctx, pinfo))
    summary = Table(
        "summary",
        "Summary",
        ["item", "value"],
        note="The recommended arrangement and plan come from the rule of `step_select`.",
    )
    p5, p7 = ctx.placement(arr, 0.5), ctx.placement(arr, 0.7)
    lo5, hi5 = common_view_x(p5.rig, p5.geometry)
    lo7, hi7 = common_view_x(p7.rig, p7.geometry)
    norm = [
        r.hla_norm_std
        for (_a, _d, _p, sc, _c, _v), r in results.items()
        if sc == DESIGN_SIGMA_C and r.valid >= 0.9 * r.trials
    ]
    items = [
        ("recommended arrangement", arr.label),
        ("baseline m", f"{arr.baseline_m:.2f}"),
        ("orientation", arr.orientation),
        ("toe of each camera deg", f"{arr.toe_deg:.2f}"),
        ("axes cross at m (from the centre of the baseline)", f"{arr.converge_m:.2f}"),
        ("recommended plan", plan.label),
        ("flashes", str(plan.total)),
        ("passes with margin at the design centre error", str(sel["passes"])),
        ("common view at 0.5 m along the target line m", f"{lo5:.3f} to {hi5:.3f}"),
        ("common view at 0.7 m along the target line m", f"{lo7:.3f} to {hi7:.3f}"),
        ("measured spread of a moving ball centre px", f"{rinfo['measured_sigma_c']:.3f}"),
        ("rms bias x of a moving ball centre px", f"{rinfo['bias_x_rms']:.3f}"),
        ("mean radius error px", f"{rinfo['bias_r_mean']:.3f}"),
        ("best focus m", f"{rinfo['focus_m']:.3f}"),
        (
            "std of the normalised HLA error in the sweep (sigma_c 0.25 px, 90 % valid trials)",
            f"{min(norm):.3f} to {max(norm):.3f}" if norm else "-",
        ),
        (
            "strobe energy for 220 DN at 0.5 m (e_per_us_at_ref, centre)",
            f"{rinfo['strobes']['centre'].e_per_us_at_ref:.1f}",
        ),
        (
            "selected pattern for 0.25 m toed (step_pattern)",
            pinfo["selected"]["plan"] if pinfo["selected"] else "-",
        ),
        (
            "alternative pattern for 0.25 m toed (step_pattern)",
            pinfo["alternative"]["plan"] if pinfo["alternative"] else "-",
        ),
    ]
    for k, v in items:
        summary.add(item=k, value=v)
    ctx.tables.insert(0, summary)
    write_all(ctx.tables, Path(out_dir), HEADER)
    ctx.log(f"done in {time.time() - t0:.0f} s")
    return {"arrangement": arr, "plan": plan, "tables": ctx.tables, **rinfo, **pinfo}
