"""The page "Setup" of the main window (design 10.1, issue #593).

This first part has the box "Session". The list of the steps comes with the next part.
"""

from __future__ import annotations

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QVBoxLayout, QWidget

from flopshot.ui.session_box import SessionBox


class SetupPage(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session_box = SessionBox()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.session_box)
        layout.addStretch(1)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(600, 200)
