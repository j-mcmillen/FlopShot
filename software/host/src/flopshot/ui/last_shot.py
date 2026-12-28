"""The last-shot view (design 10.1, issue #33): the verdict bar, the two images, the checks.

The verdict is large and has a colour: green for pass, red for fail, orange for a
missed-shot record. The verdict bar also shows the record number, the trigger source, the
time, the labels, the reports and the send state of the OpenGolfSim output (issue #425).
During a missed-shot transfer it shows the progress ("Missed shot: receiving data").
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from flopshot.output.sendstate import RecordSendState
from flopshot.ui import style
from flopshot.ui.fit import ElidedLabel, PriorityRow
from flopshot.ui.history import RecordSummary, send_detail, send_text
from flopshot.ui.images import ImageView

TRIGGER_TEXT = {"radar": "radar trigger", "mic": "mic trigger", "manual": "manual trigger"}

SEND_COLOURS = {
    RecordSendState.PENDING: style.MUTED,
    RecordSendState.SENT: style.OK,
    RecordSendState.NOT_SENT: style.WARNING,
}


def dump_progress_text(progress: Any) -> tuple[str, int, int]:
    """(text, value, maximum) of the progress of a missed-shot transfer. Maximum 0: unknown."""
    radar = f"{progress.radar_received}/{progress.radar_expected or '?'}"
    det = f"{progress.det_received}/{progress.det_expected or '?'}"
    expected = (progress.radar_expected or 0) + (progress.det_expected or 0)
    received = progress.radar_received + progress.det_received
    text = f"Missed shot: {progress.text}. Radar {radar}, detector {det}."
    if progress.radar_expected is None:
        return text, 0, 0
    return text, min(received, expected), expected


class VerdictBar(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.summary: RecordSummary | None = None
        self.dump_number: int | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        self.verdict_label = QLabel()
        style.set_font(self.verdict_label, 40, bold=True)
        self.verdict_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.verdict_label.setMinimumWidth(260)
        layout.addWidget(self.verdict_label)
        middle = QVBoxLayout()
        # A long text (a note, an older record) shows its start in a narrow window; the
        # tooltip gives all of it. It never makes the window wider than the screen.
        self.info_label = ElidedLabel(min_text="#0000")
        style.set_font(self.info_label, 22, bold=True)
        self.labels_label = ElidedLabel()
        style.set_font(self.labels_label, 18)
        self.activity_label = ElidedLabel()
        self.activity_label.setStyleSheet(f"color: {style.MUTED};")
        style.set_font(self.activity_label, 13)
        middle.addWidget(self.info_label)
        # The activity is on the line of the labels, not on a third line: the bar is two
        # lines high (the main window fits a 1366 x 768 screen).
        # The labels and the reports (FALSE TRIGGER, BALL STILL THERE) get their width first. A
        # long reason of the send state is cut (its tooltip gives all of it).
        second = PriorityRow()
        second.setContentsMargins(0, 0, 0, 0)
        second.setSpacing(6)
        second.add(self.labels_label, priority=0, stretch=1)
        self.send_label = ElidedLabel(min_text="OpenGolfSim")
        style.set_font(self.send_label, 13, bold=True)
        second.add(self.send_label, priority=2)
        second.add(self.activity_label, priority=1)
        middle.addLayout(second)
        layout.addLayout(middle, 1)
        right = QVBoxLayout()
        self.dump_label = ElidedLabel(min_text="#0000")
        style.set_font(self.dump_label, 14, bold=True)
        self.dump_label.setStyleSheet(f"color: {style.MISSED};")
        self.dump_bar = QProgressBar()
        self.dump_bar.setMinimumWidth(260)
        right.addWidget(self.dump_label)
        right.addWidget(self.dump_bar)
        layout.addLayout(right)
        self.clear()

    @property
    def verdict_text(self) -> str:
        return self.verdict_label.text()

    def clear(self) -> None:
        self.summary = None
        self.verdict_label.setText("-")
        self.verdict_label.setStyleSheet(style.badge_css(style.NEUTRAL))
        self.info_label.setText("No record yet")
        self.labels_label.setText("")
        self.show_send(None)
        self.activity_label.setText("")
        self.clear_dump()

    def show_summary(
        self, summary: RecordSummary, in_memory: bool = True, last_number: int | None = None
    ) -> None:
        """Show a record. ``last_number``: the newest record; if the shown record is older,
        the bar says that the keys F, B, L and N change the newest record (core rule)."""
        self.summary = summary
        self.verdict_label.setText(summary.verdict_text)
        self.verdict_label.setStyleSheet(style.badge_css(summary.colour))
        info = [f"#{summary.number:04d}"]
        if summary.trigger:
            info.append(TRIGGER_TEXT.get(summary.trigger, f"{summary.trigger} trigger"))
        if summary.time_text:
            info.append(summary.time_text)
        if not in_memory:
            info.append("(summary only)")
        if last_number is not None and last_number != summary.number:
            info.append(f"(F, B, L, N change the last record #{last_number:04d})")
        self.info_label.setText("   ".join(info))
        self.show_labels(summary)
        self.show_send(summary)

    def show_send(self, summary: RecordSummary | None) -> None:
        """The send state of the record in the OpenGolfSim output. A record without one (the
        output is off) shows nothing."""
        send = None if summary is None else summary.send
        self.send_label.setText(send_text(send))
        self.send_label.setToolTip(send_detail(send))
        if send is not None:
            self.send_label.setStyleSheet(f"color: {SEND_COLOURS[send.state]};")
        self.send_label.setVisible(send is not None)

    def show_labels(self, summary: RecordSummary) -> None:
        parts = [
            f"Club {summary.club or '-'}",
            f"Ball {summary.ball or '-'}",
            summary.player or "no player",
        ]
        if summary.false_trigger:
            # The app reports a false trigger itself when the ball is still on the tee after
            # the shot (tee watcher). Key F removes it (a change of the user).
            parts.append("FALSE TRIGGER (auto)" if summary.false_trigger_auto else "FALSE TRIGGER")
        if summary.bad_capture:
            parts.append("BAD CAPTURE")
        if summary.tee_text:
            parts.append(summary.tee_text)
        if summary.note:
            parts.append(f"Note: {summary.note}")
        if summary.pending:
            parts.append("(change pending)")
        self.labels_label.setText("   ".join(parts))
        tips = []
        if summary.false_trigger_auto:
            tips.append(
                "The app reported the false trigger: the ball was still on the tee after the "
                "trigger. Push F to remove the report."
            )
        if summary.tee_detail:
            tips.append(summary.tee_detail)
        self.labels_label.setToolTip("\n".join(tips))

    def set_activity(self, text: str) -> None:
        self.activity_label.setText(text)

    def show_dump(self, progress: Any) -> None:
        text, value, maximum = dump_progress_text(progress)
        self.dump_number = progress.number
        self.dump_label.setText(f"#{progress.number:04d} Missed shot: receiving data")
        self.dump_label.setToolTip(text)
        self.dump_bar.setRange(0, maximum)
        self.dump_bar.setValue(value)
        self.dump_bar.setFormat(text if maximum == 0 else "%p %")
        self.dump_label.setVisible(True)
        self.dump_bar.setVisible(True)

    def clear_dump(self) -> None:
        self.dump_number = None
        self.dump_label.setVisible(False)
        self.dump_bar.setVisible(False)


class ChecksList(QTreeWidget):
    """The checks of the record: ok or FAIL, required checks in bold, the texts."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setHeaderLabels(["", "Check", "Result"])
        self.setRootIsDecorated(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumWidth(320)
        style.set_font(self, 12)

    def show_checks(self, checks: dict[str, Any] | None, empty_text: str = "No checks") -> None:
        self.clear()
        results = (checks or {}).get("results") or []
        if not results:
            item = QTreeWidgetItem(["", empty_text, ""])
            item.setToolTip(1, empty_text)  # a long text (missed-shot status) is cut
            self.addTopLevelItem(item)
            return
        for result in results:
            if not isinstance(result, dict):
                continue
            ok = result.get("pass") is True
            required = bool(result.get("required"))
            item = QTreeWidgetItem(
                ["ok" if ok else "FAIL", str(result.get("name", "")), str(result.get("text") or "")]
            )
            colour = style.OK if ok else (style.FAIL if required else style.WARNING)
            item.setForeground(0, QBrush(QColor(colour)))
            if required:
                for column in range(3):
                    font = QFont(item.font(column))
                    font.setBold(True)
                    item.setFont(column, font)
            item.setToolTip(2, str(result.get("text") or ""))
            self.addTopLevelItem(item)
        for column in range(3):
            self.resizeColumnToContents(column)

    def rows(self) -> list[tuple[str, str, bool]]:
        """For tests: (status, name, bold) of each row."""
        out = []
        for index in range(self.topLevelItemCount()):
            item = self.topLevelItem(index)
            out.append((item.text(0), item.text(1), item.font(1).bold()))
        return out


def frame_payload(record: Any, camera: str) -> tuple[Any, str]:
    """(image payload or None, caption) of a camera in a shot record: the first frame, or
    of a stream window the frame with the most flashes (``CameraRecord.main_frame``)."""
    cameras = getattr(record, "cameras", None) or {}
    cam = cameras.get(camera)
    if cam is None:
        return None, "no camera data"
    frame = cam.main_frame()
    if frame is None:
        return None, cam.error or f"no frame ({cam.status})"
    place = cam.frames.index(frame) + 1
    more = f" (frame {place} of {len(cam.frames)})" if len(cam.frames) > 1 else ""
    if frame.status != "ok":
        return None, f"frame {frame.status}: {frame.error or cam.error or ''}".strip()
    delay = "" if frame.frame_delay_ms is None else f", delay {frame.frame_delay_ms:.1f} ms"
    caption = f"{frame.width}x{frame.height} {frame.encoding}{delay}{more}"
    if frame.image is None:
        return None, f"no image in memory{more}"
    return frame.image, caption


class ImagePair(QWidget):
    """The images of camera A and camera B side by side, and a fit button."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.views = {"a": ImageView("Camera A"), "b": ImageView("Camera B")}
        self.captions = {"a": ElidedLabel(), "b": ElidedLabel()}
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for column, camera in enumerate(("a", "b")):
            layout.addWidget(self.views[camera], 0, column)
            caption = self.captions[camera]
            caption.setStyleSheet(f"color: {style.MUTED};")
            layout.addWidget(caption, 1, column)
        self.fit_button = QPushButton("Fit images")
        self.fit_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.fit_button.setToolTip("Show the whole images (mouse wheel: zoom, drag: pan)")
        self.fit_button.clicked.connect(self.fit)
        layout.addWidget(self.fit_button, 1, 2)
        layout.setColumnStretch(0, 1)
        layout.setColumnStretch(1, 1)

    def fit(self) -> None:
        for view in self.views.values():
            view.fit()

    def show_record(self, record: Any) -> None:
        for camera in ("a", "b"):
            payload, caption = frame_payload(record, camera)
            self.views[camera].show_image(payload, caption)
            self.captions[camera].setText(f"Camera {camera.upper()}: {caption}")

    def show_text(self, text: str) -> None:
        for camera, view in self.views.items():
            view.show_text(f"Camera {camera.upper()}: {text}")
            self.captions[camera].setText("")
