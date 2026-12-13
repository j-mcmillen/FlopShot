"""The message line and the message log of the main window. Errors are red."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from flopshot.ui import style

MAX_MESSAGES = 300


class MessagePanel(QWidget):
    """The newest message in one line (large), and a log of the last messages."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.line = QLabel()
        self.line.setWordWrap(True)
        style.set_font(self.line, 13, bold=True)
        self.log = QListWidget()
        self.log.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.log.setMinimumHeight(36)
        layout.addWidget(self.line)
        layout.addWidget(self.log, 1)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 (Qt name)
        # The line can wrap, but the panel does not ask for a height for its width. With such
        # a height, the layout of the main window takes it as the minimum height of the panel
        # (140 pixels) and makes the images lower than their minimum on a 1366 x 768 screen.
        return False

    def add(self, level: str, source: str, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        where = f"{source}: " if source else ""
        entry = f"{stamp}  {level.upper():7}  {where}{text}"
        item = QListWidgetItem(entry)
        colour = style.LEVEL_COLOURS.get(level, style.TEXT)
        item.setForeground(QBrush(QColor(colour)))
        self.log.insertItem(0, item)
        while self.log.count() > MAX_MESSAGES:
            self.log.takeItem(self.log.count() - 1)
        self.line.setText(f"{where}{text}")
        self.line.setStyleSheet(f"color: {colour};")

    def entries(self) -> list[str]:
        return [self.log.item(i).text() for i in range(self.log.count())]
