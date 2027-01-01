"""The HTML report of the triage (issue #420): one page, made from a ``Report`` only.

``report_html`` gives one text. The page has no script, no link to another file and no resource
of a network: the style is in the page and the small images are ``data:`` URIs. The look is the
look of the other reports (``flopshot.dataset.report`` and ``flopshot.dataset.comparison``).

The reader is the builder at the bench, who must find the causes fast. Thus the page has this
sequence for each session:

1. The first failed step of the records, as a table with bars and with links to the records.
   These links are the filter "failed records": the page needs no script for it.
2. The causes over the session. The causes that are most frequently in the first failed step are
   first: a cause of a later step is frequently only an effect (for example the output refuses
   each record with a bad-capture report).
3. The conditions of stages 3, 4 and 5.
4. The records in the sequence of their numbers (as in the bench notes). A record where all the
   steps pass is folded, but not if one of its image files has a problem (``FRAME_FILE``)
   or its radar file is missing (``RADAR_FILE``).

Rules:

- A state is always a text and a sign, not only a colour.
- The marks in the images come from a new run of the detector: the legend of the marks and the
  note at the start of the records say so. They are not in a folded part, because a print does
  not show it.
- Each text goes through ``_t``: a text of a file can contain HTML, or characters that a page
  cannot have.
- The same report gives the same page: no time of now, and the times are UTC as in the files.
- An anchor of a record is ``s<session>-r<number>``, with the sessions from 1. If two records of
  a session have the same number, the second one gets ``s<session>-r<number>-2``, and so on.
"""

from __future__ import annotations

import html
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from flopshot import __version__
from flopshot.analysis.types import SHOT_KEYS
from flopshot.core.checks import CHECKS
from flopshot.dataset.analysis_index import key_title, stat_number
from flopshot.dataset.mic_distance import MicDistance, distance_text, distances_text
from flopshot.triage.model import (
    FAIL,
    NOT_KNOWN,
    PASS,
    STATE_TEXT,
    STEP_MEANING,
    STEP_TITLES,
    STEPS,
    AnalysisFacts,
    CameraFacts,
    Cause,
    Condition,
    RecordTriage,
    Report,
    SessionReport,
    SessionTriage,
    Thumb,
    Times,
    ValueFacts,
)
from flopshot.triage.records import FRAME_FILE, RADAR_FILE
from flopshot.triage.thumbs import KIND_COLOURS, KIND_TEXT

DEFAULT_TITLE = "FlopShot triage report"
MARKS_NOTE = (
    "The balls and the clubs that are marked in the images come from a new run of the detector for "
    "this report, without a calibration. They can differ from the images that the analysis "
    'counted (the numbers "in the analysis"). The steps use only the numbers of the analysis.'
)

_CSS = """
.viz-root {
  color-scheme: light;
  --surface-1: #ffffff; --surface-2: #f5f5f5; --text-primary: #191919;
  --text-secondary: #595959; --grid: #d6d6d6; --link: #1259a8;
  --good: #1a7f37; --serious: #9a4b00; --critical: #c62828; --unknown: #5c5c5c;
}
@media (prefers-color-scheme: dark) {
  .viz-root {
    color-scheme: dark;
    --surface-1: #191919; --surface-2: #232323; --text-primary: #efefef;
    --text-secondary: #ababab; --grid: #3f3f3f; --link: #7db8f7;
  }
  body { background: #191919; }
}
body { margin: 0; font: 14px/1.45 "Segoe UI", system-ui, sans-serif; }
/* A long word without a space goes to the next line: the page does not become wider. */
.viz-root { background: var(--surface-1); color: var(--text-primary); padding: 24px 32px;
  overflow-wrap: break-word; }
a { color: var(--link); }
h1 { font-size: 22px; margin: 0 0 4px; }
h2 { font-size: 18px; margin: 32px 0 4px; border-top: 1px solid var(--grid); padding-top: 16px; }
h3 { font-size: 16px; margin: 24px 0 4px; }
h4 { font-size: 14px; margin: 12px 0 2px; color: var(--text-secondary); font-weight: 600; }
p { margin: 4px 0; }
ul { margin: 2px 0 8px; padding-left: 24px; }
.meta { color: var(--text-secondary); margin: 0 0 8px; overflow-wrap: anywhere; }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; margin: 4px 0 8px; }
th, td { padding: 3px 10px 3px 0; text-align: left; vertical-align: top;
  border-bottom: 1px solid var(--grid); }
thead th { color: var(--text-secondary); font-weight: 600; }
tbody th { font-weight: 600; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
td.text { overflow-wrap: anywhere; }
.conditions { table-layout: fixed; width: 100%; min-width: 820px; }
.conditions th:nth-child(1) { width: 4%; }
.conditions th:nth-child(2) { width: 12%; }
.conditions th:nth-child(3) { width: 32%; }
.conditions th:nth-child(4) { width: 11%; }
.conditions th:nth-child(6) { width: 12%; }
.state { display: inline-block; padding: 0 7px; border-radius: 4px; color: #ffffff;
  font-weight: 600; white-space: nowrap; border: 1px solid transparent;
  print-color-adjust: exact; -webkit-print-color-adjust: exact; }
.pass { background: var(--good); }
.fail { background: var(--critical); }
.warning { background: var(--serious); }
.not_known { background: transparent; color: var(--text-primary);
  border: 1px dashed var(--text-secondary); }
.bar { display: inline-block; height: 14px; border-radius: 0 4px 4px 0; vertical-align: middle;
  min-width: 2px; print-color-adjust: exact; -webkit-print-color-adjust: exact; }
.bar.not_known { background: var(--unknown); border: 0; }
.barcell { width: 200px; }
.note { border-left: 4px solid var(--serious); background: var(--surface-2);
  padding: 6px 12px; margin: 8px 0; }
.records a { display: inline-block; padding: 0 6px 0 0; }
.record { border: 1px solid var(--grid); border-radius: 6px; padding: 8px 14px; margin: 10px 0; }
.record.has-fail { border-left: 5px solid var(--critical); }
.record.has-pass { border-left: 5px solid var(--good); }
.record.has-not_known { border-left: 5px dashed var(--text-secondary); }
.record:target { outline: 3px solid var(--link); }
.record h4.title, .record summary { font-size: 15px; color: var(--text-primary); margin: 0;
  font-weight: 600; }
summary { cursor: pointer; }
.steps { table-layout: fixed; width: 100%; }
.steps th, .steps td { text-align: center; padding: 3px 2px; font-size: 13px; }
.steps .first { background: var(--surface-2); outline: 2px solid var(--critical);
  outline-offset: -2px; }
.steps small { display: block; font-weight: 600; }
.causes { margin: 4px 0 8px; padding-left: 24px; }
.causes li { margin: 3px 0; overflow-wrap: anywhere; }
code { font: 12px Consolas, monospace; color: var(--text-secondary); overflow-wrap: anywhere; }
.columns { display: flex; flex-wrap: wrap; gap: 4px 24px; align-items: flex-start; }
/* The text below the table of the times does not make its column wider. */
.times { width: 280px; }
.result { flex: 1 1 480px; min-width: 0; }
figure { margin: 4px 0; width: 320px; max-width: 100%; break-inside: avoid; }
figure img { display: block; max-width: 100%; height: auto; background: #000000; }
figcaption { font-size: 12px; color: var(--text-secondary); overflow-wrap: anywhere; }
.noimage { height: 120px; display: flex; align-items: center; justify-content: center;
  border: 1px dashed var(--text-secondary); text-align: center; padding: 0 12px; }
.key { display: inline-block; width: 12px; height: 12px; border: 3px solid; background: #333333;
  vertical-align: middle; margin: 0 4px 0 0; print-color-adjust: exact;
  -webkit-print-color-adjust: exact; }
.key.round { border-radius: 50%; }
.empty { color: var(--text-secondary); font-style: italic; }
@media print {
  .viz-root { padding: 0; }
  .scroll { overflow: visible; }
  tr, h3, h4 { break-inside: avoid; }
  h3, h4 { break-after: avoid; }
}
"""

#: The sign of each state, before its text.
_SIGNS: Mapping[str, str] = {PASS: "&#10003;", FAIL: "&#10007;", NOT_KNOWN: "?"}
_SEVERITY = {"fail": 0, "warning": 1}
#: Characters that a page cannot have: the control characters (not tab and line ends) and the
#: single halves of a surrogate pair (they also cannot be written as UTF-8).
_BAD_CHARACTERS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]")
_IMAGE_URI = re.compile(r"data:image/(?:jpeg|png);base64,[A-Za-z0-9+/]+=*")
#: The step group of a record without a failed step (the summary of a session).
_ALL_PASS = "all steps pass"
_NOT_KNOWN = "not known"


def _t(value: object) -> str:
    """A text for the page: escaped, also for an attribute."""
    return html.escape(_BAD_CHARACTERS.sub("\ufffd", str(value)))


def _count(n: int, word: str) -> str:
    ending = "" if n == 1 else "es" if word.endswith("sh") else "s"
    return f"{n} {word}{ending}"


def _sentence(text: str) -> str:
    """The text with one full stop at the end (a text of a file can have one already)."""
    text = text.rstrip()
    return text if text.endswith((".", "!", "?")) else text + "."


def _folder_name(folder: str) -> str:
    """The last part of a folder: the report must not show the path of a user folder."""
    return re.split(r"[\\/]", folder.rstrip("\\/"))[-1]


def _number(v: float | None, decimals: int = 2, unit: str = "") -> str:
    """A number as text, ``"-"`` if it is not known. No negative zero."""
    try:
        v = None if v is None else float(v)
    except OverflowError:  # a whole number with more than 308 digits
        return "-"
    if v is None or not math.isfinite(v):
        return "-"
    text = f"{v:.{decimals}f}"
    if text.startswith("-") and float(text) == 0.0:
        text = text[1:]
    return text + unit


def _ms(v: float | None, zero: float) -> str:
    """A time in ms from ``zero``, both in microseconds."""
    try:
        return _number(None if v is None else (v - zero) / 1000)
    except OverflowError:
        return "-"


def _state(state: str) -> str:
    """A state as text, with its sign and its colour."""
    if state not in STATE_TEXT:
        return _t(state)
    return f'<span class="state {state}">{_SIGNS[state]} {_t(STATE_TEXT[state])}</span>'


def _table(
    head: Sequence[str], rows: Iterable[str], *, css: str = "plain", numbers: Iterable[int] = ()
) -> str:
    """A table: ``rows`` are ``<tr>`` texts. ``numbers``: the columns with numbers."""
    right = set(numbers)
    cells = "".join(
        f'<th scope="col" class="{"num" if k in right else "text"}">{_t(h)}</th>'
        for k, h in enumerate(head)
    )
    return (
        f'<div class="scroll"><table class="{css}"><thead><tr>{cells}</tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


# ---------------------------------------------------------------- one session, prepared


@dataclass(frozen=True, slots=True)
class _Session:
    """A session with its place in the report and the anchor of each record."""

    index: int
    report: SessionReport
    anchors: tuple[str, ...]

    @property
    def data(self) -> SessionTriage:
        return self.report.session

    @property
    def anchor(self) -> str:
        return f"s{self.index}"

    def links(self, numbers: Iterable[int]) -> str:
        """The record numbers as links. A number without a record: text without a link. If two
        records have the number, each one gets a link."""
        out = []
        for n in numbers:
            anchors = [
                a for a, r in zip(self.anchors, self.data.records, strict=True) if r.number == n
            ]
            out += [f'<a href="#{a}">{n}</a>' for a in anchors] or [_t(n)]
        return f'<span class="records">{" ".join(out)}</span>' if out else "-"


def _prepared(index: int, report: SessionReport) -> _Session:
    used: dict[int, int] = {}
    anchors = []
    for r in report.session.records:
        used[r.number] = used.get(r.number, 0) + 1
        tail = "" if used[r.number] == 1 else f"-{used[r.number]}"
        anchors.append(f"s{index}-r{r.number}{tail}")
    return _Session(index, report, tuple(anchors))


def _group(record: RecordTriage) -> str:
    """The first failed step, or ``_ALL_PASS``, or ``_NOT_KNOWN`` (no step fails, but not all
    the steps are known)."""
    if record.first_failed is not None:
        return record.first_failed
    return _ALL_PASS if record.ok else _NOT_KNOWN


def _group_state(record: RecordTriage) -> str:
    if record.first_failed is not None:
        return FAIL
    return PASS if record.ok else NOT_KNOWN


def _step_title(step: str) -> str:
    return STEP_TITLES.get(step, step)


def _unique(numbers: Iterable[int]) -> list[int]:
    return list(dict.fromkeys(numbers))


# ---------------------------------------------------------------- the summary of a session


def _first_failed_table(s: _Session) -> str:
    groups: dict[str, list[int]] = {g: [] for g in (*STEPS, _ALL_PASS, _NOT_KNOWN)}
    for r in s.data.records:
        groups.setdefault(_group(r), []).append(r.number)
    total = len(s.data.records)
    top = max((len(n) for n in groups.values()), default=0) or 1
    rows = []
    for group, numbers in groups.items():
        state = {_ALL_PASS: PASS, _NOT_KNOWN: NOT_KNOWN}.get(group, FAIL)
        title = _t(_step_title(group))
        if state == NOT_KNOWN:
            title = "No step fails, but not all are known"
        elif state == PASS:
            title = "All steps pass"
        n = len(numbers)
        width = 100 * n / top
        bar = f'<span class="bar {state}" style="width:{width:.1f}%"></span>' if n else ""
        rows.append(
            f'<tr><th scope="row">{title}</th><td class="num">{n}</td>'
            f'<td class="num">{100 * n / total:.0f} %</td><td class="barcell">{bar}</td>'
            f'<td class="text">{s.links(_unique(numbers))}</td></tr>'
        )
    return _table(
        ("First failed step", "Records", "Part", "", "Go to the record"), rows, numbers=(1, 2)
    )


def _causes_table(s: _Session) -> str:
    """The causes with the severity ``"fail"``, the ones of the first failed step first. A
    record counts one time for each code."""
    found: dict[str, tuple[Cause, list[int], list[int]]] = {}
    for r in s.data.records:
        seen: set[str] = set()
        for c in r.causes:
            if c.severity != FAIL or c.code in seen:
                continue
            seen.add(c.code)
            _, numbers, first = found.setdefault(c.code, (c, [], []))
            numbers.append(r.number)
            if any(
                x.code == c.code and x.severity == FAIL and x.step == r.first_failed
                for x in r.causes
            ):
                first.append(r.number)
    if not found:
        return '<p class="empty">No record has a cause of a failure.</p>'
    ranked = sorted(
        found.items(),
        key=lambda kv: (-len(kv[1][2]), -len(kv[1][1]), _step_index(kv[1][0].step), kv[0]),
    )
    rows = [
        f'<tr><td class="num">{len(numbers)}</td><td class="num">{len(first)}</td>'
        f'<td>{_t(_step_title(c.step))}</td><td class="text">{_t(c.text)}<br>'
        f'<code>{_t(code)}</code></td><td class="text">{s.links(_unique(numbers))}</td></tr>'
        for code, (c, numbers, first) in ranked
    ]
    return _table(
        (
            "Records",
            "In the first failed step",
            "Step",
            "Cause (text of the first record)",
            "Go to the record",
        ),
        rows,
        numbers=(0, 1),
    )


def _step_index(step: str) -> int:
    return STEPS.index(step) if step in STEPS else len(STEPS)


# ---------------------------------------------------------------- the conditions


def _conditions(conditions: Sequence[Condition], s: _Session | None, level: str) -> str:
    """One table for each stage. ``s`` is ``None`` for a set of sessions (no records)."""
    if not conditions:
        return '<p class="empty">The conditions were not examined.</p>'
    out = []
    for stage in dict.fromkeys(c.stage for c in conditions):
        rows = []
        for c in conditions:
            if c.stage != stage:
                continue
            records = "" if s is None else f'<td class="text">{s.links(c.records)}</td>'
            rows.append(
                f'<tr><th scope="row">{_t(c.id)}</th><td>{_state(c.state)}</td>'
                f'<td class="text">{_t(c.line)}</td><td class="text">{_t(c.value) or "-"}</td>'
                f'<td class="text">{_t(c.text)}</td>{records}</tr>'
            )
        head = ["Line", "State", "Complete when", "Value", "Why"]
        if s is not None:
            head.append("Records that fail")
        out.append(f"<{level}>Stage {_t(stage)}</{level}>" + _table(head, rows, css="conditions"))
    return "".join(out)


# ---------------------------------------------------------------- one record


def _steps_row(record: RecordTriage) -> str:
    head, cells = [], []
    for name in STEPS:
        first = name == record.first_failed
        css = ' class="first"' if first else ""
        mark = "<small>first failed step</small>" if first else ""
        head.append(f'<th scope="col"{css}>{_t(_step_title(name))}</th>')
        cells.append(f"<td{css}>{_state(record.step(name).state)}{mark}</td>")
    return (
        f'<div class="scroll"><table class="steps"><thead><tr>{"".join(head)}</tr></thead>'
        f"<tbody><tr>{''.join(cells)}</tr></tbody></table></div>"
    )


def _causes_list(record: RecordTriage) -> str:
    """The causes in their sequence, the failures before the warnings."""
    causes = sorted(record.causes, key=lambda c: _SEVERITY.get(c.severity, 2))
    items = []
    for c in causes:
        css = "fail" if c.severity == FAIL else "warning"
        items.append(
            f'<li><span class="state {css}">{_t(c.severity)}</span> '
            f"<strong>{_t(_step_title(c.step))}</strong>: {_t(c.text)} "
            f"<code>{_t(c.code)}</code></li>"
        )
    # A step that fails or is not known, without a cause: its own text tells why.
    with_cause = {c.step for c in causes if c.severity == FAIL}
    for step in record.steps:
        if step.state != PASS and step.step not in with_cause and step.text:
            items.append(
                f"<li>{_state(step.state)} <strong>{_t(_step_title(step.step))}</strong>: "
                f"{_t(step.text)}</li>"
            )
    return f'<h4>Causes</h4><ol class="causes">{"".join(items)}</ol>' if items else ""


def _thumb(thumb: Thumb) -> str:
    name = f"Camera {thumb.camera.upper()}, frame {thumb.frame}"
    facts = []
    if thumb.mean_level is not None:
        facts.append(f"Mean level {_number(thumb.mean_level, 0)} of 255")
    if thumb.saturated_fraction is not None:
        facts.append(f"{_number(100 * thumb.saturated_fraction, 1)} % saturated")
    if _IMAGE_URI.fullmatch(thumb.data_uri):
        image = (
            f'<img src="{thumb.data_uri}" width="{int(thumb.width)}" '
            f'height="{int(thumb.height)}" alt="{_t(name)}. {_t(thumb.text)}">'
        )
    else:
        image = '<div class="noimage">No image</div>'
    note = f" {_t(', '.join(facts))}." if facts else ""
    # The style has the width of the default small image: a larger one gets its own width.
    width = f' style="width:{int(thumb.width)}px"' if thumb.width > 320 else ""
    return (
        f"<figure{width}>{image}<figcaption><strong>{_t(name)}</strong> ({_t(thumb.file)}). "
        f"{_t(thumb.text)}{note}</figcaption></figure>"
    )


def _camera_line(c: CameraFacts) -> str:
    parts = [
        f"status {c.status or _NOT_KNOWN}",
        f"{_count(c.frames_ok, 'frame')} ok (the expected number is not known)"
        if c.frames_expected is None
        else f"{c.frames_ok} of {c.frames_expected} frames ok",
        _count(len(c.flash_us), "strobe flash"),
    ]
    if c.ball_images is not None:
        parts.append(_count(c.ball_images, "ball image") + " in the analysis")
    if c.club_images is not None:
        parts.append(_count(c.club_images, "club image") + " in the analysis")
    text = f" {_t(c.text)}" if c.text else ""
    return f"<li><strong>Camera {_t(c.camera.upper())}</strong>: {_t(', '.join(parts))}.{text}</li>"


def _reference(times: Times) -> tuple[float, str] | None:
    """The zero of the times: the first flash, because the images show the flashes. Without a
    flash: the first camera trigger, then the club detection, then the microphone."""
    if times.flash_us:
        return min(times.flash_us), "the first flash"
    if times.camera_trigger_us:
        return min(times.camera_trigger_us), "the first camera trigger"
    if times.radar_us is not None:
        return times.radar_us, "the club detection"
    if times.mic_us is not None:
        return times.mic_us, "the microphone time"
    return None


def _range(times: Sequence[int], zero: float) -> str:
    """The first and the last time, in ms from ``zero``."""
    ends = [_ms(v, zero) for v in dict.fromkeys((min(times), max(times)))] if times else []
    return " to ".join(ends) or "-"


def _lead(lead_us: float) -> str:
    """For example ``0.65 ms before``."""
    side = "before" if lead_us > 0 else "after" if lead_us < 0 else "at"
    return f"{_number(abs(lead_us) / 1000, 2)} ms {side}"


def _times_table(record: RecordTriage) -> str:
    t, a = record.times, record.analysis
    reference = _reference(t)
    if reference is None:
        return '<div class="times"><h4>Times</h4><p>No time is known.</p></div>'
    zero, name = reference

    def ms(value: float | None) -> str:
        return _ms(value, zero)

    rows: list[tuple[str, str]] = [
        ("Club detection (radar)", ms(t.radar_us)),
        ("Camera trigger", _range(t.camera_trigger_us, zero)),
        ("Flashes", _range(t.flash_us, zero)),
        ("Microphone", ms(t.mic_us)),
        ("Impact, from the microphone", ms(t.mic_impact_us)),
    ]
    if a is not None:
        rows += [("Impact, from the images", ms(a.impact_us)), ("Launch", ms(a.launch_us))]
    body = [
        f'<tr><th scope="row">{_t(k)}</th><td class="num">{_t(v)}</td></tr>'
        for k, v in sorted(rows, key=lambda kv: kv[1] == "-")
    ]
    extra = []
    if len(t.flash_us) > 1:
        extra.append(f"{len(t.flash_us)} flashes: {', '.join(ms(v) for v in t.flash_us)} ms.")
    if t.detection_lead_us is not None:
        extra.append(f"Club detection {_lead(t.detection_lead_us)} the impact.")
    if t.mic_us is not None and t.mic_distance_m is not None:
        distance = distance_text(t.mic_distance_m, t.mic_distance_source)
        extra.append(f"Distance to the microphone: {distance}.")
    if t.check_other_distance and t.check_lead_us is not None:
        extra.append(
            "The capture check used another distance to the microphone than the page: its value is "
            f"{_lead(t.check_lead_us)} the impact."
        )
    if a is not None and a.mic_difference_us is not None:
        extra.append(
            f"Impact from the images minus impact from the microphone: "
            f"{_number(a.mic_difference_us, 0)} us."
        )
    note = f'<p class="meta">{_t(" ".join(extra))}</p>' if extra else ""
    return (
        '<div class="times"><h4>Times</h4>'
        + _table(("Event", f"ms from {name}"), body, numbers=(1,))
        + f"{note}</div>"
    )


def _value(key: str, v: ValueFacts | None) -> str:
    if v is None or v.value is None:
        return "-"
    text = stat_number(key, v.value)
    if v.uncertainty is not None:
        text += f" ± {stat_number(key, v.uncertainty)}"
    # The method "radar" tells nothing in the column of the radar.
    how = [w for w in (v.status, v.method) if w and w != "radar"]
    return text + (f" ({', '.join(how)})" if how else "")


def _values_table(a: AnalysisFacts) -> str:
    differences = {
        "ball_speed_mps": a.radar_ball_difference,
        "club_speed_mps": a.radar_club_difference,
    }
    rows = []
    for key in SHOT_KEYS:
        if not any(
            v is not None and v.value is not None for v in (a.shot.get(key), a.radar.get(key))
        ):
            continue
        d = differences.get(key)
        rows.append(
            f'<tr><th scope="row">{_t(key_title(key))}</th><td>{_t(_value(key, a.shot.get(key)))}'
            f"</td><td>{_t(_value(key, a.radar.get(key)))}</td>"
            f'<td class="num">{_number(None if d is None else 100 * d, 1, " %")}</td></tr>'
        )
    if not rows:
        return "<h4>Shot data</h4><p>The analysis result has no value.</p>"
    return (
        "<h4>Shot data</h4>"
        + _table(("Value", "Images", "Radar", "Difference"), rows, numbers=(3,))
        + '<p class="meta">Difference: (images - radar) / radar. A value that is not in the '
        "table is not in the result.</p>"
    )


#: The causes of the step "output" that refuse the record, not the values (``records``).
_RECORD_REFUSED = ("output:record", "output:practice_swing")


def _analysis_lines(a: AnalysisFacts, causes: Iterable[Cause]) -> str:
    """The facts of the analysis result file. ``causes``: of the record. The output can accept the
    values and refuse the record (a cause of ``_RECORD_REFUSED``)."""
    refused = next((c.text for c in causes if c.code in _RECORD_REFUSED), None)
    lines = [
        f"<li>File <code>{_t(a.file)}</code>: result {_t(a.result)}, run "
        f"{_t(_NOT_KNOWN if a.run is None else a.run)}, origin {_t(a.origin or _NOT_KNOWN)}, "
        f"analysis version {_t(a.analysis_version or _NOT_KNOWN)}, "
        f"duration {_number(a.duration_ms, 0, ' ms')}.</li>"
    ]
    if a.error:
        lines.append(f"<li>Error of the analysis: {_t(_sentence(a.error))}</li>")
    cameras = " and ".join(c.upper() for c in a.cameras_used) or "none"
    lines.append(
        f"<li>Cameras used: {_t(cameras)}. Camera calibration: {_t(a.calibration_id or 'none')}. "
        f"Session calibration: {_t(a.session_calibration_id or 'none')}.</li>"
    )
    if not a.output_known:
        output = "the rule of the output was not applied"
    elif a.output_error is None:
        output = "accepts the values" + (f". {refused}" if refused else "")
    else:
        output = f"refuses the result: {a.output_error}"
    lines.append(f"<li>OpenGolfSim output: {_t(_sentence(output))}</li>")
    if a.flags:
        lines.append(f"<li>Quality flags: {_t(', '.join(a.flags))}.</li>")
    lines += [f"<li>{_t(n)}</li>" for n in a.notes]
    return f"<h4>Analysis</h4><ul>{''.join(lines)}</ul>"


def _check_names(record: RecordTriage) -> list[str]:
    order = [name for name, _ in CHECKS]
    known = [n for n in order if n in record.checks]
    return known + sorted(set(record.checks) - set(order))


def _failed_checks(record: RecordTriage) -> str:
    failed = [n for n in _check_names(record) if not record.checks[n]]
    if not failed:
        return ""
    items = "".join(
        f"<li><code>{_t(n)}</code>: {_t(record.check_texts.get(n) or 'no text')}</li>"
        for n in failed
    )
    return f"<h4>Failed capture checks</h4><ul>{items}</ul>"


def _details(record: RecordTriage) -> str:
    """The text of each step and of each capture check, folded."""
    steps = [
        f'<tr><th scope="row">{_t(_step_title(s.step))}</th><td>{_state(s.state)}</td>'
        f'<td class="text">{_t(s.text)}</td></tr>'
        for s in record.steps
    ]
    checks = [
        f'<tr><th scope="row">{_t(n)}</th><td>{_state(PASS if record.checks[n] else FAIL)}</td>'
        f'<td class="text">{_t(record.check_texts.get(n, ""))}</td></tr>'
        for n in _check_names(record)
    ]
    if not steps and not checks:
        return ""
    body = _table(("Step", "State", "Why"), steps) if steps else ""
    body += _table(("Capture check", "State", "Text"), checks) if checks else ""
    return f"<details><summary>All steps and capture checks</summary>{body}</details>"


def _record_facts(record: RecordTriage) -> str:
    facts = [
        f"trigger {record.trigger or _NOT_KNOWN}" if record.kind == "shot" else "",
        f"made {record.created_utc}" if record.created_utc else "time not known",
        f"club {record.club or _NOT_KNOWN}",
        f"ball {record.ball or _NOT_KNOWN}",
        f"verdict {record.verdict}" if record.verdict else "",
        f"radar data {record.radar_status}" if record.radar_status else "",
        "the controller record is lost"
        if record.readable and record.kind == "shot" and not record.controller_record
        else "",
        "marked as a false trigger" if record.false_trigger else "",
        "marked as a bad capture" if record.bad_capture else "",
    ]
    return f'<p class="meta">{_t("; ".join(f for f in facts if f))}. ({_t(record.folder)})</p>'


def _record(s: _Session, anchor: str, record: RecordTriage, thumbs: Sequence[Thumb]) -> str:
    group = _group(record)
    state = _group_state(record)
    result = {
        FAIL: f"first failed step: {_step_title(group)}",
        PASS: _ALL_PASS,
        NOT_KNOWN: "no step fails, but not all are known",
    }[state]
    image_problem = any(c.code.startswith(f"{FRAME_FILE}:") for c in record.causes)
    radar_problem = any(c.code == RADAR_FILE for c in record.causes)
    if state == PASS and (image_problem or radar_problem):
        problems = ["an image file has a problem"] if image_problem else []
        problems += ["the radar file is missing"] if radar_problem else []
        result += f", but {' and '.join(problems)}"
    if not record.readable:
        result = "the record cannot be read"
    kind = "missed shot" if record.kind == "missed" else record.kind
    title = f"Record {record.number} ({_t(kind)}): {_t(result)}"
    body = [_record_facts(record)]
    if not record.readable:
        body.append(
            f'<p class="note">This record cannot be read: '
            f"{_t(record.read_error or 'the reason is not known')}</p>"
        )
    body += [_steps_row(record), _causes_list(record), _failed_checks(record)]
    if thumbs:
        body.append(f'<div class="columns">{"".join(_thumb(t) for t in thumbs)}</div>')
    elif record.kind == "shot" and record.readable:
        body.append('<p class="empty">No images of this record in the report.</p>')
    cameras = [record.cameras[c] for c in sorted(record.cameras)]
    if cameras:
        body.append(f"<ul>{''.join(_camera_line(c) for c in cameras)}</ul>")
    if record.kind == "shot" and record.readable:
        if record.analysis is None:
            result_text = (
                "<h4>Analysis</h4><p>No analysis result file of this record can be used.</p>"
            )
        else:
            result_text = _values_table(record.analysis) + _analysis_lines(
                record.analysis, record.causes
            )
        body.append(
            f'<div class="columns">{_times_table(record)}'
            f'<div class="result">{result_text}</div></div>'
        )
    body.append(_details(record))
    body.append(f'<p><a href="#{s.anchor}">Back to the summary of the session</a></p>')
    css = f"record has-{state}"
    if state == PASS and not (image_problem or radar_problem):
        return (
            f'<details class="{css}" id="{anchor}"><summary>{title}</summary>'
            f"{''.join(body)}</details>"
        )
    return (
        f'<article class="{css}" id="{anchor}"><h4 class="title">{title}</h4>'
        f"{''.join(body)}</article>"
    )


# ---------------------------------------------------------------- one session


def _states(s: _Session) -> dict[str, int]:
    out = {PASS: 0, FAIL: 0, NOT_KNOWN: 0}
    for r in s.data.records:
        out[_group_state(r)] += 1
    return out


def _session_title(data: SessionTriage) -> str:
    return (data.name or _folder_name(data.folder)) + (" (synthetic)" if data.synthetic else "")


def _session_distance(data: SessionTriage) -> str:
    """The distances to the microphone that the times of the records use."""
    used = distances_text(
        MicDistance(r.times.mic_distance_m, r.times.mic_distance_source)
        for r in data.records
        if r.times.mic_distance_m is not None
    )
    if used:
        return f"microphone distance {used}"
    if data.mic_distance_m is None:
        return "microphone distance not known"
    return f"microphone distance {data.mic_distance_m:g} m"


def _session(s: _Session) -> str:
    data = s.data
    shots = sum(r.kind == "shot" for r in data.records)
    missed = sum(r.kind == "missed" for r in data.records)
    unreadable = sum(not r.readable for r in data.records)
    states = _states(s)
    counts = [
        f"{_count(len(data.records), 'record')}: {_count(shots, 'shot')}, {missed} missed",
        f"{unreadable} cannot be read" if unreadable else "",
        f"{_count(data.partial, 'record')} not complete (.partial)" if data.partial else "",
        f"{states[FAIL]} with a failed step",
        f"{states[PASS]} with all steps pass",
        f"{states[NOT_KNOWN]} not known",
    ]
    distance = _session_distance(data)
    out = [
        f'<section id="{s.anchor}"><h2>{_t(_session_title(data))}</h2>',
        f'<p class="meta">Folder {_t(_folder_name(data.folder))}; id {_t(data.session_id)}; start '
        f"{_t(data.start_utc or _NOT_KNOWN)}; end {_t(data.end_utc or _NOT_KNOWN)}; "
        f"{_t(distance)}.</p>",
    ]
    if data.synthetic:
        out.append(
            '<p class="note"><strong>Synthetic session.</strong> A program made these records, '
            "not the hardware. A condition with the state pass is no proof that a stage is "
            "complete.</p>"
        )
    out.append(f"<p>{_t('; '.join(c for c in counts if c))}.</p>")
    if data.notes:
        notes = "".join(f"<li>{_t(n)}</li>" for n in data.notes)
        out.append(f"<h3>Notes of the read</h3><ul>{notes}</ul>")
    if data.records:
        out.append(f"<h3>Where the records fail</h3>{_first_failed_table(s)}")
        out.append(
            '<h3>Causes over the session</h3><p class="meta">The sequence: how frequently a cause '
            'is in the first failed step of a record. A cause with 0 in the column "In the first '
            'failed step" is only in a later step: it is possibly an effect of an earlier fault.'
            "</p>"
            f"{_causes_table(s)}"
        )
    out.append(
        f"<h3>Conditions of stages 3, 4 and 5</h3>{_conditions(s.report.conditions, s, 'h4')}"
    )
    out.append("<h3>Records</h3>")
    if any(s.report.thumbs.values()):
        out.append(f'<p class="note">{_t(MARKS_NOTE)}</p>')
    if data.records:
        shown: set[int] = set()
        for anchor, r in zip(s.anchors, data.records, strict=True):
            # The images are by number: a second record with the same number gets none.
            thumbs = () if r.number in shown else s.report.thumbs.get(r.number, ())
            shown.add(r.number)
            out.append(_record(s, anchor, r, thumbs))
    else:
        out.append('<p class="empty">This session has no records.</p>')
    out.append("</section>")
    return "".join(out)


# ---------------------------------------------------------------- the page


def _sessions_table(sessions: Sequence[_Session]) -> str:
    rows = []
    for s in sessions:
        states = _states(s)
        groups = [_group(r) for r in s.data.records if r.first_failed is not None]
        top = max(map(groups.count, groups), default=0)
        most = [f"{_step_title(g)} ({top})" for g in STEPS if top and groups.count(g) == top]
        text = ", ".join(most) or "-"
        rows.append(
            f'<tr><th scope="row"><a href="#{s.anchor}">{_t(_session_title(s.data))}</a>'
            f"<br><code>{_t(_folder_name(s.data.folder))}</code></th>"
            f"<td>{_t(s.data.start_utc or '-')}</td>"
            f'<td class="num">{len(s.data.records)}</td><td class="num">{states[FAIL]}</td>'
            f'<td class="num">{states[PASS]}</td><td class="num">{states[NOT_KNOWN]}</td>'
            f"<td>{_t(text)}</td></tr>"
        )
    head = (
        "Session",
        "Start (UTC)",
        "Records",
        "With a failed step",
        "All steps pass",
        "Not known",
        "Most frequent first failed step",
    )
    return _table(head, rows, numbers=(2, 3, 4, 5))


def _legend() -> str:
    """How to read the report: the states, the steps and the marks in the images."""
    states = (
        f"<p>{_state(PASS)} the step or the condition is good. {_state(FAIL)} it is not good. "
        f"{_state(NOT_KNOWN)} data is missing: this is not a pass.</p>"
    )
    steps = "".join(
        f'<tr><th scope="row">{_t(STEP_TITLES[n])}</th><td class="text">{_t(STEP_MEANING[n])}</td>'
        "</tr>"
        for n in STEPS
    )
    marks = "".join(
        f'<li><span class="key{"" if kind == "club" else " round"}" '
        f'style="border-color:{KIND_COLOURS[kind]}"></span>{_t(text)}</li>'
        for kind, text in KIND_TEXT.items()
    )
    return (
        f"<h2>How to read this report</h2>{states}"
        f"<p>The marks in the images:</p><ul>{marks}</ul>"
        "<details><summary>What each step examines</summary>"
        f"{_table(('Step', 'What it examines'), [steps])}</details>"
    )


def report_html(report: Report, *, title: str | None = None) -> str:
    """The HTML page of ``report`` (the module text gives the rules)."""
    title = title or DEFAULT_TITLE
    sessions = [_prepared(k, s) for k, s in enumerate(report.sessions, start=1)]
    records = sum(len(s.data.records) for s in sessions)
    made = report.created_utc or "at a time that is not known"
    command = f" Command: <code>{_t(report.command)}</code>." if report.command else ""
    out = [
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{_t(title)}</title><style>{_CSS}</style></head>"
        f'<body><main class="viz-root"><h1>{_t(title)}</h1>'
        f'<p class="meta">Made {_t(made)} by FlopShot {_t(__version__)}. '
        f"{_count(records, 'record')} in {_count(len(sessions), 'session')}. "
        f"All the times of day are UTC.{command}</p>"
    ]
    if not sessions:
        out.append('<p class="empty">The report has no session.</p>')
    if len(sessions) > 1:
        out.append(_sessions_table(sessions))
    out.append(_legend())
    if len(sessions) > 1:
        note = ""
        if any(s.data.synthetic for s in sessions):
            note = (
                '<p class="note">The set contains a synthetic session. A condition with the '
                "state pass is no proof that a stage is complete.</p>"
            )
        out.append(
            "<h2>Conditions of stages 3, 4 and 5 for all the sessions</h2>"
            f"{note}{_conditions(report.set_conditions, None, 'h3')}"
        )
    out += [_session(s) for s in sessions]
    out.append("</main></body></html>\n")
    return "".join(out)


__all__ = ["DEFAULT_TITLE", "report_html"]
