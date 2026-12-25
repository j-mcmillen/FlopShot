"""The statistics panel of the shot browser (``flopshot.dataset.stats.SessionStats``).

The table has one row for each value of ``ROWS`` that the statistics have (a title for the
user, not the field name), and one column for each selected session, plus a first column
for all the selected sessions together. The series of the report chart, the folder and the
UTC times of the session are not rows. The buttons ask the window to write the CSV file and
the HTML report.

Shot data (issue #92, ``SessionStats.shot_data``): the rows of ``RESULT_ROWS`` give the
results of the shot records (ok, partial, failed, no result) and the results from one camera.
Then two rows for each shot data key give the mean and the sample standard deviation of the
measured values, and the number of measured and of estimated values. The values keep the units
of the files (m/s, degrees, RPM), as the CSV file and the report do. The texts are short: a
column is never wider than ``MAX_COLUMN_WIDTH`` (also on a computer whose characters are
wide), and a longer text is cut by the table, with the full text in the tooltip.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from flopshot.ui import style
from flopshot.ui.browser_model import local_text

LAST_ROW = "Synthetic records not counted"

#: The rows of the table: (title, candidate field names). The first name that the statistics
#: have gives the value.
ROWS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Records", ("records",)),
    ("Shots", ("shots",)),
    ("Missed", ("missed",)),
    ("Attempts", ("attempts",)),
    ("Detection rate", ("detection_rate",)),
    ("Pass", ("passed",)),
    ("Fail", ("failed",)),
    ("No verdict", ("no_verdict",)),
    ("Real shots", ("real_shots",)),
    ("Ball images in a row", ("ball_images_in_a_row",)),
    ("First-trigger complete", ("first_trigger_complete",)),
    ("Of the last attempts", ("first_trigger_window",)),
    ("False triggers", ("false_triggers",)),
    ("Bad captures", ("bad_captures",)),
    ("Reference data", ("reference_records",)),
    ("Reference: no reading", ("no_readings",)),
    ("Trigger sources", ("trigger_counts", "trigger_sources")),
    ("Failed checks", ("failed_check_counts",)),
    ("First record", ("first_utc",)),
    ("Last record", ("last_utc",)),
    (LAST_ROW, ("synthetic_excluded",)),
)
#: The rows of the results of the analysis: (title, field of ``shot_data``, tooltip).
RESULT_ROWS: tuple[tuple[str, str, str], ...] = (
    (
        "Shot data: ok",
        "results_ok",
        "Shot records with the result ok: the ball speed and the vertical launch angle are "
        "measured",
    ),
    (
        "Shot data: partial",
        "results_partial",
        "Shot records with the result partial: one value or more, but not the two measured "
        "values of ok",
    ),
    (
        "Shot data: failed",
        "results_failed",
        "Shot records with the result failed: the analysis calculated no value",
    ),
    (
        "Shot data: no result",
        "results_none",
        "Shot records without an analysis result that the app can read",
    ),
    ("Shot data: one camera", "one_camera", "Results from one camera only"),
)
KEY_ROW_TIP = (
    "{title}: the mean and the SD (sample standard deviation, divisor n - 1) of the measured "
    "values. No mean without a measured value. No SD with fewer than 2 measured values."
)
KEY_COUNT_TIP = "The number of values with the status measured and with the status estimated"
#: The widest column of the table (the full text is in the tooltip).
MAX_COLUMN_WIDTH = 280

#: The main counts of the summary line: (text, candidate field names).
SUMMARY: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("records", ("records",)),
    ("shots", ("shots",)),
    ("missed", ("missed",)),
    ("attempts", ("attempts",)),
    ("pass", ("passed", "pass_count", "pass_", "verdict_pass")),
    ("fail", ("failed", "fail_count", "fail", "verdict_fail")),
    ("detection rate", ("detection_rate",)),
    ("real shots", ("real_shots", "real_shot", "real_shot_count")),
    ("false triggers", ("false_triggers", "false_trigger")),
    ("bad captures", ("bad_captures", "bad_capture")),
)


def stats_fields(stats: Any) -> list[tuple[str, Any]]:
    """(name, value) of each field of a statistics object."""
    if dataclasses.is_dataclass(stats) and not isinstance(stats, type):
        return [(f.name, getattr(stats, f.name)) for f in dataclasses.fields(stats)]
    values = getattr(stats, "__dict__", None) or {}
    return [(k, v) for k, v in values.items() if not k.startswith("_")]


def field_title(name: str) -> str:
    return name.replace("_", " ").strip().capitalize()


def value_text(name: str, value: Any) -> str:
    """A short text of a value: a rate in %, a dict as "a 3, b 1", a UTC time in local time."""
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        if "rate" in name and 0.0 <= value <= 1.0:
            return f"{value * 100:.1f} %"
        return f"{value:.3g}"
    if isinstance(value, Mapping):
        if not value:
            return "-"
        return ", ".join(f"{k} {value_text(name, v)}" for k, v in value.items())
    if isinstance(value, str) and name.endswith(("_utc", "time")) and "T" in value:
        return local_text(value) or value
    if isinstance(value, Path):
        return value.name
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return ", ".join(f"{field_title(k)} {value_text(k, v)}" for k, v in stats_fields(value))
    if isinstance(value, tuple | list):
        return ", ".join(str(v) for v in value) or "-"
    return str(value)


def summary_text(stats: Any) -> str:
    """The main counts in one line. Statistics of synthetic sessions only start with
    "Synthetic"; synthetic records that the statistics do not count are given at the end
    (shot record format, section 6.1)."""
    fields = dict(stats_fields(stats))
    parts = []
    if fields.get("synthetic") is True:
        parts.append("Synthetic:")
    for text, names in SUMMARY:
        for name in names:
            if name in fields:
                parts.append(f"{text} {value_text(name, fields[name])}")
                break
    excluded = fields.get("synthetic_excluded")
    if isinstance(excluded, int) and excluded > 0:
        parts.append(f"({excluded} synthetic records not counted)")
    return "   ".join(parts)


def key_mean_text(key_stats: Any, number: Callable[[str, Any], str]) -> str:
    """The measured values of one shot data key: ``mean 52.00, SD 2.00``, ``mean 52.00`` (one
    value) or ``-`` (no measured value). ``number``: the text of a mean value of the key
    (``analysis_index.stat_number``). The text is short: a column is not wider than
    ``MAX_COLUMN_WIDTH``."""
    if key_stats.mean is None:
        return "-"
    text = f"mean {number(key_stats.key, key_stats.mean)}"
    if key_stats.sd is not None:
        text += f", SD {number(key_stats.key, key_stats.sd)}"
    return text


def key_count_text(key_stats: Any) -> str:
    """The number of values of one shot data key: ``3 measured, 1 estimated``."""
    return f"{key_stats.measured} measured, {key_stats.estimated} estimated"


Row = tuple[str, str, Callable[[Any], str]]


def field_rows(total: Any) -> list[Row]:
    """The rows of ``ROWS`` that the statistics have: (title, tooltip, text of a column)."""
    fields = dict(stats_fields(total))
    rows: list[Row] = []
    for title, names in ROWS:
        name = next((n for n in names if n in fields), None)
        if name is not None:
            rows.append((title, "", _field_text(name)))
    return rows


def _field_text(name: str) -> Callable[[Any], str]:
    return lambda stats: value_text(name, dict(stats_fields(stats)).get(name))


def shot_data_rows(total: Any) -> list[Row]:
    """The rows of the shot data, if the statistics have them (a fake of the tests has not)."""
    data = getattr(total, "shot_data", None)
    if data is None or not hasattr(data, "keys") or not hasattr(data, "results_ok"):
        return []
    from flopshot.dataset.analysis_index import KEY_LABELS, key_title, stat_number

    def result_text(field: str) -> Callable[[Any], str]:
        return lambda stats: value_text(field, getattr(_shot_data(stats), field, None))

    def mean_text(key: str) -> Callable[[Any], str]:
        def text(stats: Any) -> str:
            found = _shot_data(stats)
            return "-" if found is None else key_mean_text(found.key(key), stat_number)

        return text

    def count_text(key: str) -> Callable[[Any], str]:
        def text(stats: Any) -> str:
            found = _shot_data(stats)
            return "-" if found is None else key_count_text(found.key(key))

        return text

    rows: list[Row] = [(title, tip, result_text(field)) for title, field, tip in RESULT_ROWS]
    for k in data.keys:
        title = key_title(k.key)
        rows.append((title, KEY_ROW_TIP.format(title=title), mean_text(k.key)))
        rows.append((f"{KEY_LABELS[k.key]}: values", KEY_COUNT_TIP, count_text(k.key)))
    return rows


def _shot_data(stats: Any) -> Any:
    return getattr(stats, "shot_data", None)


def table_rows(total: Any) -> list[Row]:
    """All rows of the table: the counts, then the shot data, then the times."""
    rows = field_rows(total)
    late = [r for r in rows if r[0] in ("First record", "Last record", LAST_ROW)]
    early = [r for r in rows if r not in late]
    return [*early, *shot_data_rows(total), *late]


class StatsPanel(QWidget):
    save_csv_requested = Signal()
    save_report_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.summary = QLabel("Select one or more sessions.")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.table = QTableWidget(0, 0)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        layout.addWidget(self.table, 1)
        buttons = QHBoxLayout()
        self.result = QLabel("")
        self.result.setWordWrap(True)
        self.csv_button = QPushButton("Save CSV...")
        self.csv_button.setToolTip("One row for each selected session")
        self.report_button = QPushButton("Save report...")
        self.report_button.setToolTip("An HTML page with charts, next to the data")
        self.csv_button.clicked.connect(self.save_csv_requested.emit)
        self.report_button.clicked.connect(self.save_report_requested.emit)
        buttons.addWidget(self.result, 1)
        buttons.addWidget(self.csv_button)
        buttons.addWidget(self.report_button)
        layout.addLayout(buttons)
        self.set_buttons_enabled(False)

    def set_buttons_enabled(self, enabled: bool) -> None:
        self.csv_button.setEnabled(enabled)
        self.report_button.setEnabled(enabled)

    def show_text(self, text: str) -> None:
        self.summary.setText(text)
        self.table.clear()
        self.table.setRowCount(0)
        self.table.setColumnCount(0)
        self.set_buttons_enabled(False)

    def show_stats(self, columns: Sequence[tuple[str, Any]], total: Any) -> None:
        """``columns``: (session name, SessionStats) of each session. ``total``: all."""
        shown = [("All selected", total), *columns] if len(columns) > 1 else list(columns)
        self.summary.setText(summary_text(total) or "No statistics")
        rows = table_rows(total)
        self.table.clear()
        self.table.setColumnCount(len(shown))
        self.table.setRowCount(len(rows))
        self.table.setHorizontalHeaderLabels([title for title, _ in shown])
        self.table.setVerticalHeaderLabels([title for title, _tip, _text in rows])
        for row, (_title, tip, _text) in enumerate(rows):
            if tip:
                self.table.verticalHeaderItem(row).setToolTip(tip)
        for column, (_title, stats) in enumerate(shown):
            for row, (_row_title, tip, text_of) in enumerate(rows):
                text = text_of(stats)
                item = QTableWidgetItem(text)
                item.setToolTip(f"{text}\n{tip}" if tip else text)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()
        for column in range(self.table.columnCount()):
            if self.table.columnWidth(column) > MAX_COLUMN_WIDTH:
                self.table.setColumnWidth(column, MAX_COLUMN_WIDTH)
        self.set_buttons_enabled(True)

    def show_result(self, text: str, error: bool = False) -> None:
        self.result.setStyleSheet(f"color: {style.LEVEL_COLOURS['error']};" if error else "")
        self.result.setText(text)
