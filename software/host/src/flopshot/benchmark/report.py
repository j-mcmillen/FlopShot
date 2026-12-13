"""The benchmark report: CSV files and one HTML file (task V2-T5).

Files in the report folder:

- ``shots.csv``: one row for each shot and each value.
- ``summary.csv``: one row for each group (all, set, distance, club) and each value: the
  result against the target and the error statistics.
- ``centres.csv``: one row for each ball centre of the analysis, with the truth (``in_contact``:
  the image is in the contact phase of the club, shot record format section 13.2).
- ``centre_check.csv``: the check of the reported centre uncertainty (vision-design.md
  section 7.3), for all centres and for each set.
- ``calibration.csv`` (only with ``calibration_rows``, the option ``--calibration-cases`` of
  the command): the synthetic cases of the session calibration and the movement check (task
  V3-T8, ``flopshot.calibration.benchmark``).
- ``report.html``: the same results as tables. It opens without a network: no external
  scripts, styles or fonts.

The columns are in software/host/README.md. The same inputs give the same bytes: the files
contain no computer time (only the time that ``created_utc`` gives) and no absolute path. The
text is in Simplified Technical English.
"""

from __future__ import annotations

import csv
import html
import io
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from flopshot import __version__
from flopshot.benchmark.compare import (
    ALL,
    GROUP_KINDS,
    CentreCheck,
    Stats,
    SummaryRow,
    centre_checks,
    summarise,
)
from flopshot.benchmark.runner import BenchmarkRun
from flopshot.benchmark.targets import TARGETS, UNITS, Z_MEAN_RANGE, Z_SD_RANGE
from flopshot.storage.fields import FLASH_KEY

SHOTS_CSV = "shots.csv"
SUMMARY_CSV = "summary.csv"
CENTRES_CSV = "centres.csv"
CENTRE_CHECK_CSV = "centre_check.csv"
CALIBRATION_CSV = "calibration.csv"
REPORT_HTML = "report.html"

#: vision-plan.md section 7, "No second source for a real ball that moves": each report
#: includes this limit.
LIMIT_TEXT = (
    "Limit: synthetic shot data proves the calculations only. The images and the truth come "
    "from a model. A real ball that moves has no second source at this time. A real camera, a "
    "real strobe and a real time error can give errors that this report does not show "
    "(vision plan, section 7)."
)

#: The text of the calibration part of the report (task V3-T8, issue #82).
CALIBRATION_TEXT = (
    "The synthetic cases of task V3-T8 (they do not use the sessions of the report). Limits: "
    "aim, level and +Y axis 0.2 degrees; distance and positions 5 mm; the scale check finds "
    "a scale error of 0.5 percent; the movement check finds a turn of 0.5 degrees with a "
    "background. The rows charuco use a camera calibration that the ChArUco tool calculated "
    "from rendered board pictures; the rows exact use the exact camera calibration. The "
    "columns sigma are the uncertainties that the fixture solver reported."
)

RULES_TEXT = (
    "Rules: only a value with the status measured counts for a target. A result from one "
    "camera only does not count (shot record format, section 12.8). A shot that does not count "
    "stays in the number of shots M. The target is met when N is 95 of 100 or more of M. A "
    "shot without a true value for a key is not in M. The difference of two angles is wrapped "
    "to -180 to +180 degrees."
)


def fmt(v: float | None, digits: int = 6) -> str:
    """A number for a file: ``digits`` significant digits, empty for None."""
    if v is None:
        return ""
    text = f"{v:.{digits}g}"
    return "0" if text == "-0" else text


def fixed(v: float | None, decimals: int = 3) -> str:
    if v is None:
        return ""
    text = f"{v:.{decimals}f}"
    return text[1:] if text.startswith("-") and float(text) == 0.0 else text


def _yes(v: bool | None) -> str:
    return "" if v is None else ("yes" if v else "no")


def _csv(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for row in rows:
        w.writerow(row)
    return buf.getvalue()


SHOTS_HEADER = (
    "set",
    "session",
    "record",
    "club",
    "distance",
    "key",
    "unit",
    "truth",
    "value",
    "uncertainty",
    "status",
    "method",
    "confidence",
    "cameras_used",
    "flags",
    "counts",
    "error",
    "error_pct",
    "target",
    "target_unit",
    "target_error",
    "inside",
    "z",
    "analysis_error",
)


def shots_csv(run: BenchmarkRun) -> str:
    def row(r: Any) -> list[str]:
        t = TARGETS[r.key]
        return [
            r.set_name,
            r.session,
            str(r.record),
            r.club,
            r.distance,
            r.key,
            UNITS[r.key],
            fmt(r.truth),
            fmt(r.value),
            fmt(r.uncertainty),
            r.status,
            r.method or "",
            fmt(r.confidence),
            r.cameras,
            r.flags,
            _yes(r.counts),
            fmt(r.error),
            fmt(r.error_pct),
            fmt(t.limit),
            t.unit,
            fmt(r.target_error),
            _yes(r.inside),
            fmt(r.z),
            r.analysis_error,
        ]

    return _csv(SHOTS_HEADER, (row(r) for r in run.rows))


SUMMARY_HEADER = (
    "group_kind",
    "group",
    "key",
    "target",
    "target_unit",
    "shots",
    "measured",
    "estimated",
    "none",
    "one_camera",
    "failed",
    "counted",
    "inside",
    "required",
    "result",
    "error_mean",
    "error_sd",
    "error_rms",
    "error_p95_abs",
    "error_max_abs",
    "z_mean",
    "z_sd",
    "estimated_count",
    "estimated_error_rms",
)


def summary_csv(summary: Sequence[SummaryRow]) -> str:
    def row(s: SummaryRow) -> list[str]:
        t = TARGETS[s.key]
        return [
            s.group_kind,
            s.group,
            s.key,
            fmt(t.limit),
            t.unit,
            str(s.shots),
            str(s.measured),
            str(s.estimated),
            str(s.none),
            str(s.one_camera),
            str(s.failed),
            str(s.counted),
            str(s.inside),
            str(s.required),
            s.verdict,
            fmt(s.error.mean),
            fmt(s.error.sd),
            fmt(s.error.rms),
            fmt(s.error.p95_abs),
            fmt(s.error.max_abs),
            fmt(s.z.mean),
            fmt(s.z.sd),
            str(s.estimated_error.n),
            fmt(s.estimated_error.rms),
        ]

    return _csv(SUMMARY_HEADER, (row(s) for s in summary))


CENTRES_HEADER = (
    "set",
    "session",
    "record",
    "camera",
    "frame",
    FLASH_KEY,
    "at_rest",
    "truth_x",
    "truth_y",
    "truth_r",
    "truth_centre_x",
    "truth_centre_y",
    "x",
    "y",
    "r",
    "sigma_xy",
    "sigma_r",
    "dx",
    "dy",
    "dr",
    "dcx",
    "dcy",
    "zx",
    "zy",
    "zr",
    "in_contact",
)


def centres_csv(run: BenchmarkRun) -> str:
    def row(c: Any) -> list[str]:
        return [
            c.set_name,
            c.session,
            str(c.record),
            c.camera,
            str(c.frame),
            "" if c.flash is None else str(c.flash),
            _yes(c.at_rest),
            fmt(c.truth_x),
            fmt(c.truth_y),
            fmt(c.truth_r),
            fmt(c.truth_centre_x),
            fmt(c.truth_centre_y),
            fmt(c.x),
            fmt(c.y),
            fmt(c.r),
            fmt(c.sigma_xy),
            fmt(c.sigma_r),
            fmt(c.dx),
            fmt(c.dy),
            fmt(c.dr),
            fmt(c.dcx),
            fmt(c.dcy),
            fmt(c.zx),
            fmt(c.zy),
            fmt(c.zr),
            _yes(c.in_contact),
        ]

    return _csv(CENTRES_HEADER, (row(c) for c in run.centres))


CENTRE_CHECK_HEADER = (
    "set",
    "centres",
    "zx_mean",
    "zx_sd",
    "zy_mean",
    "zy_sd",
    "zr_mean",
    "zr_sd",
    "error_xy_rms",
    "error_r_rms",
    "floor_px",
    "result",
    "suggested_floor_px",
)


def centre_check_csv(checks: Sequence[CentreCheck]) -> str:
    def row(c: CentreCheck) -> list[str]:
        return [
            c.group,
            str(c.centres),
            fmt(c.zx.mean),
            fmt(c.zx.sd),
            fmt(c.zy.mean),
            fmt(c.zy.sd),
            fmt(c.zr.mean),
            fmt(c.zr.sd),
            fmt(c.error_xy.rms),
            fmt(c.error_r.rms),
            fmt(c.floor_px),
            c.verdict,
            fmt(c.suggested_floor_px),
        ]

    return _csv(CENTRE_CHECK_HEADER, (row(c) for c in checks))


# ---------------------------------------------------------------- HTML

_STYLE = """
body { font-family: sans-serif; margin: 1.5em; color: #1a1a1a; }
h1 { font-size: 1.5em; } h2 { font-size: 1.2em; margin-top: 1.6em; }
table { border-collapse: collapse; margin: 0.5em 0 1em 0; }
th, td { border: 1px solid #b0b0b0; padding: 0.2em 0.5em; text-align: left; }
th { background: #ececec; }
td.n { text-align: right; font-variant-numeric: tabular-nums; }
.pass { color: #11631a; font-weight: bold; }
.fail { color: #a11313; font-weight: bold; }
.limit { border: 2px solid #a86b00; padding: 0.5em; background: #fff6e0; }
.note { border-left: 4px solid #6b6b6b; padding-left: 0.5em; }
"""


def _e(text: Any) -> str:
    return html.escape(str(text), quote=True)


def _table(header: Sequence[str], rows: Iterable[Sequence[str]], numeric: set[int]) -> str:
    out = ["<table>", "<tr>" + "".join(f"<th>{_e(h)}</th>" for h in header) + "</tr>"]
    for row in rows:
        cells = []
        for i, cell in enumerate(row):
            cls = ' class="n"' if i in numeric else ""
            if cell in ("pass", "fail"):
                cls = f' class="{cell}"'
            cells.append(f"<td{cls}>{_e(cell)}</td>")
        out.append("<tr>" + "".join(cells) + "</tr>")
    out.append("</table>")
    return "\n".join(out)


_KEY_NAMES = {
    "ball_speed_mps": "Ball speed",
    "vla_deg": "Vertical launch angle",
    "hla_deg": "Horizontal launch angle",
    "club_speed_mps": "Club speed",
    "spin_rate_rpm": "Spin rate",
    "spin_axis_deg": "Spin axis",
}


def _target_table(rows: Sequence[SummaryRow]) -> str:
    header = (
        "Value",
        "Key",
        "Target",
        "Source",
        "N of M shots inside",
        "Necessary",
        "Result",
        "Measured",
        "Estimated",
        "None",
        "One camera",
        "Failed",
    )
    body = []
    for s in rows:
        t = TARGETS[s.key]
        body.append(
            (
                _KEY_NAMES[s.key],
                s.key,
                t.text(),
                t.source,
                s.text(),
                str(s.required),
                s.verdict,
                str(s.measured),
                str(s.estimated),
                str(s.none),
                str(s.one_camera),
                str(s.failed),
            )
        )
    return _table(header, body, {5, 7, 8, 9, 10, 11})


def _stats_cells(s: Stats) -> list[str]:
    return [str(s.n), fixed(s.mean), fixed(s.sd), fixed(s.rms), fixed(s.p95_abs), fixed(s.max_abs)]


def _error_table(rows: Sequence[SummaryRow]) -> str:
    header = (
        "Value",
        "Unit of the error",
        "Counted",
        "Mean",
        "SD",
        "RMS",
        "95 % of |error|",
        "Max |error|",
        "Mean of error / uncertainty",
        "SD of error / uncertainty",
        "Estimated: count",
        "Estimated: RMS",
    )
    body = []
    for s in rows:
        body.append(
            [
                _KEY_NAMES[s.key],
                TARGETS[s.key].unit,
                *_stats_cells(s.error),
                fixed(s.z.mean),
                fixed(s.z.sd),
                str(s.estimated_error.n),
                fixed(s.estimated_error.rms),
            ]
        )
    return _table(header, body, set(range(2, 12)))


def _versions_table(run: BenchmarkRun) -> str:
    header = ("Analysis version", "Settings version", "Detector", "Detector version", "Records")
    body = [(*k, str(n)) for k, n in sorted(run.versions.items())]
    return _table(header, body, {4})


def _sessions_table(run: BenchmarkRun) -> str:
    header = (
        "Session folder",
        "Set",
        "Session id",
        "Generator",
        "Seed",
        "Copy",
        "Shot records",
        "Used",
        "Distance",
        "Result files written",
        "Not used",
    )
    body = []
    for s in run.sessions:
        mark = s.synthetic or {}
        seed = mark.get("seed")
        body.append(
            (
                s.name,
                s.set_name,
                s.session_id,
                s.generator or "not synthetic",
                "" if seed is None else str(seed),
                "yes" if s.copied else "no",
                str(s.records),
                str(s.used),
                ", ".join(s.distances),
                str(s.written),
                "; ".join(s.skipped),
            )
        )
    return _table(header, body, {6, 7, 9})


def _generator_versions(run: BenchmarkRun) -> list[str]:
    seen: set[str] = set()
    for o in run.outcomes:
        g = o.truth.get("generator") or {}
        seen.add(f"{g.get('name', '')} {g.get('version', '')}".strip())
    return sorted(seen)


def _centre_section(run: BenchmarkRun, checks: Sequence[CentreCheck]) -> str:
    parts = ["<h2>Check of the reported centre uncertainty (vision design, section 7.3)</h2>"]
    lo_sd, hi_sd = Z_SD_RANGE
    lo_m, hi_m = Z_MEAN_RANGE
    parts.append(
        "<p>For x, y and r of each ball centre, the benchmark divides the error by the reported "
        f"uncertainty. The standard deviation must be {lo_sd:g} to {hi_sd:g}. The mean must be "
        f"{lo_m:+g} to {hi_m:+g}. The reference is the truth circle of the ball image.</p>"
    )
    if run.contact_images:
        in_contact = sum(1 for c in run.centres if c.in_contact)
        parts.append(
            f"<p>The truth has {run.contact_images} ball images in the contact phase of the "
            "club (the ball on the club face, not on the line of the free flight: "
            "<code>in_contact</code> of <code>truth.json</code>). "
            f"{in_contact} of the ball centres are of these images "
            "(column <code>in_contact</code> of <code>centres.csv</code>). They are in the check "
            "below.</p>"
        )
    if not run.centres:
        parts.append(
            '<p class="note">The analysis gives no ball centres. The benchmark did not do this '
            "check.</p>"
        )
        return "\n".join(parts)
    header = (
        "Set",
        "Centres",
        "Mean x",
        "SD x",
        "Mean y",
        "SD y",
        "Mean r",
        "SD r",
        "RMS error x, y (px)",
        "RMS error r (px)",
        "Floor (px)",
        "Result",
        "Message",
    )
    body = []
    for c in checks:
        body.append(
            (
                c.group,
                str(c.centres),
                fixed(c.zx.mean, 2),
                fixed(c.zx.sd, 2),
                fixed(c.zy.mean, 2),
                fixed(c.zy.sd, 2),
                fixed(c.zr.mean, 2),
                fixed(c.zr.sd, 2),
                fixed(c.error_xy.rms),
                fixed(c.error_r.rms),
                fixed(c.floor_px),
                c.verdict,
                c.text(),
            )
        )
    parts.append(_table(header, body, set(range(1, 11))))
    if run.unmatched_centres:
        parts.append(
            f"<p>{run.unmatched_centres} ball centres have no truth image (a flash number that "
            "the truth does not have, or a ball that is not visible). They are not in the "
            "check.</p>"
        )
    return "\n".join(parts)


def report_html(
    run: BenchmarkRun,
    summary: Sequence[SummaryRow],
    checks: Sequence[CentreCheck],
    created_utc: str | None = None,
    calibration_rows: Sequence[Any] | None = None,
) -> str:
    total = sum(s.records for s in run.sessions)
    out = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        "<title>FlopShot benchmark report</title>",
        f"<style>{_STYLE}</style>",
        "</head>",
        "<body>",
        "<h1>FlopShot benchmark report</h1>",
        f'<p class="limit">{_e(LIMIT_TEXT)}</p>',
        "<h2>Analysis</h2>",
        f"<p>Analysis: {_e(run.analysis.name)}. {_e(run.analysis.note)}</p>",
        f"<p>Benchmark: flopshot {_e(__version__)}. Generator: "
        f"{_e(', '.join(_generator_versions(run)) or 'none')}.</p>",
    ]
    if created_utc:
        out.append(f"<p>Report time: {_e(created_utc)}.</p>")
    out.append(_versions_table(run))
    if run.write_results:
        out.append(
            f"<p>The benchmark wrote {run.written} result files with the origin benchmark.</p>"
        )
    else:
        out.append("<p>The benchmark wrote no result files.</p>")
    out += [
        "<h2>Sessions</h2>",
        f"<p>{len(run.sessions)} sessions, {total} shot records, {len(run.outcomes)} used.</p>",
        _sessions_table(run),
        "<h2>Result against the target: all shots</h2>",
        f'<p class="note">{_e(RULES_TEXT)}</p>',
        _target_table([s for s in summary if s.group_kind == ALL]),
        "<h2>Errors of the counted values: all shots</h2>",
        "<p>The error is the value minus the truth. For a target in percent, the error is in "
        "percent of the truth. Estimated values are apart: they do not count.</p>",
        _error_table([s for s in summary if s.group_kind == ALL]),
    ]
    titles = {"set": "set", "distance": "distance", "club": "club label"}
    for kind in GROUP_KINDS:
        if kind == ALL:
            continue
        mine = [s for s in summary if s.group_kind == kind]
        for group in sorted({s.group for s in mine}):
            rows = [s for s in mine if s.group == group]
            out.append(f"<h2>Result by {titles[kind]}: {_e(group)}</h2>")
            out.append(_target_table(rows))
            out.append(_error_table(rows))
    out.append(_centre_section(run, checks))
    if calibration_rows:
        from flopshot.calibration.benchmark import CALIBRATION_HEADER, calibration_cells

        out.append("<h2>Vision 3: session calibration and movement check (synthetic)</h2>")
        out.append(f"<p>{_e(CALIBRATION_TEXT)}</p>")
        numeric = set(range(4, 15))
        cells = []
        for r in calibration_rows:
            row = calibration_cells(r)
            row[3] = "pass" if r.passed else "fail"
            cells.append(row)
        out.append(_table(CALIBRATION_HEADER, cells, numeric))
    files = [SHOTS_CSV, SUMMARY_CSV, CENTRES_CSV, CENTRE_CHECK_CSV]
    if calibration_rows is not None:
        files.append(CALIBRATION_CSV)
    files.append(REPORT_HTML)
    out += [
        "<h2>Files</h2>",
        "<ul>",
        *(f"<li>{f}</li>" for f in files),
        "</ul>",
        f'<p class="limit">{_e(LIMIT_TEXT)}</p>',
        "</body>",
        "</html>",
        "",
    ]
    return "\n".join(out)


def write_report(
    run: BenchmarkRun,
    out: Path,
    *,
    created_utc: str | None = None,
    calibration_rows: Sequence[Any] | None = None,
) -> list[Path]:
    """Write the report files into ``out`` (made if necessary). Returns the paths."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    summary = summarise(run.outcomes, run.rows)
    checks = centre_checks(run.centres, run.set_names)
    files = {
        SHOTS_CSV: shots_csv(run),
        SUMMARY_CSV: summary_csv(summary),
        CENTRES_CSV: centres_csv(run),
        CENTRE_CHECK_CSV: centre_check_csv(checks),
        REPORT_HTML: report_html(run, summary, checks, created_utc, calibration_rows),
    }
    if calibration_rows is not None:
        from flopshot.calibration.benchmark import calibration_csv

        files[CALIBRATION_CSV] = calibration_csv(calibration_rows)
    paths = []
    for name, text in files.items():
        path = out / name
        path.write_bytes(text.encode("utf-8"))
        paths.append(path)
    return paths


def target_lines(run: BenchmarkRun) -> list[str]:
    """One line for each value: the result against the target for all shots."""
    summary = summarise(run.outcomes, run.rows)
    lines = []
    for s in summary:
        if s.group_kind != ALL:
            continue
        t = TARGETS[s.key]
        lines.append(f"{s.key}: {s.text()} inside the target ({t.text()}): {s.verdict}")
    return lines


__all__ = [
    "CALIBRATION_CSV",
    "CENTRES_CSV",
    "CENTRE_CHECK_CSV",
    "LIMIT_TEXT",
    "REPORT_HTML",
    "SHOTS_CSV",
    "SUMMARY_CSV",
    "report_html",
    "target_lines",
    "write_report",
]
