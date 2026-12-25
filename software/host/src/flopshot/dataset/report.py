"""The HTML report of the statistics: one self-contained page (inline CSS and SVG, no script,
no image file, no link to another file). ``stats.write_report`` writes it.

Charts (horizontal bars, values written next to each bar, a tooltip with ``<title>``):
verdicts (pass / fail / missed), trigger sources, failed checks, and the ball images in a
row after each attempt (columns, or a step line for many attempts, with the target 100).
Each session also has a table of its counts and a table of its records by club and player.

Shot data (issue #92): each session has a chart of the analysis results of its shot records
and a table of the shot data keys (the number of measured and of estimated values, the mean
and the sample standard deviation of the measured values, in the units of the files).
"""

from __future__ import annotations

import html
from collections.abc import Sequence
from datetime import UTC, datetime

from flopshot import __version__
from flopshot.core.checks import CHECKS
from flopshot.dataset.analysis_index import SD_TEXT, key_title, stat_number
from flopshot.dataset.index import RecordSummary, folder_key
from flopshot.dataset.stats import TRIGGER_SOURCES, SessionStats
from flopshot.storage import names

TARGET_IN_A_ROW = 100
#: More attempts than this: the series chart is a step line, not columns.
MAX_COLUMNS = 120

_CSS = """
.viz-root {
  color-scheme: light;
  --surface-1: #ffffff; --surface-2: #f5f5f5; --text-primary: #191919;
  --text-secondary: #666666; --grid: #e0e0e0; --series-1: #257de0;
  --good: #0aac23; --serious: #f18a59; --critical: #dc3c3d;
}
@media (prefers-color-scheme: dark) {
  .viz-root {
    color-scheme: dark;
    --surface-1: #191919; --surface-2: #232323; --text-primary: #efefef;
    --text-secondary: #9c9c9c; --grid: #3a3a3a; --series-1: #338ced;
  }
}
body { margin: 0; font: 14px/1.45 "Segoe UI", system-ui, sans-serif; }
.viz-root { background: var(--surface-1); color: var(--text-primary); padding: 24px 32px; }
h1 { font-size: 22px; margin: 0 0 4px; }
h2 { font-size: 18px; margin: 32px 0 4px; border-top: 1px solid var(--grid); padding-top: 16px; }
h3 { font-size: 14px; margin: 16px 0 4px; color: var(--text-secondary); font-weight: 600; }
.meta { color: var(--text-secondary); margin: 0 0 12px; }
table { border-collapse: collapse; margin: 8px 0; }
th, td { padding: 3px 10px; text-align: right; border-bottom: 1px solid var(--grid); }
th:first-child, td:first-child { text-align: left; }
thead th { color: var(--text-secondary); font-weight: 600; }
.charts { display: flex; flex-wrap: wrap; gap: 8px 32px; }
.chart { margin: 0; }
svg text { fill: var(--text-primary); font: 12px "Segoe UI", system-ui, sans-serif; }
svg text.muted { fill: var(--text-secondary); }
svg .axis { stroke: var(--grid); stroke-width: 1; }
svg .target { stroke: var(--text-secondary); stroke-width: 1; stroke-dasharray: 4 3; }
svg .s1 { fill: var(--series-1); }
svg .line { fill: none; stroke: var(--series-1); stroke-width: 2; stroke-linejoin: round; }
svg .pass { fill: var(--good); }
svg .fail { fill: var(--critical); }
svg .missed { fill: var(--serious); }
.empty { color: var(--text-secondary); font-style: italic; }
"""

_e = html.escape


# ---------------------------------------------------------------- SVG charts


def _bar_path(x: float, y: float, w: float, h: float, r: float = 4.0) -> str:
    """A bar from the baseline at ``x``: square at the baseline, rounded data end."""
    if w <= 0:
        return ""
    r = min(r, w, h / 2)
    return (
        f"M{x:.1f},{y:.1f} h{w - r:.1f} a{r:.1f},{r:.1f} 0 0 1 {r:.1f},{r:.1f} "
        f"v{h - 2 * r:.1f} a{r:.1f},{r:.1f} 0 0 1 {-r:.1f},{r:.1f} h{-(w - r):.1f} z"
    )


def hbar_chart(title: str, items: Sequence[tuple[str, int, str]], unit: str = "") -> str:
    """Horizontal bars: ``items`` = (label, value, CSS class of the bar)."""
    if not items:
        return ""
    label_w, bar_w, value_w, row_h, bar_h = 170, 260, 60, 26, 16
    width = label_w + bar_w + value_w
    height = row_h * len(items) + 8
    top = max((v for _, v, _ in items), default=0) or 1
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{_e(title)}">',
        f'<line class="axis" x1="{label_w}" y1="2" x2="{label_w}" y2="{height - 4}"/>',
    ]
    for k, (label, value, css) in enumerate(items):
        y = 4 + k * row_h
        w = bar_w * value / top
        tip = f"{label}: {value}{unit}"
        parts.append(f"<g><title>{_e(tip)}</title>")
        parts.append(
            f'<text x="{label_w - 8}" y="{y + bar_h - 3}" text-anchor="end">{_e(label)}</text>'
        )
        if w > 0:
            parts.append(
                f'<path class="{_e(css)}" d="{_bar_path(label_w + 1, y, max(w, 2.0), bar_h)}"/>'
            )
        parts.append(f'<text x="{label_w + 1 + w + 6:.1f}" y="{y + bar_h - 3}">{value}</text>')
        parts.append("</g>")
    parts.append("</svg>")
    return _figure(title, "".join(parts))


#: The smallest distance (px) between two value texts of the axis.
TICK_SPACE = 14


def series_chart(title: str, series: Sequence[int], target: int = TARGET_IN_A_ROW) -> str:
    """The value after each attempt: columns (or a step line), a dashed target line."""
    if not series:
        return _figure(title, '<p class="empty">No attempts.</p>')
    left, right, top_pad, bottom = 40, 10, 22, 28
    plot_w, plot_h = 470, 150
    width, height = left + plot_w + right, top_pad + plot_h + bottom
    top = max(max(series), target)
    n = len(series)

    def ypos(v: float) -> float:
        return top_pad + plot_h - plot_h * v / top

    base = ypos(0)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{_e(title)}">',
    ]
    ticks = {0, target // 2, target}
    if ypos(target) - ypos(top) >= TICK_SPACE:  # the top value only with space for its text
        ticks.add(top)
    for tick in sorted(ticks):
        y = ypos(tick)
        parts.append(
            f'<line class="axis" x1="{left}" y1="{y:.1f}" x2="{left + plot_w}" y2="{y:.1f}"/>'
        )
        parts.append(
            f'<text class="muted" x="{left - 6}" y="{y + 4:.1f}" text-anchor="end">{tick}</text>'
        )
    slot = plot_w / n
    if n <= MAX_COLUMNS:
        gap = 2.0 if slot >= 6 else 0.0
        bar = min(24.0, max(slot - gap, 1.0))
        for k, v in enumerate(series):
            x = left + k * slot + (slot - bar) / 2
            h = base - ypos(v)
            parts.append(f"<g><title>attempt {k + 1}: {v}</title>")
            if h > 0:
                r = min(4.0, bar / 2, h)
                parts.append(
                    f'<path class="s1" d="M{x:.1f},{base:.1f} v{-(h - r):.1f} '
                    f"a{r:.1f},{r:.1f} 0 0 1 {r:.1f},{-r:.1f} h{bar - 2 * r:.1f} "
                    f'a{r:.1f},{r:.1f} 0 0 1 {r:.1f},{r:.1f} v{h - r:.1f} z"/>'
                )
            else:
                parts.append(
                    f'<rect x="{x:.1f}" y="{base - 1:.1f}" width="{bar:.1f}" height="1" '
                    'fill="transparent"/>'
                )
            parts.append("</g>")
    else:
        points = []
        for k, v in enumerate(series):
            y = ypos(v)
            points.append(f"{left + k * slot:.1f},{y:.1f} {left + (k + 1) * slot:.1f},{y:.1f}")
        parts.append(
            f'<polyline class="line" points="{" ".join(points)}"><title>'
            f"{n} attempts; last value {series[-1]}</title></polyline>"
        )
    ty = ypos(target)
    parts.append(
        f'<line class="target" x1="{left}" y1="{ty:.1f}" x2="{left + plot_w}" y2="{ty:.1f}"/>'
    )
    parts.append(
        f'<text class="muted" x="{left + plot_w}" y="{ty - 4:.1f}" text-anchor="end">'
        f"target {target}</text>"
    )
    parts.append(
        f'<text class="muted" x="{left}" y="{height - 8}">attempt 1</text>'
        f'<text class="muted" x="{left + plot_w}" y="{height - 8}" text-anchor="end">'
        f"attempt {n}</text>"
    )
    parts.append("</svg>")
    return _figure(title, "".join(parts))


def _hline(css: str, x1: float, x2: float, y: float) -> str:
    return f'<line class="{css}" x1="{x1}" y1="{y:.1f}" x2="{x2}" y2="{y:.1f}"/>'


def _figure(title: str, body: str) -> str:
    return f'<figure class="chart"><h3>{_e(title)}</h3>{body}</figure>'


# ---------------------------------------------------------------- page


def _local(utc: str | None) -> str:
    if not utc:
        return ""
    try:
        dt = datetime.fromisoformat(utc.replace("Z", "+00:00"))
    except ValueError:
        return utc
    return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _count(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _rate(s: SessionStats) -> str:
    return "" if s.detection_rate is None else f"{100 * s.detection_rate:.1f} %"


def _summary_table(stats: Sequence[SessionStats]) -> str:
    head = (
        "Session",
        "Start (local)",
        "Records",
        "Shots",
        "Missed",
        "Attempts",
        "Detection rate",
        "Pass",
        "Fail",
        "Ball images in a row",
        "First-trigger complete",
        "False triggers",
        "Bad captures",
    )
    rows = []
    for s in stats:
        cells = (
            _session_title(s),
            _local(s.session_start_utc),
            s.records,
            s.shots,
            s.missed,
            s.attempts,
            _rate(s),
            s.passed,
            s.failed,
            s.ball_images_in_a_row,
            f"{s.first_trigger_complete} of {s.first_trigger_window}",
            s.false_triggers,
            s.bad_captures,
        )
        rows.append("<tr>" + "".join(f"<td>{_e(str(c))}</td>" for c in cells) + "</tr>")
    return (
        "<table><thead><tr>" + "".join(f"<th>{_e(h)}</th>" for h in head) + "</tr></thead>"
        "<tbody>" + "".join(rows) + "</tbody></table>"
    )


def _counts_table(s: SessionStats) -> str:
    rows = [
        ("Records", s.records),
        ("Shots", s.shots),
        ("Missed shots", s.missed),
        ("Attempts", s.attempts),
        ("Detection rate (shot attempts / attempts)", _rate(s)),
        ("Pass", s.passed),
        ("Fail", s.failed),
        ("No verdict", s.no_verdict),
        ("Real shots (ball in both cameras)", s.real_shots),
        ("Ball images in a row (target 100)", s.ball_images_in_a_row),
        (
            "First-trigger complete sets (target 95 of 100)",
            f"{s.first_trigger_complete} of {s.first_trigger_window}",
        ),
        ("False triggers", s.false_triggers),
        ("Bad captures", s.bad_captures),
        ("Records with reference data", s.reference_records),
        ("Reference data: no reading", s.no_readings),
        ("First record (local)", _local(s.first_utc)),
        ("Last record (local)", _local(s.last_utc)),
    ]
    body = "".join(f"<tr><td>{_e(k)}</td><td>{_e(str(v))}</td></tr>" for k, v in rows)
    return f"<table><tbody>{body}</tbody></table>"


def _labels_table(records: Sequence[RecordSummary]) -> str:
    groups: dict[tuple[str, str], list[int]] = {}
    for r in records:
        key = (r.club or "(not known)", r.player or "(not known)")
        g = groups.setdefault(key, [0, 0, 0, 0])
        g[0] += 1
        if r.kind == names.MISSED:
            g[3] += 1
        elif r.verdict == "pass":
            g[1] += 1
        elif r.verdict == "fail":
            g[2] += 1
    if not groups:
        return ""
    head = "".join(f"<th>{h}</th>" for h in ("Club", "Player", "Records", "Pass", "Fail", "Missed"))
    rows = "".join(
        f"<tr><td>{_e(c)}</td><td>{_e(p)}</td>" + "".join(f"<td>{v}</td>" for v in g) + "</tr>"
        for (c, p), g in sorted(groups.items())
    )
    return f"<h3>Records by club and player</h3><table><thead><tr>{head}</tr></thead>" + (
        f"<tbody>{rows}</tbody></table>"
    )


def _shot_data_table(s: SessionStats) -> str:
    """The shot data of the shot records: the results and one row for each key."""
    data = s.shot_data
    counts = (
        f"Results of the analysis ({s.shots} shot records): {data.results_ok} ok, "
        f"{data.results_partial} partial, {data.results_failed} failed, "
        f"{data.results_none} without a result. Results from one camera: {data.one_camera}."
    )
    head = "".join(
        f"<th>{_e(h)}</th>"
        for h in ("Shot data", "Measured", "Estimated", "Mean (measured)", "SD (measured)")
    )
    rows = "".join(
        f"<tr><td>{_e(key_title(k.key))}</td><td>{k.measured}</td><td>{k.estimated}</td>"
        f"<td>{_e(stat_number(k.key, k.mean))}</td><td>{_e(stat_number(k.key, k.sd))}</td></tr>"
        for k in data.keys
    )
    note = (
        "Measured and Estimated: the number of values with that status. The mean and the SD "
        f"({SD_TEXT}) are of the measured values only; empty: not sufficient values."
    )
    return (
        f'<h3>Shot data</h3><p class="meta">{_e(counts)}</p>'
        f"<table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>"
        f'<p class="meta">{_e(note)}</p>'
    )


def _session_title(s: SessionStats) -> str:
    """The session name, marked if the statistics are of a synthetic session."""
    return f"{s.session_name} (synthetic)" if s.synthetic else s.session_name


def _session_section(s: SessionStats, records: Sequence[RecordSummary]) -> str:
    folder = "" if s.session_folder is None else s.session_folder.name
    verdicts = [
        ("pass", s.passed, "pass"),
        ("fail", s.failed, "fail"),
        ("missed", s.missed, "missed"),
    ]
    known = [t for t in TRIGGER_SOURCES if t in s.trigger_counts]
    other = sorted(set(s.trigger_counts) - set(TRIGGER_SOURCES))
    triggers = [(t, s.trigger_counts[t], "s1") for t in (*known, *other)]
    order = [n for n, _ in CHECKS]
    checks = sorted(
        s.failed_check_counts.items(),
        key=lambda kv: (order.index(kv[0]) if kv[0] in order else len(order), kv[0]),
    )
    failed = [(name, count, "fail") for name, count in checks]
    data = s.shot_data
    results = [
        ("ok", data.results_ok, "pass"),
        ("partial", data.results_partial, "missed"),
        ("failed", data.results_failed, "fail"),
        ("no result", data.results_none, "s1"),
    ]
    charts = [
        hbar_chart("Verdicts", verdicts),
        hbar_chart("Analysis results (shots)", results),
        hbar_chart("Trigger sources (shots)", triggers)
        or _figure("Trigger sources (shots)", '<p class="empty">No shots.</p>'),
        hbar_chart("Failed checks (shots)", failed)
        or _figure("Failed checks (shots)", '<p class="empty">No failed checks.</p>'),
        series_chart("Ball images in a row after each attempt", s.in_a_row_series),
    ]
    return (
        f"<section><h2>{_e(_session_title(s))}</h2>"
        f'<p class="meta">{_e(folder)} &middot; start {_e(_local(s.session_start_utc))}</p>'
        f'<div class="charts">{"".join(charts)}</div>'
        f"<h3>Counts</h3>{_counts_table(s)}{_shot_data_table(s)}{_labels_table(records)}"
        "</section>"
    )


def build_report(
    stats: Sequence[SessionStats],
    records: Sequence[RecordSummary],
    title: str | None = None,
    now: datetime | None = None,
) -> str:
    """The HTML text of the report. ``records``: the records of the statistics (for the
    tables by club and player)."""
    title = title or "FlopShot capture statistics"
    made = (now or datetime.now(UTC)).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    by_session: dict[str, list[RecordSummary]] = {}
    for r in records:
        by_session.setdefault(folder_key(r.session_folder), []).append(r)
    sections = []
    for s in stats:
        if s.session_folder is not None:
            recs = by_session.get(folder_key(s.session_folder), [])
        elif s.synthetic_excluded:
            recs = [r for r in records if not getattr(r, "synthetic", False)]
        else:
            recs = list(records)
        sections.append(_session_section(s, recs))
    total = sum(s.records for s in stats)
    excluded = sum(s.synthetic_excluded for s in stats)
    synthetic = sum(1 for s in stats if s.synthetic)
    note = ""
    if synthetic:
        note += (
            f" {_count(synthetic, 'session')} of synthetic shots (marked): these are not real "
            "shots."
        )
    if excluded:
        note += (
            f" {_count(excluded, 'record')} of synthetic sessions are not in the statistics of "
            "the real sessions."
        )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{_e(title)}</title><style>{_CSS}</style></head>"
        f'<body><main class="viz-root"><h1>{_e(title)}</h1>'
        f'<p class="meta">Made {_e(made)} (local time) by FlopShot {_e(__version__)}. '
        f"{_count(total, 'record')} in {_count(len(stats), 'session')}. "
        "An attempt is a shot started by the radar or the microphone without a false-trigger "
        f"report, or a missed-shot record.{_e(note)}</p>"
        f"{_summary_table(stats)}{''.join(sections)}</main></body></html>\n"
    )
