"""The detail of the selected record in the shot browser.

It uses the widgets of the last-shot view (design 10.1): the two images with zoom, the checks
list and the radar plot. Above them it shows the shot data of the record (issue #92,
``browser_shotdata.ShotDataPanel``): the best analysis result that the index read. The window
reads the record from the disk in a worker thread (``read_detail``,
``flopshot.storage.reader``) and gives the result to ``show_record``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSplitter, QVBoxLayout, QWidget

from flopshot.storage import reader
from flopshot.ui import style
from flopshot.ui.browser_model import local_text, verdict_colour, verdict_text
from flopshot.ui.browser_shotdata import ShotDataPanel
from flopshot.ui.fit import ElidedLabel
from flopshot.ui.last_shot import TRIGGER_TEXT, ChecksList, ImagePair
from flopshot.ui.radar_plot import RadarPlot
from flopshot.ui.tee_settings import false_trigger_is_auto, tee_detail, tee_of, tee_text

#: The false-trigger report that the tee watcher set (history source "auto"), as in the
#: header of the record in the main window.
FALSE_TRIGGER_AUTO_TEXT = "FALSE TRIGGER (auto)"


@dataclass(frozen=True, slots=True)
class Detail:
    """A record read from the disk, with its images (worker thread, no Qt)."""

    record: Any


def read_detail(folder: Path) -> Detail:
    """Worker thread: the record with its images and radar data."""
    return Detail(reader.read_record(Path(folder), load_images=True))


class DetailPanel(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.summary: Any = None
        #: The result of the ball-gone check of the record read from the disk ("" if none).
        self.tee_text = ""
        #: The labels of the record read from the disk, and the newer labels that the core
        #: announced for a record of the running session (None if none). They tell if the
        #: false-trigger report came from the tee watcher (history source "auto").
        self.record_labels: Any = None
        self.live_labels: Any = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        self.badge = QLabel("-")
        style.set_font(self.badge, 18, bold=True)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setMinimumWidth(110)
        self.info = ElidedLabel()
        style.set_font(self.info, 13, bold=True)
        header.addWidget(self.badge)
        header.addWidget(self.info, 1)
        layout.addLayout(header)
        self.labels = ElidedLabel()
        layout.addWidget(self.labels)
        self.shot_data = ShotDataPanel()
        layout.addWidget(self.shot_data)
        self.image_pair = ImagePair()
        self.checks_list = ChecksList()
        self.checks_list.setMinimumWidth(260)
        self.radar_plot = RadarPlot()
        top = QSplitter(Qt.Orientation.Horizontal)
        top.addWidget(self.image_pair)
        top.addWidget(self.checks_list)
        top.setStretchFactor(0, 3)
        top.setStretchFactor(1, 1)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(top)
        split.addWidget(self.radar_plot)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        layout.addWidget(split, 1)
        self.show_none("No record selected")

    def _header(self, summary: Any) -> None:
        self.summary = summary
        self.badge.setText(verdict_text(summary))
        self.badge.setStyleSheet(style.badge_css(verdict_colour(summary)))
        info = [f"#{summary.number:04d}", str(summary.session_name)]
        if summary.trigger:
            info.append(TRIGGER_TEXT.get(summary.trigger, f"{summary.trigger} trigger"))
        when = local_text(summary.created_utc)
        if when:
            info.append(when)
        self.info.setText("   ".join(info))
        self.show_labels(summary)
        self.shot_data.show_summary(summary)

    def update_summary(self, summary: Any) -> None:
        """The index read the shown record again: its labels and its shot data can be new (a
        label change, or an analysis result that arrived after the record). The images, the
        checks and the radar plot stay: these files of a record do not change."""
        self.summary = summary
        self.show_labels(summary)
        self.shot_data.show_summary(summary)

    def show_labels(self, summary: Any) -> None:
        parts = [
            f"Club {summary.club or '-'}",
            f"Ball {summary.ball or '-'}",
            summary.player or "no player",
        ]
        reports = self.reports_text(summary)
        if reports:
            parts.append(reports)
        if self.tee_text:
            parts.append(self.tee_text)
        if summary.note:
            parts.append(f"Note: {summary.note}")
        self.labels.setText("   ".join(parts))

    def false_trigger_auto(self, summary: Any) -> bool:
        """True if the false-trigger report of the summary came from the tee watcher."""
        labels = self.live_labels if self.live_labels is not None else self.record_labels
        return (
            bool(summary.false_trigger)
            and labels is not None
            and bool(getattr(labels, "false_trigger", False))
            and false_trigger_is_auto(labels)
        )

    def reports_text(self, summary: Any) -> str:
        """``FALSE TRIGGER (auto), BAD CAPTURE`` or a part of it, or ``""``."""
        parts = []
        if summary.false_trigger:
            parts.append(
                FALSE_TRIGGER_AUTO_TEXT if self.false_trigger_auto(summary) else "FALSE TRIGGER"
            )
        if summary.bad_capture:
            parts.append("BAD CAPTURE")
        return ", ".join(parts)

    def _set_tee(self, record: Any) -> None:
        self.record_labels = None if record is None else getattr(record, "labels", None)
        tee = None if record is None else tee_of(record, self.record_labels)
        self.tee_text = tee_text(tee)
        self.labels.setToolTip(tee_detail(tee))

    def show_none(self, text: str) -> None:
        self.summary = None
        self._set_tee(None)
        self.badge.setText("-")
        self.badge.setStyleSheet(style.badge_css(style.NEUTRAL))
        self.info.setText(text)
        self.labels.setText("")
        self.shot_data.show_none()
        self.image_pair.show_text("no record")
        self.checks_list.show_checks(None, "No record")
        self.radar_plot.clear_plot("No record")

    def show_loading(self, summary: Any) -> None:
        self._set_tee(None)
        self._header(summary)
        self.image_pair.show_text("loading")
        self.checks_list.show_checks(None, "Loading")
        self.radar_plot.clear_plot("Loading")

    def show_record(self, summary: Any, detail: Detail) -> None:
        record = detail.record
        self._set_tee(record)
        self._header(summary)
        if summary.kind == "missed":
            self.image_pair.show_text("a missed-shot record has no images")
            status = getattr(record, "status", None) or "-"
            self.checks_list.show_checks(None, f"Missed-shot record: status {status}")
        else:
            self.image_pair.show_record(record)
            self.checks_list.show_checks(getattr(record, "checks", None))
        self.radar_plot.show_record(record)

    def show_error(self, summary: Any, text: str) -> None:
        self._set_tee(None)
        self._header(summary)
        self.image_pair.show_text("the record cannot be read")
        self.checks_list.show_checks(None, text)
        self.radar_plot.clear_plot(f"The record cannot be read: {text}")
