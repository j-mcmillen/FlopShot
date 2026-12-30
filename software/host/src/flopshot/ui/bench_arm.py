"""The bench arm of the page "Settings" (design 9 and 10.2): only for the first-power procedure.

Only a click with the mouse on "Yes" of the confirmation window sends
``BenchArm(seconds, confirmed=True)``. No key starts the bench arm: the button of the section and
the answer "Yes" take no keyboard focus (Tab and the arrow keys do not go to them), the answers have
no mnemonic ("Yes", not "&Yes"), and the default answer is "No". The section checks the state again
after the answer. The button is not enabled until an ``ArmState`` says that the core can arm and
the strobe is in IDLE.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING

import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from flopshot.core import commands as cmd
from flopshot.ui import firmware_view
from flopshot.ui.setting_editors import (
    SettingRow,
    prepare_editor,
    range_text,
    set_bold,
    text_label,
)
from flopshot.ui.settings_sections import Page
from flopshot.ui.tee_settings import NOT_SENT_TEXT

if TYPE_CHECKING:
    from flopshot.core.outputs import ArmState

# Bench arm limits: firmware README rule R5 (each arm 600 s maximum). The firmware default
# arm time (30 s) is the first value of the field.
BENCH_MIN_S = 1
BENCH_MAX_S = 600
BENCH_DEFAULT_S = 30
# After a bench arm is sent, the button stays disabled until the arm state changes, or for
# this time (the ack time-out of the core is 0.5 s).
BENCH_RESEND_BLOCK_MS = 3000
#: Red letters that a user can read on the dark page.
RED = "#ff5a52"

SAFETY_DOCUMENT = "docs/safety.md"
WARNING_TEXT = (
    "WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ THE SAFETY "
    f"DOCUMENT ({SAFETY_DOCUMENT}) BEFORE YOU OPERATE THE STROBE FROM THE APP."
)
# docs/safety.md section 2.
EYE_TEXT = (
    "DO NOT LOOK AT THE EMITTERS WHEN THE BOARD HAS POWER. Keep a distance of 100 mm or more "
    "between the emitters and the eyes of persons and animals."
)
BENCH_INFO_TEXT = (
    "Use the bench arm only for the first-power procedure. The bank voltage can be 15.8 V or "
    "less. The bench arm has no extension. Keep the eyes of persons and animals away from the "
    "emitters. Push Stop (or Esc) to disarm the strobe immediately."
)


class BenchArmBox(QWidget):
    """The warnings, the time and the button of the bench arm. Stop is in the top bar."""

    def __init__(
        self,
        page: Page,
        clock: Callable[[], int] | None = None,
        firmware_busy: Callable[[], bool] = lambda: False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.page = page
        self._clock = clock or getattr(page.proxy, "now_ns", None) or time.perf_counter_ns
        self._firmware_busy = firmware_busy
        self.arm_state: ArmState | None = None

        warning = text_label(WARNING_TEXT, RED, name="bench_warning")
        eyes = text_label(EYE_TEXT, RED, name="bench_eye_warning")
        warning.setStyleSheet(f"color: {RED}; font-weight: bold; font-size: 14pt;")
        set_bold(eyes, True)

        self.seconds = QSpinBox()
        self.seconds.setObjectName("bench_seconds")
        self.seconds.setRange(BENCH_MIN_S, BENCH_MAX_S)
        self.seconds.setValue(BENCH_DEFAULT_S)
        prepare_editor(self.seconds)
        self.row = SettingRow(
            "Time of the bench arm",
            [self.seconds],
            unit="s",
            info=range_text(f"{BENCH_MIN_S} to {BENCH_MAX_S}", str(BENCH_DEFAULT_S), "s"),
            help_text="The button uses this time. It is not the arm time of the session.",
        )

        self.bench_button = QPushButton("Start the bench arm...")
        self.bench_button.setObjectName("bench_button")
        self.bench_button.setStyleSheet(f"color: {RED}; font-weight: bold;")
        # A click only: no shortcut, and no keyboard focus (Space cannot push it).
        self.bench_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.bench_button.clicked.connect(self.ask_bench_arm)
        self.bench_button.setEnabled(False)  # until an ArmState says IDLE and can arm
        self.state_label = text_label("Strobe state: not known.", name="bench_state")

        buttons = QHBoxLayout()
        buttons.addWidget(self.bench_button)
        buttons.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in (warning, eyes, text_label(BENCH_INFO_TEXT), self.row, self.state_label):
            layout.addWidget(widget)
        layout.addLayout(buttons)

        self.countdown = QTimer(self)
        self.countdown.setInterval(500)
        self.countdown.timeout.connect(self._show_state)
        # After a bench arm is sent: no second one until the arm state changes.
        self._sent_state: str | None = None
        self.resend_block = QTimer(self)
        self.resend_block.setSingleShot(True)
        self.resend_block.setInterval(BENCH_RESEND_BLOCK_MS)
        self.resend_block.timeout.connect(self._end_resend_block)

    def confirm_box(self, seconds: int) -> QMessageBox:
        """The confirmation window: on the heap (a child of this box). The default answer is "No".
        "Yes" takes no keyboard focus and has no mnemonic, thus no key gives "Yes": only a click
        does."""
        box = QMessageBox(
            QMessageBox.Icon.Warning,
            "Confirm the bench arm",
            f"{WARNING_TEXT}\n\n{EYE_TEXT}\n\nThe strobe will be armed for {seconds} s in "
            "bench arm.\n\nAre the eyes of all persons and animals away from the emitters?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            self,
        )
        # A window of the operating system (macOS) has its own rules for the keys.
        box.setOption(QMessageBox.Option.DontUseNativeDialog)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        box.setEscapeButton(QMessageBox.StandardButton.No)
        for button, text in (
            (QMessageBox.StandardButton.Yes, "Yes"),
            (QMessageBox.StandardButton.No, "No"),
        ):
            widget = box.button(button)
            if widget is not None:
                widget.setText(text)
        yes = box.button(QMessageBox.StandardButton.Yes)
        yes.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        yes.setAutoDefault(False)
        return box

    def ask_bench_arm(self) -> None:
        if not self.bench_button.isEnabled():
            return
        if self._firmware_busy():
            self.page.report("warning", firmware_view.BUSY_ARM_TEXT)
            return
        seconds = int(self.seconds.value())
        lo, hi = self.seconds.minimum(), self.seconds.maximum()
        if not lo <= seconds <= hi:  # the spin box prevents this
            return
        box = self.confirm_box(seconds)
        yes = run_confirm_box(box)
        if not shiboken6.isValid(self):  # the app closed while the box was open
            return
        if shiboken6.isValid(box):
            box.deleteLater()
        if not yes:
            self.page.report("info", "The bench arm is cancelled. Nothing is sent.")
            return
        if not self.bench_button.isEnabled():  # the state changed while the box was open
            self.page.report(
                "warning", "The arm state changed. The bench arm is cancelled. Nothing is sent."
            )
            return
        if self._firmware_busy():  # an update started while the box was open
            self.page.report("warning", firmware_view.BUSY_ARM_TEXT)
            return
        if not self.page.send(cmd.BenchArm(seconds=seconds, confirmed=True)):
            self.page.report("info", NOT_SENT_TEXT)
            return
        self.page.report("info", f"Sent: bench arm for {seconds} s.")
        self._sent_state = self.arm_state.state if self.arm_state is not None else "idle"
        self.bench_button.setEnabled(False)
        self.resend_block.start()

    def _end_resend_block(self) -> None:
        self._sent_state = None
        self._show_state()

    def session_ended(self) -> None:
        """No session: the state is not known, and the button does not operate."""
        self.arm_state = self._sent_state = None
        self.countdown.stop()
        self.resend_block.stop()
        self.bench_button.setEnabled(False)
        self.state_label.setText("Strobe state: not known.")
        self.state_label.setStyleSheet("")

    def on_arm_state(self, state: ArmState) -> None:
        self.arm_state = state
        if self._sent_state is not None and state.state != self._sent_state:
            self._sent_state = None  # the arm state changed: the normal rule applies again
            self.resend_block.stop()
        self._show_state()

    def _show_state(self) -> None:
        state = self.arm_state
        if state is None:
            return
        name = state.state or ("armed" if state.armed else "idle")
        text = f"Strobe state: {name.upper()}."
        left = None
        if state.arm_end_ns is not None and name in ("armed", "bench"):
            left = max(0.0, (state.arm_end_ns - self._clock()) / 1e9)
            text += f" Disarms in {left:.0f} s."
        if not state.can_arm and state.reason:
            text += f" Cannot arm: {state.reason}"
        self.state_label.setText(text)
        armed = name in ("armed", "bench") or state.armed
        self.state_label.setStyleSheet(f"color: {RED}; font-weight: bold;" if armed else "")
        # The firmware accepts the bench arm only in IDLE; the core checks it again.
        enabled = bool(state.can_arm) and name == "idle" and not state.armed
        self.bench_button.setEnabled(enabled and self._sent_state is None)
        if left is not None and left > 0:
            if not self.countdown.isActive():
                self.countdown.start()
        else:
            self.countdown.stop()


def run_confirm_box(box: QMessageBox) -> bool:
    """Show the confirmation window and wait. True only for "Yes". (In the window of the bench arm,
    no key gives "Yes": ``confirm_box``.) The tests replace this function."""
    box.exec()
    return is_yes(box)


def is_yes(box: QMessageBox) -> bool:
    """The answer of the closed confirmation window."""
    if not shiboken6.isValid(box):
        return False
    yes = box.button(QMessageBox.StandardButton.Yes)
    return yes is not None and box.clickedButton() is yes
