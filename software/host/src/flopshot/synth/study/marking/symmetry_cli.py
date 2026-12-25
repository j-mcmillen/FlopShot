"""``python -m flopshot.synth.study.marking.symmetry_cli``: the study of the near-symmetries of
the pattern ``a1`` (issue #305; ball-marking-pattern.md section 6.1).

Run in ``software/host`` with ``OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1``::

    S="uv run python -m flopshot.synth.study.marking.symmetry_cli"
    $S all --out <folder> --sessions <folder of the rendered sessions> --workers 4

``all`` runs the parts below, one after the other; each part is also a command of its own:

- ``turns``: the wrong orientations with the highest scores over all views (``symmetry``):
  ``views.csv`` (one row for each image) and ``turns.csv`` (one row for each wrong orientation
  with a margin of less than ``symmetry.MARGIN_MAX``).
- ``candidates``: the same for other dot patterns (``--patterns``; a name of the pattern study,
  or ``a1-minus:3,9`` for ``a1`` without the dots 3 and 9):
  ``candidate_views.csv`` and ``candidate_turns.csv``.
- ``mix``: the fit of the spin when a part of the images is wrong: ``mix.csv``.
- ``tracker``: the real spin step on rendered images, also with a wrong anchor: ``tracker.csv``.
- ``anchors``: how often the search of an anchor loses the true orientation: ``anchors.csv``.
- ``known``: the cases of issue #305 that are not in the sessions of the benchmark:
  ``known_images.csv`` and ``known_shots.csv``. It renders them into ``--render`` (default: a
  temporary folder).
- ``records``: each record of ``--sessions`` (the sessions of ``flopshot-benchmark-v8 --part
  full``, only read): ``record_images.csv`` and ``record_shots.csv``.
- ``delay``: the same records with the sound delay of the microphone and an error of it:
  ``delay_shots.csv``. ``all`` without ``--sessions`` does not run ``records`` and ``delay``.
- ``tables``: ``symmetry.md`` from the files of the folder (``all`` runs it at the end).

``--size test`` is a very small run for the tests (0.5 m only). ``--seed`` changes
the views, the shots and the noise. The results do not depend on ``--workers`` (the times do).
"""

from __future__ import annotations

import argparse
import csv
import math
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.analysis import orientation as ori
from flopshot.benchmark.vision8 import ORIENT_MAX_DEG, ORIENT_P95_MAX_DEG
from flopshot.core.checks import SPEED_OF_SOUND_M_S
from flopshot.synth.study.marking import measure as ms
from flopshot.synth.study.marking import symmetry as sy
from flopshot.synth.study.marking import symmetry_shots as ss

PARTS = ("turns", "candidates", "mix", "tracker", "anchors", "known", "records", "delay", "tables")
#: Size: views of a1, views of the candidates, tries of the mix, shots of the tracker (for each
#: family, kind and distance), views of the anchors.
SIZES: dict[str, tuple[int, int, int, int, int]] = {
    "test": (1, 1, 1, 1, 2),
    "full": (400, 60, 10, 50, 4000),
}
#: The errors of the sound delay of the size ``test`` (``None``: no sound delay).
TEST_DELAY_ERRORS_US = (None, 0.0, -1000.0)
#: The parts that read the rendered sessions of ``--sessions``.
SESSION_PARTS = ("records", "delay")
#: The dot patterns of the comparison. ``a1-6large`` is the control: section 6 of the document
#: found that it is ambiguous, thus the search of this study must find it too.
CANDIDATES = ("a1-small", "a1-12", "a1-6large")


# ---------------------------------------------------------------- the tables


def _table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + " --- |" * len(head)]
    out += ["| " + " | ".join("-" if v == "" else str(v) for v in r) + " |" for r in rows]
    return [*out, ""]


def _read(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _typed(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    """The numbers of a CSV file as numbers (an empty field stays a text)."""

    def one(v: str) -> Any:
        try:
            return float(v)
        except ValueError:
            return v

    return [{k: one(v) for k, v in r.items()} for r in rows]


def _pct(n: int, total: int) -> str:
    return f"{n} of {total}" + (f" ({100.0 * n / total:.1f} %)" if total else "")


def view_tables(views: list[dict[str, Any]], turns: list[dict[str, Any]]) -> list[str]:
    """The summary and the near-symmetries of each pattern."""
    if not views:
        return []
    out = ["### The margin against the best wrong orientation", ""]
    rows = []
    for s in sy.summary_rows(views):
        rows.append(
            [
                s["pattern"],
                s["kind"],
                f"{s['distance_m']:g} m",
                s["images"],
                f"{s['marks_median']:g} / {s['marks_min']}",
                f"{s['margin_median']:.3f}",
                f"{s['margin_p1']:.3f}",
                f"{s['margin_min']:.3f}",
                *(
                    f"{100 * s[k]:.1f} %"
                    for k in ("share_wrong_wins", "share_below_0.05", "share_below_0.10")
                ),
                s["search_wrong_ambiguity"],
                s["search_wrong_search"],
                f"{s['true_err_median_deg']:.2f} / {s['true_err_p95_deg']:.2f}",
            ]
        )
    out += _table(
        [
            "Pattern",
            "Kind",
            "D",
            "Images",
            "Marks in view, median / least",
            "Margin, median",
            "Margin, 1 % value",
            "Margin, least",
            "Wrong one wins",
            "Margin < 0.05",
            "Margin < 0.10",
            "Search wrong: ambiguity",
            "Search wrong: search",
            "Error of the true one, median / 95 % (deg)",
        ],
        rows,
    )
    for name in dict.fromkeys(v["pattern"] for v in views):
        rows = []
        for c in sy.cluster_rows(name, turns)[:15]:
            rows.append(
                [
                    c["turn"],
                    c["angle_deg"],
                    f"{c['axis_lat_deg']:g} / {c['axis_lon_deg']:g}",
                    c["images"],
                    f"{c['ideal']} / {c['real']}",
                    c["images_wrong_wins"],
                    f"{c['score_max']:.3f}",
                    f"{c['margin_median']:.3f}",
                    f"{c['margin_min']:.3f}",
                    f"{c['pair_margin_min']:.3f}",
                    c["matched_dots"],
                ]
            )
        n = sum(1 for v in views if v["pattern"] == name)
        limit = f"{sy.MARGIN_MAX:.2f}"
        out += [f"### The strongest wrong turns of `{name}` (margin < {limit}, {n} images)", ""]
        if not rows:
            out += [f"None: no wrong orientation has a margin of less than {limit}.", ""]
            continue
        out += _table(
            [
                "Turn",
                "Angle (deg)",
                "Axis, latitude / longitude (deg)",
                "Images",
                "Ideal / real",
                "Wrong one wins",
                "Largest wrong score",
                "Margin, median",
                "Margin, least",
                "Margin of the two cameras, least",
                "Dots put on a dot",
            ],
            rows,
        )
    return out


def mix_table(rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return []
    out = ["### The fit of the spin when a part of the images has an extra turn", ""]
    body = []
    for part in dict.fromkeys(r["part"] for r in rows):
        line = [part]
        for n in dict.fromkeys(r["flashes"] for r in rows):
            c = Counter(r["outcome"] for r in rows if r["part"] == part and r["flashes"] == n)
            line.append(f"{c['wrong']} / {c['no spin']} / {sum(c.values())}")
        w = [r for r in rows if r["part"] == part and r["outcome"] == "wrong"]
        chi = [r["chi2_per_dof"] for r in w]
        line.append(f"{np.median(chi):.1f}" if chi else "")
        body.append(line)
    heads = [f"{int(n)} flashes" for n in dict.fromkeys(r["flashes"] for r in rows)]
    note = "Each cell: wrong spin / no spin / tries. The other tries have a right spin."
    return [*out, note, "", *_table(["Turned part", *heads, "chi2 / dof of the wrong"], body)]


def tracker_table(rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return []
    out = ["### The real spin step on rendered images", ""]
    body = []
    for fam in dict.fromkeys(r["family"] for r in rows):
        for mode in ss.MODES:
            s = [r for r in rows if r["family"] == fam and r["mode"] == mode]
            forced = [r for r in s if r["forced_deg"] != ""]
            sc = [r["forced_score"] for r in forced]
            some = [r for r in s if r["used_turned"] > 0]
            off = [r["forced_from_around_deg"] for r in s if r["forced_from_around_deg"] != ""]
            inside = [r["forced_inside_score"] for r in s if r["forced_inside_score"] != ""]
            body.append(
                [
                    fam,
                    mode,
                    len(s),
                    int(sum(r["used"] for r in s)),
                    int(sum(r["used_turned"] for r in s)),
                    sum(r["used_turned"] < r["used"] for r in some),
                    len(forced) if mode != "natural" else "",
                    f"{np.median(sc):.2f} / {max(sc):.2f}" if sc else "",
                    f"{max(off):.0f} / {max(inside):.2f}" if inside else "",
                    sum(r["forced_used"] == "True" for r in forced) if mode != "natural" else "",
                    sum(r["outcome"] == "right" for r in s),
                    sum(r["outcome"] == "no spin" for r in s),
                    sum(r["outcome"] == "wrong" for r in s),
                    sum(r["check_changes"] == "True" for r in s),
                ]
            )
    head = [
        "Shots",
        "Anchor",
        "Tries",
        "Used images",
        "Of them wrong",
        "Shots with mixed orientations",
        "Wrong anchor given",
        "Its score, median / largest",
        "Largest angle from the middle of the region (deg) / largest score inside the region",
        "Wrong anchor used",
        "Right spin",
        "No spin",
        "Wrong spin",
        "Shots that the check changes",
    ]
    return [*out, *_table(head, body)]


def anchor_tables(rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return []
    out = ["### The search of an anchor (one search in one image of `a1`)", ""]
    body = []
    images = [
        (r["kind"], r["distance_m"], r[f"coarse_px_{c}"], r[f"err_{c}_deg"])
        for r in rows
        for c in sy.CAMERAS
    ]
    n_few = 2.0 * ori.COARSE_PIXELS
    groups: list[tuple[str, Callable[[Any], bool]]] = [
        ("all", lambda i: True),
        *((k, lambda i, k=k: i[0] == k) for k in sy.KINDS),
        *((f"{d:g} m", lambda i, d=d: i[1] == d) for d in ms.DISTANCES_M),
        (f"coarse level with {n_few:.0f} pixels or fewer", lambda i: i[2] <= n_few),
        (f"coarse level with more than {n_few:.0f} pixels", lambda i: i[2] > n_few),
    ]
    for name, use in groups:
        sel = [i for i in images if use(i)]
        lost = sum(i[3] > sy.TRUE_DEG for i in sel)
        body.append([name, len(sel), lost, f"{100.0 * lost / len(sel):.2f} %" if sel else ""])
    out += _table(["Images", "Number", "True orientation lost", "Share"], body)
    first = [r for r in rows if r[f"err_{r['first']}_deg"] > sy.TRUE_DEG]
    bad = [r for r in first if r["accepted"] == "True"]
    again = sum(r["err_more_starts_deg"] > sy.TRUE_DEG for r in first)
    out += [
        f"Anchors (views with the two cameras): {len(rows)}. The first image lost the true "
        f"orientation: {len(first)}; the checks accept the wrong anchor: {len(bad)}. With 4 "
        f"times the starts the first image stays wrong: {again} of {len(first)}.",
        "",
    ]
    if bad:
        cols = ("all", "from")
        out += ["The whole shots of the wrong anchors that the checks accept:", ""]
        out += _table(
            [
                "View",
                "Kind",
                "D",
                "Shot",
                "Score",
                "All flashes: spin (wrong / used images; flashes)",
                "From the flash of the view on",
            ],
            [
                [
                    int(r["view"]),
                    r["kind"],
                    f"{r['distance_m']:g} m",
                    f"{r['club']}, {r['spin_rpm']:.0f} RPM",
                    f"{r['score_' + r['first']]:.3f}",
                    *(
                        f"{r[c + '_outcome']} ({r[c + '_turned']}; {r[c + '_flashes_used']})"
                        for c in cols
                    ),
                ]
                for r in bad
            ],
        )
    return out


def known_table(shots: list[dict[str, Any]]) -> list[str]:
    """The shots whose flash numbers are not the true ones, and all known cases."""
    if not shots:
        return []
    body = []
    for s in shots:
        body.append(
            [
                f"{s['profile']} {s['set']} {s['distance_m']:g} m",
                f"{int(s['record'])} ({s['club']}, {s['spin_rpm']:.0f} RPM)",
                f"{s['turn_per_flash_deg']:.1f}",
                s["flash_shift"],
                s["rest_range"],
                s["err_given_max_deg"],
                s["err_true_max_deg"],
                s["check_score"],
                s["check_second"],
                f"{s['rate_err_pct']} / {s['axis_err_deg']}",
                s["mic_flash_shift"],
            ]
        )
    return _table(
        [
            "Session",
            "Record",
            "Turn of the ball in one flash time (deg)",
            "Flash number given less the true one: images",
            "Flashes at rest, range",
            "Largest error, flash given (deg)",
            "Largest error, true flash (deg)",
            "Score of the result, all images",
            "Score of the best other turn",
            "Spin rate (%) / axis (deg) error",
            "Shift with the sound delay",
        ],
        body,
    )


def _shifted(text: str) -> bool:
    """True if a flash number of the shot is not the true one (``symmetry_shots.shift_text``)."""
    return any(not t.startswith("+0:") for t in text.split())


def values_table(shots: list[dict[str, Any]]) -> list[str]:
    """The other values of the shots, without and with the sound delay (both, with ``/``)."""

    def both(s: dict[str, Any], col: str) -> str:
        return " / ".join(str(s[k]) if s[k] != "" else "none" for k in (col, f"mic_{col}"))

    if not shots or "launch_err_us" not in shots[0]:
        return []
    cols = {
        "Launch time (us)": "launch_err_us",
        "Impact time (us)": "impact_err_us",
        "Ball speed (m/s)": "ball_speed_err_mps",
        "VLA (deg)": "vla_err_deg",
        "HLA (deg)": "hla_err_deg",
        "Club speed (m/s)": "club_speed_err_mps",
        "Result": "result",
    }
    return [
        "The errors of the other values of these shots, without / with the sound delay:",
        "",
        *_table(
            ["Session", "Record", *cols, "Flags without the sound delay", "Flags with it"],
            [
                [
                    f"{s['profile']} {s['set']} {s['distance_m']:g} m",
                    f"{int(s['record'])}",
                    *(both(s, c) for c in cols.values()),
                    s["flags"],
                    s["mic_flags"],
                ]
                for s in shots
            ],
        ),
    ]


def _rule4(errs: Sequence[float]) -> bool:
    """Rule 4 of the benchmark for one camera and one distance."""
    p95 = float(np.percentile(errs, 95)) if errs else math.inf
    return p95 <= ORIENT_P95_MAX_DEG and max(errs) <= ORIENT_MAX_DEG


def delay_table(rows: list[dict[str, Any]]) -> list[str]:
    """The flash numbers, the results and rule 4 for each error of the sound delay."""
    if not rows:
        return []
    keys = [(d, c) for d in ms.DISTANCES_M for c in sy.CAMERAS]
    order = sorted(
        dict.fromkeys(r["error_us"] for r in rows), key=lambda e: (e != "none", e == "none" or e)
    )
    body = []
    for e in order:
        sel = [r for r in rows if r["error_us"] == e]
        bad = [r for r in sel if _shifted(r["flash_shift"])]
        seen = [r for r in bad if r["orient_err_a_deg"] != "" or r["orient_err_b_deg"] != ""]
        silent = [r for r in bad if r["result"] == "ok" and r["ambiguous"] == ""]
        n = Counter(r["result"] for r in sel)
        cells, good = [], True
        for d, c in keys:
            errs = [
                float(x)
                for r in sel
                if r["set"] == "spin-placed" and r["distance_m"] == d
                for x in str(r[f"orient_err_{c}_deg"]).split()
            ]
            good = good and _rule4(errs)
            cells.append(f"{np.percentile(errs, 95):.2f} / {max(errs):.2f}" if errs else "")
        launch = [r["launch_err_us"] for r in bad if r["launch_err_us"] != ""]
        body.append(
            [
                "no delay" if e == "none" else f"{e:+.0f}" if e else "0",
                "" if e == "none" else f"{e * 1e-6 * SPEED_OF_SOUND_M_S:+.2f}" if e else "0",
                len(bad),
                len(seen),
                n["ok"],
                n["partial"],
                len(sel) - n["ok"] - n["partial"],
                len(silent),
                f"{min(launch):+.0f} to {max(launch):+.0f}" if launch else "",
                *cells,
                "pass" if good else "fail",
            ]
        )
    delays = sorted({r["true_delay_us"] for r in rows})
    return [
        "### The sound delay of the microphone with an error",
        "",
        f"Shots: {len({(r['profile'], r['set'], r['distance_m'], r['record']) for r in rows})}. "
        f"The true sound delay of the records: {delays[0]:g} us to {delays[-1]:g} us. The error: "
        "the delay that the analysis gets less the true one. Rule 4: the set `spin-placed`, the "
        "orientation against the flash number given (95 % / largest, degrees).",
        "",
        *_table(
            [
                "Error (us)",
                "Error of the microphone distance (m)",
                "Shots with shifted flash numbers",
                "Of them with orientations",
                "Shots `ok`",
                "Shots `partial`",
                "Shots with another result",
                "Shifted, `ok` and no reason",
                "Error of the launch time of the shifted shots (us)",
                *(f"{d:g} m {c.upper()}" for d, c in keys),
                "Rule 4",
            ],
            body,
        ),
    ]


RULE4 = (
    ("as it is (the flash number given)", "err_given_deg"),
    ("with the prototype of the check, the true flash", "err_checked_deg"),
    ("against the true flash", "err_true_deg"),
    ("with the sound delay, the flash number given", "err_mic_deg"),
)


def record_tables(images: list[dict[str, Any]], shots: list[dict[str, Any]]) -> list[str]:
    if not shots:
        return []
    out = ["### The records of the benchmark: the shots with a shifted flash number", ""]
    shifted = [s for s in shots if _shifted(s["flash_shift"])]
    with_images = [s for s in shots if s["flash_shift"]]
    out += [
        f"Shots: {len(shots)}. Shots with moving ball images in the spin step: "
        f"{len(with_images)}. With a shifted flash number: {len(shifted)}.",
        "",
        *known_table(shifted),
        *values_table(shifted),
        "### Rule 4 of the benchmark on these records (set `spin-placed`)",
        "",
    ]
    body = []
    for text, col in RULE4:
        for d in ms.DISTANCES_M:
            for cam in sy.CAMERAS:
                e = [
                    float(r[col])
                    for r in images
                    if r["set"] == "spin-placed"
                    and r["profile"] == "measured"
                    and r["distance_m"] == d
                    and r["camera"] == cam
                    and r[col] != ""
                ]
                if e:
                    p95, mx = float(np.percentile(e, 95)), max(e)
                    word = "pass" if _rule4(e) else "fail"
                    body.append(
                        [text, f"{d:g} m", cam.upper(), len(e), f"{p95:.2f}", f"{mx:.2f}", word]
                    )
    out += _table(
        ["Orientation error", "D", "Camera", "Images", "95 % (deg)", "Largest (deg)", "Rule 4"],
        body,
    )
    # The prototype of the check.
    done = [s for s in shots if s["check_score"] != ""]
    used = [r for r in images if r["err_true_deg"] != ""]
    wrong = [r for r in used if r["err_true_deg"] > sy.TRUE_DEG]
    gap = [s["check_score"] - s["check_second"] for s in done if s["check_second"] != ""]
    gap = [g for g in gap if math.isfinite(g)]
    starts = [s for s in shots if s["starts_turn_deg"] != ""]
    ts = [s["check_time_s"] for s in done]
    t2 = [s["starts_time_s"] for s in starts]
    out += ["### The prototype of the check of the symmetric orientations", ""]
    n_wrong = len({(r["set"], r["distance_m"], r["record"]) for r in wrong})
    n_starts = sum(s["starts_turn_deg"] > sy.TRUE_DEG for s in starts)
    out += _table(
        ["Value", "Number"],
        [
            ["Shots with an orientation", len(done)],
            ["Images with an orientation", len(used)],
            ["Images with a wrong orientation (against the true flash)", len(wrong)],
            ["Shots with a wrong orientation", n_wrong],
            ["Shots that the check changes", sum(s["check_changes"] == "True" for s in done)],
            ["Shots whose anchor changes with 4 times the starts", _pct(n_starts, len(starts))],
            [
                "Score of the result less the best other turn, all images of the shot: "
                "median / least",
                f"{np.median(gap):.3f} / {min(gap):.3f}" if gap else "",
            ],
            [
                "Time of the check for one shot: median / largest (s)",
                f"{np.median(ts):.2f} / {max(ts):.2f}" if ts else "",
            ],
            [
                "Time of the anchor search with 4 times the starts: median / largest (s)",
                f"{np.median(t2):.2f} / {max(t2):.2f}" if t2 else "",
            ],
        ],
    )
    return out


def tables(folder: Path) -> str:
    """``symmetry.md`` from the CSV files of ``folder`` (a file that is not there is skipped)."""

    def get(name: str) -> list[dict[str, Any]]:
        return _typed(_read(folder / name))

    known = get("known_shots.csv")
    out = [
        "# The near-symmetries of the dot patterns: the tables (issue #305)",
        "",
        "Made by `uv run python -m flopshot.synth.study.marking.symmetry_cli tables` from the "
        "CSV files of this folder. Do not edit: make the file again. Definitions: the module "
        "texts of `flopshot.synth.study.marking.symmetry` and `symmetry_shots`. All images are "
        "synthetic (no dimples, no gloss).",
        "",
        *view_tables(get("views.csv"), get("turns.csv")),
        *view_tables(get("candidate_views.csv"), get("candidate_turns.csv")),
        *(["### The other known cases of issue #305", "", *known_table(known)] if known else []),
        *values_table(known),
        *record_tables(get("record_images.csv"), get("record_shots.csv")),
        *delay_table(get("delay_shots.csv")),
        *mix_table(get("mix.csv")),
        *tracker_table(get("tracker.csv")),
        *anchor_tables(get("anchors.csv")),
    ]
    return "\n".join(out).rstrip("\n") + "\n"


# ---------------------------------------------------------------- the command


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m flopshot.synth.study.marking.symmetry_cli",
        description="The near-symmetries of the dot pattern of a marked ball (issue #305).",
    )
    ap.add_argument("part", choices=("all", *PARTS))
    ap.add_argument("--out", type=Path, required=True, help="the folder of the result files")
    ap.add_argument("--size", choices=tuple(SIZES), default="full")
    ap.add_argument("--seed", type=int, default=sy.SEED)
    ap.add_argument("--workers", type=int, default=1, help="processes (1)")
    ap.add_argument(
        "--patterns", default=" ".join(CANDIDATES), help="the candidates, separated by spaces"
    )
    ap.add_argument("--sessions", type=Path, help="the folder of the rendered sessions (read)")
    ap.add_argument("--render", type=Path, help="known: the folder of the rendered cases")
    ap.add_argument("--limit", type=int, help="the first records of each session only")
    return ap


def run_part(part: str, args: argparse.Namespace) -> None:
    out: Path = args.out
    n_views, n_cand, tries, shots, n_anchors = SIZES[args.size]
    seed, workers = args.seed, args.workers
    distances = ms.DISTANCES_M[:1] if args.size == "test" else ms.DISTANCES_M
    if part in ("turns", "candidates"):
        names = ("a1",) if part == "turns" else tuple(args.patterns.split())
        count = n_views if part == "turns" else n_cand
        rows, turns = sy.run_turns(
            names, count=count, distances=distances, seed=seed, workers=workers
        )
        prefix = "" if part == "turns" else "candidate_"
        ms.write_csv(out / f"{prefix}views.csv", sy.VIEW_COLUMNS, rows)
        ms.write_csv(out / f"{prefix}turns.csv", sy.TURN_COLUMNS, turns)
    elif part == "mix":
        small = {"flashes": (4,), "angles": (33.0,)} if args.size == "test" else {}
        rows = ss.run_mix(tries=tries, seed=seed, workers=workers, **small)
        ms.write_csv(out / "mix.csv", ss.MIX_COLUMNS, rows)
    elif part == "tracker":
        rows = ss.run_tracker(count=shots, distances=distances, seed=seed, workers=workers)
        ms.write_csv(out / "tracker.csv", ss.TRACKER_COLUMNS, rows)
    elif part == "anchors":
        rows = ss.run_anchors(count=n_anchors, seed=seed, workers=workers)
        ms.write_csv(out / "anchors.csv", ss.ANCHOR_COLUMNS, rows)
    elif part == "delay":
        errors = TEST_DELAY_ERRORS_US if args.size == "test" else ss.DELAY_ERRORS_US
        rows = ss.run_delay(args.sessions, errors=errors, workers=workers, limit=args.limit)
        ms.write_csv(out / "delay_shots.csv", ss.DELAY_COLUMNS, rows)
    elif part == "tables":
        (out / "symmetry.md").write_text(tables(out), encoding="utf-8", newline="\n")
    else:
        with tempfile.TemporaryDirectory() as temp:
            root = args.sessions
            if part == "known":
                root = args.render or Path(temp)
                cases = ss.KNOWN_CASES[-1:] if args.size == "test" else ss.KNOWN_CASES
                ss.known_records(root, cases)
            images, rows = ss.run_records(root, workers=workers, limit=args.limit)
        prefix = "known" if part == "known" else "record"
        ms.write_csv(out / f"{prefix}_images.csv", ss.IMAGE_COLUMNS, images)
        ms.write_csv(out / f"{prefix}_shots.csv", ss.SHOT_COLUMNS, rows)


def main(
    argv: Sequence[str] | None = None, say: Callable[[str], None] = lambda t: print(t, flush=True)
) -> int:
    ap = parser()
    args = ap.parse_args(argv)
    if args.part in SESSION_PARTS and args.sessions is None:
        ap.error(f"{args.part} needs --sessions")
    args.out.mkdir(parents=True, exist_ok=True)
    for part in PARTS if args.part == "all" else (args.part,):
        if part in SESSION_PARTS and args.sessions is None:
            say(f"{part}: not run (no --sessions)")
            continue
        t0 = time.perf_counter()
        run_part(part, args)
        say(f"{part}: {time.perf_counter() - t0:.0f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
