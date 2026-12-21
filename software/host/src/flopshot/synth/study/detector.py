"""The first detector on the images of the camera geometry study (issue #188).

``python -m flopshot.synth.study --detector`` renders the images of three steps of the study
again, with the same seeds, the same arrangement (``b250-toed``) and the same comparison, and
measures each ball image with the first detector of ``flopshot.analysis.detect``
(``ClassicDetector``, vision-design.md section 7.3) in place of the reference estimator of
``estimator``:

- ``step_pattern_rendered``: the moving ball images and the shot values (end to end) of the two
  flash patterns, 8 flashes (2 + 6, 1750 us) and 7 flashes (2 + 5, 2000 us);
- ``step_fixture``: the rendered fixture balls (3 placements at each distance, 1 and 8 frames);
- ``step_rest``: the ball at rest with the tee and the mat (4 frames for each case).

It writes new tables (``detector_*``) and the pass or fail of the acceptance conditions AC1,
AC2, AC3 and AC5 of vision-design.md section 9.13. The tables of the study do not change.

The study steps give the detector the full frame. The detector finds the ball images itself;
the observation nearest to the true centre (less than half a radius from it) is the result for
that ball image. An image that has no such observation is "not found". The detector gets the
calibration input of the synthetic provider (``flopshot.synth.calibration``), not the truth.

Strobe positions (``arrangement.strobe_position``): ``centre``, the strobe of the study (0.05 m
above the centre of the baseline), and ``enclosure``, the strobe of the camera bar of pull
request #183 (0.10 m below the centre of the baseline, hardware/enclosure/README.md). For each,
the strobe energy gives 220 DN at 0.5 m (``rendered.calibrate_strobe``).

The detector does not read ``truth.json``: the truth stays in this module, which compares.
All numbers are calculations on synthetic images. They are not measurements.
"""

from __future__ import annotations

import math
import pickle
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from flopshot.analysis.calibration import ball_radius_range_px
from flopshot.analysis.detect import ClassicDetector, DetectContext, Detector
from flopshot.synth import lens_blur
from flopshot.synth.arrangement import Arrangement, Placement, place, strobe_position
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.camera import CAMERAS
from flopshot.synth.flight import ShotSpec
from flopshot.synth.render import Renderer, RenderSettings
from flopshot.synth.scene import Strobe
from flopshot.synth.study import fixture as fx
from flopshot.synth.study import optics, rendered
from flopshot.synth.study import pattern as pt
from flopshot.synth.study.estimator import CircleEstimate, estimate_circle
from flopshot.synth.study.montecarlo import SHOT_CLASSES, FlashPlan, ShotClass, config_seed
from flopshot.synth.study.tables import Table, write_all

#: The decided arrangement (the same as ``run.OWNER_ARRANGEMENT``).
ARRANGEMENT = Arrangement(0.25, "toed")
#: The selected and the alternative pattern of the study (table ``summary``).
PLANS = (FlashPlan(2, 6, 1750), FlashPlan(2, 5, 2000))
STROBES = ("centre", "enclosure")

#: AC1 (vision-design.md 9.13): the largest sigma_c at which the pattern passes all targets
#: (table pattern_candidates, column sigma_c_max_px), by the number of flashes.
AC1_LIMIT_PX = {8: 0.35, 7: 0.25}
#: AC2: the mean error of the centre in each camera, and the mean error of the ball speed.
AC2_BIAS_LIMIT_PX = 0.1
AC2_SPEED_LIMIT_PCT = 0.1
#: AC5: the RMS centre error of the ball at rest (FX-1 for the decided arrangement).
AC5_LIMIT_PX = 0.239
#: A detector observation is the result for a ball image if its centre is nearer than this
#: part of the true radius (as tests/test_analysis_detect_synth.py).
MATCH_RADIUS_PART = 0.5

#: The ball at rest: the shot of ``run.step_rest``.
REST_SPEED_MPS = 60.0
REST_VLA_DEG = 12.0


@dataclass(frozen=True, slots=True)
class DetectorStudyConfig:
    plans: tuple[FlashPlan, ...]
    distances: tuple[float, ...]
    shots: int
    classes: tuple[ShotClass, ...]
    strobes: tuple[str, ...]
    fixture_distances: tuple[float, ...]
    fixture_frames: tuple[int, ...]
    fixture_offsets: tuple[float, ...]
    rest_frames: int
    quick: bool = False


#: The values of ``run.FULL`` for the three steps.
FULL = DetectorStudyConfig(
    plans=PLANS,
    distances=(0.5, 0.6, 0.7),
    shots=16,
    classes=SHOT_CLASSES,
    strobes=STROBES,
    fixture_distances=(0.5, 0.6, 0.7),
    fixture_frames=(1, 8),
    fixture_offsets=(-0.02, 0.0, 0.02),
    rest_frames=4,
)

#: A small case for the tests (one shot, one distance): its numbers are not the results.
QUICK = DetectorStudyConfig(
    plans=(FlashPlan(2, 5, 2000),),
    distances=(0.7,),
    shots=1,
    classes=SHOT_CLASSES[:1],
    strobes=STROBES,
    fixture_distances=(0.7,),
    fixture_frames=(1,),
    fixture_offsets=(0.0,),
    rest_frames=1,
    quick=True,
)


@dataclass(slots=True)
class Record:
    """One ball image: the truth that the study step gave (the start point of the reference
    estimator), the detector result and the reference estimator result on the same image."""

    tag: str
    camera: str
    exclude: bool
    true_x_px: float
    true_y_px: float
    true_r_px: float
    found: bool
    x_px: float
    y_px: float
    r_px: float
    refined: bool
    merged: bool
    saturated_fraction: float
    centre_sigma_px: float
    ref_ok: bool
    ref_x_px: float
    ref_y_px: float
    ref_r_px: float


@dataclass(slots=True)
class DetectorEstimator:
    """The first detector with the call of a ``CentreEstimator`` (``estimator.py``).

    It detects each frame one time (the steps call it once for each ball image of a frame with
    the same image object; it keeps the last image of each camera) and gives the observation
    nearest to ``start_xy``. Each call adds a ``Record`` with the result of the reference
    estimator on the same image (for the comparison; it does not change the result). ``tag``:
    a text that the caller sets (for example the shot class), copied into each record."""

    placement: Placement
    detector: Detector = field(default_factory=ClassicDetector)
    tag: str = ""
    records: list[Record] = field(default_factory=list)
    frames: int = 0
    seconds: float = 0.0
    _ranges: dict = field(default_factory=dict)
    _models: dict = field(default_factory=dict)
    #: For each camera: the last image object and its observations.
    _last: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        rig, geom = self.placement.rig, self.placement.geometry
        cameras = synthetic_camera_calibration(rig)
        session = synthetic_session_calibration(geom, rig)
        for c in CAMERAS:
            self._ranges[c] = ball_radius_range_px(session, cameras, c)  # type: ignore[arg-type]
            self._models[c] = cameras.cameras[c]  # type: ignore[index]

    def _detect(self, image: np.ndarray, camera: str, flashes: int) -> tuple:
        last = self._last.get(camera)
        if last is not None and last[0] is image:
            return last[1]
        img = image
        if img.dtype != np.uint8:
            # The mean of fixture frames (float): the detector takes 8-bit frames (section 7.1).
            img = np.clip(np.rint(img), 0, 255).astype(np.uint8)
        lo, hi = self._ranges[camera]
        ctx = DetectContext(camera, 0, flashes, lo, hi, camera_model=self._models[camera])  # type: ignore[arg-type]
        t0 = time.perf_counter()
        out = self.detector.detect(img, ctx)
        self.seconds += time.perf_counter() - t0
        self.frames += 1
        self._last[camera] = (image, out.balls)
        return out.balls

    def __call__(
        self,
        image: np.ndarray,
        start_xy: tuple[float, float],
        r_expected_px: float,
        *,
        camera: str,
        flashes: int,
        n_rays: int = 64,
        exclude_dir_deg: float | None = None,
        exclude_half_deg: float = 60.0,
    ) -> CircleEstimate:
        balls = self._detect(image, camera, flashes)
        x0, y0 = start_xy
        best = min(balls, key=lambda b: math.hypot(b.x - x0, b.y - y0), default=None)
        ok = best is not None and math.hypot(best.x - x0, best.y - y0) < (
            MATCH_RADIUS_PART * r_expected_px
        )
        ref = estimate_circle(
            image,
            start_xy,
            r_expected_px,
            n_rays=n_rays,
            exclude_dir_deg=exclude_dir_deg,
            exclude_half_deg=exclude_half_deg,
        )
        nan = math.nan
        self.records.append(
            Record(
                self.tag,
                camera,
                exclude_dir_deg is not None,
                x0,
                y0,
                r_expected_px,
                ok,
                best.x if ok else nan,  # type: ignore[union-attr]
                best.y if ok else nan,  # type: ignore[union-attr]
                best.r if ok else nan,  # type: ignore[union-attr]
                bool(ok and best.refined),  # type: ignore[union-attr]
                bool(ok and best.merged),  # type: ignore[union-attr]
                best.saturated_fraction if ok else nan,  # type: ignore[union-attr]
                best.centre_sigma_px if ok else nan,  # type: ignore[union-attr]
                ref.ok,
                ref.x_px,
                ref.y_px,
                ref.r_px,
            )
        )
        if not ok:
            return CircleEstimate(nan, nan, nan, nan, 0, False)
        return CircleEstimate(best.x, best.y, best.r, nan, 0, True)  # type: ignore[union-attr]


# ------------------------------------------------------------------------- statistics


def _errors(recs: list[Record], reference: bool) -> np.ndarray:
    """(n, 3): x, y, r errors of the found images (detector or reference estimator)."""
    if reference:
        rows = [
            (r.ref_x_px - r.true_x_px, r.ref_y_px - r.true_y_px, r.ref_r_px - r.true_r_px)
            for r in recs
            if r.ref_ok
        ]
    else:
        rows = [
            (r.x_px - r.true_x_px, r.y_px - r.true_y_px, r.r_px - r.true_r_px)
            for r in recs
            if r.found
        ]
    return np.array(rows, dtype=float).reshape(-1, 3)


def pooled_spread(groups: list[np.ndarray]) -> float:
    """The pooled standard deviation of the x and y errors about the mean of each group (the
    spread of table pattern_rendered_centres: one group for each camera and shot class)."""
    n = np.array([len(g) for g in groups if len(g) > 1], dtype=float)
    if n.size == 0:
        return math.nan
    var = np.array(
        [0.5 * (g[:, 0].var(ddof=1) + g[:, 1].var(ddof=1)) for g in groups if len(g) > 1]
    )
    return float(math.sqrt(np.sum((n - 1) * var) / np.sum(n - 1)))


def _mean(a: np.ndarray) -> float:
    return float(a.mean()) if a.size else math.nan


def _rms(a: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(a)))) if a.size else math.nan


# ------------------------------------------------------------------------------- steps


def _strobe(mode: str, d: float, plan: FlashPlan) -> Strobe:
    """The strobe of ``mode`` at the distance ``d`` with the energy of 220 DN at 0.5 m."""
    e = rendered.calibrate_strobe(place(ARRANGEMENT, 0.5), mode, plan).e_per_us_at_ref
    return Strobe(position_unit_m=strobe_position(place(ARRANGEMENT, d), mode), e_per_us_at_ref=e)


def measure_pattern(cfg: DetectorStudyConfig, mode: str, log: Callable[[str], None]) -> dict:
    """``run.step_pattern_rendered`` with the detector: the records and the shot errors of
    each plan, distance and shot class."""
    focus = optics.best_focus_m(0.5, 0.7)
    out: dict = {}
    for pl in cfg.plans:
        for d in cfg.distances:
            p = place(ARRANGEMENT, d)
            strobe = _strobe(mode, d, pl)
            psf = lens_blur.psf_sigma_px(d, focus, lens_blur.F_NUMBER_SELLER)
            det = DetectorEstimator(p)
            shots = {}
            t0 = time.time()
            for cls in cfg.classes:
                det.tag = cls.name
                _ie, se = rendered.moving_ball(
                    p,
                    cls,
                    pl,
                    shots=cfg.shots,
                    seed=config_seed("pattern-rendered", pl.label, d, cls.name),
                    strobe=strobe,
                    psf_sigma_px=psf,
                    estimator=det,
                )
                shots[cls.name] = se
            out[(pl.label, d)] = {
                "records": det.records,
                "shots": shots,
                "frames": det.frames,
                "detect_s": det.seconds,
            }
            log(
                f"pattern {mode} {pl.label} {d} m: {len(det.records)} images, "
                f"{det.frames} frames, detector {det.seconds:.0f} s, all {time.time() - t0:.0f} s"
            )
    return out


def measure_fixture(cfg: DetectorStudyConfig, mode: str, log: Callable[[str], None]) -> dict:
    """``run.step_fixture`` (the rendered fixture balls) with the detector. The fixture frames
    have one flash of the shot width: the result does not depend on the flash pattern."""
    focus = optics.best_focus_m(0.5, 0.7)
    plan = cfg.plans[0]
    out: dict = {}
    for d in cfg.fixture_distances:
        p0 = place(ARRANGEMENT, d)
        acc = fx.fixture_accuracy(p0.rig, p0.geometry)
        for frames in cfg.fixture_frames:
            errs = []
            fits = []
            expected = 0
            refined = 0
            for k, off in enumerate(cfg.fixture_offsets):
                p = place(ARRANGEMENT, d, view_centre_x_m=p0.view_centre_x_m + off)
                e = rendered.calibrate_strobe(place(ARRANGEMENT, 0.5), mode, plan).e_per_us_at_ref
                st = Strobe(position_unit_m=strobe_position(p, mode), e_per_us_at_ref=e)
                det = DetectorEstimator(p)
                one = rendered.fixture_balls(
                    p,
                    st,
                    frames=frames,
                    seed=config_seed("fixture", d, frames, k),
                    psf_sigma_px=lens_blur.psf_sigma_px(d, focus, lens_blur.F_NUMBER_SELLER),
                    width_us=plan.width_us,
                    estimator=det,
                )
                expected += len(det.records)
                refined += sum(r.refined for r in det.records)
                errs += one
                got = {(e.camera, e.ball): (e.dx_corr_px, e.dy_corr_px) for e in one}
                names = list(fx.design_balls())
                if all((c, n) in got for n in names for c in CAMERAS):
                    delta = np.array([v for n in names for c in CAMERAS for v in got[(c, n)]])
                    fits.append(fx.fit_error(p.rig, p.geometry, delta))
            out[(d, frames)] = {
                "errors": errs,
                "fits": fits,
                "expected": expected,
                "refined": refined,
                "fx1_px": acc.fx1_px(),
            }
        log(f"fixture {mode} {d} m")
    return out


def measure_rest(cfg: DetectorStudyConfig, mode: str, log: Callable[[str], None]) -> dict:
    """``run.step_rest`` with the detector, for each plan of ``cfg`` (2 flashes before the
    impact): the records of the ball at rest."""
    focus = optics.best_focus_m(0.5, 0.7)
    shot = ShotSpec(ball_speed_mps=REST_SPEED_MPS, vla_deg=REST_VLA_DEG, hla_deg=0.0, launch_us=1e6)
    out: dict = {}
    for d in cfg.distances:
        p = place(ARRANGEMENT, d)
        psf = lens_blur.psf_sigma_px(d, focus, lens_blur.F_NUMBER_SELLER)
        renderer = Renderer(p.rig, RenderSettings())
        for pl in cfg.plans:
            strobe = _strobe(mode, d, pl)
            det = DetectorEstimator(p)
            sat: list[tuple[str, float]] = []
            for k in range(cfg.rest_frames):
                errs, _pos = pt.rest_errors(
                    p,
                    pl,
                    strobe,
                    shot=shot,
                    psf_sigma_px=psf,
                    noise_seed=config_seed("rest", pl.label, d, k),
                    renderer=renderer,
                    estimator=det,
                )
                sat += [(e.camera, e.saturated_fraction) for e in errs if not e.exclude]
            out[(pl.label, d)] = {"records": det.records, "saturated": sat}
        log(f"rest {mode} {d} m")
    return out


# ------------------------------------------------------------------------------ tables


def _tables(cfg: DetectorStudyConfig, res: dict) -> list[Table]:
    est_names = ("detector", "reference")
    cen = Table(
        "detector_centres",
        "Moving ball images of the two patterns: centre error of the first detector (AC1, AC2)",
        [
            "strobe",
            "plan",
            "distance_m",
            "estimator",
            "images",
            "found",
            "refined",
            "spread_px",
            "bias_x_a_px",
            "bias_x_b_px",
            "bias_y_a_px",
            "bias_y_b_px",
            "bias_r_px",
            "rms_px",
            "max_abs_px",
        ],
        note=(
            "The images of step_pattern_rendered (the same seeds, b250-toed, 16 shots of each "
            "shot class, the lens blur and the noise). strobe: centre (the study, 0.05 m above "
            "the centre of the baseline) or enclosure (0.10 m below it). estimator: detector "
            "(flopshot.analysis.detect.ClassicDetector on the full frame) or reference (the "
            "reference estimator of the study on the same images; with the strobe centre it "
            "gives table pattern_rendered_centres again). images: the ball images fully in the "
            "view. found: the images with a result (detector: an observation less than half a "
            "radius from the true centre). refined: the results of the shading refinement "
            "(step 6a). spread: the pooled standard deviation of the x and y errors about the "
            "mean of each camera and shot class (AC1). bias_x, bias_y: the mean error of each "
            "camera (AC2). rms: the RMS of the x and y errors (bias and spread together). "
            "max_abs: the largest x or y error."
        ),
        formats={
            k: ".3f"
            for k in (
                "spread_px",
                "bias_x_a_px",
                "bias_x_b_px",
                "bias_y_a_px",
                "bias_y_b_px",
                "bias_r_px",
                "rms_px",
                "max_abs_px",
            )
        },
    )
    e2e = Table(
        "detector_e2e",
        "Rendered shots of the two patterns: shot values from the first detector (AC2)",
        [
            "strobe",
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
            "As table pattern_rendered_e2e, with the centres of the detector: the correction "
            "of the sphere image, the triangulation and the fit of the study (stereo), no "
            "calibration terms. mean_used: the images in the two cameras that the fit used "
            "(a flash is used if the detector found its image in the two cameras)."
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
    fxt = Table(
        "detector_fixture",
        "Rendered fixture balls: centre error of the first detector (AC3)",
        [
            "strobe",
            "distance_m",
            "frames",
            "balls",
            "found",
            "refined",
            "bias_x_px",
            "bias_y_px",
            "std_x_px",
            "std_y_px",
            "rms_total_px",
            "max_abs_px",
            "bias_r_px",
            "fx1_px",
            "aim_err_deg",
            "level_err_deg",
            "scale_err_pct",
        ],
        note=(
            "The images of step_fixture (the same seeds, 3 placements, calibration frames with "
            "one flash of the shot width; the frames do not depend on the flash pattern). The "
            "detector gets the mean of the frames rounded to 8 bits, and the full frame: it has "
            "no rule for the sector of the seat. As table fixture_rendered: the centre after "
            "the correction of the sphere image minus the image of the true centre. "
            "rms_total: sqrt(mean(dx^2 + dy^2) / 2), the value that requirement FX-1 limits. "
            "fx1: FX-1 at this distance (the method of table fixture_fx1, the placement of "
            "this distance): 0.321 px at 0.5 m, 0.273 px at 0.6 m, 0.239 px at 0.7 m. This "
            "column is different from the column fx1_px of table fixture_rendered, which gives "
            "the value of 0.7 m (0.239 px) on each row. aim_err, "
            "level_err, scale_err: through the linear fit of the fixture solver (AC4, for "
            "information; the fixture solver does not exist)."
        ),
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
                "fx1_px",
                "aim_err_deg",
                "level_err_deg",
                "scale_err_pct",
            )
        },
    )
    rest = Table(
        "detector_rest",
        "Ball at rest with the tee and the mat: the first detector (AC5)",
        [
            "strobe",
            "plan",
            "distance_m",
            "camera",
            "estimator",
            "frames",
            "found",
            "refined",
            "merged",
            "saturated_fraction",
            "dx_px",
            "dy_px",
            "dr_px",
            "rms_px",
        ],
        note=(
            "The frames of step_rest (the same seeds for the plan 2+6@1750; one driver shot, "
            "60 m/s, VLA 12 degrees, the first image after the impact 0.75 dt after it, the "
            "ball, the tee and the mat, the lens blur and the noise). found: the part of the "
            "frames with a result. saturated_fraction: the part of the pixels inside the true "
            "circle at 255. dx, dy, dr: the mean error of the frames with a result. rms: the "
            "RMS of the x and y errors of these frames. reference: the reference estimator "
            "with all radial lines (as table rest_centre, tee_sector_excluded no)."
        ),
        formats={
            "found": ".2f",
            "saturated_fraction": ".2f",
            "dx_px": ".3f",
            "dy_px": ".3f",
            "dr_px": ".3f",
            "rms_px": ".3f",
        },
    )
    cond = Table(
        "detector_conditions",
        "Acceptance conditions of vision-design.md section 9.13 for the first detector",
        ["condition", "strobe", "plan", "distance_m", "value", "limit", "result"],
        note=(
            "AC1: spread_px of table detector_centres against the largest sigma_c of the "
            "pattern (0.35 px with 8 flashes, 0.25 px with 7 flashes). AC2 centre: the largest "
            "absolute mean error of x and of y of the two cameras (bias_x, bias_y of table "
            "detector_centres; with the strobe below the cameras the direction toward the "
            "strobe is y). AC2 speed: the largest absolute speed_mean_pct of the shot classes "
            "(table detector_e2e). AC3: rms_total_px of table detector_fixture, 8 frames, "
            "against FX-1 of that distance (0.321 px at 0.5 m, 0.273 px at 0.6 m, 0.239 px at "
            "0.7 m; no flash pattern). The limit at 0.5 m and 0.6 m is a decision for the "
            "owner; the other reading (0.239 px at each distance, as column fx1_px of table "
            "fixture_rendered) gives the same results here. AC5: the "
            "ball at rest found in all frames in each camera, and the larger RMS centre error "
            "of the two cameras (table detector_rest) against 0.239 px. The limits of AC2 and "
            "AC5 are first values."
        ),
        formats={"value": ".3f", "limit": ".3f"},
    )

    def verdict(ok: bool) -> str:
        return "pass" if ok else "fail"

    for mode in cfg.strobes:
        pat = res[("pattern", mode)]
        for pl in cfg.plans:
            for d in cfg.distances:
                cell = pat[(pl.label, d)]
                recs: list[Record] = cell["records"]
                summary: dict[str, dict] = {}
                for est in est_names:
                    ref = est == "reference"
                    groups = []
                    by_cam: dict[str, np.ndarray] = {}
                    for c in CAMERAS:
                        rc = [r for r in recs if r.camera == c]
                        by_cam[c] = _errors(rc, ref)
                        for cls in cfg.classes:
                            g = _errors([r for r in rc if r.tag == cls.name], ref)
                            if len(g):
                                groups.append(g)
                    allerr = _errors(recs, ref)
                    found = int(sum(r.ref_ok if ref else r.found for r in recs))
                    row = {
                        "spread_px": pooled_spread(groups),
                        "bias_x_a_px": _mean(by_cam["a"][:, 0]),
                        "bias_x_b_px": _mean(by_cam["b"][:, 0]),
                        "bias_y_a_px": _mean(by_cam["a"][:, 1]),
                        "bias_y_b_px": _mean(by_cam["b"][:, 1]),
                    }
                    cen.add(
                        strobe=mode,
                        plan=pl.label,
                        distance_m=d,
                        estimator=est,
                        images=len(recs),
                        found=found,
                        refined=int(sum(r.refined for r in recs)) if not ref else 0,
                        bias_r_px=_mean(allerr[:, 2]),
                        rms_px=_rms(allerr[:, :2]),
                        max_abs_px=float(np.abs(allerr[:, :2]).max()) if allerr.size else math.nan,
                        **row,
                    )
                    summary[est] = row
                row = summary["detector"]
                cond.add(
                    condition="AC1 spread",
                    strobe=mode,
                    plan=pl.label,
                    distance_m=d,
                    value=row["spread_px"],
                    limit=AC1_LIMIT_PX[pl.total],
                    result=verdict(row["spread_px"] <= AC1_LIMIT_PX[pl.total]),
                )
                bias = max(
                    abs(row[k])
                    for k in ("bias_x_a_px", "bias_x_b_px", "bias_y_a_px", "bias_y_b_px")
                )
                cond.add(
                    condition="AC2 centre bias",
                    strobe=mode,
                    plan=pl.label,
                    distance_m=d,
                    value=bias,
                    limit=AC2_BIAS_LIMIT_PX,
                    result=verdict(bias <= AC2_BIAS_LIMIT_PX),
                )
                worst = 0.0
                for cls in cfg.classes:
                    se = cell["shots"].get(cls.name, [])
                    if not se:
                        continue
                    s = np.array([(x.speed_pct, x.vla_deg, x.hla_deg, x.n_used) for x in se])
                    e2e.add(
                        strobe=mode,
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
                    worst = max(worst, abs(float(s[:, 0].mean())))
                cond.add(
                    condition="AC2 speed bias",
                    strobe=mode,
                    plan=pl.label,
                    distance_m=d,
                    value=worst,
                    limit=AC2_SPEED_LIMIT_PCT,
                    result=verdict(worst <= AC2_SPEED_LIMIT_PCT),
                )
        fix = res[("fixture", mode)]
        for d in cfg.fixture_distances:
            for frames in cfg.fixture_frames:
                cell = fix[(d, frames)]
                a = np.array(
                    [(e.dx_corr_px, e.dy_corr_px, e.dr_px) for e in cell["errors"]], dtype=float
                ).reshape(-1, 3)
                fits = cell["fits"]
                rms_total = (
                    float(np.sqrt(np.mean(a[:, 0] ** 2 + a[:, 1] ** 2) / 2.0))
                    if len(a)
                    else math.nan
                )
                fxt.add(
                    strobe=mode,
                    distance_m=d,
                    frames=frames,
                    balls=cell["expected"],
                    found=len(a),
                    refined=cell["refined"],
                    bias_x_px=_mean(a[:, 0]),
                    bias_y_px=_mean(a[:, 1]),
                    std_x_px=float(a[:, 0].std(ddof=1)) if len(a) > 1 else math.nan,
                    std_y_px=float(a[:, 1].std(ddof=1)) if len(a) > 1 else math.nan,
                    rms_total_px=rms_total,
                    max_abs_px=float(np.abs(a[:, :2]).max()) if len(a) else math.nan,
                    bias_r_px=_mean(a[:, 2]),
                    fx1_px=cell["fx1_px"],
                    aim_err_deg=max((f.aim_deg for f in fits), default=math.nan),
                    level_err_deg=max((f.level_deg for f in fits), default=math.nan),
                    scale_err_pct=100 * float(np.mean([f.scale for f in fits]))
                    if fits
                    else math.nan,
                )
                if frames == max(cfg.fixture_frames):
                    ok = len(a) == cell["expected"] and rms_total <= cell["fx1_px"]
                    cond.add(
                        condition="AC3 fixture (FX-1)",
                        strobe=mode,
                        plan="any",
                        distance_m=d,
                        value=rms_total,
                        limit=cell["fx1_px"],
                        result=verdict(ok),
                    )
        rst = res[("rest", mode)]
        for pl in cfg.plans:
            for d in cfg.distances:
                cell = rst[(pl.label, d)]
                recs = [r for r in cell["records"] if not r.exclude]
                worst_rms = 0.0
                all_found = True
                for c in CAMERAS:
                    rc = [r for r in recs if r.camera == c]
                    sat = [s for cam, s in cell["saturated"] if cam == c]
                    for est in est_names:
                        ref = est == "reference"
                        e = _errors(rc, ref)
                        n_found = int(sum(r.ref_ok if ref else r.found for r in rc))
                        rest.add(
                            strobe=mode,
                            plan=pl.label,
                            distance_m=d,
                            camera=c,
                            estimator=est,
                            frames=len(rc),
                            found=n_found / len(rc) if rc else math.nan,
                            refined=int(sum(r.refined for r in rc)) if not ref else 0,
                            merged=int(sum(r.merged for r in rc)) if not ref else 0,
                            saturated_fraction=float(np.mean(sat)) if sat else math.nan,
                            dx_px=_mean(e[:, 0]),
                            dy_px=_mean(e[:, 1]),
                            dr_px=_mean(e[:, 2]),
                            rms_px=_rms(e[:, :2]),
                        )
                        if not ref:
                            all_found &= bool(rc) and n_found == len(rc)
                            if len(e):
                                worst_rms = max(worst_rms, _rms(e[:, :2]))
                cond.add(
                    condition="AC5 ball at rest",
                    strobe=mode,
                    plan=pl.label,
                    distance_m=d,
                    value=worst_rms if all_found else math.nan,
                    limit=AC5_LIMIT_PX,
                    result=verdict(all_found and worst_rms <= AC5_LIMIT_PX)
                    if all_found
                    else "fail (not found)",
                )
    timing = Table(
        "detector_time",
        "Time of the detector on the frames of the three steps",
        ["strobe", "step", "frames", "detector_s", "per_frame_s"],
        note="Time of ClassicDetector.detect only (one process, one processor core).",
        formats={"detector_s": ".0f", "per_frame_s": ".2f"},
    )
    for mode in cfg.strobes:
        cells = res[("pattern", mode)].values()
        n = sum(c["frames"] for c in cells)
        s = sum(c["detect_s"] for c in cells)
        timing.add(
            strobe=mode,
            step="pattern_rendered",
            frames=n,
            detector_s=s,
            per_frame_s=s / n if n else math.nan,
        )
    return [cond, cen, e2e, fxt, rest, timing]


HEADER = """# The first detector on the images of the camera geometry study (issue #188)

Made by `python -m flopshot.synth.study --detector`. Do not edit: run the command again. The
document `software/docs/camera-geometry-study.md` (section 19) explains the tables. The tables
of the study (folder `camera-geometry-study`) do not change.

All numbers are calculations on synthetic images. They are not measurements.
"""


def run_detector_study(
    out_dir: Path,
    *,
    quick: bool = False,
    strobes: tuple[str, ...] | None = None,
    log: Callable[[str], None] | None = None,
    cache_dir: Path | None = None,
    write: bool = True,
) -> dict:
    """Measure the detector on the images of the three steps and write the tables to
    ``out_dir``. ``strobes``: a part of the strobe positions of the configuration (each
    strobe is a separate stage of the cache; thus two processes can measure the two strobes
    into one cache, and a last run with all strobes writes the tables from the cache).
    ``write``: False measures only (into the cache)."""
    cfg = QUICK if quick else FULL
    if strobes is not None:
        unknown = set(strobes) - set(cfg.strobes)
        if unknown:
            raise ValueError(f"unknown strobe {sorted(unknown)}; known: {cfg.strobes}")
        cfg = DetectorStudyConfig(**{**_fields(cfg), "strobes": tuple(strobes)})
    say = log or (lambda s: None)
    t0 = time.time()
    res: dict = {}

    def stage(name: str, mode: str, fn: Callable[[], dict]) -> dict:
        path = None
        if cache_dir is not None:
            path = Path(cache_dir) / f"detector-{'quick' if quick else 'full'}-{name}-{mode}.pkl"
            if path.exists():
                with path.open("rb") as fh:
                    say(f"{name} {mode}: from the cache")
                    return pickle.load(fh)
        out = fn()
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            with tmp.open("wb") as fh:
                pickle.dump(out, fh, protocol=pickle.HIGHEST_PROTOCOL)
            tmp.replace(path)
        say(f"{name} {mode}: {time.time() - t0:.0f} s")
        return out

    for mode in cfg.strobes:
        res[("pattern", mode)] = stage("pattern", mode, lambda m=mode: measure_pattern(cfg, m, say))
        res[("fixture", mode)] = stage("fixture", mode, lambda m=mode: measure_fixture(cfg, m, say))
        res[("rest", mode)] = stage("rest", mode, lambda m=mode: measure_rest(cfg, m, say))
    tables = _tables(cfg, res)
    if write:
        write_all(tables, Path(out_dir), HEADER)
    say(f"done in {time.time() - t0:.0f} s")
    return {"tables": tables, "results": res}


def _fields(cfg: DetectorStudyConfig) -> dict:
    return {k: getattr(cfg, k) for k in DetectorStudyConfig.__dataclass_fields__}
