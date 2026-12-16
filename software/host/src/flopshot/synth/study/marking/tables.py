"""The tables of the marking pattern study (issue #102) from the committed CSV files.

The document ``software/docs/ball-marking-pattern.md`` uses these tables. The command makes
them again::

    uv run python -m flopshot.synth.study.marking.tables [--root <folder>] [--out <file>]

``--root``: the folder of the result folders (default
``software/docs/vision-marking-pattern-study``). The command writes ``tables.md`` in that
folder (``--out``: another file). Each table names the folder and the file that it comes
from. A folder that does not exist is skipped.

Definitions (the same as ``measure``):

- A gross error is an orientation error of more than ``measure.GROSS_DEG`` (20 degrees).
- The spin groups: ``low`` = the clubs ``LOW_SPIN_CLUBS`` (driver and woods, 1800 rpm to
  5500 rpm), ``high`` = ``HIGH_SPIN_CLUBS`` (the wedges, 6800 rpm to 10 500 rpm), ``all`` =
  all shots.
- "Two flashes": the columns ``..._2`` (the first 2 consecutive images of the camera). "All
  flashes": the slope of all consecutive images of the camera (2 to 6).
- In the targets: ``|rate error| <= 10 %`` AND ``|axis error| <= 3 degrees``. A shot with
  fewer than 2 images is not in the targets (the share is of all shots).
- ``turns_wrong``: the smallest rotation is wrong (more than 180 degrees between two flashes);
  ``..._prior``: the rotation is selected with the back spin prior (wrong at 360 degrees or
  more).
"""

from __future__ import annotations

import argparse
import csv
import math
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

import numpy as np

from flopshot.synth.constants import BALL_RADIUS_M
from flopshot.synth.objects.marked import candidate_names, candidate_pattern
from flopshot.synth.sets.clubs import CLUB_DATA
from flopshot.synth.study.marking import measure
from flopshot.synth.study.marking import render as rd

LOW_SPIN_CLUBS = frozenset({"DR", "3W", "5W"})
HIGH_SPIN_CLUBS = frozenset({"PW", "GW", "SW", "LW"})
SPIN_GROUPS: dict[str, Callable[[str], bool]] = {
    "low": lambda c: c in LOW_SPIN_CLUBS,
    "high": lambda c: c in HIGH_SPIN_CLUBS,
    "all": lambda c: True,
}
#: The ball image diameters of the document (the camera geometry study): 0.5 m and 0.7 m.
BALL_PX = {0.5: 114.0, 0.7: 81.0}
#: The half angle of the visible cap for the count of the marks in view (the test of A1).
VIEW_CAP_DEG = 55.0


def read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _f(x: str) -> float:
    try:
        return float(x)
    except ValueError:
        return float("nan")


def _fmt(x: float, n: int = 2) -> str:
    if not math.isfinite(x):
        return "-"
    return f"{x:.{n}f}"


def _pct(x: float) -> str:
    return "-" if not math.isfinite(x) else f"{100.0 * x:.0f} %"


def _p(x: np.ndarray, q: float) -> float:
    x = x[np.isfinite(x)]
    return float(np.percentile(x, q)) if x.size else float("nan")


def _nanmedian(x: np.ndarray) -> float:
    """The median of the finite values (an image without a second orientation has no gap)."""
    x = x[np.isfinite(x)]
    return float(np.median(x)) if x.size else float("nan")


def md_table(header: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines)


def _group(rows: list[dict[str, str]], keys: Sequence[str]) -> dict[tuple, list[dict[str, str]]]:
    out: dict[tuple, list[dict[str, str]]] = {}
    for r in rows:
        out.setdefault(tuple(r[k] for k in keys), []).append(r)
    return out


def _rank(pattern: str) -> int:
    """The place of a pattern in the sequence of ``candidate_names``."""
    names = candidate_names()
    return names.index(pattern) if pattern in names else len(names)


# ----------------------------------------------------------------- the candidates


def unit_sphere(n: int) -> np.ndarray:
    """``n`` directions on a Fibonacci sphere."""
    i = np.arange(n) + 0.5
    z = 1.0 - 2.0 * i / n
    phi = math.pi * (1.0 + math.sqrt(5.0)) * i
    r = np.sqrt(1.0 - z * z)
    return np.column_stack([r * np.cos(phi), r * np.sin(phi), z])


def candidate_rows(n_dirs: int = 400_000, n_views: int = 4000) -> list[list[str]]:
    """The table of the candidates: marks, sizes (mm, px at 81 and 114 px), the dark share of
    the surface, the smallest and the mean count of the marks in view."""
    dirs = unit_sphere(n_dirs)
    views = unit_sphere(n_views)
    cos_cap = math.cos(math.radians(VIEW_CAP_DEG))
    out = []
    for name in candidate_names():
        p = candidate_pattern(name)
        dark = float(np.mean(p.marked(dirs, BALL_RADIUS_M)))
        if p.dotset is not None:
            sizes = sorted({round(2000.0 * r, 2) for r in p.dotset.radii_m})
            marks = f"{len(p.dotset.radii_m)} dots"
            count = np.count_nonzero(views @ p.dotset.directions().T >= cos_cap, axis=1)
        elif p.bandset is not None:
            sizes = sorted({round(2000.0 * w, 2) for w in p.bandset.half_widths_m})
            marks = f"{len(p.bandset.half_widths_m)} great circles"
            # A great circle is in the cap if its normal is more than (90 - cap) degrees from
            # the view direction.
            sin_cap = math.sin(math.radians(VIEW_CAP_DEG))
            count = np.count_nonzero(np.abs(views @ p.bandset.normals().T) <= sin_cap, axis=1)
        else:
            sizes = [round(2000.0 * p.size_m, 2)]
            marks = {"dots": "6 dots", "line": "1 great circle", "logo": "1 logo"}[p.kind]
            count = None
        size_mm = " / ".join(f"{s:g}" for s in sizes)

        def px(d_px: float, sizes: list[float] = sizes) -> str:
            return " / ".join(f"{s / (2000.0 * BALL_RADIUS_M) * d_px:.1f}" for s in sizes)

        out.append(
            [
                f"`{name}`",
                marks,
                size_mm,
                px(81.0),
                px(114.0),
                f"{100.0 * dark:.1f} %",
                "-" if count is None else f"{int(count.min())}",
                "-" if count is None else f"{float(count.mean()):.1f}",
            ]
        )
    return out


# ----------------------------------------------------------------- orientation


def orientation_rows(
    rows: list[dict[str, str]], keys: Sequence[str] = ("pattern", "distance_m", "camera")
) -> list[list[str]]:
    """For each group: images, ball diameter (median px), orientation error median, 95 %
    value, gross share, the share of a close second orientation, the share of search misses."""
    out = []
    groups = _group(rows, keys)
    for k in sorted(groups, key=lambda t: (_rank(t[0]), *t[1:])):
        g = groups[k]
        e = np.array([_f(r["orient_err_deg"]) for r in g])
        gap = np.array([_f(r["score"]) - _f(r["second_score"]) for r in g])
        miss = np.array([r["search_miss"] == "True" for r in g])
        dpx = np.array([_f(r["ball_diameter_px"]) for r in g])
        out.append(
            [
                *(f"`{k[0]}`", *k[1:]),
                str(e.size),
                _fmt(float(np.median(dpx)), 0),
                _fmt(float(np.median(e)), 3),
                _fmt(_p(e, 95), 2),
                _pct(float(np.mean(e > measure.GROSS_DEG))),
                _pct(float(np.mean(gap < measure.SECOND_CLOSE))),
                _fmt(_nanmedian(gap), 3),
                _fmt(_nanmedian(np.array([_f(r["second_angle_deg"]) for r in g])), 0),
                _pct(float(np.mean(miss))),
            ]
        )
    return out


ORIENTATION_HEADER = (
    "Images",
    "Ball (px)",
    "Median (deg)",
    "95 % (deg)",
    "Gross",
    "Second close",
    "Score gap to second (median of the images with a second)",
    "Second at (deg, median of the images with a second)",
    "Search miss",
)


# ----------------------------------------------------------------- spin


def _spin_stats(g: list[dict[str, str]], suffix: str, prior: bool = False) -> list[str]:
    n_all = len(g)
    ok = [r for r in g if int(r["n_images"]) >= 2]
    pre = "spin_rate_prior_err_pct" if prior else "spin_rate_err_pct"
    pax = "spin_axis_prior_err_deg" if prior else "spin_axis_err_deg"
    rate = np.abs(np.array([_f(r[pre + suffix]) for r in ok]))
    axis = np.abs(np.array([_f(r[pax + suffix]) for r in ok]))
    inside = np.isfinite(rate) & np.isfinite(axis)
    inside &= (np.nan_to_num(rate, nan=1e9) <= measure.TARGET_RATE_PCT) & (
        np.nan_to_num(axis, nan=1e9) <= measure.TARGET_AXIS_DEG
    )
    return [
        f"{len(ok)} / {n_all}",
        _fmt(_p(rate, 50), 2),
        _fmt(_p(rate, 95), 2),
        _fmt(_p(axis, 50), 2),
        _fmt(_p(axis, 95), 2),
        _pct(float(inside.sum()) / max(1, n_all)),
    ]


SPIN_HEADER = (
    "Shots (2+ images / all)",
    "Rate median (%)",
    "Rate 95 % (%)",
    "Axis median (deg)",
    "Axis 95 % (deg)",
    "In the targets",
)


def spin_rows(
    rows: list[dict[str, str]],
    keys: Sequence[str] = ("pattern",),
    groups: Sequence[str] = ("low", "high", "all"),
    flashes: Sequence[str] = ("2", "all"),
    prior: bool = False,
) -> list[list[str]]:
    """For each group of ``keys``, each spin group and each flash count: the spin statistics
    of all cameras and distances of the group together."""
    out = []
    grouped = _group(rows, keys)
    for k in sorted(grouped, key=lambda t: (_rank(t[0]), *t[1:])):
        for sg in groups:
            g = [r for r in grouped[k] if SPIN_GROUPS[sg](r["club"])]
            if not g:
                continue
            for fl in flashes:
                suffix = "_2" if fl == "2" else ""
                out.append([*(f"`{k[0]}`", *k[1:]), sg, fl, *_spin_stats(g, suffix, prior=prior)])
    return out


def formula_rows(
    o_rows: list[dict[str, str]], s_rows: list[dict[str, str]], by: str = "dt_us"
) -> list[list[str]]:
    """The rate error of two flashes against the formula of vision-design.md 8.7.1:
    ``sigma_rate = sqrt(2) sigma_o / (360 dt) x 60`` rpm, for each pattern and each value of the
    column ``by``. ``sigma_o``: the RMS of the orientation error of the images without a gross
    error, divided by sqrt(3) (the error of one axis: the orientation error is the length of a
    3D rotation vector). Measured: the RMS of the rate error (rpm) of the shots of the group
    without a gross error and with less than 180 degrees between two flashes (``turns_wrong``
    false), two flashes. The last column is measured / formula."""
    out = []
    og = _group(o_rows, ("pattern", by))
    sg = _group(s_rows, ("pattern", by))
    for k in sorted(og, key=lambda t: (_rank(t[0]), _f(t[1]))):
        e = np.array([_f(r["orient_err_deg"]) for r in og[k]])
        e = e[e <= measure.GROSS_DEG]
        if e.size == 0:
            continue
        sig_o = float(np.sqrt(np.mean(e**2)) / math.sqrt(3.0))
        dts = {r["dt_us"] for r in og[k]}
        if len(dts) != 1:
            raise ValueError(f"more than one dt in the group {k}")
        dt = float(dts.pop()) * 1e-6
        pred = math.sqrt(2.0) * sig_o / (360.0 * dt) * 60.0
        s = [
            r
            for r in sg.get(k, [])
            if int(r["n_images"]) >= 2 and int(r["n_gross"]) == 0 and r["turns_wrong"] == "False"
        ]
        err = np.array([_f(r["spin_rate_err_pct_2"]) * _f(r["spin_rpm"]) / 100.0 for r in s])
        err = err[np.isfinite(err)]
        meas = float(np.sqrt(np.mean(err**2))) if err.size else float("nan")
        out.append(
            [
                f"`{k[0]}`",
                k[1],
                str(e.size),
                _fmt(sig_o, 3),
                _fmt(pred, 0),
                str(err.size),
                _fmt(meas, 0),
                _fmt(meas / pred, 2),
            ]
        )
    return out


FORMULA_HEADER = (
    "Images",
    "sigma_o one axis (deg)",
    "Formula sigma_rate (rpm)",
    "Shots",
    "Measured RMS rate error, 2 flashes (rpm)",
    "Measured / formula",
)


# ----------------------------------------------------------------- comparison of patterns


def _in(rows: list[dict[str, str]], suffix: str) -> np.ndarray:
    """For each spin row: True when both errors are inside the targets (2+ images)."""
    out = []
    for r in rows:
        rate = abs(_f(r["spin_rate_err_pct" + suffix]))
        axis = abs(_f(r["spin_axis_err_deg" + suffix]))
        ok = int(r["n_images"]) >= 2 and math.isfinite(rate) and math.isfinite(axis)
        out.append(ok and rate <= measure.TARGET_RATE_PCT and axis <= measure.TARGET_AXIS_DEG)
    return np.array(out, dtype=bool)


def _rms_rpm(rows: list[dict[str, str]], suffix: str) -> float:
    """The RMS of the rate error in rpm of the rows with 2 images or more (gross errors
    included)."""
    err = np.array(
        [
            _f(r["spin_rate_err_pct" + suffix]) * _f(r["spin_rpm"]) / 100.0
            for r in rows
            if int(r["n_images"]) >= 2
        ]
    )
    err = err[np.isfinite(err)]
    return float(np.sqrt(np.mean(err**2))) if err.size else float("nan")


def compare_rows(
    o_rows: list[dict[str, str]],
    s_rows: list[dict[str, str]],
    keys: Sequence[str] = ("pattern",),
    spin_group: str = "all",
) -> list[list[str]]:
    """For each group of ``keys`` (the shots of ``spin_group``): the spin rows and the
    independent balls (the shots: the 4 rows of a shot, 2 cameras x 2 distances, share one
    marked ball and one flight), the rows in the targets and the balls with a row outside the
    targets (two flashes; all flashes), the RMS rate error (rpm), the 95 % values and the
    largest value of the rate error (%) and of the axis error (deg), two flashes and all
    flashes, the orientation error of one flash (median, 95 %) and the gross share."""
    out = []
    sel = SPIN_GROUPS[spin_group]
    og = _group([r for r in o_rows if sel(r["club"])], keys)
    sg = _group([r for r in s_rows if sel(r["club"])], keys)
    for k in sorted(sg, key=lambda t: (_rank(t[0]), *t[1:])):
        g = sg[k]
        shots = sorted({r["shot"] for r in g}, key=int)
        spins = np.array([_f(r["spin_rpm"]) for r in g])
        cells = [f"`{k[0]}`", *k[1:], f"{len(g)} / {len(shots)}"]
        cells.append(f"{spins.min():.0f} to {spins.max():.0f}")
        for suffix in ("_2", ""):
            ins = _in(g, suffix)
            bad = {r["shot"] for r, ok in zip(g, ins, strict=True) if not ok}
            cells.append(f"{int(ins.sum())} / {len(g)}; {len(bad)} / {len(shots)}")
        for suffix in ("_2", ""):
            ok = [r for r in g if int(r["n_images"]) >= 2]
            rate = np.abs(np.array([_f(r["spin_rate_err_pct" + suffix]) for r in ok]))
            axis = np.abs(np.array([_f(r["spin_axis_err_deg" + suffix]) for r in ok]))
            cells += [
                _fmt(_rms_rpm(g, suffix), 0),
                f"{_fmt(_p(rate, 95))} / {_fmt(_p(rate, 100))}",
                f"{_fmt(_p(axis, 95))} / {_fmt(_p(axis, 100))}",
            ]
        e = np.array([_f(r["orient_err_deg"]) for r in og.get(k, [])])
        cells.append(f"{_fmt(float(np.median(e)))} / {_fmt(_p(e, 95))}" if e.size else "-")
        cells.append(_pct(float(np.mean(e > measure.GROSS_DEG))) if e.size else "-")
        out.append(cells)
    return out


COMPARE_HEADER = (
    "Rows / balls",
    "Spin (rpm)",
    "In the targets, 2 flashes: rows; balls with a row outside",
    "In the targets, all flashes: rows; balls with a row outside",
    "RMS rate error, 2 flashes (rpm)",
    "Rate error 95 % / largest, 2 flashes (%)",
    "Axis error 95 % / largest, 2 flashes (deg)",
    "RMS rate error, all flashes (rpm)",
    "Rate error 95 % / largest, all flashes (%)",
    "Axis error 95 % / largest, all flashes (deg)",
    "Orientation median / 95 % (deg)",
    "Gross",
)


def same_rows_dt(
    s_dt: list[dict[str, str]],
    s_base: list[dict[str, str]],
) -> list[list[str]]:
    """The RMS rate error of two flashes (rpm) at a longer dt against the SAME rows (shot,
    camera, distance) at 1750 us of ``s_base``: the rows of the dt sweep with 2+ images, no
    gross error and less than 180 degrees between two flashes, and with 2+ images and no gross
    error at 1750 us."""
    out = []
    base = {
        (r["pattern"], r["shot"], r["camera"], r["distance_m"]): r
        for r in s_base
        if int(r["n_images"]) >= 2 and int(r["n_gross"]) == 0
    }
    sg = _group(s_dt, ("pattern", "dt_us"))
    for k in sorted(sg, key=lambda t: (_rank(t[0]), _f(t[1]))):
        pairs = []
        for r in sg[k]:
            b = base.get((r["pattern"], r["shot"], r["camera"], r["distance_m"]))
            ok = int(r["n_images"]) >= 2 and int(r["n_gross"]) == 0
            if b is None or not ok or r["turns_wrong"] != "False":
                continue
            e_dt = _f(r["spin_rate_err_pct_2"]) * _f(r["spin_rpm"]) / 100.0
            e_b = _f(b["spin_rate_err_pct_2"]) * _f(b["spin_rpm"]) / 100.0
            pairs.append((e_b, e_dt))
        if not pairs:
            continue
        a = np.array(pairs)
        rms_b = float(np.sqrt(np.mean(a[:, 0] ** 2)))
        rms_dt = float(np.sqrt(np.mean(a[:, 1] ** 2)))
        out.append(
            [
                f"`{k[0]}`",
                k[1],
                str(len(pairs)),
                _fmt(rms_b, 0),
                _fmt(rms_dt, 0),
                _fmt(rms_dt / rms_b, 2),
                _fmt(float(rd.DT_DEFAULT_US) / _f(k[1]), 2),
            ]
        )
    return out


SAME_ROWS_DT_HEADER = (
    "Pattern",
    "dt (us)",
    "Rows",
    "RMS rate error at 1750 us, 2 flashes (rpm)",
    "RMS rate error at dt, 2 flashes (rpm)",
    "Ratio",
    "1750 / dt",
)


def ball_size_rows(o_rows: list[dict[str, str]]) -> list[list[str]]:
    """The ball image diameter (px) for each distance and camera: smallest, median, largest;
    the mm for each px at the smallest image, and the dots of 3.5 mm and 2.5 mm in px there."""
    out = []
    d_mm = 2000.0 * BALL_RADIUS_M
    g = _group(o_rows, ("distance_m", "camera"))
    for k in sorted(g):
        px = np.array([_f(r["ball_diameter_px"]) for r in g[k]])
        lo = float(px.min())
        out.append(
            [
                *k,
                str(px.size),
                _fmt(lo, 1),
                _fmt(float(np.median(px)), 1),
                _fmt(float(px.max()), 1),
                _fmt(d_mm / lo, 3),
                _fmt(3.5 / d_mm * lo, 1),
                _fmt(2.5 / d_mm * lo, 1),
            ]
        )
    return out


BALL_SIZE_HEADER = (
    "Distance (m)",
    "Camera",
    "Images",
    "Smallest (px)",
    "Median (px)",
    "Largest (px)",
    "mm for each px at the smallest",
    "Dot of 3.5 mm at the smallest (px)",
    "Dot of 2.5 mm at the smallest (px)",
)


# ----------------------------------------------------------------- sweeps


def sweep_rows(
    o_rows: list[dict[str, str]], s_rows: list[dict[str, str]], by: str
) -> list[list[str]]:
    """For each pattern and each value of the column ``by`` (all distances and cameras): the
    orientation error and the spin of all flashes (all shots)."""
    out = []
    og = _group(o_rows, ("pattern", by))
    sg = _group(s_rows, ("pattern", by))
    for k in sorted(og, key=lambda t: (_rank(t[0]), _f(t[1]) if by != "defect" else t[1])):
        e = np.array([_f(r["orient_err_deg"]) for r in og[k]])
        s = sg.get(k, [])
        out.append(
            [
                f"`{k[0]}`",
                k[1],
                str(e.size),
                _fmt(float(np.median(e)), 3),
                _fmt(_p(e, 95), 2),
                _pct(float(np.mean(e > measure.GROSS_DEG))),
                *_spin_stats(s, "_2")[-1:],
                *_spin_stats(s, ""),
            ]
        )
    return out


SWEEP_HEADER = (
    "Images",
    "Orientation median (deg)",
    "Orientation 95 % (deg)",
    "Gross",
    "In the targets, 2 flashes",
    "Shots (2+ images / all)",
    "Rate median (%)",
    "Rate 95 % (%)",
    "Axis median (deg)",
    "Axis 95 % (deg)",
    "In the targets, all flashes",
)


def dt_rows(s_rows: list[dict[str, str]]) -> list[list[str]]:
    """For each pattern and dt: the images for each shot, the shares of the wrong turn counts,
    and the targets with and without the back spin prior, and the 95 % values of the errors
    with the prior (all flashes)."""
    out = []
    sg = _group(s_rows, ("pattern", "dt_us"))
    for k in sorted(sg, key=lambda t: (_rank(t[0]), _f(t[1]))):
        g = sg[k]
        n_img = np.array([int(r["n_images"]) for r in g])
        tw = np.mean([r["turns_wrong"] == "True" for r in g])
        twp = np.mean([r["turns_wrong_prior"] == "True" for r in g])
        out.append(
            [
                f"`{k[0]}`",
                k[1],
                str(len(g)),
                _fmt(float(np.mean(n_img)), 1),
                _pct(float(np.mean(n_img >= 2))),
                _pct(float(tw)),
                _pct(float(twp)),
                _spin_stats(g, "")[-1],
                _spin_stats(g, "", prior=True)[-1],
                _spin_stats(g, "", prior=True)[2],
                _spin_stats(g, "", prior=True)[4],
            ]
        )
    return out


DT_HEADER = (
    "Pattern",
    "dt (us)",
    "Shots (camera x distance)",
    "Images for each shot (mean)",
    "Shots with 2+ images",
    "Turn count wrong, smallest rotation",
    "Turn count wrong, back spin prior",
    "In the targets, smallest rotation",
    "In the targets, back spin prior",
    "Rate 95 %, prior (%)",
    "Axis 95 %, prior (deg)",
)


# ----------------------------------------------------------------- turns

TURN_DT_US = (1750, 3500, 4400, 8500)
TURN_CLUBS = ("DR", "7i", "PW", "SW")


def turn_rows() -> list[list[str]]:
    """For each dt: the spin limits (180 degrees between two flashes: the smallest rotation;
    360 degrees: the back spin prior) and the rotation between two flashes at the largest
    spin of the clubs ``TURN_CLUBS`` in ``CLUB_DATA``."""
    out = []
    for dt in TURN_DT_US:
        t = dt * 1e-6
        cells = [str(dt), f"{180.0 / (360.0 * t) * 60.0:.0f}", f"{60.0 / t:.0f}"]
        for club in TURN_CLUBS:
            rpm = CLUB_DATA[club].spin_rate_rpm[1]
            cells.append(f"{rpm / 60.0 * 360.0 * t:.0f}")
        out.append(cells)
    return out


TURN_HEADER = (
    "dt (us)",
    "Limit, smallest rotation (rpm)",
    "Limit, back spin prior (rpm)",
    *(f"{c}: rotation at the largest spin (deg)" for c in TURN_CLUBS),
)


# ----------------------------------------------------------------- fragment

FRAGMENT_FINDERS = (
    ("rest", "ballfind", "Ball finder of the checks, ball at rest"),
    ("flight", "ballfind", "Ball finder of the checks, ball in flight"),
    ("frame", "ball_seen", "Check ball_seen (shot frame)"),
    ("tee", "teewatch", "Tee watcher"),
    ("flight", "classic", "Analysis detector (ClassicDetector), ball in flight"),
)


def fragment_rows(rows: list[dict[str, str]], orientation_set: str = "random") -> list[list[str]]:
    """The found share of each finder for each pattern and mark albedo (both distances
    together, the orientation set ``random`` or ``worst``), and the plain ball."""
    out = []
    g = _group(rows, ("pattern", "mark_albedo"))
    for k in sorted(g, key=lambda t: (_rank(t[0]), _f(t[1]))):
        cells = [f"`{k[0]}`", k[1]]
        for scene, finder, _ in FRAGMENT_FINDERS:
            sel = [
                r
                for r in g[k]
                if r["scene"] == scene
                and r["finder"] == finder
                and r["orientation_set"] == orientation_set
            ]
            if not sel:
                cells.append("-")
                continue
            parts = []
            for r in sorted(sel, key=lambda r: _f(r["distance_m"])):
                parts.append(f"{_pct(_f(r['found_share']))} ({_pct(_f(r['found_plain_share']))})")
            cells.append(" / ".join(parts))
        out.append(cells)
    return out


FRAGMENT_HEADER = ("Pattern", "Mark albedo", *(t for _, _, t in FRAGMENT_FINDERS))


def inscribed_rows(rows: list[dict[str, str]]) -> list[list[str]]:
    """The tee watcher at mark albedo 0.08: the median and the smallest share of the largest
    bright disc inside the ball image (the plain ball in brackets), random orientations."""
    out = []
    sel = [
        r
        for r in rows
        if r["scene"] == "tee"
        and r["finder"] == "teewatch"
        and r["orientation_set"] == "random"
        and r["mark_albedo"] == "0.08"
    ]
    g = _group(sel, ("pattern",))
    for k in sorted(g, key=lambda t: _rank(t[0])):
        parts = []
        for r in sorted(g[k], key=lambda r: _f(r["distance_m"])):
            parts.append(
                f"{_fmt(_f(r['inscribed_share_median']))} / {_fmt(_f(r['inscribed_share_min']))}"
                f" ({_fmt(_f(r['inscribed_share_plain_min']))})"
            )
        out.append([f"`{k[0]}`", *parts])
    return out


def pieces_rows(rows: list[dict[str, str]]) -> list[list[str]]:
    """The ball finder of the checks, ball in flight, mark albedo 0.08, random orientations:
    the count of the bright pieces inside the ball image (median, largest) and the share of
    the largest piece in the ball image (median, smallest; the plain ball smallest), at 0.5 m
    and 0.7 m."""
    out = []
    sel = [
        r
        for r in rows
        if r["scene"] == "flight"
        and r["finder"] == "ballfind"
        and r["orientation_set"] == "random"
        and r["mark_albedo"] == "0.08"
    ]
    g = _group(sel, ("pattern",))
    for k in sorted(g, key=lambda t: _rank(t[0])):
        cells = [f"`{k[0]}`"]
        for r in sorted(g[k], key=lambda r: _f(r["distance_m"])):
            cells += [
                f"{_fmt(_f(r['pieces_median']), 1)} / {_fmt(_f(r['pieces_max']), 0)}",
                f"{_pct(_f(r['largest_piece_share_median']))} / "
                f"{_pct(_f(r['largest_piece_share_min']))} "
                f"({_pct(_f(r['largest_piece_share_plain_min']))})",
            ]
        out.append(cells)
    return out


PIECES_HEADER = (
    "Pattern",
    "0.5 m: pieces, median / largest",
    "0.5 m: largest piece, median / smallest (plain ball smallest)",
    "0.7 m: pieces, median / largest",
    "0.7 m: largest piece, median / smallest (plain ball smallest)",
)


# ----------------------------------------------------------------- the file


def sweep_folders(root: Path, name: str) -> list[Path]:
    """The folders of one sweep: ``sweep/<name>/`` and ``sweep/<name>-<value>/``."""
    sweep = root / "sweep"
    if not sweep.exists():
        return []
    found = [sweep / name] + sorted(sweep.glob(f"{name}-*"))
    return [f for f in found if (f / "orientation.csv").exists()]


def baseline(
    base_o: list[dict[str, str]], base_s: list[dict[str, str]], o: list[dict[str, str]]
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """The rows of the run ``realistic`` with the patterns and the shots of a sweep (the
    shots depend only on the seed and the shot number)."""
    if not o:
        return [], []
    patterns = {r["pattern"] for r in o}
    shots = {r["shot"] for r in o}

    def keep(r: dict[str, str]) -> bool:
        return r["pattern"] in patterns and r["shot"] in shots

    return [r for r in base_o if keep(r)], [r for r in base_s if keep(r)]


#: The run folders with the standard tables, in this sequence.
RUNS = ("full", "realistic", "seed7", "low-spin", "ci")
COMPARE_NOTE = (
    "Rows: the spin rows (shot x camera x distance). Balls: the shots; the 4 rows of a shot "
    "share one marked ball (one placement draw) and one flight, thus they are not "
    "independent. RMS rate error: rows with 2 images or more, gross errors included."
)


def default_root() -> Path:
    return measure.default_out("x").parent


def make(root: Path) -> str:
    parts = [
        "# Marking pattern study: the tables",
        "",
        "Made by `uv run python -m flopshot.synth.study.marking.tables` from the CSV files of the "
        "folders. Do not edit: make the file again. Definitions: the module text of "
        "`flopshot.synth.study.marking.tables`.",
        "",
        "## The candidates",
        "",
        "Sizes: the dot diameter or the full band width. Marks in view: the count of the dots "
        f"(centre) or great circles in a cap of {VIEW_CAP_DEG:g} degrees about the view "
        "direction, on 4000 view directions. Dark share: the share of the surface on a mark "
        "(400 000 directions).",
        "",
        md_table(
            (
                "Pattern",
                "Marks",
                "Size (mm)",
                "Size at 81 px (px)",
                "Size at 114 px (px)",
                "Dark share",
                "Marks in view, smallest",
                "Marks in view, mean",
            ),
            candidate_rows(),
        ),
    ]
    parts += [
        "",
        "## The turn count",
        "",
        "Calculated from `CLUB_DATA` (`flopshot.synth.sets.clubs`). The largest spin: "
        + ", ".join(f"{c} {CLUB_DATA[c].spin_rate_rpm[1]:.0f} rpm" for c in TURN_CLUBS)
        + ".",
        "",
        md_table(TURN_HEADER, turn_rows()),
    ]
    runs: dict[str, tuple[list[dict[str, str]], list[dict[str, str]]]] = {}
    for name in RUNS:
        folder = root / name
        if not (folder / "orientation.csv").exists():
            continue
        o = read(folder / "orientation.csv")
        s = read(folder / "spin.csv")
        runs[name] = (o, s)
        parts += [
            "",
            f"## Run `{name}`",
            "",
            f"### Orientation error for one flash (`{name}/orientation.csv`)",
            "",
            md_table(
                ("Pattern", "Distance (m)", "Camera", *ORIENTATION_HEADER), orientation_rows(o)
            ),
            "",
            f"### Orientation error for one flash, all distances and cameras "
            f"(`{name}/orientation.csv`)",
            "",
            md_table(("Pattern", *ORIENTATION_HEADER), orientation_rows(o, ("pattern",))),
            "",
            f"### Spin, all distances and cameras (`{name}/spin.csv`)",
            "",
            "Spin group `low`: DR, 3W, 5W; `high`: PW, GW, SW, LW. Flashes `2`: the first two "
            "images; `all`: all consecutive images of the camera.",
            "",
            md_table(("Pattern", "Spin", "Flashes", *SPIN_HEADER), spin_rows(s)),
            "",
            f"### Spin for each distance and camera, all shots (`{name}/spin.csv`)",
            "",
            md_table(
                ("Pattern", "Distance (m)", "Camera", "Spin", "Flashes", *SPIN_HEADER),
                spin_rows(s, ("pattern", "distance_m", "camera"), groups=("all",)),
            ),
            "",
            f"### Spin for each distance, low and high spin, all flashes (`{name}/spin.csv`)",
            "",
            md_table(
                ("Pattern", "Distance (m)", "Spin", "Flashes", *SPIN_HEADER),
                spin_rows(s, ("pattern", "distance_m"), groups=("low", "high"), flashes=("all",)),
            ),
            "",
            f"### The formula of vision-design.md 8.7.1 (`{name}`)",
            "",
            md_table(("Pattern", "dt (us)", *FORMULA_HEADER), formula_rows(o, s)),
            "",
            f"### Comparison of the patterns, all shots (`{name}`)",
            "",
            COMPARE_NOTE,
            "",
            md_table(("Pattern", *COMPARE_HEADER), compare_rows(o, s)),
        ]
        for sg_name in ("low", "high"):
            rows_sg = compare_rows(o, s, ("pattern", "distance_m"), sg_name)
            if not rows_sg:
                continue
            parts += [
                "",
                f"### Comparison for each distance, {sg_name} spin (`{name}`)",
                "",
                md_table(("Pattern", "Distance (m)", *COMPARE_HEADER), rows_sg),
            ]
        parts += [
            "",
            f"### The ball image diameter (`{name}/orientation.csv`)",
            "",
            md_table(BALL_SIZE_HEADER, ball_size_rows(o)),
        ]
    if "realistic" in runs and "seed7" in runs:
        so, ss = runs["seed7"]
        ro, rs = runs["realistic"]
        pats = {r["pattern"] for r in so}
        ro, rs = [r for r in ro if r["pattern"] in pats], [r for r in rs if r["pattern"] in pats]
        first = {r["shot"] for r in ss}
        blocks = (
            (
                f"seed 102, shots 0 to {len(first) - 1}",
                [r for r in ro if r["shot"] in first],
                [r for r in rs if r["shot"] in first],
            ),
            ("seed 102, all shots", ro, rs),
            ("seed 7", so, ss),
        )
        rows_seed: list[list[str]] = []
        for label, bo, bs in blocks:
            rows_seed += [[r[0], label, *r[1:]] for r in compare_rows(bo, bs)]
        rows_seed.sort(key=lambda r: _rank(r[0].strip("`")))
        parts += [
            "",
            "## Second seed: `realistic/` (seed 102) and `seed7/` (seed 7)",
            "",
            "The same settings (circle 0.25 px, placement 1.5 degrees, albedo 0.08, 1750 us). "
            + COMPARE_NOTE,
            "",
            md_table(("Pattern", "Run", *COMPARE_HEADER), rows_seed),
        ]
    sweeps = (
        ("albedo", "mark_albedo", "Mark albedo"),
        ("placement", "placement_sigma_deg", "Placement sigma (deg)"),
        ("circle", "circle_sigma_px", "Circle sigma (px)"),
        ("dt", "dt_us", "dt (us)"),
        ("defect", "defect", "Defect"),
        ("band-offset", "band_offset_mm", "Band offset sigma (mm)"),
    )
    base_o = (
        read(root / "realistic" / "orientation.csv")
        if (root / "realistic" / "spin.csv").exists()
        else []
    )
    base_s = (
        read(root / "realistic" / "spin.csv") if (root / "realistic" / "spin.csv").exists() else []
    )
    for name, col, label in sweeps:
        folders = sweep_folders(root, name)
        if not folders:
            continue
        o: list[dict[str, str]] = []
        s: list[dict[str, str]] = []
        for folder in folders:
            o += read(folder / "orientation.csv")
            s += read(folder / "spin.csv")
        bo, bs = baseline(base_o, base_s, o)
        parts += [
            "",
            f"## Sweep `{name}` ("
            + ", ".join(f"`{f.relative_to(root).as_posix()}/`" for f in folders)
            + ")",
            "",
            "All distances and cameras together. Spin: all shots of the run. The rows of the "
            f"baseline come from `realistic/` ({len(bo)} images: the same shots and patterns; "
            "circle 0.25 px, placement 1.5 degrees, albedo 0.08, dt 1750 us, no defect).",
            "",
            md_table(("Pattern", label, *SWEEP_HEADER), sweep_rows(o + bo, s + bs, col)),
        ]
        if name in ("placement", "circle", "albedo"):
            parts += [
                "",
                "Comparison of the patterns (the baseline rows included). " + COMPARE_NOTE,
                "",
                md_table(
                    ("Pattern", label, *COMPARE_HEADER),
                    compare_rows(o + bo, s + bs, ("pattern", col)),
                ),
                "",
                "The formula of vision-design.md 8.7.1 (the baseline rows included):",
                "",
                md_table(("Pattern", label, *FORMULA_HEADER), formula_rows(o + bo, s + bs, col)),
            ]
        if name == "dt":
            parts += [
                "",
                "Turn counts (all flashes):",
                "",
                md_table(DT_HEADER, dt_rows(s)),
                "",
                md_table(("Pattern", "dt (us)", *FORMULA_HEADER), formula_rows(o, s)),
                "",
                "The RMS rate error of two flashes against the same rows at 1750 us (run "
                "`realistic`): the rows with 2 images or more, no gross error, and less than "
                "180 degrees between two flashes at dt.",
                "",
                md_table(SAME_ROWS_DT_HEADER, same_rows_dt(s, base_s)),
            ]
    frag = root / "fragment" / "fragment_summary.csv"
    if frag.exists():
        f_rows = read(frag)
        parts += [
            "",
            "## Fragment: the finders with marked balls (`fragment/fragment_summary.csv`)",
            "",
            "Found share at 0.5 m / 0.7 m; the plain ball in brackets.",
            "",
            "### Random orientations",
            "",
            md_table(FRAGMENT_HEADER, fragment_rows(f_rows, "random")),
            "",
            "### Worst orientations",
            "",
            md_table(FRAGMENT_HEADER, fragment_rows(f_rows, "worst")),
            "",
            "### Tee watcher: the largest bright disc inside the ball image, mark albedo 0.08",
            "",
            "Share of the ball radius: median / smallest (plain ball smallest), random "
            "orientations, at 0.5 m and 0.7 m.",
            "",
            md_table(("Pattern", "0.5 m", "0.7 m"), inscribed_rows(f_rows)),
            "",
            "### The bright pieces inside the ball image: ball finder of the checks, ball in "
            "flight, mark albedo 0.08",
            "",
            "Random orientations. Pieces: the connected bright pieces (4 px or more) of the "
            "mask of the finder inside the true disc. Largest piece: its pixels / the pixels "
            "of the disc (the plain ball also has a dark side away from the strobe).",
            "",
            md_table(PIECES_HEADER, pieces_rows(f_rows)),
        ]
    return "\n".join(parts) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m flopshot.synth.study.marking.tables",
        description="The tables of the marking pattern study (issue #102).",
    )
    ap.add_argument("--root", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)
    root = args.root or default_root()
    text = make(root)
    out = args.out or root / "tables.md"
    out.write_text(text, encoding="utf-8")
    print(f"tables: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
