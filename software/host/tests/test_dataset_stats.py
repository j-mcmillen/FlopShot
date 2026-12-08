"""Statistics, CSV and HTML report (flopshot.dataset.stats and report)."""

from __future__ import annotations

import csv
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

import pytest
from dataset_rig import add_missed, add_shot, make_session

from flopshot.dataset.index import DataIndex, RecordSummary
from flopshot.dataset.report import MAX_COLUMNS, build_report, series_chart
from flopshot.dataset.stats import (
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
    assert page.tags.count("svg") == 4  # verdicts, triggers, failed checks, in a row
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
