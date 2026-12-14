"""The message line and the message log of the main window. Errors are red."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from flopshot.ui import style
from flopshot.ui.fit import ElidedLabel

MAX_MESSAGES = 300


class MessageLine(ElidedLabel):
    """The large message line: one line, never cut.

    A text that is too long for the width shows its start and an ellipsis ("..."), and the
    tooltip gives all of the text. ``text()`` gives all of the text. The height is always the
    height of one line of the font, also without a text and in a small window: the layout
    cannot make the line lower (review R1: a message of two lines got the height of about one
    line and a half, and its letters were cut at the top and at the bottom).
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent=parent)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def line_height(self) -> int:
        """The height that one line of the font needs, as ``QLabel`` measures it (with some
        fonts it is 1 pixel more than the height of the font metrics). The text on the screen
        is always one line, thus the height does not change with the message."""
        return max(QLabel.sizeHint(self).height(), self.fontMetrics().height())

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(super().sizeHint().width(), self.line_height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(super().minimumSizeHint().width(), self.line_height())


class MessagePanel(QWidget):
    """The newest message in one line (large), and a log of the last messages."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.line = MessageLine()
        style.set_font(self.line, 13, bold=True)
        self.log = QListWidget()
        self.log.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.log.setMinimumHeight(36)
        layout.addWidget(self.line)
        layout.addWidget(self.log, 1)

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
        # The large line is one line: a line break of the message shows as a space there.
        self.line.setText(" ".join(f"{where}{text}".splitlines()))
        self.line.setToolTip(f"{where}{text}")
        self.line.setStyleSheet(f"color: {colour};")

    def entries(self) -> list[str]:
        return [self.log.item(i).text() for i in range(self.log.count())]
