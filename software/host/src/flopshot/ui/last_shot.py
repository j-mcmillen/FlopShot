"""The parts of a shot that the main window and the shot browser show (design 10.1, issue #33): the
list of the capture checks and the two images. Also the text of a missed-shot transfer.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from flopshot.ui import style
from flopshot.ui.fit import ElidedLabel
from flopshot.ui.images import ImageView

TRIGGER_TEXT = {"radar": "radar trigger", "mic": "mic trigger", "manual": "manual trigger"}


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


class ChecksList(QTreeWidget):
    """The checks of the record: ok or FAIL, required checks in bold, the texts."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setHeaderLabels(["", "Check", "Result"])
        self.setRootIsDecorated(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumWidth(320)
        # The box is low: a scroll bar at its bottom hides a check. The tooltip has a long text.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        style.set_font(self, 12)

    def show_checks(self, checks: dict[str, Any] | None, empty_text: str = "No checks") -> None:
        self.clear()
        results = (checks or {}).get("results") or []
        if not results:
            item = QTreeWidgetItem(["", empty_text, ""])
            item.setToolTip(1, empty_text)  # a long text (missed-shot status) is cut
            self.addTopLevelItem(item)
            self.resizeColumnToContents(0)
            self.resizeColumnToContents(1)
            return
        failed: list[tuple[bool, QTreeWidgetItem]] = []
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
            if not ok:
                failed.append((required, item))
        for column in range(2):  # the last column has the remaining width
            self.resizeColumnToContents(column)
        if failed:  # a failed required check is visible at once
            self.scrollToItem(max(failed, key=lambda pair: pair[0])[1])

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
        self.fit_button = QPushButton("Fit images")
        self.fit_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.fit_button.setToolTip("Show the whole images (mouse wheel: zoom, drag: pan)")
        self.fit_button.clicked.connect(self.fit)
        # The button is beside the caption of camera B: the images get all the width.
        beside = QHBoxLayout()
        beside.setContentsMargins(0, 0, 0, 0)
        beside.addWidget(self.captions["b"], 1)
        beside.addWidget(self.fit_button)
        layout.addWidget(self.captions["a"], 1, 0)
        layout.addLayout(beside, 1, 1)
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
