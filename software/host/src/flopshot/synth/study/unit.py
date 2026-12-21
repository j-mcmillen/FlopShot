"""The steps of the camera geometry study for ONE fixed unit (issue #218).

``python -m flopshot.synth.study --unit measured`` runs the steps of the study that apply to
one unit with a known lens and a known camera arrangement, for the measured unit of the owner
(``flopshot.synth.measured``: the lens of each camera with its distortion, and the measured
position of camera B). ``--unit design`` runs the same steps for the arrangement that the owner
decided (0.25 m, toed, the nominal lens): the same code then gives the numbers of the design
tables (the same seeds), which is a check of this module.

The design tables of the study (``run.run_study``: the sweep of the baselines, the selection of
the arrangement and of the flash pattern) are the record of the design decision. This module
does not make them and does not change them.

What this module does for the unit, for the two flash patterns of the owner (``PLANS``):

- ``views``: the values of the unit, the placement and the common view, the view of each lens,
  the size of the ball image, and (measured unit only) the calculation of the depth of the
  optical centre in the enclosure.
- ``fixture``: requirement FX-1, the fixture in the view of the two cameras, and the limits of
  the camera height and of the place of the unit.
- ``accuracy_<pattern>``: the Monte Carlo of the pattern (the first targets of Vision 4, the
  largest centre error, the largest distance).
- ``rendered_<pattern>_<strobe>``: the centre errors of the reference estimator on rendered
  images, and the shot values from them.
- ``fixture_rendered_<strobe>``: the centre errors on the rendered calibration fixture.
- ``rest_<pattern>``: the ball at rest with the tee and the mat.
- ``spread``: the Monte Carlo with the spread that the rendered images gave.

What is different from the arrangements of the study (``arrangement.Arrangement``): the rig of
a measured unit has a lens with distortion for each camera, an image centre that is not the
centre of the sensor, and two cameras that are not symmetric. Thus the projection, its Jacobian
and the correction of the sphere image use the lens of each camera (``stereo``), the truth of
a ball image is the circle of the distorted outline (``rendered.true_circle``), the full ball
is in an image when its true outline is in it (``arrangement.full_ball_in_image``), and the
placement is that of ``arrangement.place_rig`` (the placement of the shot set profiles
``measured`` and ``measured-7``).

Each stage has fixed seeds and does not depend on the sequence of the stages. With a cache
folder, a stage that is complete is kept, and the tables are written after each stage. Thus a
run that stops can continue, and partial results are on the disk.
"""

from __future__ import annotations

import math
import multiprocessing
import os
import pickle
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np

from flopshot.synth import lens_blur
from flopshot.synth.arrangement import (
    BALL_HEIGHT_M,
    HEIGHT_M,
    TEE_MARGIN_M,
    Arrangement,
    Placement,
    common_view_x,
    full_ball_in_image,
    place,
    place_rig,
    rig_frame,
    strobe_position,
)
from flopshot.synth.camera import CAMERAS, StereoRig
from flopshot.synth.constants import (
    BALL_RADIUS_M,
    FLASH_WIDTH_DEFAULT_US,
)
from flopshot.synth.flight import ShotSpec, launch_velocity_target
from flopshot.synth.measured import MEASURED_SOURCE, measured_rig
from flopshot.synth.projection import project_ball
from flopshot.synth.render import Renderer, RenderSettings
from flopshot.synth.scene import Strobe
from flopshot.synth.study import fixture as fx
from flopshot.synth.study import optics, rendered
from flopshot.synth.study import pattern as pt
from flopshot.synth.study.montecarlo import (
    SHOT_CLASSES,
    FlashPlan,
    MCResult,
    ShotClass,
    config_seed,
    simulate,
)
from flopshot.synth.study.tables import Table, write_all

#: The same targets, margin and calibration terms as the design tables (``run``). They are
#: repeated here because ``run`` is the design path; test_synth_study_unit compares them.
TARGET_SPEED_PCT = 1.0
TARGET_VLA_DEG = 0.5
TARGET_HLA_DEG = 0.5
SELECT_MARGIN = 0.9
DESIGN_SIGMA_C = 0.25
AIM_SIGMA_DEG = 0.1
LEVEL_SIGMA_DEG = 0.1

#: The arrangement that the owner decided on 10 December 2026 (``run.OWNER_ARRANGEMENT``).
DESIGN_ARRANGEMENT = Arrangement(0.25, "toed")
#: The two flash patterns of the owner: 8 flashes 1750 us apart (the selected pattern, the shot
#: set profiles ``study`` and ``measured``) and 7 flashes 2000 us apart (the alternative, the
#: profiles ``study-7`` and ``measured-7``). Both stay (owner decision, issue #218).
PLANS = (FlashPlan(2, 6, 1750), FlashPlan(2, 5, 2000))

UNIT_NAMES = ("measured", "design")


@dataclass(frozen=True, slots=True)
class UnitLabel:
    """In the place of an ``Arrangement`` in the ``Placement`` of a unit that is not an
    arrangement of the study: the label (a part of the seed of ``simulate``) and the baseline."""

    label: str
    baseline_m: float


@dataclass(frozen=True, slots=True, eq=False)
class Unit:
    """One fixed unit: its name, its rig with the full image size, and (design unit only) the
    arrangement of the study that it is."""

    name: str
    rig: StereoRig
    arrangement: Arrangement | None
    source: str

    @property
    def label(self) -> str:
        return self.name if self.arrangement is None else self.arrangement.label

    @property
    def baseline_m(self) -> float:
        return float(np.linalg.norm(self.rig.t_unit_cam_b))

    def placement(
        self, distance_m: float, *, height_m: float = HEIGHT_M, shift_m: float = 0.0
    ) -> Placement:
        """The unit at the session distance. ``height_m``, ``shift_m``: the camera height, and
        the unit moved along the target line from its nominal place (the place for the height
        ``HEIGHT_M``), as ``fixture.arrangement_view_check``. ``ValueError``: no such place."""
        return _placement(self, round(distance_m, 4), round(height_m, 4), round(shift_m, 4))


@cache
def _placement(unit: Unit, d: float, height_m: float, shift_m: float) -> Placement:
    nominal = height_m == round(HEIGHT_M, 4) and shift_m == 0.0
    arr = unit.arrangement
    if arr is not None:
        if nominal:
            return place(arr, d)
        a2 = Arrangement(arr.baseline_m, arr.orientation, arr.converge_m, height_m)
        return place(a2, d, view_centre_x_m=unit.placement(d).view_centre_x_m + shift_m)
    rig = unit.rig
    if nominal:
        geom = place_rig(rig, d, height_m=HEIGHT_M, tee_margin_m=TEE_MARGIN_M)
    else:
        x_c = unit.placement(d).view_centre_x_m + shift_m
        geom = place_rig(rig, d, height_m=height_m, view_centre_x_m=x_c)
    a = geom.unit_origin_fixture()
    b = geom.unit_to_fixture(rig.t_unit_cam_b)
    return Placement(
        UnitLabel(unit.name, unit.baseline_m),  # type: ignore[arg-type]
        d,
        rig,
        geom,
        a,
        b,
        float(a[0]) + unit.baseline_m / 2.0,
        up_unit_m=geom.dir_to_unit(np.array([0.0, 0.0, 1.0])),
    )


@cache
def get_unit(name: str) -> Unit:
    if name == "measured":
        return Unit("measured", measured_rig(), None, MEASURED_SOURCE)
    if name == "design":
        arr = DESIGN_ARRANGEMENT
        return Unit(
            "design",
            place(arr, 0.6).rig,
            arr,
            "the arrangement that the owner decided on 10 December 2026 (0.25 m, toed, the "
            "axes cross at 0.60 m) with the nominal lens (f = 1333.3 px, no distortion)",
        )
    raise ValueError(f"unknown unit {name!r} (known: {', '.join(UNIT_NAMES)})")


@dataclass(frozen=True, slots=True)
class UnitConfig:
    plans: tuple[FlashPlan, ...]
    distances: tuple[float, ...]
    sigmas: tuple[float, ...]
    trials: int
    final_trials: int
    sigma_search: tuple[float, ...]
    dmax_distances: tuple[float, ...]
    view_distances: tuple[float, ...]
    view_heights: tuple[float, ...]
    view_shifts: tuple[float, ...]
    limit_step_m: float
    render_distances: tuple[float, ...]
    render_shots: int
    render_strobes: tuple[str, ...]
    fixture_frames: tuple[int, ...]
    fixture_offsets: tuple[float, ...]
    rest_strobes: tuple[str, ...]
    classes: tuple[ShotClass, ...] = SHOT_CLASSES
    quick: bool = False


FULL = UnitConfig(
    plans=PLANS,
    distances=(0.50, 0.55, 0.60, 0.65, 0.70),
    sigmas=(0.10, 0.25, 0.50),
    trials=1000,
    final_trials=10000,
    sigma_search=tuple(round(0.05 * k, 2) for k in range(1, 13)),
    dmax_distances=tuple(round(0.50 + 0.05 * k, 2) for k in range(11)),
    view_distances=(0.5, 0.6, 0.7),
    view_heights=(0.05, 0.10, 0.20, 0.30),
    view_shifts=(-0.10, 0.0, 0.10),
    limit_step_m=0.01,
    render_distances=(0.5, 0.6, 0.7),
    render_shots=16,
    render_strobes=("centre", "enclosure"),
    fixture_frames=(1, 8),
    fixture_offsets=(-0.02, 0.0, 0.02),
    rest_strobes=("centre", "enclosure"),
)

QUICK = UnitConfig(
    plans=PLANS,
    distances=(0.50, 0.70),
    sigmas=(0.25,),
    trials=200,
    final_trials=400,
    sigma_search=(0.20, 0.25, 0.30),
    dmax_distances=(0.50, 0.60, 0.70),
    view_distances=(0.7,),
    view_heights=(0.10, 0.30),
    view_shifts=(0.0, 0.10),
    limit_step_m=0.05,
    render_distances=(0.7,),
    render_shots=1,
    render_strobes=("centre",),
    fixture_frames=(1,),
    fixture_offsets=(0.0,),
    rest_strobes=("centre",),
    quick=True,
)


def plan_tag(plan: FlashPlan) -> str:
    """A name of a pattern for a stage and a cache file: ``2+6@1750`` gives ``2-6-1750``."""
    return f"{plan.before}-{plan.after}-{plan.period_us}"


# ----------------------------------------------------------------- values of the unit


def camera_turns_deg(rig: StereoRig) -> tuple[float, float]:
    """The turn of camera A and of camera B toward the other camera (degrees), in the rig frame
    (``rig_frame``: x along the baseline, z the mean direction of the two optical axes)."""
    r = rig_frame(rig)
    za = r @ np.array([0.0, 0.0, 1.0])
    zb = r @ rig.R_unit_cam_b[:, 2]
    return (
        math.degrees(math.atan2(za[0], za[2])),
        math.degrees(math.atan2(-zb[0], zb[2])),
    )


def corner_distortion_px(rig: StereoRig, cam: str) -> tuple[float, float]:
    """The smallest and the largest distance (pixels) between a corner of the raw image and the
    pinhole position of the same line of sight, of the four corners."""
    m = rig.model(cam)  # type: ignore[arg-type]
    out = []
    for x in (-0.5, m.width_px - 0.5):
        for y in (-0.5, m.height_px - 0.5):
            xn, yn = m.undistort(
                np.array([(x - m.cx_px) / m.fx_px]), np.array([(y - m.cy_px) / m.fy_px])
            )
            out.append(math.hypot(m.fx_px * xn[0] + m.cx_px - x, m.fy_px * yn[0] + m.cy_px - y))
    return min(out), max(out)


def _edge_angle_deg(rig: StereoRig, cam: str, x: float, y: float) -> float:
    d = rig.model(cam).rays_cam(np.array([x]), np.array([y]))[0]  # type: ignore[arg-type]
    return math.degrees(math.acos(float(d[2])))


def unit_psf_px(unit: Unit, distance_m: float, focus_m: float) -> float:
    """The lens blur (Gaussian sigma, pixels) as ``lens_blur.psf_sigma_px``, with the focal length
    of the unit: the mean ``fx_px`` of the two cameras x the pixel pitch (the thin-lens blur
    increases with f^2). The design unit has the nominal 4 mm of ``optics``."""
    if unit.arrangement is not None:
        return lens_blur.psf_sigma_px(distance_m, focus_m, lens_blur.F_NUMBER_SELLER)
    pitch_um = unit.rig.sensor("a").pixel_pitch_um
    focal_mm = 0.5 * (unit.rig.camera_a.fx_px + unit.rig.camera_b.fx_px) * pitch_um * 1e-3
    c = lens_blur.blur_diameter_um(distance_m, focus_m, lens_blur.F_NUMBER_SELLER, focal_mm)
    return (
        math.hypot(c / 4.0, 0.42 * lens_blur.WAVELENGTH_UM * lens_blur.F_NUMBER_SELLER) / pitch_um
    )


def _interval(xs: np.ndarray, ok: np.ndarray) -> tuple[float, float]:
    if not np.any(ok):
        return (math.nan, math.nan)
    idx = np.nonzero(ok)[0]
    return (float(xs[idx[0]]), float(xs[idx[-1]]))


def outline_view_x(p: Placement, cams: tuple[str, ...] = CAMERAS) -> tuple[float, float]:
    """The interval of the target line (30 mm above the mat) in which the full ball is in the
    image of each camera of ``cams``, with the true outline (``full_ball_in_image``). The grid
    of ``common_view_x``."""
    xs = np.linspace(-1.5, 1.5, 6001)
    pts = np.stack([xs, np.zeros_like(xs), np.full_like(xs, BALL_HEIGHT_M)], axis=1)
    pu = p.geometry.fixture_to_unit(pts)
    ok = np.ones(xs.size, dtype=bool)
    for cam in cams:
        ok &= full_ball_in_image(p.rig.model(cam), p.rig.to_cam(cam, pu))  # type: ignore[arg-type]
    return _interval(xs, ok)


def outline_view_z(p: Placement) -> tuple[float, float]:
    """The interval of the heights at the view centre in which the full ball is in the two
    images (the grid of table ``views`` of the design)."""
    zs = np.linspace(-0.3, 0.6, 1801)
    pts = np.stack([np.full_like(zs, p.view_centre_x_m), np.zeros_like(zs), zs], axis=1)
    pu = p.geometry.fixture_to_unit(pts)
    ok = np.ones(zs.size, dtype=bool)
    for cam in CAMERAS:
        ok &= full_ball_in_image(p.rig.model(cam), p.rig.to_cam(cam, pu))
    return _interval(zs, ok)


def point_view_x(p: Placement, cam: str) -> tuple[float, float]:
    """The interval of the target line (30 mm above the mat) of which each point is in the
    image of one camera."""
    xs = np.linspace(-1.5, 1.5, 6001)
    pts = np.stack([xs, np.zeros_like(xs), np.full_like(xs, BALL_HEIGHT_M)], axis=1)
    pc = p.rig.to_cam(cam, p.geometry.fixture_to_unit(pts))  # type: ignore[arg-type]
    m = p.rig.model(cam)  # type: ignore[arg-type]
    uv = m.project_cam(np.where(pc[:, 2:3] > 0.05, pc, np.array([0.0, 0.0, 1.0])))
    ok = (
        (pc[:, 2] > 0.05)
        & (uv[:, 0] >= -0.5)
        & (uv[:, 0] <= m.width_px - 0.5)
        & (uv[:, 1] >= -0.5)
        & (uv[:, 1] <= m.height_px - 0.5)
    )
    return _interval(xs, ok)


# ----------------------------------------------------------------- optical centre


@dataclass(frozen=True, slots=True)
class OpticalCentreModel:
    """One model of the camera bar (the plane of the bar, millimetres): the depth of the
    optical centre in front of the rear face of the camera board, and what it gives."""

    depth_mm: float
    baseline_mm: float
    t_x_mm: float
    t_z_mm: float


def bar_model(
    depth_mm: float,
    turn_a_deg: float,
    turn_b_deg: float,
    *,
    design_baseline_mm: float,
    design_turn_deg: float,
    design_depth_mm: float,
) -> OpticalCentreModel:
    """The baseline and the position of camera B in camera frame A for a depth of the optical
    centre.

    The model: the camera bar holds the centre of the rear face of each camera board at its
    design position (``hardware/enclosure/make_enclosure.py``: the optical centre of the design
    minus ``OPTICAL_CENTRE_DEPTH`` along the design optical axis). The optical centre of each
    camera is ``depth_mm`` in front of that point, along the optical axis of the camera, which
    is turned ``turn_a_deg`` or ``turn_b_deg`` toward the other camera. The height of the
    cameras is not in the model."""
    t0 = math.radians(design_turn_deg)
    a, b = math.radians(turn_a_deg), math.radians(turn_b_deg)
    half = design_baseline_mm / 2.0
    pb_a = np.array([-half, 0.0]) - design_depth_mm * np.array([math.sin(t0), math.cos(t0)])
    pb_b = np.array([half, 0.0]) - design_depth_mm * np.array([-math.sin(t0), math.cos(t0)])
    za = np.array([math.sin(a), math.cos(a)])
    zb = np.array([-math.sin(b), math.cos(b)])
    v = (pb_b + depth_mm * zb) - (pb_a + depth_mm * za)
    xa = np.array([math.cos(a), -math.sin(a)])
    return OpticalCentreModel(depth_mm, float(np.linalg.norm(v)), float(v @ xa), float(v @ za))


def depth_for_baseline_mm(baseline_mm: float, turn_a_deg: float, turn_b_deg: float, **kw) -> float:
    """The depth of the optical centre at which ``bar_model`` gives ``baseline_mm`` (bisection;
    the baseline decreases when the depth increases, for cameras turned toward each other)."""
    lo, hi = 0.0, 100.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if bar_model(mid, turn_a_deg, turn_b_deg, **kw).baseline_mm > baseline_mm:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


# ----------------------------------------------------------------- stage: views


def stage_views(unit: Unit, cfg: UnitConfig, dep: dict) -> tuple[list[Table], dict]:
    rig = unit.rig
    turn_a, turn_b = camera_turns_deg(rig)
    cross_m = unit.baseline_m / (math.tan(math.radians(turn_a)) + math.tan(math.radians(turn_b)))
    tu = Table(
        "unit",
        f"The unit: {unit.name}",
        ["item", "camera_a", "camera_b"],
        note=f"Source: {unit.source}. The turn of each camera is toward the other camera, in "
        "the rig frame (x along the baseline, z the mean direction of the two optical axes). "
        "Distortion at the corners: the distance between a corner of the raw image and the "
        "pinhole position of the same line of sight (smallest and largest of the four corners).",
    )
    ca, cb = rig.camera_a, rig.camera_b
    da, db = corner_distortion_px(rig, "a"), corner_distortion_px(rig, "b")
    for item, va, vb in (
        ("focal length fx px", f"{ca.fx_px:.1f}", f"{cb.fx_px:.1f}"),
        ("focal length fy px", f"{ca.fy_px:.1f}", f"{cb.fy_px:.1f}"),
        ("image centre x px", f"{ca.cx_px:.1f}", f"{cb.cx_px:.1f}"),
        ("image centre y px", f"{ca.cy_px:.1f}", f"{cb.cy_px:.1f}"),
        ("k1", f"{ca.dist[0]:.4f}", f"{cb.dist[0]:.4f}"),
        ("k2", f"{ca.dist[1]:.4f}", f"{cb.dist[1]:.4f}"),
        (
            "distortion at the corners px",
            f"{da[0]:.0f} to {da[1]:.0f}",
            f"{db[0]:.0f} to {db[1]:.0f}",
        ),
        ("turn toward the other camera deg", f"{turn_a:.2f}", f"{turn_b:.2f}"),
        ("baseline mm", f"{1e3 * unit.baseline_m:.2f}", ""),
        ("angle between the optical axes deg", f"{turn_a + turn_b:.2f}", ""),
        ("the optical axes cross in front of the baseline m", f"{cross_m:.3f}", ""),
    ):
        tu.add(item=item, camera_a=va, camera_b=vb)

    tv = Table(
        "views",
        f"Placement and common view ({unit.name})",
        [
            "distance_m",
            "view_centre_x_m",
            "cam_a_x_m",
            "cam_a_y_m",
            "rule_x_min_m",
            "rule_x_max_m",
            "rule_width_m",
            "common_x_min_m",
            "common_x_max_m",
            "common_width_m",
            "common_z_min_m",
            "common_z_max_m",
            "camera_a_x_min_m",
            "camera_a_x_max_m",
            "camera_b_x_min_m",
            "camera_b_x_max_m",
        ],
        note=(
            "The placement of the study: the unit level, the baseline along the target line, "
            f"the centre of the baseline {HEIGHT_M} m above the mat, the tee {TEE_MARGIN_M} m "
            "from the left edge of the view of the placement rule. Intervals along the target "
            "line (fixture X, 30 mm above the mat); camera A position in the fixture frame. "
            "rule: the rule of the placement, the image of the ball centre with a margin of "
            "the pinhole radius f R / Z in the two images (`common_view_x`; the rule of the "
            "design tables and of the shot set profiles). common: the full TRUE outline of "
            "the ball is in the two images (with the lens distortion the ball image is smaller "
            "near the edges; without distortion the two rules are the same). common_z: the "
            "interval of heights at the view centre (true outline). camera_a, camera_b: the "
            "interval of which each point is in the image of one camera."
        ),
        formats={
            c: ".3f"
            for c in (
                "view_centre_x_m",
                "cam_a_x_m",
                "cam_a_y_m",
                "rule_x_min_m",
                "rule_x_max_m",
                "rule_width_m",
                "common_x_min_m",
                "common_x_max_m",
                "common_width_m",
                "common_z_min_m",
                "common_z_max_m",
                "camera_a_x_min_m",
                "camera_a_x_max_m",
                "camera_b_x_min_m",
                "camera_b_x_max_m",
            )
        },
    )
    views = {}
    for d in cfg.distances:
        p = unit.placement(d)
        rlo, rhi = common_view_x(p.rig, p.geometry)
        lo, hi = outline_view_x(p)
        zlo, zhi = outline_view_z(p)
        alo, ahi = point_view_x(p, "a")
        blo, bhi = point_view_x(p, "b")
        views[d] = (lo, hi)
        tv.add(
            distance_m=d,
            view_centre_x_m=p.view_centre_x_m,
            cam_a_x_m=float(p.cam_a_fixture_m[0]),
            cam_a_y_m=float(p.cam_a_fixture_m[1]),
            rule_x_min_m=rlo,
            rule_x_max_m=rhi,
            rule_width_m=rhi - rlo,
            common_x_min_m=lo,
            common_x_max_m=hi,
            common_width_m=hi - lo,
            common_z_min_m=zlo,
            common_z_max_m=zhi,
            camera_a_x_min_m=alo,
            camera_a_x_max_m=ahi,
            camera_b_x_min_m=blo,
            camera_b_x_max_m=bhi,
        )

    tl = Table(
        "lens_view",
        f"Field of view of each camera ({unit.name})",
        [
            "camera",
            "left_deg",
            "right_deg",
            "horizontal_deg",
            "up_deg",
            "down_deg",
            "vertical_deg",
            "corner_min_deg",
            "corner_max_deg",
        ],
        note="The angle from the optical axis to the middle of each edge of the image and to "
        "the corners, with the lens distortion (the line of sight of the edge of the outer "
        "pixel). horizontal = left + right, vertical = up + down. The window of the enclosure "
        "must not cut these angles.",
        formats={
            c: ".1f"
            for c in (
                "left_deg",
                "right_deg",
                "horizontal_deg",
                "up_deg",
                "down_deg",
                "vertical_deg",
                "corner_min_deg",
                "corner_max_deg",
            )
        },
    )
    for cam in CAMERAS:
        m = rig.model(cam)
        x1, y1 = m.width_px - 0.5, m.height_px - 0.5
        left = _edge_angle_deg(rig, cam, -0.5, m.cy_px)
        right = _edge_angle_deg(rig, cam, x1, m.cy_px)
        up = _edge_angle_deg(rig, cam, m.cx_px, -0.5)
        down = _edge_angle_deg(rig, cam, m.cx_px, y1)
        corners = [_edge_angle_deg(rig, cam, x, y) for x in (-0.5, x1) for y in (-0.5, y1)]
        tl.add(
            camera=cam,
            left_deg=left,
            right_deg=right,
            horizontal_deg=left + right,
            up_deg=up,
            down_deg=down,
            vertical_deg=up + down,
            corner_min_deg=min(corners),
            corner_max_deg=max(corners),
        )

    tb = Table(
        "ball_size",
        f"Ball image size ({unit.name})",
        [
            "distance_m",
            "camera",
            "radius_axis_px",
            "radius_tee_px",
            "radius_view_centre_px",
            "radius_view_end_px",
            "one_px_mm",
            "motion_60_px",
        ],
        note="radius_axis: the pinhole radius f R / D on the optical axis (D: the session "
        "distance, f: fx of the camera). radius_tee, radius_view_centre, radius_view_end: the "
        "radius of the true circle of the ball image (with the lens distortion) of a ball on "
        "the target line at the tee, at the centre and at the far end of the common view. "
        "one_px: D / f. motion_60: the movement during one flash of 12 us at 60 m/s, on the "
        "optical axis.",
        formats={
            "radius_axis_px": ".1f",
            "radius_tee_px": ".1f",
            "radius_view_centre_px": ".1f",
            "radius_view_end_px": ".1f",
            "one_px_mm": ".3f",
            "motion_60_px": ".2f",
        },
    )
    for d in cfg.view_distances:
        p = unit.placement(d)
        lo, hi = outline_view_x(p)
        for cam in CAMERAS:
            m = rig.model(cam)

            def radius(x: float, p: Placement = p, cam: str = cam) -> float:
                pu = p.geometry.fixture_to_unit(np.array([x, 0.0, BALL_HEIGHT_M]))
                pr = project_ball(p.rig, cam, pu)  # type: ignore[arg-type]
                return rendered.true_circle(pr, p.rig.model(cam)).r_px  # type: ignore[arg-type]

            tb.add(
                distance_m=d,
                camera=cam,
                radius_axis_px=m.fx_px * BALL_RADIUS_M / d,
                radius_tee_px=radius(0.0),
                radius_view_centre_px=radius(0.5 * (lo + hi)),
                radius_view_end_px=radius(hi),
                one_px_mm=1e3 * d / m.fx_px,
                motion_60_px=60.0 * FLASH_WIDTH_DEFAULT_US * 1e-6 * m.fx_px / d,
            )
    tables = [tu, tv, tl, tb]
    if unit.arrangement is None:
        tables.append(_optical_centre_table(unit, turn_a, turn_b))
    return tables, {"views": views, "turns_deg": (turn_a, turn_b), "cross_m": cross_m}


def _optical_centre_table(unit: Unit, turn_a: float, turn_b: float) -> Table:
    arr = DESIGN_ARRANGEMENT
    kw = dict(
        design_baseline_mm=1e3 * arr.baseline_m,
        design_turn_deg=arr.toe_deg,
        design_depth_mm=pt.OPTICAL_CENTRE_DEPTH_MM,
    )
    b_mm = 1e3 * unit.baseline_m
    t = unit.rig.t_unit_cam_b
    to = Table(
        "optical_centre",
        "The depth of the optical centre in the camera bar: a calculation",
        [
            "model",
            "turn_a_deg",
            "turn_b_deg",
            "depth_mm",
            "more_depth_mm",
            "baseline_mm",
            "t_x_mm",
            "t_z_mm",
        ],
        note=(
            "A CALCULATION, NOT A MEASUREMENT. No person measured the position of the optical "
            "centre, and this table does not change the design value. The model (function "
            "`bar_model`): the camera bar holds the centre of the rear face of each camera "
            "board at its design position, and the optical centre is `depth` in front of that "
            "point along the optical axis (`OPTICAL_CENTRE_DEPTH` of "
            f"hardware/enclosure/make_enclosure.py, {pt.OPTICAL_CENTRE_DEPTH_MM:.0f} mm, first "
            "value). With cameras that are turned toward each other, more depth gives a "
            "shorter baseline. Row `design`: the design values. Rows `depth for the measured "
            "baseline`: the depth at which the model gives the measured baseline, with the "
            "design turn of each camera, and with the measured turn of each camera. Row "
            "`measured`: the values of the calibration. t_x, t_z: camera B in camera frame A "
            "along x and along the optical axis; they show how much of the measured position "
            "the model gives (the model has one free value). Other causes give the same "
            "baseline: the print of the bar, the seat of the boards, the lens in its holder. "
            "The measured values are first values of a rough tool (one set of 20 pairs)."
        ),
        formats={
            "turn_a_deg": ".2f",
            "turn_b_deg": ".2f",
            "depth_mm": ".1f",
            "more_depth_mm": ".1f",
            "baseline_mm": ".2f",
            "t_x_mm": ".1f",
            "t_z_mm": ".1f",
        },
    )

    def add(model: str, a: float, b: float, m: OpticalCentreModel) -> None:
        to.add(
            model=model,
            turn_a_deg=a,
            turn_b_deg=b,
            depth_mm=m.depth_mm,
            more_depth_mm=m.depth_mm - pt.OPTICAL_CENTRE_DEPTH_MM,
            baseline_mm=m.baseline_mm,
            t_x_mm=m.t_x_mm,
            t_z_mm=m.t_z_mm,
        )

    t0 = arr.toe_deg
    add("design", t0, t0, bar_model(pt.OPTICAL_CENTRE_DEPTH_MM, t0, t0, **kw))
    add(
        "depth for the measured baseline, design turns",
        t0,
        t0,
        bar_model(depth_for_baseline_mm(b_mm, t0, t0, **kw), t0, t0, **kw),
    )
    add(
        "depth for the measured baseline, measured turns",
        turn_a,
        turn_b,
        bar_model(depth_for_baseline_mm(b_mm, turn_a, turn_b, **kw), turn_a, turn_b, **kw),
    )
    add(
        "design depth, measured turns",
        turn_a,
        turn_b,
        bar_model(pt.OPTICAL_CENTRE_DEPTH_MM, turn_a, turn_b, **kw),
    )
    to.add(
        model="measured",
        turn_a_deg=turn_a,
        turn_b_deg=turn_b,
        depth_mm=math.nan,
        more_depth_mm=math.nan,
        baseline_mm=b_mm,
        t_x_mm=1e3 * float(t[0]),
        t_z_mm=1e3 * float(t[2]),
    )
    return to


# ----------------------------------------------------------------- stage: fixture


def _fixture_view(unit: Unit, d: float, h: float, s: float) -> fx.FixtureView | None:
    try:
        p = unit.placement(d, height_m=h, shift_m=s)
    except ValueError:
        return None
    return fx.fixture_view(p.rig, p.geometry)


def _limit(unit: Unit, d: float, step: float, lo: float, hi: float, *, height: bool):
    """The interval around the nominal value (the height ``HEIGHT_M`` or the shift 0) of the
    grid ``lo`` to ``hi`` in which the four balls are fully in the two images, and the smallest
    gap ratio in it."""
    start = HEIGHT_M if height else 0.0

    def view(v: float) -> fx.FixtureView | None:
        return _fixture_view(unit, d, v, 0.0) if height else _fixture_view(unit, d, HEIGHT_M, v)

    first = view(start)
    if first is None or not first.all_in_view:
        return math.nan, math.nan, math.nan
    gap = first.min_gap_ratio
    ends = []
    for sign, end in ((-1.0, lo), (1.0, hi)):
        last = start
        n = round(abs(end - start) / step)
        for k in range(1, n + 1):
            v = round(start + sign * k * step, 4)
            fv = view(v)
            if fv is None or not fv.all_in_view:
                break
            last = v
            gap = min(gap, fv.min_gap_ratio)
        ends.append(last)
    return ends[0], ends[1], gap


def stage_fixture(unit: Unit, cfg: UnitConfig, dep: dict) -> tuple[list[Table], dict]:
    t = Table(
        "fixture_fx1",
        f"Requirement FX-1 ({unit.name}; method of calibration-fixture-spec appendix A)",
        [
            "distance_m",
            "aim_deg",
            "level_deg",
            "scale_pct",
            "distance_err_mm",
            "fx1_px",
            "limited_by",
        ],
        note="aim, level, scale and the distance error (1 sigma) for sigma_c = 0.1 px. FX-1: "
        "the largest sigma_c that gives aim and level of 0.1 degree or less and 3 x the scale "
        "uncertainty of 0.3 % or less. The placement of the study. The projection of each "
        "camera has its lens distortion.",
        formats={
            "aim_deg": ".3f",
            "level_deg": ".3f",
            "scale_pct": ".3f",
            "distance_err_mm": ".3f",
            "fx1_px": ".3f",
        },
    )
    fx1 = {}
    for d in cfg.view_distances:
        p = unit.placement(d)
        acc = fx.fixture_accuracy(p.rig, p.geometry)
        lim = {
            "aim": fx.AIM_LIMIT_DEG / acc.aim_deg,
            "level": fx.LEVEL_LIMIT_DEG / acc.level_deg,
            "scale": fx.SCALE_LIMIT / 3.0 / acc.scale,
        }
        fx1[d] = acc.fx1_px()
        t.add(
            distance_m=d,
            aim_deg=0.1 * acc.aim_deg,
            level_deg=0.1 * acc.level_deg,
            scale_pct=100 * 0.1 * acc.scale,
            distance_err_mm=0.1 * acc.distance_mm,
            fx1_px=acc.fx1_px(),
            limited_by=min(lim, key=lim.get),  # type: ignore[arg-type]
        )
    tv = Table(
        "fixture_view",
        f"Fixture in the view of the two cameras ({unit.name})",
        ["distance_m", "height_m", "shift_m", "all_in_view", "min_gap_ratio", "min_edge_px"],
        note="The four balls of the fixture (design positions). height: the camera height. "
        "shift: the unit along the target line from its nominal place. min_gap_ratio: the "
        "smallest gap between two ball outlines / the smaller radius (requirement 0.20, "
        "calibration-fixture-spec 6.3). min_edge_px: the smallest distance of a ball outline "
        "from the edge of an image. With lens distortion: the true outline in the raw image.",
        formats={"min_gap_ratio": ".2f", "min_edge_px": ".0f"},
    )
    for d in cfg.view_distances:
        for h in cfg.view_heights:
            for s in cfg.view_shifts:
                v = _fixture_view(unit, d, h, s)
                if v is None:
                    continue
                tv.add(
                    distance_m=d,
                    height_m=h,
                    shift_m=s,
                    all_in_view=v.all_in_view,
                    min_gap_ratio=v.min_gap_ratio,
                    min_edge_px=v.min_edge_px,
                )
    step = cfg.limit_step_m
    tl = Table(
        "fixture_limits",
        f"Limits of the camera height and of the place of the unit for the fixture ({unit.name})",
        [
            "distance_m",
            "height_min_m",
            "height_max_m",
            "height_gap_ratio",
            "shift_min_m",
            "shift_max_m",
            "shift_gap_ratio",
        ],
        note=(
            "The interval in which the four balls are fully in the two images. height: the "
            f"camera height at the nominal place of the unit (grid 0 m to 0.30 m, steps of "
            f"{step} m). shift: the unit along the target line from its nominal place, toward "
            f"the target is positive, at the camera height {HEIGHT_M} m (grid -0.30 m to "
            f"0.30 m, steps of {step} m). A value at the end of a grid means 'this value or "
            "more'. gap_ratio: the smallest gap between two ball outlines / the smaller "
            "radius in the interval (requirement 0.20). The design tables do not have this "
            "table: `--unit design` gives its values for the design."
        ),
        formats={
            "height_min_m": ".2f",
            "height_max_m": ".2f",
            "height_gap_ratio": ".2f",
            "shift_min_m": ".2f",
            "shift_max_m": ".2f",
            "shift_gap_ratio": ".2f",
        },
    )
    for d in cfg.view_distances:
        h0, h1, hg = _limit(unit, d, step, 0.0, 0.30, height=True)
        s0, s1, sg = _limit(unit, d, step, -0.30, 0.30, height=False)
        tl.add(
            distance_m=d,
            height_min_m=h0,
            height_max_m=h1,
            height_gap_ratio=hg,
            shift_min_m=s0,
            shift_max_m=s1,
            shift_gap_ratio=sg,
        )
    return [t, tv, tl], {"fx1": fx1}


# ----------------------------------------------------------------- stage: accuracy


def _passes(r: MCResult, margin: float = 1.0) -> tuple[bool, bool, bool]:
    return (
        r.speed_p95_pct < TARGET_SPEED_PCT * margin,
        r.vla_cal_p95_deg < TARGET_VLA_DEG * margin,
        r.hla_cal_p95_deg < TARGET_HLA_DEG * margin,
    )


def _worst(rs: list[MCResult]) -> tuple[float, float, float]:
    def worst(values) -> float:
        # No valid trial (NaN) counts as a fail.
        return max(math.inf if math.isnan(v) else v for v in values)

    return (
        worst(r.speed_p95_pct for r in rs),
        worst(r.vla_cal_p95_deg for r in rs),
        worst(r.hla_cal_p95_deg for r in rs),
    )


def _ratio(w: tuple[float, float, float]) -> float:
    return max(w[0] / TARGET_SPEED_PCT, w[1] / TARGET_VLA_DEG, w[2] / TARGET_HLA_DEG)


class _Sims:
    """The Monte Carlo of one unit and one pattern, each configuration one time. The seed of
    each configuration is that of ``simulate`` (the label of the unit, the distance, the
    pattern, the class, the centre error, the covered case): for the design unit, the seeds
    of the design tables."""

    def __init__(self, unit: Unit, plan: FlashPlan) -> None:
        self.unit, self.plan = unit, plan
        self.done: dict = {}

    def get(self, d: float, cls: ShotClass, sc: float, cov: bool, trials: int) -> MCResult:
        key = (round(d, 4), cls.name, sc, cov, trials)
        if key not in self.done:
            self.done[key] = simulate(
                self.unit.placement(d),
                self.plan,
                cls,
                sc,
                covered=cov,
                trials=trials,
                aim_sigma_deg=AIM_SIGMA_DEG,
                level_sigma_deg=LEVEL_SIGMA_DEG,
            )
        return self.done[key]

    def cases(self, d: float, sc: float, trials: int, classes) -> list[MCResult]:
        return [self.get(d, cls, sc, cov, trials) for cls in classes for cov in (False, True)]


_P95_FORMATS = {"speed_p95_pct": ".2f", "vla_p95_deg": ".2f", "hla_p95_deg": ".2f"}


def stage_accuracy(
    unit: Unit, cfg: UnitConfig, dep: dict, *, plan: FlashPlan
) -> tuple[list[Table], dict]:
    sims = _Sims(unit, plan)
    fastest = max(cfg.classes, key=lambda c: c.speed_mps)
    short = min(cfg.classes, key=lambda c: c.speed_mps)
    acc = Table(
        "accuracy",
        f"Monte Carlo of the two patterns ({unit.name}): each case",
        [
            "plan",
            "sigma_c_px",
            "distance_m",
            "shot_class",
            "covered",
            "trials",
            "valid",
            "mean_used",
            "frac_lost",
            "speed_p95_pct",
            "vla_p95_deg",
            "hla_mean_deg",
            "hla_p95_deg",
            "speed_pass",
            "vla_pass",
            "hla_pass",
        ],
        note=(
            f"{cfg.final_trials} trials each, with the calibration terms (aim and level "
            f"{AIM_SIGMA_DEG} degree). p95: the 95th percentile of the absolute error. Targets "
            "(Vision 4): speed 1 %, VLA 0.5 degree, HLA 0.5 degree for 95 of 100 shots. "
            "mean_used: the mean number of images in the fit. The centre error sigma_c is in "
            "the raw image (with the lens distortion); the triangulation uses the lens of "
            "each camera without an error of the camera calibration."
        ),
        markdown=False,
    )
    worst_t = Table(
        "accuracy_worst",
        f"Monte Carlo of the two patterns ({unit.name}): worst 95th percentile at each distance",
        [
            "plan",
            "sigma_c_px",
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
            "Worst of the two shot classes, with and without a covered first image (table "
            "accuracy). worst_ratio: the largest part of a target that the worst 95th "
            "percentile uses. margin_pct: 100 x (1 - worst_ratio). passes_margin: worst_ratio "
            f"less than {SELECT_MARGIN}. images_in_view: the images after the impact in the "
            f"common view for the worst shot of the class ({fastest.name} "
            f"{fastest.speed_mps:.0f} m/s, and {short.speed_mps:.0f} m/s). all_in_view_up_to: "
            "the largest ball speed (driver launch angles) at which all the images after the "
            "impact stay in the common view. As table pattern_worst of the design."
        ),
        formats=_P95_FORMATS
        | {
            "worst_ratio": ".2f",
            "margin_pct": ".0f",
            "min_mean_used": ".2f",
            "all_in_view_up_to_mps": ".1f",
        },
    )
    worst_ratio: dict[float, float] = {}
    for sc in cfg.sigmas:
        for d in cfg.distances:
            rs = []
            for cls in cfg.classes:
                for cov in (False, True):
                    r = sims.get(d, cls, sc, cov, cfg.final_trials)
                    rs.append(r)
                    ps = _passes(r)
                    acc.add(
                        plan=plan.label,
                        sigma_c_px=sc,
                        distance_m=d,
                        shot_class=cls.name,
                        covered=cov,
                        trials=r.trials,
                        valid=r.valid,
                        mean_used=r.mean_used,
                        frac_lost=r.frac_lost,
                        speed_p95_pct=r.speed_p95_pct,
                        vla_p95_deg=r.vla_cal_p95_deg,
                        hla_mean_deg=r.hla_mean_deg,
                        hla_p95_deg=r.hla_cal_p95_deg,
                        speed_pass=ps[0],
                        vla_pass=ps[1],
                        hla_pass=ps[2],
                    )
            w = _worst(rs)
            ratio = _ratio(w)
            if sc == DESIGN_SIGMA_C:
                worst_ratio[d] = ratio
            p = unit.placement(d)
            worst_t.add(
                plan=plan.label,
                sigma_c_px=sc,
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

    # The largest centre error at which all targets pass.
    ts = Table(
        "sigma_c_max",
        f"Largest centre error that passes all targets ({unit.name})",
        ["plan", "distances", "trials", "sigma_c_max_px"],
        note=(
            f"The largest value of the grid {cfg.sigma_search[0]} px to "
            f"{cfg.sigma_search[-1]} px at which all three targets pass for both shot classes, "
            "with and without a covered first image, with all the smaller values of the grid. "
            "distances `all`: at each distance of table accuracy (as sigma_c_max of table "
            "pattern_candidates of the design). distances `0.5 and 0.7`: at 0.5 m and 0.7 m "
            "only (as table required_sigma_c of the design). '<' the first value of the grid: "
            "no value passes."
        ),
    )
    sigma_max = {}
    for name, dists in (("all", cfg.distances), ("0.5 and 0.7", (0.5, 0.7))):
        best = None
        for sc in cfg.sigma_search:
            ok = all(
                all(_passes(r)) for d in dists for r in sims.cases(d, sc, cfg.trials, cfg.classes)
            )
            if not ok:
                break
            best = sc
        sigma_max[name] = best
        ts.add(
            plan=plan.label,
            distances=name,
            trials=cfg.trials,
            sigma_c_max_px=f"<{cfg.sigma_search[0]}" if best is None else f"{best:.2f}",
        )

    td = Table(
        "dmax",
        f"Largest session distance at which each first target passes ({unit.name})",
        ["plan", "sigma_c_px", "speed_dmax_m", "vla_dmax_m", "hla_dmax_m"],
        note=(
            f"The largest distance of the grid {cfg.dmax_distances[0]:.2f} m to "
            f"{cfg.dmax_distances[-1]:.2f} m at which the target passes, with all the smaller "
            f"distances of the grid, for both shot classes, with and without a covered first "
            f"image ({cfg.trials} trials). A value at the end of the grid means 'this value or "
            "more'. The range of the product is 0.5 m to 0.7 m: a larger value shows the "
            "margin only. '<0.50': fails at 0.5 m."
        ),
    )
    for sc in sorted({0.10, DESIGN_SIGMA_C, 0.50} & set(cfg.sigmas) | {DESIGN_SIGMA_C}):
        last: list[float | None] = [None, None, None]
        stopped = [False, False, False]
        for d in cfg.dmax_distances:
            ok = [True, True, True]
            for r in sims.cases(d, sc, cfg.trials, cfg.classes):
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
            plan=plan.label,
            sigma_c_px=sc,
            speed_dmax_m=vals[0],
            vla_dmax_m=vals[1],
            hla_dmax_m=vals[2],
        )
    return [worst_t, ts, td, acc], {"worst_ratio": worst_ratio, "sigma_c_max": sigma_max}


# ----------------------------------------------------------------- stage: rendered


def _strobe(unit: Unit, d: float, mode: str, e_per_us: float) -> Strobe:
    p = unit.placement(d)
    return Strobe(position_unit_m=strobe_position(p, mode), e_per_us_at_ref=e_per_us)


def _sd(v: np.ndarray) -> float:
    return float(v.std(ddof=1)) if v.size > 1 else math.nan


def _pooled(groups: list[tuple[int, np.ndarray]]) -> float:
    """The pooled standard deviation of x and y (one value) of groups ``(n, (std_x, std_y))``."""
    if not groups:
        return math.nan
    n = np.array([g[0] for g in groups], dtype=float)
    var = np.array([0.5 * (g[1][0] ** 2 + g[1][1] ** 2) for g in groups])
    return float(math.sqrt(np.sum((n - 1) * var) / np.sum(n - 1)))


def stage_rendered(
    unit: Unit, cfg: UnitConfig, dep: dict, *, plan: FlashPlan, mode: str
) -> tuple[list[Table], dict]:
    """Rendered moving ball images of one pattern with one strobe position, as
    ``run.step_pattern_rendered`` (the same seeds: the same shots and the same noise seeds for
    each unit and each strobe position)."""
    focus = optics.best_focus_m(0.5, 0.7)
    strobe0 = rendered.calibrate_strobe(unit.placement(0.5), mode, plan)
    imgs = Table(
        "rendered_images",
        f"Rendered moving ball images ({unit.name}): the error of each centre",
        [
            "plan",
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
        f"Rendered moving ball images ({unit.name}): bias and spread of the centre "
        "(reference estimator)",
        [
            "plan",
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
            "bias: the mean error (the estimated circle centre minus the true circle centre in "
            "the raw image; with lens distortion the true circle is the circle of the "
            "distorted outline). std: the standard deviation about the bias. psf: the lens "
            f"blur for one focus at {focus:.3f} m and F2.0 with the focal length of the unit. "
            "strobe `centre`: between the cameras, 0.05 m above the baseline (the strobe of "
            "the design tables). `enclosure`: 0.10 m below the centre of the baseline (the "
            "strobe board of the enclosure). `centre-wide`: `centre` with a flash width of "
            "12 us x (D / 0.5)^2. For each strobe position the brightest moving ball pixel is "
            f"{rendered.PEAK_TARGET_DN:.0f} DN at 0.5 m without noise; the energy is the same "
            "at all distances."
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
        f"Rendered shots ({unit.name}): shot values from the reference estimator (end to end)",
        [
            "plan",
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
            "Only the flashes after the launch are rendered. The centres of the reference "
            "estimator, the correction of the sphere image (vision-design 8.3 step 1; with "
            "lens distortion the inversion of the analysis, "
            "`flopshot.analysis.geometry.sphere_from_circles`), the triangulation and the fit "
            f"with the true lens of each camera. {cfg.render_shots} shots for each row. No "
            "calibration terms (the true aim and level, no error of the camera calibration)."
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
    cen = Table(
        "rendered_centres",
        f"Rendered moving ball images ({unit.name}): centre error of the reference estimator "
        "at each distance",
        [
            "plan",
            "strobe",
            "distance_m",
            "images",
            "spread_px",
            "bias_x_a_px",
            "bias_x_b_px",
            "bias_y_a_px",
            "bias_y_b_px",
            "bias_r_px",
        ],
        note=(
            "spread: the pooled standard deviation of the x and y errors about the mean of each "
            "camera and shot class. bias_x, bias_y: the mean error of each camera (both "
            "classes). bias_r: the mean radius error. As table pattern_rendered_centres of the "
            "design."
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
            )
        },
    )
    cells = [(mode, d) for d in cfg.render_distances]
    if mode == "centre" and not cfg.quick:
        cells.append(("centre-wide", cfg.render_distances[-1]))
    all_groups: list[tuple[int, np.ndarray]] = []
    spreads: dict[float, float] = {}
    for label, d in cells:
        p = unit.placement(d)
        plan_r = plan
        if label == "centre-wide":
            plan_r = FlashPlan(
                plan.before, plan.after, plan.period_us, round(plan.width_us * (d / 0.5) ** 2)
            )
        strobe = _strobe(unit, d, mode, strobe0.e_per_us_at_ref)
        psf = unit_psf_px(unit, d, focus)
        groups: list[tuple[int, np.ndarray]] = []
        allx: dict[str, list[float]] = {"a": [], "b": []}
        ally: dict[str, list[float]] = {"a": [], "b": []}
        radii: list[float] = []
        for cls in cfg.classes:
            ie, se = rendered.moving_ball(
                p,
                cls,
                plan_r,
                shots=cfg.render_shots,
                seed=config_seed("pattern-rendered", plan.label, d, cls.name),
                strobe=strobe,
                psf_sigma_px=psf,
            )
            for x in ie:
                imgs.add(
                    plan=plan.label,
                    strobe=label,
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
            for cam in CAMERAS:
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
                    plan=plan.label,
                    strobe=label,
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
                if len(a) > 1:
                    groups.append((len(a), std[:2]))
                allx[cam] += [float(v) for v in a[:, 0]]
                ally[cam] += [float(v) for v in a[:, 1]]
            radii += [x.dr_px for x in ie]
            if se:
                s = np.array([(x.speed_pct, x.vla_deg, x.hla_deg, x.n_used) for x in se])
                e2e.add(
                    plan=plan.label,
                    strobe=label,
                    distance_m=d,
                    shot_class=cls.name,
                    shots=len(s),
                    mean_used=float(s[:, 3].mean()),
                    speed_mean_pct=float(s[:, 0].mean()),
                    speed_std_pct=_sd(s[:, 0]),
                    speed_p95_pct=float(np.percentile(np.abs(s[:, 0]), 95)),
                    vla_mean_deg=float(s[:, 1].mean()),
                    vla_std_deg=_sd(s[:, 1]),
                    vla_p95_deg=float(np.percentile(np.abs(s[:, 1]), 95)),
                    hla_mean_deg=float(s[:, 2].mean()),
                    hla_std_deg=_sd(s[:, 2]),
                    hla_p95_deg=float(np.percentile(np.abs(s[:, 2]), 95)),
                )

        def mean(v: list[float]) -> float:
            return float(np.mean(v)) if v else math.nan

        cen.add(
            plan=plan.label,
            strobe=label,
            distance_m=d,
            images=len(allx["a"]) + len(allx["b"]),
            spread_px=_pooled(groups),
            bias_x_a_px=mean(allx["a"]),
            bias_x_b_px=mean(allx["b"]),
            bias_y_a_px=mean(ally["a"]),
            bias_y_b_px=mean(ally["b"]),
            bias_r_px=mean(radii),
        )
        if label == mode:
            all_groups += groups
            spreads[d] = _pooled(groups)
    return [cen, summ, e2e, imgs], {
        "spread_px": _pooled(all_groups),
        "spread_by_distance": spreads,
        "e_per_us_at_ref": strobe0.e_per_us_at_ref,
    }


# ----------------------------------------------------------------- stage: rendered fixture


def stage_fixture_rendered(
    unit: Unit, cfg: UnitConfig, dep: dict, *, mode: str
) -> tuple[list[Table], dict]:
    """The rendered calibration fixture, as the last part of ``run.step_fixture`` (the same
    seeds). The flash width is the same for the two patterns, thus this stage does not depend
    on the pattern."""
    plan = cfg.plans[0]
    focus = optics.best_focus_m(0.5, 0.7)
    strobe0 = rendered.calibrate_strobe(unit.placement(0.5), mode, plan)
    tr = Table(
        "fixture_rendered",
        f"Rendered fixture balls ({unit.name}): centre error (reference estimator)",
        [
            "strobe",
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
        "minus the true circle centre, x only). fx1: requirement FX-1 of this unit at this "
        "distance (table fixture_fx1; the design table gives the value at 0.7 m in each row). "
        "aim_err, level_err: the largest error of the aim and of the level, and scale_err the "
        "mean scale error, that these centre errors give through the linear fit of the "
        "fixture solver (limits of the specification 14.3: 0.1 degree and 0.3 %).",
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
    names = list(fx.design_balls())
    for d in cfg.render_distances:
        p0 = unit.placement(d)
        fx1 = fx.fixture_accuracy(p0.rig, p0.geometry).fx1_px()
        psf = unit_psf_px(unit, d, focus)
        for frames in cfg.fixture_frames:
            errs = []
            fits = []
            for k, off in enumerate(cfg.fixture_offsets):
                p = unit.placement(d, shift_m=off)
                st = Strobe(
                    position_unit_m=strobe_position(p, mode),
                    e_per_us_at_ref=strobe0.e_per_us_at_ref,
                )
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
                if all((c, n) in got for n in names for c in CAMERAS):
                    delta = np.array([v for n in names for c in CAMERAS for v in got[(c, n)]])
                    fits.append(fx.fit_error(p.rig, p.geometry, delta))
            if not errs:
                continue
            a = np.array([(e.dx_corr_px, e.dy_corr_px, e.dr_px, e.dx_px, e.peak_dn) for e in errs])
            tr.add(
                strobe=mode,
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
                fx1_px=fx1,
                aim_err_deg=max((f.aim_deg for f in fits), default=math.nan),
                level_err_deg=max((f.level_deg for f in fits), default=math.nan),
                scale_err_pct=100 * float(np.mean([f.scale for f in fits])) if fits else math.nan,
            )
    return [tr], {}


# ----------------------------------------------------------------- stage: ball at rest


def stage_rest(
    unit: Unit, cfg: UnitConfig, dep: dict, *, plan: FlashPlan
) -> tuple[list[Table], dict]:
    """The ball at rest with the tee and the mat for one pattern, as ``run.step_rest`` (the
    same seeds). The comparison with 1 flash before the impact of the design is not made again:
    the two patterns of the owner have 2 flashes before the impact."""
    focus = optics.best_focus_m(0.5, 0.7)
    speed, vla = 60.0, 12.0
    v_hat = launch_velocity_target(speed, vla, 0.0) / speed
    seeds = max(1, cfg.render_shots // 4)
    tc = Table(
        "rest_centre",
        f"Ball at rest with the tee and the mat ({unit.name}): reference estimator",
        [
            "plan",
            "strobe",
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
            "the tee and the mat, the lens blur and the noise. found: the part of the frames "
            "in which the estimator gave a circle. saturated_fraction: the part of the pixels "
            "of the ball at rest at 255. region_ratio: the area of the region above the "
            "threshold that contains the ball / the area of the ball image. dx, dy, dr: the "
            "mean error of the circle (estimator minus the true circle) of the frames with a "
            "circle. tee_sector_excluded: no radial lines in 120 degrees around the down "
            "direction. As table rest_centre of the design."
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
        f"Ball at rest with the tee and the mat ({unit.name}): error of the position",
        [
            "plan",
            "strobe",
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
            "The corrected centres of the two cameras, triangulated, minus the true centre, in "
            "the fixture frame, the mean of the frames in which both cameras gave a circle. "
            f"launch_us_err_60: the error of the launch time that this position gives for a "
            f"ball of {speed:.0f} m/s. As table rest_position of the design."
        ),
        formats={
            "found": ".2f",
            "err_x_mm": ".2f",
            "err_y_mm": ".2f",
            "err_z_mm": ".2f",
            "launch_us_err_60": ".0f",
        },
    )
    shot = ShotSpec(ball_speed_mps=speed, vla_deg=vla, hla_deg=0.0, launch_us=1e6)
    for mode in cfg.rest_strobes:
        strobe0 = rendered.calibrate_strobe(unit.placement(0.5), mode, plan)
        for d in cfg.render_distances:
            p = unit.placement(d)
            strobe = _strobe(unit, d, mode, strobe0.e_per_us_at_ref)
            psf = unit_psf_px(unit, d, focus)
            renderer = Renderer(p.rig, RenderSettings())
            errs: list = []
            pos: dict[bool, list] = {False: [], True: []}
            for k in range(seeds):
                e, ps = pt.rest_errors(
                    p,
                    plan,
                    strobe,
                    shot=shot,
                    psf_sigma_px=psf,
                    noise_seed=config_seed("rest", plan.label, d, k),
                    renderer=renderer,
                )
                errs += e
                for ex, v in ps.items():
                    if v is not None:
                        pos[ex].append(v)
            for cam in CAMERAS:
                for ex in (False, True):
                    rs = [x for x in errs if x.camera == cam and x.exclude == ex]
                    ok = [x for x in rs if x.ok]
                    tc.add(
                        plan=plan.label,
                        strobe=mode,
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
                    plan=plan.label,
                    strobe=mode,
                    distance_m=d,
                    tee_sector_excluded=ex,
                    frames=seeds,
                    found=len(pos[ex]) / seeds,
                    err_x_mm=1e3 * float(m[0]),
                    err_y_mm=1e3 * float(m[1]),
                    err_z_mm=1e3 * float(m[2]),
                    launch_us_err_60=float(m @ v_hat) / speed * 1e6,
                )
    return [tc, tp], {}


# ----------------------------------------------------------------- stage: spread


def stage_spread(unit: Unit, cfg: UnitConfig, dep: dict) -> tuple[list[Table], dict]:
    """The Monte Carlo with the spread that the rendered images of each pattern and each strobe
    position gave (as the row of the measured spread of table ``recommended`` of the design)."""
    t = Table(
        "accuracy_spread",
        f"Monte Carlo with the spread of the rendered images ({unit.name})",
        [
            "plan",
            "strobe",
            "sigma_c_px",
            "distance_m",
            "speed_p95_pct",
            "vla_p95_deg",
            "hla_p95_deg",
            "worst_ratio",
            "passes",
        ],
        note=(
            "sigma_c: the pooled spread of the centre of the rendered moving ball images of "
            "this pattern and strobe position (all distances, the bias not included; rounded "
            f"to 0.001 px). {cfg.final_trials} trials, worst of the two shot classes, with and "
            "without a covered first image, with the calibration terms."
        ),
        formats=_P95_FORMATS | {"worst_ratio": ".2f"},
    )
    dists = sorted({0.5, 0.6, 0.7} & set(cfg.distances) | {0.5, 0.7})
    for plan in cfg.plans:
        sims = _Sims(unit, plan)
        for mode in cfg.render_strobes:
            spread = dep[f"rendered_{plan_tag(plan)}_{mode}"]["spread_px"]
            if not math.isfinite(spread):
                continue
            sc = round(spread, 3)
            for d in dists:
                w = _worst(sims.cases(d, sc, cfg.final_trials, cfg.classes))
                t.add(
                    plan=plan.label,
                    strobe=mode,
                    sigma_c_px=sc,
                    distance_m=d,
                    speed_p95_pct=w[0],
                    vla_p95_deg=w[1],
                    hla_p95_deg=w[2],
                    worst_ratio=_ratio(w),
                    passes=_ratio(w) < 1.0,
                )
    return [t], {}


# ----------------------------------------------------------------- the stages and the run


@dataclass(frozen=True, slots=True)
class Stage:
    name: str
    fn: Callable
    kwargs: tuple[tuple[str, object], ...] = ()
    needs: tuple[str, ...] = ()


def stages(cfg: UnitConfig) -> list[Stage]:
    """The stages in the sequence of the tables. Only ``spread`` needs other stages."""
    out = [Stage("views", stage_views), Stage("fixture", stage_fixture)]
    for plan in cfg.plans:
        out.append(Stage(f"accuracy_{plan_tag(plan)}", stage_accuracy, (("plan", plan),)))
    rendered_names = []
    for plan in cfg.plans:
        for mode in cfg.render_strobes:
            name = f"rendered_{plan_tag(plan)}_{mode}"
            rendered_names.append(name)
            out.append(Stage(name, stage_rendered, (("plan", plan), ("mode", mode))))
    for mode in cfg.render_strobes:
        out.append(Stage(f"fixture_rendered_{mode}", stage_fixture_rendered, (("mode", mode),)))
    for plan in cfg.plans:
        out.append(Stage(f"rest_{plan_tag(plan)}", stage_rest, (("plan", plan),)))
    out.append(Stage("spread", stage_spread, (), tuple(rendered_names)))
    return out


def stage_names(quick: bool = False) -> list[str]:
    return [s.name for s in stages(QUICK if quick else FULL)]


def _run_stage(
    unit_name: str, quick: bool, name: str, dep: dict
) -> tuple[list[Table], dict, float]:
    """One stage (a function of the module, so that a process of ``--jobs`` can run it)."""
    cfg = QUICK if quick else FULL
    st = next(s for s in stages(cfg) if s.name == name)
    t0 = time.time()
    tables, out = st.fn(get_unit(unit_name), cfg, dep, **dict(st.kwargs))
    return tables, out, time.time() - t0


#: The sequence of the tables in ``results.md``.
TABLE_ORDER = (
    "summary",
    "unit",
    "views",
    "lens_view",
    "ball_size",
    "optical_centre",
    "fixture_fx1",
    "fixture_view",
    "fixture_limits",
    "accuracy_worst",
    "sigma_c_max",
    "dmax",
    "accuracy_spread",
    "rendered_centres",
    "rendered_summary",
    "rendered_e2e",
    "fixture_rendered",
    "rest_centre",
    "rest_position",
    "accuracy",
    "rendered_images",
)

LIMIT_TEXT = (
    "The measured values are first values of a rough tool (`software/tools/bench`): one set of "
    "20 pairs of frames, no uncertainty for the lens values. The camera calibration of the app "
    "will replace them, and these tables must then be made again."
)


def header(unit: Unit, quick: bool, missing: list[str]) -> str:
    cmd = f"python -m flopshot.synth.study --unit {unit.name}"
    lines = [
        f"# Camera geometry study: the tables of one unit ({unit.name})",
        "",
        f"Made by `{cmd}` (issue #218). Do not edit: run the command again. The document "
        "`software/docs/camera-geometry-study.md` explains the tables.",
        "",
        f"Unit: {unit.source}.",
        "",
        "All numbers are calculations on a model and on synthetic images. They are not "
        "measurements of the accuracy of the unit. The Monte Carlo and the rendered images use "
        "the true lens of each camera: an error of the camera calibration is not in the "
        "numbers.",
    ]
    if unit.arrangement is None:
        lines += ["", LIMIT_TEXT]
    if quick:
        lines += ["", "**A quick subset (`--quick`, for the tests). These are not the results.**"]
    if missing:
        lines += [
            "",
            "**This run is not complete. Stages that are not in these tables: "
            + ", ".join(missing)
            + ".**",
        ]
    return "\n".join(lines) + "\n"


def _summary(unit: Unit, cfg: UnitConfig, outs: dict[str, dict]) -> Table:
    t = Table(
        "summary",
        f"Summary ({unit.name})",
        ["item", "value"],
        note="Each value comes from the table that the item names.",
    )
    v = outs.get("views")
    if v:
        ta, tb = v["turns_deg"]
        t.add(item="baseline mm (unit)", value=f"{1e3 * unit.baseline_m:.2f}")
        t.add(item="turn of camera A and camera B deg (unit)", value=f"{ta:.2f} and {tb:.2f}")
        for d in (0.5, 0.7):
            if d in v["views"]:
                lo, hi = v["views"][d]
                t.add(
                    item=f"common view at {d} m along the target line m (views, true outline)",
                    value=f"{lo:.3f} to {hi:.3f}",
                )
    f = outs.get("fixture")
    if f:
        for d, val in f["fx1"].items():
            t.add(item=f"requirement FX-1 at {d} m px (fixture_fx1)", value=f"{val:.3f}")
    for plan in cfg.plans:
        a = outs.get(f"accuracy_{plan_tag(plan)}")
        if a:
            wr = a["worst_ratio"]
            if wr:
                t.add(
                    item=f"{plan.label}: largest part of a target, sigma_c {DESIGN_SIGMA_C} px "
                    "(accuracy_worst)",
                    value=f"{max(wr.values()):.2f}",
                )
            for k, best in a["sigma_c_max"].items():
                t.add(
                    item=f"{plan.label}: largest sigma_c px, distances {k} (sigma_c_max)",
                    value="-" if best is None else f"{best:.2f}",
                )
        for mode in cfg.render_strobes:
            r = outs.get(f"rendered_{plan_tag(plan)}_{mode}")
            if r:
                t.add(
                    item=f"{plan.label}, strobe {mode}: spread of a moving ball centre px "
                    "(rendered_centres, all distances)",
                    value=f"{r['spread_px']:.3f}",
                )
                t.add(
                    item=f"{plan.label}, strobe {mode}: strobe energy for "
                    f"{rendered.PEAK_TARGET_DN:.0f} DN at 0.5 m (e_per_us_at_ref)",
                    value=f"{r['e_per_us_at_ref']:.1f}",
                )
    return t


def _assemble(
    unit: Unit, cfg: UnitConfig, done: dict[str, tuple[list[Table], dict]]
) -> list[Table]:
    """All the tables of the stages that are complete, in the sequence of ``TABLE_ORDER``.
    Tables with the same name (one for each pattern or strobe position) become one table."""
    merged: dict[str, Table] = {}
    for st in stages(cfg):
        if st.name not in done:
            continue
        for t in done[st.name][0]:
            if t.name in merged:
                merged[t.name].rows.extend(t.rows)
            else:
                merged[t.name] = Table(
                    t.name,
                    t.title,
                    list(t.columns),
                    t.note,
                    dict(t.formats),
                    list(t.rows),
                    t.markdown,
                )
    merged["summary"] = _summary(unit, cfg, {k: v[1] for k, v in done.items()})
    order = {n: i for i, n in enumerate(TABLE_ORDER)}
    return sorted(merged.values(), key=lambda t: order.get(t.name, len(order)))


def run_unit(
    out_dir: Path,
    unit_name: str = "measured",
    *,
    quick: bool = False,
    log: Callable[[str], None] | None = None,
    cache_dir: Path | None = None,
    jobs: int = 1,
    only: tuple[str, ...] | None = None,
) -> dict:
    """Run the stages for the unit and write the tables to ``out_dir`` after each stage.

    ``cache_dir``: keep each stage that is complete in this folder (pickle files of this module
    only). A run with the same folder takes the stages that are in it. Delete the folder after
    a change of the code, of the configuration or of the measured values. ``jobs``: the number
    of processes; the stages do not depend on their sequence, thus the files are the same for
    each number. ``only``: run only these stages (and write the tables of the stages that are
    complete); a stage that needs a stage that is not complete is not run."""
    log = log or (lambda s: None)
    cfg = QUICK if quick else FULL
    unit = get_unit(unit_name)
    all_stages = stages(cfg)
    names = [s.name for s in all_stages]
    if only:
        unknown = [n for n in only if n not in names]
        if unknown:
            raise ValueError(f"unknown stage {unknown[0]!r} (stages: {', '.join(names)})")
    out_dir = Path(out_dir)
    t0 = time.time()
    done: dict[str, tuple[list[Table], dict]] = {}

    def cache_path(name: str) -> Path | None:
        if cache_dir is None:
            return None
        return Path(cache_dir) / f"unit-{unit.name}-{'quick' if quick else 'full'}-{name}.pkl"

    def write() -> None:
        missing = [n for n in names if n not in done]
        write_all(_assemble(unit, cfg, done), out_dir, header(unit, quick, missing))

    def finish(name: str, tables: list[Table], out: dict, seconds: float) -> None:
        done[name] = (tables, out)
        path = cache_path(name)
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(f".{os.getpid()}.tmp")
            with tmp.open("wb") as fh:
                pickle.dump((tables, out), fh, protocol=pickle.HIGHEST_PROTOCOL)
            tmp.replace(path)
        write()
        log(f"{name}: {seconds:.0f} s (run: {time.time() - t0:.0f} s)")

    for name in names:
        path = cache_path(name)
        if path is not None and path.exists():
            with path.open("rb") as fh:
                done[name] = pickle.load(fh)
            log(f"{name}: from the cache")
    todo = [s for s in all_stages if s.name not in done and (not only or s.name in only)]
    first = [s for s in todo if not s.needs]
    if jobs > 1 and len(first) > 1:
        # "spawn": the same on each platform, and no fork of a process with threads.
        ctx = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max_workers=jobs, mp_context=ctx) as pool:
            futures = {pool.submit(_run_stage, unit.name, quick, s.name, {}): s for s in first}
            for fut in as_completed(futures):
                finish(futures[fut].name, *fut.result())
    else:
        for s in first:
            finish(s.name, *_run_stage(unit.name, quick, s.name, {}))
    for s in todo:
        if not s.needs:
            continue
        if any(n not in done for n in s.needs):
            log(f"{s.name}: not run (it needs stages that are not complete)")
            continue
        finish(s.name, *_run_stage(unit.name, quick, s.name, {n: done[n][1] for n in s.needs}))
    write()
    missing = [n for n in names if n not in done]
    log(
        f"done in {time.time() - t0:.0f} s"
        + (f"; not complete: {', '.join(missing)}" if missing else "")
    )
    return {"unit": unit, "tables": _assemble(unit, cfg, done), "missing": missing}
