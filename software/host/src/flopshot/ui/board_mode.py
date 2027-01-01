"""The mode of the pictures of the calibration board, and the time of a pose during the pictures
(issue #665; software/docs/calibration.md section 5.5).

``ModeChoice`` selects before the start what starts each picture (``StartBoardCapture.trigger``):
the board in the box and still, or the clock. ``PoseTimeRow`` shows the time of a pose while the
pictures run by the time, with a button for less and one for more. The two widgets only tell what
the user wants: the page gives it to ``BoardStep``. They never arm, start or flash.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QVBoxLayout, QWidget

from flopshot.core.board_capture import (
    AUTO_WAIT_S,
    HOLD_S,
    OTHER_STILL_S,
    POSE_MAX_S,
    POSE_MIN_S,
)
from flopshot.ui.fit import ElidedLabel
from flopshot.ui.setting_editors import prepare_editor, text_label
from flopshot.ui.step_page import push_button

STILL, TIME = "still", "time"
#: The first one is the default.
MODES = (("When the board is in the box and still", STILL), ("By the time", TIME))
MODE_TEXTS = {
    STILL: (
        "Put the board in the box on the live picture and hold it still: the app takes the picture "
        f"WITHOUT A COUNTDOWN. Also outside the box, when the board is still for "
        f"{OTHER_STILL_S:.0f} s. After {AUTO_WAIT_S:.0f} s, the clock takes one."
    ),
    TIME: (
        "The app takes a picture each time that the time for a pose ended, also if the board is "
        "not at a good place. You can change the time during the pictures."
    ),
}
#: Beside the button "Continue": the values are possibly below the edge of the window then.
CONTINUE_TEXTS = {
    STILL: (
        'Mode (field "Take each picture"): when the board is in the box and still, or for '
        f"{OTHER_STILL_S:.0f} s outside it, WITHOUT A COUNTDOWN."
    ),
    TIME: (
        f'Mode (field "Take each picture"): by the time, {HOLD_S:g} s of HOLD STILL before the '
        "flashes."
    ),
}
STEP_S = 1.0


class ModeChoice(QWidget):
    """The choice, with the text of the selected mode."""

    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.combo = QComboBox()
        for text, trigger in MODES:
            self.combo.addItem(text, trigger)
        prepare_editor(self.combo)
        # Not the length of its longest text: as for the list "Optics" (Windows, #640).
        self.combo.setMinimumContentsLength(12)
        self.text = text_label(name="values_mode")
        lines = QVBoxLayout(self)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(3)
        lines.addWidget(self.combo)
        lines.addWidget(self.text)
        self.combo.currentIndexChanged.connect(self._changed)
        self._changed()

    def _changed(self, *_: object) -> None:
        self.text.setText(MODE_TEXTS[self.trigger])
        self.changed.emit()

    @property
    def trigger(self) -> str:
        return str(self.combo.currentData())


class PoseTimeRow(QWidget):
    """The time of a pose of the pictures that run."""

    asked = Signal(float)  # a click: the time that the user wants (s)

    def __init__(self) -> None:
        super().__init__()
        self.label = ElidedLabel(min_text="Pose")
        self.less_button = push_button("\N{MINUS SIGN}", "Less time for each pose")
        self.more_button = push_button("+", "More time for each pose")
        self.less_button.clicked.connect(lambda: self._ask(-STEP_S))
        self.more_button.clicked.connect(lambda: self._ask(STEP_S))
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        line.addWidget(self.label, 1)
        line.addWidget(self.less_button)
        line.addWidget(self.more_button)
        self._seconds: float | None = None
        self.hide()

    def show_time(self, seconds: float | None) -> None:
        """None: the time cannot change now."""
        self._seconds = seconds
        self.setVisible(seconds is not None)
        if seconds is None:
            return
        self.label.setText(f"Time for each pose: {seconds:g} s")
        self.less_button.setEnabled(seconds > POSE_MIN_S)
        self.more_button.setEnabled(seconds < POSE_MAX_S)

    def _ask(self, change: float) -> None:
        if self._seconds is not None:
            self.asked.emit(min(POSE_MAX_S, max(POSE_MIN_S, self._seconds + change)))
