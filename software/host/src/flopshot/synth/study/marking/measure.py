"""The runner of the marking pattern study (issue #102): shots, images, orientations, spin and
the CSV files.

The command (see ``__main__``)::

    uv run python -m flopshot.synth.study.marking --patterns a1,lines-3 [--out <folder>]
        [--size ci|full] [--seed N] [--mark-albedo 0.08,0.3] [--dt-us 1750,4400]
        [--circle-sigma-px [S]] [--placement-sigma-deg D] [--defect missing|false]
        [--band-offset-mm H] [--distances 0.5,0.7] [--clubs DR,SW]
        [--spin-rpm LOW,HIGH] [--workers 4]

Shots. ``--size`` gives the number of shots (``SIZES``). Shot ``i`` uses the club
``CLUB_CYCLE[i mod n]``: the driver and the sand wedge come first, then one club of each other
group, the lob wedge, and so on. Ball speed, VLA and spin rate are uniform in the ranges of
``CLUB_DATA``; HLA and spin axis uniform in ``HLA_RANGE_DEG`` and ``SPIN_AXIS_RANGE_DEG``;
``R0_unit_ball`` uniform on SO(3); the image time of the first flash after the launch uniform
from 100 us to 1650 us. The shots, ``R0`` and the noise depend only on ``--seed`` and the shot
number: each pattern, distance, camera and option sees the same shots.

Shot options (default: none, the shots above):

- ``--clubs``: the clubs of the shots, in turn (shot ``i`` uses club ``i mod n`` of the list),
  in the place of ``CLUB_CYCLE``.
- ``--spin-rpm LOW,HIGH``: the spin rate is uniform from LOW to HIGH, in the place of the range
  of the club. The range must be inside the spin range of each club of the shots in
  ``CLUB_DATA``. Ball speed, VLA, HLA and spin axis stay from the ranges of the club, with the
  same random draws: thus a shot with this option is the same shot with another spin rate.

Images. For each shot, distance and camera: the 6 flashes after the launch of the profile
``measured`` (8 flashes, 2 before the impact), ``dt`` apart. A ball image is used if it is
fully in the image (``render.in_view``).

Orientation. ``orient.orient`` with the NOMINAL pattern and the circle of the image: the true
circle, or with ``--circle-sigma-px`` a circle with a Gaussian error of the centre (each axis)
and of the radius (the value of the design of the detector is 0.25 px, the default of the
option without a value). ``orient_err_deg`` is the angle of the rotation from the true to the
measured ``R_unit_ball``. ``true_score`` (an extra column) is the score at the true
orientation: if it is more than ``score`` + 0.002 (``search_miss``), the search of the script
missed the best orientation (a fault of the script, not of the pattern); if not, a gross error
is a property of the image and the pattern (a symmetry or a false match). With a placement
error the best orientation of the true basin is not at the true orientation and scores higher
than ``true_score``: then ``search_miss`` is a lower bound (a miss can stay hidden).

Spin (vision-design.md section 8.7.1 steps 3 to 5, section 8.7 for the definitions). For each
pair of consecutive flashes ``k, k+1`` with an image in the camera: ``q = R_{k+1} R_k^T`` (unit
frame) gives the rotation vector ``phi n`` with ``phi`` from 0 to 180 degrees (the smallest
rotation). The rotation vectors of the pairs are added (an angle along the flashes, unwrapped)
and the spin vector is the least-squares slope of this angle against the image time: with 2
images it is ``phi n / dt``; with more images it is a weighted mean of the pair values. Then
``omega_target = geometry.dir_to_fixture(omega_unit)`` and ``spin_rate_rpm`` and
``spin_axis_deg`` with ``flight.shot_data`` and the TRUE launch velocity (the direction of the
ball comes from the fit of the positions, which is much more accurate than the spin). The
columns ``..._2`` use only the first 2 images of the camera.

Turns. The smallest rotation is wrong when the true rotation between two flashes is more than
180 degrees (``turns_wrong``: true for the shot when ``|omega| dt`` is more than 180 degrees;
it is a property of the shot and ``dt``). The columns ``..._prior_...`` select the rotation of
each pair with the prior that a golf shot has back spin: of ``phi n`` and ``(phi - 360) n``
(the same orientation change, the other way around), the one with a positive component along
the back spin direction ``b = u x Z`` (vision-frames.md section 8.3; ``u`` the true ball
direction). This gives the true rotation up to 360 degrees; ``turns_wrong_prior`` is true when
the true rotation is 360 degrees or more.

Sensitivity options (the rendered ball is changed, the measurement always uses the nominal
pattern):

- ``--mark-albedo``: a list. The ball albedo is 0.90.
- ``--placement-sigma-deg``: each dot centre (kind ``dotset``) or each band normal (kind
  ``bands``) is turned by a random angle: a 2D Gaussian in the tangent plane with this
  standard deviation in each direction (a different draw for each shot). Not for the kinds
  ``dots``, ``line``, ``logo``.
- ``--defect missing``: one random dot of the rendered ball is missing; ``--defect false``: one
  false dot (the median radius, a random direction) is added (kind ``dotset`` only).
- ``--band-offset-mm``: each band of the rendered ball is a small circle, not a great circle:
  its plane is at a Gaussian distance (this standard deviation) from the centre of the ball
  (the pen was not in the plane through the centre). Kind ``bands`` only.
- ``--dt-us``: a list of times between the flashes (1750 us is the profile; 3500, 4400 and
  8500 us are the longer intervals of issue #98 / pull request #290).
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import math
import os
import sys
import time
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import numpy as np

from flopshot.storage.fields import FLASH_KEY
from flopshot.synth.cli import HLA_RANGE_DEG, SPIN_AXIS_RANGE_DEG
from flopshot.synth.flight import ShotSpec, shot_data
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects.marked import (
    BallPattern,
    BandSet,
    DotSet,
    candidate_names,
    candidate_pattern,
)
from flopshot.synth.sets.clubs import CLUB_DATA
from flopshot.synth.study.marking import orient as om
from flopshot.synth.study.marking import render as rd

#: The clubs of the shots, in turn: driver and sand wedge first (low and high spin), then the
#: other groups (wood, hybrid, irons, wedges).
CLUB_CYCLE = ("DR", "SW", "3W", "4H", "5i", "7i", "9i", "PW", "LW", "5W", "6i", "GW")
#: The number of shots of each size.
SIZES = {"test": 1, "ci": 3, "full": 24}
DISTANCES_M = (0.5, 0.7)
CAMERAS = ("a", "b")
GROSS_DEG = 20.0
TARGET_RATE_PCT = 10.0
TARGET_AXIS_DEG = 3.0
SEARCH_MISS = 0.002
#: The second orientation is "close" when its score is less than this below the best.
SECOND_CLOSE = 0.01
BALL_ALBEDO = 0.90

ORIENTATION_COLUMNS = (
    "pattern",
    "mark_albedo",
    "distance_m",
    "camera",
    "ball_diameter_px",
    "club",
    "speed_mps",
    "spin_rpm",
    "spin_axis_deg",
    "dt_us",
    "shot",
    FLASH_KEY,
    "orient_err_deg",
    "score",
    "second_score",
    "second_angle_deg",
    # Extra columns.
    "true_score",
    "search_miss",
    "n_pixels",
    "circle_sigma_px",
    "placement_sigma_deg",
    "defect",
    "band_offset_mm",
)
SPIN_COLUMNS = (
    "pattern",
    "mark_albedo",
    "distance_m",
    "camera",
    "club",
    "speed_mps",
    "spin_rpm",
    "spin_axis_deg",
    "dt_us",
    "shot",
    "n_images",
    "spin_rate_meas_rpm",
    "spin_rate_err_pct",
    "spin_axis_meas_deg",
    "spin_axis_err_deg",
    "turns_wrong",
    # Extra columns.
    "spin_rate_err_pct_2",
    "spin_axis_err_deg_2",
    "spin_rate_prior_meas_rpm",
    "spin_rate_prior_err_pct",
    "spin_axis_prior_meas_deg",
    "spin_axis_prior_err_deg",
    "spin_rate_prior_err_pct_2",
    "spin_axis_prior_err_deg_2",
    "turns_wrong_prior",
    "n_gross",
    "circle_sigma_px",
    "placement_sigma_deg",
    "defect",
    "band_offset_mm",
)
GROUP_COLUMNS = (
    "pattern",
    "distance_m",
    "camera",
    "mark_albedo",
    "dt_us",
    "circle_sigma_px",
    "placement_sigma_deg",
    "defect",
    "band_offset_mm",
)
SUMMARY_COLUMNS = (
    *GROUP_COLUMNS,
    "n_images",
    "orient_err_median_deg",
    "orient_err_p95_deg",
    "orient_err_max_deg",
    "gross_share",
    "second_close_share",
    "second_score_gap_median",
    "search_miss_share",
    "n_shots",
    "n_shots_2",
    "spin_rate_err_p95_pct_2",
    "spin_axis_err_p95_deg_2",
    "spin_rate_err_p95_pct",
    "spin_axis_err_p95_deg",
    "in_target_share_2",
    "in_target_share",
    "turns_wrong_share",
    "in_target_prior_share",
)


# ----------------------------------------------------------------- shots


@dataclass(frozen=True, slots=True)
class Shot:
    index: int
    club: str
    spec: ShotSpec
    r0: np.ndarray
    first_after_us: float
    noise_seed: int


def make_shot(
    seed: int,
    index: int,
    clubs: Sequence[str] = CLUB_CYCLE,
    spin_rpm: tuple[float, float] | None = None,
) -> Shot:
    """Shot ``index`` of the seed (the same for each pattern, distance and option).
    ``clubs``: the clubs in turn; ``spin_rpm``: a spin range in the place of the range of the
    club (see the module text, "Shot options")."""
    rng = np.random.default_rng([int(seed), int(index)])
    club = clubs[index % len(clubs)]
    cr = CLUB_DATA[club]
    spin_range = cr.spin_rate_rpm if spin_rpm is None else spin_rpm
    spec = ShotSpec(
        ball_speed_mps=float(rng.uniform(*cr.ball_speed_mps)),
        vla_deg=float(rng.uniform(*cr.vla_deg)),
        hla_deg=float(rng.uniform(*HLA_RANGE_DEG)),
        launch_us=rd.LAUNCH_US,
        spin_rate_rpm=float(rng.uniform(*spin_range)),
        spin_axis_deg=float(rng.uniform(*SPIN_AXIS_RANGE_DEG)),
    )
    r0 = om.random_rotation(rng)
    first = float(rng.uniform(100.0, rd.PROFILE.period_us - 100.0))
    return Shot(index, club, spec, r0, first, int(rng.integers(0, 2**31 - 1)))


# ----------------------------------------------------------------- the rendered pattern


def _tangent_turn(d: np.ndarray, sigma_rad: float, rng: np.random.Generator) -> np.ndarray:
    """Turn each unit vector of ``d`` (N, 3) by a 2D Gaussian in its tangent plane."""
    out = np.empty_like(d)
    for i, v in enumerate(d):
        helper = np.array([1.0, 0.0, 0.0]) if abs(v[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        e1 = np.cross(v, helper)
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(v, e1)
        a, b = rng.normal(0.0, sigma_rad, size=2)
        ang = math.hypot(a, b)
        if ang < 1e-15:
            out[i] = v
            continue
        t = (a * e1 + b * e2) / ang
        out[i] = math.cos(ang) * v + math.sin(ang) * t
    return out


@dataclass(frozen=True, slots=True)
class OffsetBands:
    """A rendered ball whose bands are small circles: band ``i`` is at the directions with
    ``|n . normal_i - offset_i| <= sin(half_width_i / R)`` (``offset_i = h_i / R``). The same
    members that ``MarkedBall`` uses from a ``BallPattern``."""

    bandset: BandSet
    offsets: tuple[float, ...]
    mark_albedo: float = 0.08
    R0_unit_ball: tuple[tuple[float, float, float], ...] | None = None
    kind: str = "bands"

    def r0(self) -> np.ndarray:
        if self.R0_unit_ball is None:
            return np.eye(3)
        return np.asarray(self.R0_unit_ball, dtype=np.float64).reshape(3, 3)

    def marked(self, n_ball: np.ndarray, radius_m: float) -> np.ndarray:
        sin_max = np.sin(self.bandset.half_widths() / radius_m)
        off = np.asarray(self.offsets, dtype=np.float64) / radius_m
        return np.any(np.abs(n_ball @ self.bandset.normals().T - off) <= sin_max, axis=1)

    def json(self) -> dict[str, Any]:
        return {"kind": "bands-offset", "offsets_m": list(self.offsets)}


@dataclass(frozen=True, slots=True)
class Variant:
    """The options of one run: the pattern, the ink and the sensitivity values."""

    pattern: str
    mark_albedo: float
    dt_us: int
    circle_sigma_px: float = 0.0
    placement_sigma_deg: float = 0.0
    defect: str = "none"
    band_offset_mm: float = 0.0

    def nominal(self) -> BallPattern:
        return candidate_pattern(self.pattern, mark_albedo=self.mark_albedo)

    def rendered(self, shot: Shot) -> BallPattern:
        """The pattern of the rendered ball for this shot (the nominal pattern, or a moved
        copy; the draw depends on the seed of the shot only)."""
        pat = self.nominal()
        changed = self.placement_sigma_deg > 0 or self.defect != "none" or self.band_offset_mm > 0
        if not changed:
            return pat
        rng = np.random.default_rng([shot.noise_seed, 102])
        sig = math.radians(self.placement_sigma_deg)
        if pat.dotset is not None:
            if self.band_offset_mm > 0:
                raise ValueError("--band-offset-mm is only for the kind bands")
            ds = pat.dotset
            d = ds.directions()
            r = ds.radii()
            if sig > 0:
                d = _tangent_turn(d, sig, rng)
            if self.defect == "missing":
                keep = np.delete(np.arange(d.shape[0]), int(rng.integers(0, d.shape[0])))
                d, r = d[keep], r[keep]
            elif self.defect == "false":
                v = rng.normal(size=3)
                d = np.vstack([d, v / np.linalg.norm(v)])
                r = np.append(r, float(np.median(ds.radii())))
            moved = DotSet(ds.name + "-moved", tuple(map(tuple, d)), tuple(r))
            return dataclasses.replace(pat, dotset=moved)
        if pat.bandset is not None:
            if self.defect != "none":
                raise ValueError("--defect is only for the kind dotset")
            bs = pat.bandset
            if sig > 0:
                bs = bs.with_normals(_tangent_turn(bs.normals(), sig, rng), bs.name + "-moved")
            if self.band_offset_mm > 0:
                h = rng.normal(0.0, self.band_offset_mm / 1000.0, size=len(bs.half_widths_m))
                ob = OffsetBands(bs, tuple(float(x) for x in h), pat.mark_albedo)
                return cast(BallPattern, ob)
            return dataclasses.replace(pat, bandset=bs)
        raise ValueError(
            f"the sensitivity options need a dotset or a bands pattern ({self.pattern})"
        )


def _with_r0(pat: BallPattern, r0: np.ndarray) -> BallPattern:
    if isinstance(pat, OffsetBands):
        rows = tuple(tuple(float(v) for v in row) for row in r0)
        return cast(BallPattern, dataclasses.replace(pat, R0_unit_ball=rows))
    return rd.with_r0(pat, r0)


# ----------------------------------------------------------------- spin


@dataclass(frozen=True, slots=True)
class Spin:
    rate_rpm: float
    axis_deg: float
    prior_rate_rpm: float
    prior_axis_deg: float


def _slope(angles: np.ndarray, times_s: np.ndarray) -> np.ndarray:
    t = times_s - times_s.mean()
    a = angles - angles.mean(axis=0)
    return (t @ a) / float(t @ t)


def back_spin_unit(shot: ShotSpec, geometry: SessionGeometry) -> np.ndarray:
    """The back spin direction ``b = u x Z`` (vision-frames.md 8.3) in the unit frame."""
    v = shot.v_target_mps()
    b = np.cross(v / np.linalg.norm(v), np.array([0.0, 0.0, 1.0]))
    return geometry.dir_to_unit(b / np.linalg.norm(b))


def spin_from_orientations(
    rs: Sequence[np.ndarray], times_s: np.ndarray, shot: ShotSpec, geometry: SessionGeometry
) -> Spin:
    """The spin from the orientations of consecutive flashes (see the module text)."""
    b_unit = back_spin_unit(shot, geometry)
    small = [np.zeros(3)]
    prior = [np.zeros(3)]
    for r1, r2 in zip(rs[:-1], rs[1:], strict=True):
        rv = om.matrix_to_rotvec(r2 @ np.asarray(r1).T)
        phi = float(np.linalg.norm(rv))
        small.append(small[-1] + rv)
        alt = rv - 2.0 * math.pi * rv / phi if phi > 1e-12 else rv
        prior.append(prior[-1] + (rv if rv @ b_unit >= alt @ b_unit else alt))
    t = np.asarray(times_s, dtype=np.float64)
    out = []
    for angles in (np.array(small), np.array(prior)):
        w_unit = _slope(angles, t)
        sd = shot_data(shot.v_target_mps(), geometry.dir_to_fixture(w_unit))
        axis = (
            float("nan")
            if sd.spin_axis_deg is None or sd.spin_rate_rpm < 100.0
            else sd.spin_axis_deg
        )
        out.append((sd.spin_rate_rpm, axis))
    return Spin(out[0][0], out[0][1], out[1][0], out[1][1])


def _axis_err(meas: float, true: float) -> float:
    if not math.isfinite(meas):
        return float("nan")
    return (meas - true + 180.0) % 360.0 - 180.0


# ----------------------------------------------------------------- one task


@dataclass(frozen=True, slots=True)
class Task:
    variant: Variant
    distance_m: float
    shot_index: int
    seed: int
    clubs: tuple[str, ...] = CLUB_CYCLE
    spin_rpm: tuple[float, float] | None = None


def run_task(task: Task) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The orientation rows and the spin rows of one shot at one distance (both cameras)."""
    v = task.variant
    shot = make_shot(task.seed, task.shot_index, task.clubs, task.spin_rpm)
    su = rd.setup(task.distance_m)
    nominal = v.nominal()
    rendered_pat = v.rendered(shot)
    rng = np.random.default_rng([shot.noise_seed, 7, int(round(task.distance_m * 1000))])
    true = shot_data(shot.spec.v_target_mps(), shot.spec.omega_target_radps())
    common = {
        "pattern": v.pattern,
        "mark_albedo": v.mark_albedo,
        "distance_m": task.distance_m,
        "club": shot.club,
        "speed_mps": round(shot.spec.ball_speed_mps, 3),
        "spin_rpm": round(true.spin_rate_rpm, 2),
        "spin_axis_deg": round(float(true.spin_axis_deg or 0.0), 3),
        "dt_us": v.dt_us,
        "shot": shot.index,
    }
    extra = {
        "circle_sigma_px": v.circle_sigma_px,
        "placement_sigma_deg": v.placement_sigma_deg,
        "defect": v.defect,
        "band_offset_mm": v.band_offset_mm,
    }
    o_rows: list[dict[str, Any]] = []
    s_rows: list[dict[str, Any]] = []
    for cam in CAMERAS:
        ball = rd.make_marked_ball(shot.spec, su.geometry, _with_r0(rendered_pat, shot.r0))
        fp = rd.flash_pattern(shot.first_after_us, rd.PROFILE.after, v.dt_us)
        meas: list[tuple[int, float, np.ndarray, bool]] = []
        seed = shot.noise_seed + (0 if cam == "a" else 1) + int(round(task.distance_m * 1000))
        for k, f in enumerate(fp.flashes()):
            b = rd.render_flash(su, ball, cam, f, noise_seed=seed + 7919 * k)
            if b is None:
                continue
            c = (b.circle.x_px, b.circle.y_px, b.circle.r_px)
            if v.circle_sigma_px > 0:
                e = rng.normal(0.0, v.circle_sigma_px, size=3)
                c = (c[0] + e[0], c[1] + e[1], c[2] + e[2])
            strobe = su.strobe.position_unit_m
            res = om.orient(b.image, b.x0, b.y0, c, su.rig, cam, strobe, nominal)
            ts = om.score_at(b.image, b.x0, b.y0, c, su.rig, cam, strobe, nominal, b.R_unit_ball)
            err = om.angle_deg(res.R_unit_ball, b.R_unit_ball)
            meas.append((k, b.t_us, res.R_unit_ball, err > GROSS_DEG))
            o_rows.append(
                {
                    **common,
                    "camera": cam,
                    "ball_diameter_px": round(2.0 * b.circle.r_px, 2),
                    FLASH_KEY: k,
                    "orient_err_deg": round(err, 4),
                    "score": round(res.score, 5),
                    "second_score": round(res.second_score, 5),
                    "second_angle_deg": round(res.second_angle_deg, 2),
                    "true_score": round(ts, 5),
                    "search_miss": ts > res.score + SEARCH_MISS,
                    "n_pixels": res.n_pixels,
                    **extra,
                }
            )
        s_rows.append(_spin_row(meas, shot, su.geometry, true, {**common, "camera": cam}, extra))
    return o_rows, s_rows


def _spin_row(
    meas: list[tuple[int, float, np.ndarray, bool]],
    shot: Shot,
    geometry: SessionGeometry,
    true: Any,
    common: dict[str, Any],
    extra: dict[str, Any],
) -> dict[str, Any]:
    # The first run of consecutive flashes.
    run = meas[:1]
    for m in meas[1:]:
        if m[0] != run[-1][0] + 1:
            break
        run.append(m)
    nan = float("nan")
    row: dict[str, Any] = {**common, "n_images": len(run)}
    w = float(np.linalg.norm(shot.spec.omega_target_radps()))
    turn = math.degrees(w * common["dt_us"] * 1e-6)
    vals: dict[str, float] = {}
    for suffix, part in (("", run), ("_2", run[:2])):
        if len(part) < 2:
            sp = Spin(nan, nan, nan, nan)
        else:
            times = np.array([(m[1] - part[0][1]) * 1e-6 for m in part])
            sp = spin_from_orientations([m[2] for m in part], times, shot.spec, geometry)
        vals["rate" + suffix] = sp.rate_rpm
        vals["rate_err" + suffix] = 100.0 * (sp.rate_rpm - true.spin_rate_rpm) / true.spin_rate_rpm
        vals["axis" + suffix] = sp.axis_deg
        vals["axis_err" + suffix] = _axis_err(sp.axis_deg, float(true.spin_axis_deg))
        vals["prate" + suffix] = sp.prior_rate_rpm
        vals["prate_err" + suffix] = (
            100.0 * (sp.prior_rate_rpm - true.spin_rate_rpm) / true.spin_rate_rpm
        )
        vals["paxis" + suffix] = sp.prior_axis_deg
        vals["paxis_err" + suffix] = _axis_err(sp.prior_axis_deg, float(true.spin_axis_deg))

    def r(x: float, n: int = 4) -> float:
        return round(x, n) if math.isfinite(x) else nan

    row.update(
        {
            "spin_rate_meas_rpm": r(vals["rate"], 2),
            "spin_rate_err_pct": r(vals["rate_err"]),
            "spin_axis_meas_deg": r(vals["axis"]),
            "spin_axis_err_deg": r(vals["axis_err"]),
            "turns_wrong": turn > 180.0,
            "spin_rate_err_pct_2": r(vals["rate_err_2"]),
            "spin_axis_err_deg_2": r(vals["axis_err_2"]),
            "spin_rate_prior_meas_rpm": r(vals["prate"], 2),
            "spin_rate_prior_err_pct": r(vals["prate_err"]),
            "spin_axis_prior_meas_deg": r(vals["paxis"]),
            "spin_axis_prior_err_deg": r(vals["paxis_err"]),
            "spin_rate_prior_err_pct_2": r(vals["prate_err_2"]),
            "spin_axis_prior_err_deg_2": r(vals["paxis_err_2"]),
            "turns_wrong_prior": turn >= 360.0,
            "n_gross": sum(1 for m in run if m[3]),
            **extra,
        }
    )
    return row


# ----------------------------------------------------------------- summary


def _p95(x: np.ndarray) -> float:
    x = x[np.isfinite(x)]
    return float(np.percentile(x, 95)) if x.size else float("nan")


def _in_target(rate: np.ndarray, axis: np.ndarray) -> np.ndarray:
    ok = np.isfinite(rate) & np.isfinite(axis)
    return (
        ok
        & (np.abs(np.nan_to_num(rate)) <= TARGET_RATE_PCT)
        & (np.abs(np.nan_to_num(axis)) <= TARGET_AXIS_DEG)
    )


def summarise(o_rows: list[dict[str, Any]], s_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row for each group (``GROUP_COLUMNS``). The spin values use the shots with 2 images
    or more; the shares of the targets use all shots of the group (a shot without 2 images is
    not in the target)."""

    def key(r: dict[str, Any]) -> tuple:
        return tuple(r[c] for c in GROUP_COLUMNS)

    groups: dict[tuple, tuple[list, list]] = {}
    for r in o_rows:
        groups.setdefault(key(r), ([], []))[0].append(r)
    for r in s_rows:
        groups.setdefault(key(r), ([], []))[1].append(r)
    out = []
    for k in sorted(groups, key=lambda t: tuple(str(x) for x in t)):
        orows, srows = groups[k]
        e = np.array([r["orient_err_deg"] for r in orows], dtype=np.float64)
        sc = np.array([r["score"] for r in orows], dtype=np.float64)
        s2 = np.array([r["second_score"] for r in orows], dtype=np.float64)
        miss = np.array([bool(r["search_miss"]) for r in orows])
        gap = sc - s2

        def col(name: str, rows: list = srows) -> np.ndarray:
            return np.array([float(r[name]) for r in rows], dtype=np.float64)

        n2 = np.array([r["n_images"] >= 2 for r in srows], dtype=bool)
        rate, axis = np.abs(col("spin_rate_err_pct")), np.abs(col("spin_axis_err_deg"))
        rate2, axis2 = np.abs(col("spin_rate_err_pct_2")), np.abs(col("spin_axis_err_deg_2"))
        prate, paxis = col("spin_rate_prior_err_pct"), col("spin_axis_prior_err_deg")
        n_s = max(1, len(srows))
        row = dict(zip(GROUP_COLUMNS, k, strict=True))
        row.update(
            {
                "n_images": int(e.size),
                "orient_err_median_deg": _r(np.median(e)) if e.size else float("nan"),
                "orient_err_p95_deg": _r(np.percentile(e, 95)) if e.size else float("nan"),
                "orient_err_max_deg": _r(e.max()) if e.size else float("nan"),
                "gross_share": _r(np.mean(e > GROSS_DEG)) if e.size else float("nan"),
                "second_close_share": _r(np.mean(gap < SECOND_CLOSE)) if e.size else float("nan"),
                "second_score_gap_median": _r(np.nanmedian(gap)) if e.size else float("nan"),
                "search_miss_share": _r(np.mean(miss)) if e.size else float("nan"),
                "n_shots": len(srows),
                "n_shots_2": int(n2.sum()),
                "spin_rate_err_p95_pct_2": _r(_p95(rate2)),
                "spin_axis_err_p95_deg_2": _r(_p95(axis2)),
                "spin_rate_err_p95_pct": _r(_p95(rate)),
                "spin_axis_err_p95_deg": _r(_p95(axis)),
                "in_target_share_2": _r(_in_target(rate2, axis2).sum() / n_s),
                "in_target_share": _r(_in_target(rate, axis).sum() / n_s),
                "turns_wrong_share": _r(np.mean([bool(r["turns_wrong"]) for r in srows])),
                "in_target_prior_share": _r(_in_target(prate, paxis).sum() / n_s),
            }
        )
        out.append(row)
    return out


def _r(x: float, n: int = 4) -> float:
    x = float(x)
    return round(x, n) if math.isfinite(x) else float("nan")


def write_csv(path: Path, columns: Sequence[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(columns), lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({c: r[c] for c in columns})


# ----------------------------------------------------------------- command line


def default_out(size: str) -> Path:
    """The folder of the result files in the documents of this repository."""
    software = Path(__file__).resolve().parents[6]
    return software / "docs" / "vision-marking-pattern-study" / size


def _floats(text: str) -> list[float]:
    return [float(x) for x in text.split(",") if x.strip()]


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m flopshot.synth.study.marking",
        description="Marking pattern study (issue #102): orientation and spin errors of "
        "candidate patterns on synthetic images.",
    )
    ap.add_argument(
        "--patterns",
        default=",".join(candidate_names()),
        help="candidate names, separated by commas (default: all)",
    )
    ap.add_argument("--out", type=Path, default=None, help="the folder of the CSV files")
    ap.add_argument("--size", choices=tuple(SIZES), default="ci", help="the number of shots")
    ap.add_argument("--shots", type=int, default=None, help="the number of shots (not --size)")
    ap.add_argument("--seed", type=int, default=102)
    ap.add_argument("--distances", default="0.5,0.7", help="metres, separated by commas")
    ap.add_argument("--mark-albedo", default="0.08", help="albedos of the marks (list)")
    ap.add_argument("--dt-us", default=str(rd.DT_DEFAULT_US), help="times between flashes (list)")
    ap.add_argument(
        "--circle-sigma-px",
        type=float,
        nargs="?",
        const=0.25,
        default=0.0,
        help="add a Gaussian circle error (centre and radius; without a value: 0.25 px)",
    )
    ap.add_argument("--placement-sigma-deg", type=float, default=0.0)
    ap.add_argument("--defect", choices=("none", "missing", "false"), default="none")
    ap.add_argument("--band-offset-mm", type=float, default=0.0)
    ap.add_argument(
        "--clubs",
        default=None,
        help="the clubs of the shots, in turn, separated by commas (default: CLUB_CYCLE)",
    )
    ap.add_argument(
        "--spin-rpm",
        default=None,
        help="LOW,HIGH: the spin rate range of the shots (inside the range of each club)",
    )
    ap.add_argument("--workers", type=int, default=1, help="processes (1)")
    return ap


def shot_options(
    clubs_text: str | None, spin_text: str | None
) -> tuple[tuple[str, ...], tuple[float, float] | None]:
    """The clubs and the spin range of ``--clubs`` and ``--spin-rpm`` (ValueError if one is
    not correct)."""
    clubs = (
        CLUB_CYCLE
        if clubs_text is None
        else tuple(c.strip() for c in clubs_text.split(",") if c.strip())
    )
    if not clubs:
        raise ValueError("--clubs is empty")
    for c in clubs:
        if c not in CLUB_DATA:
            raise ValueError(f"unknown club {c!r}")
    if spin_text is None:
        return clubs, None
    vals = _floats(spin_text)
    if len(vals) != 2 or not vals[0] < vals[1]:
        raise ValueError("--spin-rpm needs two values LOW,HIGH with LOW < HIGH")
    for c in clubs:
        lo, hi = CLUB_DATA[c].spin_rate_rpm
        if vals[0] < lo or vals[1] > hi:
            raise ValueError(f"--spin-rpm {vals[0]:g},{vals[1]:g} is not inside {c} {lo:g}-{hi:g}")
    return clubs, (vals[0], vals[1])


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        clubs, spin_rpm = shot_options(args.clubs, args.spin_rpm)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    names = [p.strip() for p in args.patterns.split(",") if p.strip()]
    for n in names:
        if n not in candidate_names():
            print(f"unknown pattern {n!r}; known: {', '.join(candidate_names())}", file=sys.stderr)
            return 2
    # The sensitivity options of the rendered pattern need a pattern of the kind that they
    # change: the other patterns are not run.
    keep = []
    for n in names:
        pat = candidate_pattern(n)
        ok = True
        if args.placement_sigma_deg > 0 and pat.dotset is None and pat.bandset is None:
            ok = False
        if args.defect != "none" and pat.dotset is None:
            ok = False
        if args.band_offset_mm > 0 and pat.bandset is None:
            ok = False
        if ok:
            keep.append(n)
        else:
            print(f"pattern {n}: not run (the option does not apply to its kind)", file=sys.stderr)
    names = keep
    n_shots = args.shots if args.shots is not None else SIZES[args.size]
    out = args.out or default_out(args.size)
    out.mkdir(parents=True, exist_ok=True)
    variants = [
        Variant(
            n,
            a,
            int(dt),
            args.circle_sigma_px,
            args.placement_sigma_deg,
            args.defect,
            args.band_offset_mm,
        )
        for n in names
        for a in _floats(args.mark_albedo)
        for dt in _floats(args.dt_us)
    ]
    tasks = [
        Task(v, d, i, args.seed, clubs, spin_rpm)
        for v in variants
        for d in _floats(args.distances)
        for i in range(n_shots)
    ]
    t0 = time.perf_counter()
    o_rows: list[dict[str, Any]] = []
    s_rows: list[dict[str, Any]] = []
    if args.workers <= 1:
        results = map(run_task, tasks)
    else:
        os.environ.setdefault("OMP_NUM_THREADS", "1")
        pool = ProcessPoolExecutor(max_workers=args.workers)
        results = pool.map(run_task, tasks, chunksize=1)
    for done, (o, s) in enumerate(results, start=1):
        o_rows.extend(o)
        s_rows.extend(s)
        print(f"\r{done}/{len(tasks)} tasks", end="", file=sys.stderr)
    print("", file=sys.stderr)
    write_csv(out / "orientation.csv", ORIENTATION_COLUMNS, o_rows)
    write_csv(out / "spin.csv", SPIN_COLUMNS, s_rows)
    write_csv(out / "summary.csv", SUMMARY_COLUMNS, summarise(o_rows, s_rows))
    dt = time.perf_counter() - t0
    n_img = max(1, len(o_rows))
    print(
        f"{len(o_rows)} images in {dt:.0f} s ({dt / n_img:.2f} s per image with "
        f"{max(1, args.workers)} process(es), the mark tables included); files: {out}",
        file=sys.stderr,
    )
    return 0
