"""The statistics panel of the shot browser (``flopshot.dataset.stats.SessionStats``).

The table has one row for each value of ``ROWS`` that the statistics have (a title for the
user, not the field name), and one column for each selected session, plus a first column
for all the selected sessions together. The series of the report chart, the folder and the
UTC times of the session are not rows. The buttons ask the window to write the CSV file and
the HTML report.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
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

from flopshot.ui.browser_model import local_text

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
    ("Trigger sources", ("trigger_counts", "trigger_sources")),
    ("Failed checks", ("failed_check_counts",)),
    ("First record", ("first_utc",)),
    ("Last record", ("last_utc",)),
    ("Synthetic records not counted", ("synthetic_excluded",)),
)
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
        fields = dict(stats_fields(total))
        rows: list[tuple[str, str]] = []
        for title, names in ROWS:
            name = next((n for n in names if n in fields), None)
            if name is not None:
                rows.append((title, name))
        self.table.clear()
        self.table.setColumnCount(len(shown))
        self.table.setRowCount(len(rows))
        self.table.setHorizontalHeaderLabels([title for title, _ in shown])
        self.table.setVerticalHeaderLabels([title for title, _ in rows])
        for column, (_title, stats) in enumerate(shown):
            values = dict(stats_fields(stats))
            for row, (_row_title, name) in enumerate(rows):
                text = value_text(name, values.get(name))
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()
        for column in range(self.table.columnCount()):
            if self.table.columnWidth(column) > MAX_COLUMN_WIDTH:
                self.table.setColumnWidth(column, MAX_COLUMN_WIDTH)
        self.set_buttons_enabled(True)

    def show_result(self, text: str, error: bool = False) -> None:
        self.result.setStyleSheet("color: #ff5a52;" if error else "")
        self.result.setText(text)
