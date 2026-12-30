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

#: The mark of the parts of the shown record while a newer shot is in work, and their opacity.
PREVIOUS_TEXT = "previous shot"
DIM_OPACITY = 0.4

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


STATUS_ROLE = Qt.ItemDataRole.UserRole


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
        self.dimmed = False

    def set_dimmed(self, dimmed: bool) -> None:
        """The main window: a newer shot is in work, and the checks are not the checks of it."""
        if dimmed != self.dimmed:
            self.dimmed = dimmed
            for index in range(self.topLevelItemCount()):
                self._colour(self.topLevelItem(index))

    def _colour(self, item: QTreeWidgetItem) -> None:
        """The colour of the status (``STATUS_ROLE``), and the usual colour of the texts."""
        for column in range(3):
            name = (item.data(0, STATUS_ROLE) if column == 0 else None) or style.TEXT
            colour = QColor(name)
            if self.dimmed:
                colour.setAlphaF(DIM_OPACITY)
            item.setForeground(column, QBrush(colour))

    def show_checks(self, checks: dict[str, Any] | None, empty_text: str = "No checks") -> None:
        self.clear()
        results = (checks or {}).get("results") or []
        if not results:
            item = QTreeWidgetItem(["", empty_text, ""])
            item.setToolTip(1, empty_text)  # a long text (missed-shot status) is cut
            self._colour(item)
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
            item.setData(0, STATUS_ROLE, colour)
            self._colour(item)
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
        #: The number of the record in the captions ("#0042"), or "", and the texts after it.
        self._name = ""
        self._texts = {"a": "", "b": ""}
        self.dimmed = False
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for column, camera in enumerate(("a", "b")):
            layout.addWidget(self.views[camera], 0, column)
            self.captions[camera].setStyleSheet(f"color: {style.MUTED};")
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

    def set_dimmed(self, dimmed: bool) -> None:
        """The main window: a newer shot is in work, and the images are not the images of it."""
        if dimmed != self.dimmed:
            self.dimmed = dimmed
            for view in self.views.values():
                view.set_opacity(DIM_OPACITY if dimmed else 1.0)
            self._show_captions()

    def _show_captions(self) -> None:
        mark = f" ({PREVIOUS_TEXT})" if self.dimmed and self._name else ""
        colour = style.WARNING if mark else style.MUTED
        for camera, caption in self.captions.items():
            caption.setText(f"{self._name}{mark}  {self._texts[camera]}".strip())
            caption.setStyleSheet(f"color: {colour};")

    def show_record(self, record: Any, name: str = "") -> None:
        """``name``: the record number at the start of the captions (the main window)."""
        self._name = name
        for camera in ("a", "b"):
            payload, caption = frame_payload(record, camera)
            self.views[camera].show_image(payload, caption)
            self._texts[camera] = f"Camera {camera.upper()}: {caption}"
        self._show_captions()

    def show_text(self, text: str, name: str = "") -> None:
        self._name = name
        for camera, view in self.views.items():
            view.show_text(f"Camera {camera.upper()}: {text}")
            self._texts[camera] = ""
        self._show_captions()
