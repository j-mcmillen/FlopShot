"""The fault window (design 9): a red modal window over the main window.

It shows the text of the firmware. If the text tells the user to disconnect the power
supply (``power_off``), the window shows this instruction first. The app does not arm again
until the user closes this window: the close sends ``AcknowledgeFault()`` (the main window
does it, on the signal ``acknowledged``). Esc does not close the window: in this app Esc
means Stop, and a key that the user pushes by habit must not acknowledge a fault. The close
button takes no keyboard focus, thus Space and Enter do not close the window either.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QKeyEvent
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout, QWidget

from flopshot.ui import style

POWER_OFF_TEXT = "DISCONNECT THE POWER SUPPLY NOW. KEEP AWAY FROM THE EMITTERS."
TITLE_TEXT = "STROBE FAULT. DO NOT ARM THE STROBE."
#: The title when the firmware text tells the user to disconnect the power supply (or that a
#: failure possibly keeps the emitters on): the app cannot say that the strobe is disarmed.
POWER_OFF_TITLE_TEXT = "STROBE FAULT. THE EMITTERS CAN STILL BE ON."
CLOSE_TEXT = "I have read the text. Close this window."


class FaultWindow(QDialog):
    acknowledged = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("FlopShot: strobe fault")
        self.setModal(True)
        self.setStyleSheet(
            f"QDialog {{ background-color: {style.FAIL}; }} QLabel {{ color: white; }}"
        )
        self.setMinimumSize(640, 360)
        self.texts: list[str] = []
        self.power_off = False
        self._done = False
        layout = QVBoxLayout(self)
        self.power_label = QLabel(POWER_OFF_TEXT)
        style.set_font(self.power_label, 26, bold=True)
        self.power_label.setWordWrap(True)
        self.title_label = QLabel(TITLE_TEXT)
        style.set_font(self.title_label, 20, bold=True)
        self.text_label = QLabel()
        self.text_label.setWordWrap(True)
        self.text_label.setTextFormat(Qt.TextFormat.PlainText)
        self.text_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        style.set_font(self.text_label, 16)
        self.note_label = QLabel(
            "The app does not arm the strobe until you close this window. "
            "Read the safety document (docs/safety.md) before you arm again."
        )
        self.note_label.setWordWrap(True)
        self.close_button = QPushButton(CLOSE_TEXT)
        style.set_font(self.close_button, 14, bold=True)
        self.close_button.setAutoDefault(False)
        # No keyboard focus: a key that the user pushes by habit (Space, Enter) must not
        # close the window. Only a click closes it.
        self.close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_button.clicked.connect(self.accept)
        layout.addWidget(self.power_label)
        layout.addWidget(self.title_label)
        layout.addWidget(self.text_label, 1)
        layout.addWidget(self.note_label)
        layout.addWidget(self.close_button)
        self.power_label.setVisible(False)

    def add_fault(self, text: str, power_off: bool) -> None:
        """A fault (a second fault while the window is open adds its text)."""
        if text and text not in self.texts:
            self.texts.append(text)
        self.power_off = self.power_off or power_off
        self.power_label.setVisible(self.power_off)
        self.title_label.setText(POWER_OFF_TITLE_TEXT if self.power_off else TITLE_TEXT)
        self.text_label.setText("\n\n".join(self.texts))

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt name)
        if event.key() == Qt.Key.Key_Escape:
            event.accept()  # Esc is Stop (the main window sends it); it does not close
            return
        super().keyPressEvent(event)

    def reject(self) -> None:
        """Esc calls reject(); only the button or the window close acknowledge."""

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt name)
        """The close button of the title bar: acknowledge and close."""
        self._acknowledge()
        self.done(QDialog.DialogCode.Accepted)
        event.accept()

    def accept(self) -> None:
        self._acknowledge()
        super().accept()

    def close_without_acknowledge(self) -> None:
        """The core cleared the fault (``FaultCleared``): close, send nothing."""
        self._done = True
        self.done(QDialog.DialogCode.Accepted)

    def _acknowledge(self) -> None:
        if not self._done:
            self._done = True
            self.acknowledged.emit()
