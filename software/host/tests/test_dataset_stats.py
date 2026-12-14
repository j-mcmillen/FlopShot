"""Statistics, CSV and HTML report (flopshot.dataset.stats and report)."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

import pytest
from dataset_rig import add_analysis, add_missed, add_shot, make_session, value_object, write_json

from flopshot.dataset.index import DataIndex, RecordSummary
from flopshot.dataset.report import MAX_COLUMNS, build_report, series_chart
from flopshot.dataset.stats import (
    SHOT_DATA_COLUMNS,
    csv_columns,
    default_report_path,
    session_stats,
    stats_by_session,
    write_csv,
    write_report,
)


@pytest.fixture
def stage3(tmp_path: Path) -> list[RecordSummary]:
    s = make_session(tmp_path, "stage-3")
    add_shot(s, 1)
    add_shot(s, 2)
    add_shot(s, 3, trigger="mic", failed=("frame_b", "ball_seen_b"))
    add_shot(s, 4, trigger="manual")  # not an attempt
    add_shot(s, 5, false_trigger=True)  # not an attempt
    add_missed(s, 6)
    add_shot(s, 7)
    add_shot(s, 8, bad_capture=True, club="DR")
    return DataIndex(tmp_path).records([s])


def test_session_stats(stage3: list[RecordSummary]) -> None:
    st = session_stats(stage3)
    assert (st.records, st.shots, st.missed, st.attempts) == (8, 7, 1, 6)
    assert (st.passed, st.failed, st.no_verdict) == (6, 1, 0)
    assert st.detection_rate == pytest.approx(5 / 6)
    assert st.ball_images_in_a_row == 0  # the bad-capture report of 8 ends the row
    assert st.in_a_row_series == (1, 2, 0, 0, 1, 0)
    assert (st.first_trigger_complete, st.first_trigger_window) == (4, 6)
    assert (st.false_triggers, st.bad_captures, st.real_shots) == (1, 1, 6)
    assert st.trigger_counts == {"radar": 5, "mic": 1, "manual": 1}
    assert st.failed_check_counts == {"frame_b": 1, "ball_seen_b": 1}
    assert st.session_name == "stage-3" and st.session_folder == stage3[0].session_folder
    assert st.first_utc == stage3[0].created_utc and st.last_utc == stage3[-1].created_utc


def test_order_of_completion(tmp_path: Path) -> None:
    """The counts use the order of completion: a missed record completes after the shot
    that follows its key press."""
    s = make_session(tmp_path)
    add_missed(s, 1, created_utc="2026-12-20T19:31:30.000000Z")
    add_shot(s, 2, created_utc="2026-12-20T19:31:10.000000Z")
    st = session_stats(DataIndex(tmp_path).records([s]))
    assert st.in_a_row_series == (1, 0) and st.ball_images_in_a_row == 0


def test_empty_and_several_sessions(tmp_path: Path) -> None:
    empty = session_stats([])
    assert empty.records == 0 and empty.detection_rate is None and empty.first_utc is None
    a = make_session(tmp_path, "a", "2026-12-20_100000", start_utc="2026-12-20T10:00:00.0Z")
    b = make_session(tmp_path, "b", "2026-12-21_100000", start_utc="2026-12-21T10:00:00.0Z")
    add_shot(b, 1)
    add_shot(a, 1)
    add_shot(a, 2, trigger="manual")
    recs = DataIndex(tmp_path).records([a, b])
    per = stats_by_session(recs)
    assert [(s.session_name, s.records) for s in per] == [("a", 2), ("b", 1)]
    both = session_stats(recs)
    assert both.session_folder is None and both.session_name == "2 sessions"


def test_csv(tmp_path: Path, stage3: list[RecordSummary]) -> None:
    other = make_session(
        tmp_path, "other", "2026-12-22_100000", start_utc="2026-12-22T09:00:00.000000Z"
    )
    add_shot(other, 1, trigger=None, failed=("flash_count",))
    recs = DataIndex(tmp_path).records([stage3[0].session_folder, other])
    stats = stats_by_session(recs)
    path = write_csv(stats, tmp_path / "out" / "stats.csv")
    text = path.read_bytes().decode("utf-8-sig")
    assert "\r" not in text
    rows = list(csv.DictReader(text.splitlines()))
    assert [r["session"] for r in rows] == ["stage-3", "other"]
    first = rows[0]
    assert (first["records"], first["attempts"], first["detection_rate"]) == ("8", "6", "0.8333")
    assert (first["trigger_radar"], first["trigger_none"], first["failed_frame_b"]) == (
        "5",
        "0",
        "1",
    )
    assert rows[1]["trigger_none"] == "1" and rows[1]["failed_flash_count"] == "1"
    assert list(rows[0]) == csv_columns(stats)


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.attrs: list[tuple[str, str | None]] = []
        self.text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag)
        self.attrs.extend(attrs)

    def handle_data(self, data: str) -> None:
        self.text.append(data)


def _parse(text: str) -> _Page:
    page = _Page()
    page.feed(text)
    return page


def test_report_html(tmp_path: Path, stage3: list[RecordSummary]) -> None:
    stats = stats_by_session(stage3)
    path = write_report(stats, stage3, tmp_path / "report.html", title="Test <report> & co")
    text = path.read_text("utf-8")
    assert text.startswith("<!DOCTYPE html>")
    page = _parse(text)
    # Self-contained: no script, no link, no image or other file.
    for tag in ("script", "link", "img", "iframe", "object"):
        assert tag not in page.tags
    names = {k for k, _ in page.attrs}
    assert "src" not in names and "href" not in names
    # verdicts, analysis results, triggers, failed checks, in a row
    assert page.tags.count("svg") == 5
    assert page.tags.count("table") >= 3  # summary, counts, by club and player
    assert "Test <report> & co" in "".join(page.text)  # escaped, then read back
    joined = " ".join(page.text)
    for word in ("Verdicts", "Trigger sources", "Failed checks", "Ball images in a row"):
        assert word in joined
    assert "frame_b" in joined and "target 100" in joined and "4 of 6" in joined
    assert page.tags.count("title") > 10  # the tooltips of the marks


def test_report_names_are_escaped(tmp_path: Path) -> None:
    s = make_session(tmp_path, "x")
    add_shot(s, 1, club='<img src="x">')
    recs = DataIndex(tmp_path).records([s])
    text = build_report(stats_by_session(recs), recs)
    assert "<img" not in text and "&lt;img" in text


def test_report_default_path(tmp_path: Path, stage3: list[RecordSummary]) -> None:
    stats = stats_by_session(stage3)
    first = write_report(stats, stage3)
    day = datetime.now().strftime("%Y-%m-%d")
    assert first == tmp_path / "reports" / f"{day}_stage-3.html"
    second = write_report(stats, stage3)
    assert second.name == f"{day}_stage-3-2.html" and first.exists()
    two = default_report_path(tmp_path, [*stats, *stats], datetime(2026, 12, 24))
    assert two.name == "2026-12-24_2-sessions.html"
    assert not list((tmp_path / "reports").glob("*.tmp"))
    with pytest.raises(ValueError):
        write_report([], [])


def test_series_chart_forms() -> None:
    columns = series_chart("t", list(range(10)))
    assert columns.count("<path") == 9  # the first value is 0: no bar
    line = series_chart("t", [1] * (MAX_COLUMNS + 1))
    assert "<polyline" in line and "<path" not in line
    assert "No attempts" in series_chart("t", [])


def test_dataset_package_does_not_import_qt() -> None:
    import subprocess
    import sys

    code = (
        "import sys, flopshot.dataset, flopshot.dataset.report; "
        "qt = ('PySide6', 'pyqtgraph', 'shiboken6'); "
        "bad = [m for m in sys.modules if m.split('.')[0] in qt]; "
        "sys.exit(1 if bad else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_total_of_two_sessions_keeps_the_reports_of_each_record(tmp_path: Path) -> None:
    """Review data-read F1: record 1 of session b did not overwrite the false-trigger report
    of record 1 of session a in the total (the counter keeps the reports by number)."""
    a = make_session(tmp_path, "a", "2026-12-20_143005")
    b = make_session(tmp_path, "b", "2026-12-21_143005", start_utc="2026-12-21T19:30:05.000000Z")
    add_shot(a, 1, false_trigger=True, created_utc="2026-12-20T19:31:00.000000Z")
    add_shot(a, 2, bad_capture=True, created_utc="2026-12-20T19:32:00.000000Z")
    add_shot(b, 1, created_utc="2026-12-21T19:31:00.000000Z")
    add_shot(b, 2, created_utc="2026-12-21T19:32:00.000000Z")
    index = DataIndex(tmp_path)
    total = session_stats(index.records([a, b]))
    assert total.false_triggers == 1
    assert total.attempts == 3  # a#1 is a false trigger: not an attempt
    assert total.bad_captures == 1
    assert total.ball_images_in_a_row == 2
    assert total.in_a_row_series == (0, 1, 2)  # a#2 (bad capture) ends the row


def test_csv_for_excel(tmp_path: Path) -> None:
    """Review data-read F5: a byte order mark (Excel reads UTF-8), and a name that starts
    with "=" is not a formula."""
    from dataset_rig import SESSION_JSON, write_json

    s = make_session(tmp_path, "x")
    data = dict(SESSION_JSON)
    data.update(
        name='=HYPERLINK("http://example.invalid","click")', start_utc="2026-12-20T19:30:05Z"
    )
    write_json(s / "session.json", data)
    add_shot(s, 1)
    path = write_csv([session_stats(DataIndex(tmp_path).records([s]))], tmp_path / "out.csv")
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    row = next(csv.DictReader(raw.decode("utf-8-sig").splitlines()))
    assert row["session"].startswith("'=HYPERLINK(")
    assert row["records"] == "1"


def test_series_chart_value_texts_do_not_overlap() -> None:
    """Review data-read F6: for a top value of 101 to 110 the texts 100 and the top were on
    each other."""
    chart = series_chart("t", list(range(1, 104)))
    assert ">103</text>" not in chart and ">100</text>" in chart
    chart = series_chart("t", list(range(1, 141)))
    assert ">140</text>" in chart


# ---------------------------------------------------------------- shot data (issue #92)

ESTIMATED = {
    "result": "partial",
    "cameras_used": ["b"],
    "shot": {
        "ball_speed_mps": value_object(40.0, "estimated", 0.58, "radius"),
        "vla_deg": value_object(12.0, "estimated", 0.65, "radius"),
        "club_speed_mps": value_object(None),
    },
}


@pytest.fixture
def with_results(tmp_path: Path) -> list[RecordSummary]:
    """7 shot records: 3 ok (ball speed 50, 52, 54 m/s), 1 partial from one camera, 1 failed,
    1 without a result, 1 with a damaged result file; and 1 missed-shot record."""
    s = make_session(tmp_path, "results")
    for n, speed in ((1, 50.0), (2, 52.0), (3, 54.0)):
        add_analysis(add_shot(s, n), shot={"ball_speed_mps": value_object(speed)})
    add_analysis(add_shot(s, 4), **ESTIMATED)
    add_analysis(add_shot(s, 5, false_trigger=True), result="failed")
    add_shot(s, 6)
    (add_shot(s, 7) / "analysis.json").write_text("{", encoding="utf-8")
    add_missed(s, 8)
    return DataIndex(tmp_path).records([s])


def test_shot_data_statistics(with_results: list[RecordSummary]) -> None:
    st = session_stats(with_results)
    d = st.shot_data
    assert st.shots == 7
    assert (d.results_ok, d.results_partial, d.results_failed, d.results_none) == (3, 1, 1, 2)
    assert d.results_ok + d.results_partial + d.results_failed + d.results_none == st.shots
    assert d.one_camera == 1
    ball = d.key("ball_speed_mps")
    assert (ball.measured, ball.estimated, ball.mean, ball.sd) == (3, 1, 52.0, 2.0)
    vla = d.key("vla_deg")  # 17.8 in each ok result: the deviation is 0, not empty
    assert (vla.measured, vla.estimated, vla.mean, vla.sd) == (3, 1, pytest.approx(17.8), 0.0)
    club = d.key("club_speed_mps")
    assert (club.measured, club.estimated) == (3, 0)
    assert d.key("spin_axis_deg").mean is None


def test_shot_data_of_one_measured_value_has_a_mean_and_no_deviation(tmp_path: Path) -> None:
    s = make_session(tmp_path)
    add_analysis(add_shot(s, 1))
    ball = session_stats(DataIndex(tmp_path).records([s])).shot_data.key("ball_speed_mps")
    assert (ball.measured, ball.mean, ball.sd) == (1, 52.3, None)


def test_shot_data_statistics_keep_synthetic_sessions_apart(tmp_path: Path) -> None:
    real = make_session(tmp_path, "real")
    add_analysis(add_shot(real, 1), shot={"ball_speed_mps": value_object(60.0)})
    synth = make_session(tmp_path, "synth", "2026-12-21_100000")
    data = json.loads((synth / "session.json").read_text("utf-8"))
    data["synthetic"] = {"generator": "test", "seed": 1}
    write_json(synth / "session.json", data)
    add_analysis(add_shot(synth, 1), shot={"ball_speed_mps": value_object(20.0)})
    add_analysis(add_shot(synth, 2), shot={"ball_speed_mps": value_object(30.0)})
    recs = DataIndex(tmp_path).records([real, synth])
    assert [r.synthetic for r in recs] == [False, True, True]
    total = session_stats(recs)  # real records are there: the synthetic ones do not count
    assert total.synthetic_excluded == 2 and total.shot_data.results_ok == 1
    assert total.shot_data.key("ball_speed_mps").mean == 60.0
    both = session_stats(recs, include_synthetic=True)
    assert both.shot_data.results_ok == 3
    by_session = {s.session_name: s for s in stats_by_session(recs)}
    assert by_session["synth"].synthetic
    assert by_session["synth"].shot_data.key("ball_speed_mps").mean == 25.0
    assert by_session["real"].shot_data.key("ball_speed_mps").measured == 1


def test_csv_has_the_shot_data(tmp_path: Path, with_results: list[RecordSummary]) -> None:
    empty = make_session(tmp_path, "empty", "2026-12-22_100000")
    add_shot(empty, 1)
    recs = DataIndex(tmp_path).records([with_results[0].session_folder, empty])
    stats = stats_by_session(recs)
    path = write_csv(stats, tmp_path / "stats.csv")
    rows = list(csv.DictReader(path.read_bytes().decode("utf-8-sig").splitlines()))
    columns = list(rows[0])
    assert columns == csv_columns(stats)
    assert tuple(columns[-len(SHOT_DATA_COLUMNS) :]) == SHOT_DATA_COLUMNS  # after the others
    assert len(SHOT_DATA_COLUMNS) == 5 + 6 * 4
    first = next(r for r in rows if r["session"] == "results")
    assert [first[c] for c in SHOT_DATA_COLUMNS[:5]] == ["3", "1", "1", "2", "1"]
    assert (
        first["ball_speed_mps_measured"],
        first["ball_speed_mps_estimated"],
        first["ball_speed_mps_mean"],
        first["ball_speed_mps_sd"],
    ) == ("3", "1", "52.0000", "2.0000")
    assert (first["spin_rate_rpm_measured"], first["spin_rate_rpm_estimated"]) == ("0", "4")
    assert (first["spin_rate_rpm_mean"], first["spin_rate_rpm_sd"]) == ("", "")
    other = next(r for r in rows if r["session"] == "empty")
    assert [other[c] for c in SHOT_DATA_COLUMNS[:5]] == ["0", "0", "0", "1", "0"]
    assert other["vla_deg_measured"] == "0" and other["vla_deg_mean"] == ""


def test_report_has_the_shot_data(tmp_path: Path, with_results: list[RecordSummary]) -> None:
    stats = stats_by_session(with_results)
    text = write_report(stats, with_results, tmp_path / "report.html").read_text("utf-8")
    page = _parse(text)
    joined = " ".join(" ".join(page.text).split())
    assert "Analysis results (shots)" in joined and "Shot data" in joined
    assert "Results of the analysis (7 shot records): 3 ok, 1 partial, 1 failed, 2 without a" in (
        joined
    )
    assert "Results from one camera: 1." in joined
    assert "sample standard deviation, divisor n - 1" in joined
    cells = [t.strip() for t in page.text if t.strip()]
    row = cells[cells.index("Ball speed (m/s)") :]
    assert row[1:5] == ["3", "1", "52.00", "2.00"]  # the units of the files: m/s
    spin = cells[cells.index("Spin rate (rpm)") :]
    assert spin[1:3] == ["0", "4"] and spin[3] == "Spin axis (deg)"  # no mean, no deviation
    assert "mph" not in joined


def test_report_chart_of_the_analysis_results_has_the_right_values(tmp_path: Path) -> None:
    """The chart "Analysis results (shots)" of the report: one bar for each result word, with
    the count of the session. The four counts are different, so that a value in the wrong
    row fails."""
    import re

    s = make_session(tmp_path, "chart")
    number = 0
    for changes, count in (({}, 4), (ESTIMATED, 3), ({"result": "failed"}, 2)):
        for _ in range(count):
            number += 1
            add_analysis(add_shot(s, number), **changes)
    add_shot(s, 10)  # no result
    add_missed(s, 11)  # not a shot record: not in the chart
    records = DataIndex(tmp_path).records([s])
    data = session_stats(records).shot_data
    assert (data.results_ok, data.results_partial, data.results_failed, data.results_none) == (
        4,
        3,
        2,
        1,
    )
    text = build_report(stats_by_session(records), records)
    charts = re.findall(r'<svg[^>]*aria-label="Analysis results \(shots\)".*?</svg>', text, re.S)
    assert len(charts) == 1
    (chart,) = charts
    groups = re.findall(r"<g><title>(.*?)</title>(.*?)</g>", chart, re.S)
    assert [title for title, _ in groups] == ["ok: 4", "partial: 3", "failed: 2", "no result: 1"]
    shown = []
    for _title, body in groups:
        label, value = re.findall(r"<text[^>]*>(.*?)</text>", body)
        (css,) = re.findall(r'<path class="(\w+)"', body)
        shown.append((label, int(value), css))
    assert shown == [
        ("ok", 4, "pass"),
        ("partial", 3, "missed"),
        ("failed", 2, "fail"),
        ("no result", 1, "s1"),
    ]
    # The value text of a longer bar is more to the right: the bars have the same sequence.
    x = [float(v) for v in re.findall(r'<text x="([\d.]+)" y="\d+">\d+</text>', chart)]
    assert x == sorted(x, reverse=True) and len(set(x)) == 4
