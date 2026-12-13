"""Make the tables of the HLA uncertainty study (issue #232) from the source data.

Sources:

- `software/docs/vision-benchmark-vision-4/shots.csv`: the committed table of the benchmark
  of Vision 4 (pull request #229). It gives the tables `causes_cells`, `causes_detail`,
  `honesty_total` and `limit_option`.
- The files of `collect.py` (one line of JSON for each shot, 0.5 m and 0.7 m). They give the
  other tables. Without them (`--shots` not given) only the tables of `shots.csv` are made.

Usage (from `software/host`, with `PYTHONPATH=src`; no package of the analysis is imported):

    python ../docs/vision-hla-uncertainty-study/make_tables.py --out ../docs/vision-hla-uncertainty-study \
        --shots <shots-0.70.jsonl> <shots-0.50.jsonl>

The script writes one CSV file for each table and prints the tables as Markdown.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SHOTS_CSV = HERE.parent / "vision-benchmark-vision-4" / "shots.csv"

#: The sets of the "Complete when" of Vision 4 (owner decision of 12 December 2026).
SETS = ("full-driver", "full-woods", "full-hybrids", "full-irons", "full-wedges", "tee-offset")
PROFILES = ("study", "study-7")
KEYS = ("ball_speed_mps", "vla_deg", "hla_deg")
SHORT = {"ball_speed_mps": "BS", "vla_deg": "VLA", "hla_deg": "HLA"}
#: The measured limit of section 10.2 (BS relative to the value) and the target of Vision 4.
LIMIT_M = {"ball_speed_mps": 0.005, "vla_deg": 0.25, "hla_deg": 0.25}
TARGET = {"ball_speed_mps": 1.0, "vla_deg": 0.5, "hla_deg": 0.5}  # BS in %
#: The keys whose best status a cause of the quality step limits (vision-design 8.8, 10.1).
CAUSE_KEYS = {
    "one_camera": ("hla_deg",),
    "no_camera_calibration": KEYS,
    "no_session_calibration": ("vla_deg", "hla_deg"),
    "few_ball_images": KEYS,
    "radius_contradiction": KEYS,
    "launch_outside_window": ("ball_speed_mps",),
    "mic_disagrees": ("ball_speed_mps",),
    "radar_disagrees": ("ball_speed_mps",),
    "calibration_scale_not_known": ("ball_speed_mps",),
}


# ---------------------------------------------------------------- helpers


def num(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def dist(d: Any) -> str:
    return f"{float(d):.2f}"


def write(out: Path | None, name: str, header: Sequence[str], rows: Iterable[Sequence[Any]]):
    rows = [list(r) for r in rows]
    if out is not None:
        with (out / f"{name}.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(header)
            w.writerows(rows)
    print(f"\n### {name}\n")
    print("| " + " | ".join(header) + " |")
    print("| " + " | ".join("---" for _ in header) + " |")
    for r in rows:
        print("| " + " | ".join(str(c) for c in r) + " |")


def fmt(v: float | None, digits: int = 3) -> str:
    return "" if v is None else f"{v:.{digits}f}"


def pct(n: int, d: int) -> str:
    return "" if d == 0 else f"{100.0 * n / d:.0f}"


def rms(xs: Sequence[float]) -> float | None:
    return math.sqrt(sum(x * x for x in xs) / len(xs)) if xs else None


def quantile(xs: Sequence[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    i = q * (len(s) - 1)
    lo = math.floor(i)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (i - lo)


# ---------------------------------------------------------------- shots.csv


def read_shots(path: Path = SHOTS_CSV) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as fh:
        return [r for r in csv.DictReader(fh) if r["set"] in SETS]


def sigma_over(r: dict[str, str], key: str, limit: dict[str, float] = LIMIT_M) -> bool:
    """True if the stated uncertainty is more than the measured limit."""
    s = num(r[f"{key}_uncertainty"])
    if s is None:
        return False
    if key == "ball_speed_mps":
        v = num(r[f"{key}_value"])
        return v is not None and s > limit[key] * abs(v)
    return s > limit[key]


def reasons(r: dict[str, str], key: str) -> list[str]:
    """Why a value is `estimated`: `sigma` (the uncertainty is more than the measured limit)
    and the causes of the quality step that limit this key."""
    out = ["sigma"] if sigma_over(r, key) else []
    out += [c for c in r["causes"].split() if key in CAUSE_KEYS.get(c, ())]
    return out or ["no cause given"]


def category(r: dict[str, str]) -> str:
    """One category for a shot that fails the strict rule (reading (b))."""
    if r["two_cameras"] != "yes":
        return "no two-camera result"
    if r["inside_a"] != "yes":
        return "outside a limit"
    est = [k for k in KEYS if r[f"{k}_status"] != "measured"]
    if not est:
        return "inside"  # cannot happen when inside_b is "no"
    if len(est) == 1:
        k = est[0]
        return f"only {SHORT[k]}: " + " ".join(reasons(r, k))
    parts = []
    for k in est:
        parts.append(f"{SHORT[k]} ({' '.join(reasons(r, k))})")
    return "several: " + ", ".join(parts)


def table_causes(shots: list[dict[str, str]], out: Path | None) -> None:
    cells: dict[tuple[str, str, str], list[dict[str, str]]] = defaultdict(list)
    for r in shots:
        cells[(r["profile"], dist(r["distance_m"]), r["set"])].append(r)
    cols = [
        "no two-camera result",
        "outside a limit",
        "only HLA: sigma",
        "only HLA: a flag",
        "only VLA",
        "only BS",
        "BS VLA HLA: few_ball_images",
        "BS VLA HLA: radius_contradiction",
        "BS VLA HLA: sigma and few_ball_images",
        "several: sigma only",
        "other",
    ]

    def col(cat: str) -> str:
        """The column of a category (the table `causes_detail` keeps the category)."""
        if cat in cols[:3]:
            return cat
        if cat.startswith("only HLA"):
            return "only HLA: a flag"
        if cat.startswith("only VLA"):
            return "only VLA"
        if cat.startswith("only BS"):
            return "only BS"
        if "radius_contradiction" in cat:
            return "BS VLA HLA: radius_contradiction"
        if "few_ball_images" in cat and "sigma" in cat:
            return "BS VLA HLA: sigma and few_ball_images"
        if "few_ball_images" in cat:
            return "BS VLA HLA: few_ball_images"
        if not any(c in cat for c in CAUSE_KEYS) and "no cause" not in cat:
            return "several: sigma only"
        return "other"

    rows = []
    detail = Counter()
    for key in sorted(cells, key=lambda k: (k[1], k[0], SETS.index(k[2]))):
        rs = cells[key]
        fails = [r for r in rs if r["inside_b"] != "yes"]
        c = Counter(col(category(r)) for r in fails)
        for r in fails:
            detail[(key[1], key[0], key[2], category(r))] += 1
        assert sum(c.values()) == len(fails)
        rows.append(
            [key[0], key[1], key[2], len(rs), len(rs) - len(fails), len(fails)]
            + [c.get(x, 0) for x in cols]
        )
    write(
        out,
        "causes_cells",
        ["profile", "distance_m", "set", "shots", "pass_b", "fail_b", *cols],
        rows,
    )
    write(
        out,
        "causes_detail",
        ["distance_m", "profile", "set", "cause", "shots"],
        [
            [*k, n]
            for k, n in sorted(
                detail.items(), key=lambda kv: (kv[0][0], kv[0][1], SETS.index(kv[0][2]), -kv[1])
            )
        ],
    )


def err_of(r: dict[str, str], key: str) -> float | None:
    """The error in the unit of the target (BS in % of the truth)."""
    e = num(r[f"{key}_error"])
    if e is None:
        return None
    return e  # shots.csv: BS error already in %, angles in degrees


def sig_of(r: dict[str, str], key: str) -> float | None:
    s = num(r[f"{key}_uncertainty"])
    if s is None:
        return None
    if key == "ball_speed_mps":
        t = num(r[f"{key}_truth"])
        return None if not t else 100.0 * s / t
    return s


def honesty_row(errs: Sequence[float], sigs: Sequence[float]) -> list[Any]:
    z = [e / s for e, s in zip(errs, sigs, strict=True) if s > 0]
    n = len(z)
    r_e, r_s = rms(errs), rms(sigs)
    return [
        n,
        fmt(r_e, 4),
        fmt(r_s, 4),
        fmt(None if not r_s else r_e / r_s, 3),
        fmt(rms(z), 3),
        pct(sum(1 for x in z if abs(x) < 1), n),
        pct(sum(1 for x in z if abs(x) < 2), n),
    ]


def table_honesty_total(shots: list[dict[str, str]], out: Path | None) -> None:
    rows = []
    for d in ("0.70", "0.50"):
        for p in PROFILES:
            for key in KEYS:
                errs, sigs = [], []
                for r in shots:
                    if r["profile"] != p or dist(r["distance_m"]) != d or r["two_cameras"] != "yes":
                        continue
                    e, s = err_of(r, key), sig_of(r, key)
                    if e is None or s is None:
                        continue
                    errs.append(e)
                    sigs.append(s)
                rows.append([d, p, SHORT[key], *honesty_row(errs, sigs)])
    write(
        out,
        "honesty_total",
        [
            "distance_m",
            "profile",
            "value",
            "shots",
            "rms_error",
            "rms_sigma",
            "ratio",
            "rms_z",
            "pct_below_1_sigma",
            "pct_below_2_sigma",
        ],
        rows,
    )


def strict_pass(r: dict[str, str], limit: dict[str, float]) -> bool:
    """The strict rule with other measured limits of the uncertainty (a calculation from the
    table: the status of each value is `measured` with the new limits if its only reason is
    `sigma`)."""
    if r["two_cameras"] != "yes" or r["inside_a"] != "yes":
        return False
    for k in KEYS:
        if r[f"{k}_status"] == "measured":
            continue
        rs = reasons(r, k)
        if rs != ["sigma"] or sigma_over(r, k, limit):
            return False
    return True


def table_limit(shots: list[dict[str, str]], out: Path | None) -> None:
    rows = []
    for hla_limit in (0.25, 0.30, 0.35, 0.40, 0.50):
        limit = dict(LIMIT_M, hla_deg=hla_limit)
        for d in ("0.70", "0.50"):
            for p in PROFILES:
                for s in SETS:
                    rs = [
                        r
                        for r in shots
                        if r["profile"] == p and dist(r["distance_m"]) == d and r["set"] == s
                    ]
                    now = sum(1 for r in rs if r["inside_b"] == "yes")
                    new = [r for r in rs if strict_pass(r, limit)]
                    gained = [r for r in new if r["inside_b"] != "yes"]
                    worst = max((abs(num(r["hla_deg_error"]) or 0.0) for r in gained), default=None)
                    rows.append(
                        [
                            fmt(hla_limit, 2),
                            d,
                            p,
                            s,
                            len(rs),
                            now,
                            len(new),
                            len(gained),
                            fmt(worst, 3),
                        ]
                    )
    write(
        out,
        "limit_option",
        [
            "hla_limit_deg",
            "distance_m",
            "profile",
            "set",
            "shots",
            "pass_now",
            "pass_calculated",
            "recovered",
            "max_abs_hla_error_recovered_deg",
        ],
        rows,
    )


# ---------------------------------------------------------------- collect.py data


def read_jsonl(paths: Sequence[str]) -> list[dict[str, Any]]:
    out = []
    for p in paths:
        with open(p, encoding="utf-8") as fh:
            out += [json.loads(line) for line in fh if line.strip()]
    for s in out:
        s["profile"] = "study-7" if s["folder"].endswith("study-7") else "study"
        s["set_name"] = s["set"].rsplit("-study", 1)[0]
        s["d"] = dist(s["distance_m"])
    return out


def is_two(s: dict[str, Any]) -> bool:
    return s.get("fit", {}).get("method") == "stereo" and s.get("fit", {}).get("status") == "ok"


def fit_positions(s: dict[str, Any]) -> list[dict[str, Any]]:
    return [p for p in s["positions"] if p.get("in_fit")]


def geom(s: dict[str, Any]) -> dict[str, float | None]:
    """The geometry of the positions of the fit: the count, the time span, the path length,
    the mean range from camera A, the mean angle between the two lines of sight, the mean
    stated depth uncertainty (Z of the unit frame) and the errors against the truth of the
    synthetic images."""
    ps = fit_positions(s)
    if not ps:
        return {}
    ts = [p["t_us"] for p in ps]
    xs = [p["p_mm"] for p in ps]
    span = (max(ts) - min(ts)) / 1000.0
    path = math.dist(xs[0], xs[-1]) if len(xs) > 1 else 0.0
    zs = [p["err_mm"][2] for p in ps if p.get("err_mm")]
    cerr = []
    csig = []
    for p in ps:
        for im in p["images"].values():
            if im.get("dx") is not None:
                cerr += [im["dx"], im["dy"]]
            if im.get("csig") is not None:
                csig.append(im["csig"])
    return {
        "n": len(ps),
        "span_ms": span,
        "path_mm": path,
        "range_m": sum(p["range_m"] for p in ps) / len(ps),
        "gamma_deg": sum(p["gamma_deg"] for p in ps) / len(ps),
        "sd_z_mm": sum(p["sd_mm"][2] for p in ps) / len(ps),
        "err_z_rms_mm": rms(zs),
        "centre_err_rms_px": rms(cerr),
        "csig_mean_px": sum(csig) / len(csig) if csig else None,
    }


def again(s: dict[str, Any], floor: float, sigma: float | None = None) -> dict[str, Any] | None:
    """The result of steps 3 to 5 again (collect.py) with this floor, and with the detector
    uncertainty replaced by ``sigma`` (``None``: the detector uncertainty of the run)."""
    for a in s.get("again", []):
        sg = a.get("sigma_px")
        if (
            abs(a["floor_px"] - floor) < 1e-9
            and ((sg is None) == (sigma is None))
            and (sigma is None or abs(sg - sigma) < 1e-9)
        ):
            return a
    return None


#: The variants of the calculation of option (a): (name, floor, sigma).
VARIANTS = (
    ("floor 0.25 (the run)", 0.25, None),
    ("floor 0.15", 0.15, None),
    ("floor 0.10", 0.10, None),
    ("floor 0.05", 0.05, None),
    ("no floor", 0.0, None),
    ("fixed 0.10 px", 0.0, 0.10),
    ("fixed 0.05 px", 0.0, 0.05),
)


def table_terms(
    data: list[dict[str, Any]], shots: dict[tuple, dict[str, str]], out: Path | None
) -> None:
    """The terms of the HLA uncertainty for a sample: at 0.7 m, `full-driver` and `tee-offset`,
    both profiles, the 3 shots with the largest HLA uncertainty and 2 shots near the median."""
    rows = []
    for p in PROFILES:
        for st in ("full-driver", "tee-offset"):
            group = [
                s
                for s in data
                if s["profile"] == p
                and s["set_name"] == st
                and s["d"] == "0.70"
                and is_two(s)
                and s.get("terms")
            ]
            group.sort(key=lambda s: s["terms"]["hla_sigma"])
            if not group:
                continue
            mid = len(group) // 2
            pick = [group[mid - 1], group[mid], *group[-3:]]
            for s in pick:
                t, g = s["terms"], geom(s)
                hv = s["values"]["hla_deg"]
                err = None if hv.get("value") is None else hv["value"] - s["truth"]["hla_deg"]
                a05 = again(s, 0.0, 0.05)
                rows.append(
                    [
                        p,
                        st,
                        s["record"],
                        fmt(s["truth"]["ball_speed_mps"], 1),
                        g["n"],
                        s["flashes_after"],
                        s["flashes_after_both"],
                        fmt(g["span_ms"], 2),
                        fmt(g["path_mm"], 0),
                        fmt(g["range_m"], 3),
                        fmt(g["gamma_deg"], 1),
                        fmt(g["sd_z_mm"], 3),
                        fmt(g["err_z_rms_mm"], 3),
                        fmt(g["csig_mean_px"], 3),
                        fmt(g["centre_err_rms_px"], 3),
                        fmt(t["hla_fit"], 3),
                        fmt(t["aim"], 2),
                        fmt(t["tilt"], 3),
                        fmt(t["hla_sigma"], 3),
                        hv.get("status"),
                        fmt(err, 3),
                        fmt(None if a05 is None else a05.get("hla_fit"), 3),
                    ]
                )
    write(
        out,
        "terms_sample",
        [
            "profile",
            "set",
            "record",
            "speed_mps",
            "n_fit",
            "flashes_after_impact",
            "visible_both",
            "span_ms",
            "path_mm",
            "range_m",
            "gamma_deg",
            "stated_sd_z_mm",
            "synthetic_err_z_rms_mm",
            "detector_sigma_px",
            "synthetic_centre_err_rms_px",
            "hla_fit_deg",
            "aim_deg",
            "tilt_deg",
            "hla_sigma_deg",
            "hla_status",
            "hla_error_deg",
            "hla_fit_fixed_0.05_px_deg",
        ],
        rows,
    )


def table_honesty_fit(data: list[dict[str, Any]], out: Path | None) -> None:
    """The error against the truth, compared with the stated uncertainty of the fit (without the
    aim and the level, which have no error in the synthetic sessions) and with the total."""
    rows = []
    for d in ("0.70", "0.50"):
        for p in PROFILES:
            for key, fitkey in (
                ("hla_deg", "hla_fit"),
                ("vla_deg", "vla_fit"),
                ("ball_speed_mps", "speed_fit"),
            ):
                errs, sigs = [], []
                for s in data:
                    if s["profile"] != p or s["d"] != d or not is_two(s):
                        continue
                    v = s["values"][key].get("value")
                    if v is None:
                        continue
                    t = s["truth"][key]
                    if key == "ball_speed_mps":
                        e = 100.0 * (v - t) / t
                        sg = s["fit"]["speed_fit"]
                        sg = None if sg is None else 100.0 * sg / t
                    else:
                        e = v - t
                        sg = s["terms"][fitkey]
                    if sg is None or sg <= 0:
                        continue
                    errs.append(e)
                    sigs.append(sg)
                rows.append([d, p, SHORT[key], "fit only", *honesty_row(errs, sigs)])
    write(
        out,
        "honesty_fit",
        [
            "distance_m",
            "profile",
            "value",
            "sigma",
            "shots",
            "rms_error",
            "rms_sigma",
            "ratio",
            "rms_z",
            "pct_below_1_sigma",
            "pct_below_2_sigma",
        ],
        rows,
    )


Binner = tuple[str, Callable[[dict[str, Any]], float | None], Sequence[tuple[float, float, str]]]


def table_honesty_bins(
    data: list[dict[str, Any]], tees: dict[tuple, tuple[float, float]], out: Path | None
) -> None:
    inf = math.inf
    binners: list[Binner] = [
        (
            "stated HLA sigma (fit), deg",
            lambda s: s["terms"]["hla_fit"],
            [
                (0, 0.1, "below 0.10"),
                (0.1, 0.15, "0.10 to 0.15"),
                (0.15, 0.2, "0.15 to 0.20"),
                (0.2, 0.23, "0.20 to 0.23"),
                (0.23, inf, "0.23 or more"),
            ],
        ),
        (
            "ball speed, m/s",
            lambda s: s["truth"]["ball_speed_mps"],
            [
                (0, 40, "below 40"),
                (40, 55, "40 to 55"),
                (55, 65, "55 to 65"),
                (65, inf, "65 or more"),
            ],
        ),
        (
            "positions in the fit",
            lambda s: geom(s).get("n"),
            [(0, 3.5, "2 or 3"), (3.5, 4.5, "4"), (4.5, 5.5, "5"), (5.5, inf, "6")],
        ),
        (
            "tee X, mm",
            lambda s: tees.get(key_of(s), (None, None))[0],
            [
                (-inf, -40, "below -40"),
                (-40, 0, "-40 to 0"),
                (0, 40, "0 to 40"),
                (40, inf, "40 or more"),
            ],
        ),
        (
            "tee Y, mm",
            lambda s: tees.get(key_of(s), (None, None))[1],
            [
                (-inf, -25, "below -25"),
                (-25, 0, "-25 to 0"),
                (0, 25, "0 to 25"),
                (25, inf, "25 or more"),
            ],
        ),
    ]
    rows = []
    for d in ("0.70", "0.50"):
        for name, fn, bins in binners:
            for lo, hi, label in bins:
                errs, sigs, tot = [], [], []
                for s in data:
                    if s["d"] != d or not is_two(s) or s["values"]["hla_deg"].get("value") is None:
                        continue
                    if name.startswith("tee") and s["set_name"] != "tee-offset":
                        continue
                    x = fn(s)
                    if x is None or not (lo <= x < hi):
                        continue
                    errs.append(s["values"]["hla_deg"]["value"] - s["truth"]["hla_deg"])
                    sigs.append(s["terms"]["hla_fit"])
                    tot.append(s["terms"]["hla_sigma"])
                rows.append(
                    [d, name, label, *honesty_row(errs, sigs), sum(1 for t in tot if t > 0.25)]
                )
    write(
        out,
        "honesty_bins",
        [
            "distance_m",
            "bin_of",
            "bin",
            "shots",
            "rms_error_deg",
            "rms_fit_sigma_deg",
            "ratio",
            "rms_z",
            "pct_below_1_sigma",
            "pct_below_2_sigma",
            "shots_hla_sigma_over_0.25",
        ],
        rows,
    )


def key_of(s: dict[str, Any]) -> tuple:
    return (s["profile"], s["d"], s["set_name"], int(s["record"]))


def table_depends(data: list[dict[str, Any]], out: Path | None) -> None:
    """The stated HLA uncertainty (total and fit) against the set, the profile and the count of
    positions, with the geometry."""
    rows = []
    for d in ("0.70", "0.50"):
        for p in PROFILES:
            for st in SETS:
                g = [
                    s
                    for s in data
                    if s["d"] == d
                    and s["profile"] == p
                    and s["set_name"] == st
                    and is_two(s)
                    and s.get("terms")
                ]
                if not g:
                    continue
                fits = [s["terms"]["hla_fit"] for s in g]
                gs = [geom(s) for s in g]
                nc = Counter(x["n"] for x in gs)
                rows.append(
                    [
                        d,
                        p,
                        st,
                        len(g),
                        fmt(sum(s["truth"]["ball_speed_mps"] for s in g) / len(g), 1),
                        fmt(sum(x["n"] for x in gs) / len(gs), 2),
                        " ".join(f"{k}:{nc[k]}" for k in sorted(nc)),
                        fmt(sum(x["path_mm"] for x in gs) / len(gs), 0),
                        fmt(sum(x["range_m"] for x in gs) / len(gs), 3),
                        fmt(sum(x["sd_z_mm"] for x in gs) / len(gs), 3),
                        fmt(quantile(fits, 0.5), 3),
                        fmt(quantile(fits, 0.95), 3),
                        fmt(max(fits), 3),
                        sum(1 for s in g if s["terms"]["hla_sigma"] > 0.25),
                    ]
                )
    write(
        out,
        "depends_set",
        [
            "distance_m",
            "profile",
            "set",
            "two_camera_shots",
            "mean_speed_mps",
            "mean_n_fit",
            "n_fit_counts",
            "mean_path_mm",
            "mean_range_m",
            "mean_stated_sd_z_mm",
            "hla_fit_median_deg",
            "hla_fit_p95_deg",
            "hla_fit_max_deg",
            "hla_sigma_over_0.25",
        ],
        rows,
    )
    # By the count of positions and the profile (0.7 m, all sets).
    rows = []
    for d in ("0.70", "0.50"):
        for p in PROFILES:
            by: dict[int, list] = defaultdict(list)
            for s in data:
                if s["d"] == d and s["profile"] == p and is_two(s) and s.get("terms"):
                    by[geom(s)["n"]].append(s)
            for n in sorted(by):
                g = by[n]
                fits = [s["terms"]["hla_fit"] for s in g]
                gs = [geom(s) for s in g]
                rows.append(
                    [
                        d,
                        p,
                        n,
                        len(g),
                        fmt(sum(s["truth"]["ball_speed_mps"] for s in g) / len(g), 1),
                        fmt(sum(x["path_mm"] for x in gs) / len(gs), 0),
                        fmt(quantile(fits, 0.5), 3),
                        fmt(max(fits), 3),
                        sum(1 for s in g if s["terms"]["hla_sigma"] > 0.25),
                    ]
                )
    write(
        out,
        "depends_n",
        [
            "distance_m",
            "profile",
            "n_fit",
            "two_camera_shots",
            "mean_speed_mps",
            "mean_path_mm",
            "hla_fit_median_deg",
            "hla_fit_max_deg",
            "hla_sigma_over_0.25",
        ],
        rows,
    )


def sigma_only(r: dict[str, str]) -> bool:
    """A shot of `shots.csv` that fails the strict rule only because of the uncertainty: a
    two-camera result inside the three targets, each value not `measured` has `sigma` as its
    only reason."""
    if r["two_cameras"] != "yes" or r["inside_a"] != "yes":
        return False
    est = [k for k in KEYS if r[f"{k}_status"] != "measured"]
    return bool(est) and all(reasons(r, k) == ["sigma"] for k in est)


def passes(s: dict[str, Any], a: dict[str, Any] | None) -> bool:
    """The strict rule for a result of steps 3 to 5 again."""
    if (
        a is None
        or a.get("method") != "stereo"
        or a.get("fit_status") != "ok"
        or a.get("hla") is None
    ):
        return False
    if any(a["status"][k] != "measured" for k in KEYS):
        return False
    t = s["truth"]
    eb = 100 * abs(a["speed"] - t["ball_speed_mps"]) / t["ball_speed_mps"]
    return eb < 1.0 and abs(a["vla"] - t["vla_deg"]) < 0.5 and abs(a["hla"] - t["hla_deg"]) < 0.5


def table_floor(
    data: list[dict[str, Any]], shots: dict[tuple, dict[str, str]], out: Path | None
) -> None:
    """Option (a), a calculation: steps 3 to 5 again with another uncertainty of the ball
    centres, on the same association. A shot passes if it is a two-camera result, the three
    errors are inside the targets, and the three statuses of the quality step (section 10.3
    with the causes) are `measured`. The flags of the run that are not causes do not limit
    these three values (`few_ball_images` without `ambiguous`, `saturated`, the warnings).
    "worst": the largest error of a `measured` value, in targets (error / target)."""
    rows = []
    for d in ("0.70", "0.50"):
        for p in PROFILES:
            for st in SETS:
                g = [s for s in data if s["d"] == d and s["profile"] == p and s["set_name"] == st]
                if not g:
                    continue
                now = sum(1 for s in g if shots[key_of(s)]["inside_b"] == "yes")
                row = [d, p, st, len(g), now]
                for _name, fl, sg in VARIANTS:
                    n_pass, n_other, worst = 0, 0, 0.0
                    for s in g:
                        a = again(s, fl, sg)
                        r = shots[key_of(s)]
                        if passes(s, a):
                            # Counted only if the run failed for the uncertainty alone (or
                            # passed). A shot whose cause of the run (for example
                            # `radius_contradiction`) is gone in the calculation is counted
                            # apart: a smaller uncertainty makes the reprojection gate of
                            # step 3 remove the wrong pair; that is not a correct status.
                            if r["inside_b"] == "yes" or sigma_only(r):
                                n_pass += 1
                            else:
                                n_other += 1
                        if a is None or a.get("hla") is None or a.get("method") != "stereo":
                            continue
                        t = s["truth"]
                        if a["status"]["hla_deg"] == "measured":
                            worst = max(worst, abs(a["hla"] - t["hla_deg"]) / 0.5)
                        if a["status"]["vla_deg"] == "measured":
                            worst = max(worst, abs(a["vla"] - t["vla_deg"]) / 0.5)
                        if a["status"]["ball_speed_mps"] == "measured":
                            worst = max(
                                worst,
                                100 * abs(a["speed"] - t["ball_speed_mps"]) / t["ball_speed_mps"],
                            )
                    row += [n_pass, n_other, fmt(worst, 3)]
                rows.append(row)
    head = ["distance_m", "profile", "set", "shots", "pass_now"]
    for name, _fl, _sg in VARIANTS:
        head += [f"pass, {name}", f"other cause gone, {name}", f"worst, {name}"]
    write(out, "floor_option", head, rows)
    # The honesty of the stated fit uncertainty of the HLA for each variant.
    rows = []
    for d in ("0.70", "0.50"):
        for p in PROFILES:
            for name, fl, sg in VARIANTS:
                errs, sigs, over = [], [], 0
                for s in data:
                    if s["d"] != d or s["profile"] != p:
                        continue
                    a = again(s, fl, sg)
                    if (
                        a is None
                        or a.get("method") != "stereo"
                        or a.get("fit_status") != "ok"
                        or not a.get("hla_fit")
                    ):
                        continue
                    errs.append(a["hla"] - s["truth"]["hla_deg"])
                    sigs.append(a["hla_fit"])
                    over += (a.get("hla_sigma") or 0) > 0.25
                rows.append([d, p, name, *honesty_row(errs, sigs), over])
    write(
        out,
        "floor_honesty",
        [
            "distance_m",
            "profile",
            "variant",
            "shots",
            "rms_error_deg",
            "rms_fit_sigma_deg",
            "ratio",
            "rms_z",
            "pct_below_1_sigma",
            "pct_below_2_sigma",
            "hla_sigma_over_0.25",
        ],
        rows,
    )


def table_chi2(data: list[dict[str, Any]], out: Path | None) -> None:
    """The evidence inside the analysis: the chi-square of the fit per degree of freedom. With
    an honest position covariance its mean is 1; its square root is the ratio of the scatter of
    the positions about the path to the stated scatter."""
    rows = []
    for d in ("0.70", "0.50"):
        for p in PROFILES:
            c = [
                s["fit"]["chi2_per_dof"]
                for s in data
                if s["d"] == d
                and s["profile"] == p
                and is_two(s)
                and s["fit"].get("chi2_per_dof") is not None
            ]
            med = quantile(c, 0.5)
            rows.append(
                [
                    d,
                    p,
                    len(c),
                    fmt(sum(c) / len(c) if c else None, 4),
                    fmt(med, 4),
                    fmt(quantile(c, 0.95), 4),
                    fmt(max(c) if c else None, 3),
                    fmt(None if med is None else math.sqrt(med), 3),
                    sum(1 for x in c if x > 1.0),
                ]
            )
    write(
        out,
        "fit_chi2",
        [
            "distance_m",
            "profile",
            "fits",
            "mean_chi2_per_dof",
            "median",
            "p95",
            "max",
            "sqrt_median",
            "fits_over_1",
        ],
        rows,
    )


def table_centres(data: list[dict[str, Any]], out: Path | None) -> None:
    """The error against the truth (synthetic images) of the ball centres and of the depth of
    the positions of the fit,
    against the uncertainty that the detector reports and the floor. Only the two-camera shots
    without a cause of the quality step for the ball values (a cause such as
    `radius_contradiction` or an ambiguous association marks positions that are wrong by
    design). A centre with an error of more than 2 px is counted apart (`excluded`): such an
    image is not the image of that flash in the truth."""
    rows = []
    for d in ("0.70", "0.50"):
        for p in PROFILES:
            e, sg, ez, sz, excl, shots_n = [], [], [], [], 0, 0
            for s in data:
                if s["d"] != d or s["profile"] != p or not is_two(s):
                    continue
                if any(c in CAUSE_KEYS for c in s["causes"]):
                    continue
                shots_n += 1
                for ps in fit_positions(s):
                    bad = False
                    for im in ps["images"].values():
                        if im.get("dx") is None:
                            continue
                        if max(abs(im["dx"]), abs(im["dy"])) > 2.0:
                            excl += 1
                            bad = True
                            continue
                        e += [im["dx"], im["dy"]]
                        sg.append(im["csig"])
                    if ps.get("err_mm") and not bad:
                        ez.append(ps["err_mm"][2])
                        sz.append(ps["sd_mm"][2])
            rows.append(
                [
                    d,
                    p,
                    shots_n,
                    len(sg),
                    excl,
                    fmt(rms(e), 3),
                    fmt(quantile([abs(x) for x in e], 0.95), 3),
                    fmt(max((abs(x) for x in e), default=None), 3),
                    fmt(quantile(sg, 0.5), 3),
                    pct(sum(1 for x in sg if x > 0.25), len(sg)),
                    fmt(max(sg, default=None), 3),
                    len(ez),
                    fmt(rms(ez), 3),
                    fmt(rms(sz), 3),
                    fmt(None if not sz else rms(ez) / rms(sz), 3),
                ]
            )
    write(
        out,
        "centres",
        [
            "distance_m",
            "profile",
            "shots",
            "images",
            "excluded_over_2px",
            "centre_err_rms_px",
            "centre_err_p95_px",
            "centre_err_max_px",
            "detector_sigma_median_px",
            "pct_detector_sigma_over_floor",
            "detector_sigma_max_px",
            "positions",
            "depth_err_rms_mm",
            "stated_depth_sd_rms_mm",
            "ratio",
        ],
        rows,
    )


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=None, help="the folder of the CSV files (default: print only)")
    ap.add_argument("--shots", nargs="*", default=[], help="the files of collect.py")
    args = ap.parse_args(argv)
    out = Path(args.out) if args.out else None
    shots = read_shots()
    table_causes(shots, out)
    table_honesty_total(shots, out)
    table_limit(shots, out)
    if args.shots:
        data = read_jsonl(args.shots)
        by_key = {
            (r["profile"], dist(r["distance_m"]), r["set"], int(r["record"])): r for r in shots
        }
        tees = {
            k: (1000 * (num(r["tee_x_m"]) or 0.0), 1000 * (num(r["tee_y_m"]) or 0.0))
            for k, r in by_key.items()
        }
        # The run must give the values of the committed table.
        diff = 0
        for s in data:
            r = by_key[key_of(s)]
            for k in KEYS:
                v, st = s["values"][k].get("status"), r[f"{k}_status"]
                if v != st:
                    diff += 1
        print(f"\nShots of collect.py: {len(data)}; status different from shots.csv: {diff}")
        table_terms(data, by_key, out)
        table_honesty_fit(data, out)
        table_honesty_bins(data, tees, out)
        table_depends(data, out)
        table_centres(data, out)
        table_floor(data, by_key, out)
        table_chi2(data, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
