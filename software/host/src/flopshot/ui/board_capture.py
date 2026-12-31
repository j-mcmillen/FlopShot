"""The display of the camera calibration with the strobe (issue #528; software/docs/calibration.md
section 5): the timed guidance for a person that stands at the unit with the board.

``BoardCaptureView`` is a tab of the calibration window. It shows the events of the core
(``BoardCaptureEvent``) in letters that a person can read from the unit. It sends
the commands of its buttons. It decides nothing. The beeps are only an addition: the display alone
is sufficient (the bench computer has no speaker).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from flopshot.core import commands as cmd
from flopshot.ui import style
from flopshot.ui.bridge import AppProxy
from flopshot.ui.stop_path import send_stop

#: The safety rule on the display (docs/safety.md, section 2.5).
SAFETY_TEXT = (
    "SAFETY: hold the board 0.3 m or more from the unit. Keep 100 mm or more between the emitters "
    "and the eyes. Do not put your head between the board and the unit. Keep children and animals "
    "away. A continuous light of the lamp IR ON (D8) shows a fault: disconnect the USB-C power "
    "supply."
)
#: A person must be able to read the safety rule from the unit (points).
SAFETY_POINTS = 18
#: The large word and its colour for each phase.
WORDS: dict[str, tuple[str, str]] = {
    "off": ("NOT STARTED", style.NEUTRAL),
    "start": ("GO TO THE UNIT", style.NEUTRAL),
    "still": ("HOLD STILL", style.FAIL),
    "picture": ("HOLD STILL", style.FAIL),
    "move": ("MOVE", style.PASS),
    "wait": ("WAIT", style.MISSED),
    "paused": ("PAUSED", style.MISSED),
    "calculating": ("CALCULATING", style.NEUTRAL),
    "done": ("DONE", style.PASS),
    "failed": ("NO RESULT", style.FAIL),
}
#: The phases in which the pictures are taken.
CYCLE = frozenset({"start", "still", "picture", "move", "wait"})
TRENDS = {
    "better": ("BETTER", style.OK),
    "worse": ("WORSE", style.LEVEL_COLOURS["error"]),
    "same": ("SAME", style.MUTED),
}


def bgr_image(view: np.ndarray) -> QImage:
    """A colour picture (BGR) of the core as a QImage with its own pixels."""
    data = np.ascontiguousarray(view)
    height, width = data.shape[:2]
    return QImage(data.data, width, height, data.strides[0], QImage.Format.Format_BGR888).copy()


def result_lines(result: Any) -> str:
    """The residuals of a camera calibration in some words."""
    parts = [
        f"Camera {c.upper()}: error {lens.rms_px:.3f} px ({lens.views} pictures)"
        for c, lens in sorted(result.cameras.items())
    ]
    st = result.stereo
    if st is not None:
        parts.append(
            f"Distance of the cameras: {st.baseline_m * 1000:.1f} mm, error between them "
            f"{st.epipolar_rms_px:.3f} px ({st.pairs} pairs)"
        )
    parts += [
        f"{'REFUSED' if r.level == 'refuse' else 'Warning'}: {r.text}" for r in result.reasons
    ]
    return "\n".join(parts)


class PictureLabel(QLabel):
    """A picture that fills its place and keeps its shape."""

    def __init__(self) -> None:
        super().__init__()
        self._pixmap: QPixmap | None = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(240, 150)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setStyleSheet("background-color: #000000;")

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(480, 300)

    def show_view(self, view: np.ndarray | None) -> None:
        self._pixmap = None if view is None else QPixmap.fromImage(bgr_image(view))
        self._scale()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._scale()

    def _scale(self) -> None:
        if self._pixmap is None:
            self.clear()
            return
        self.setPixmap(
            self._pixmap.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )


class CameraPanel(QWidget):
    """One camera: the picture and the result of the pose."""

    def __init__(self, camera: str) -> None:
        super().__init__()
        self.camera = camera
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        title = QLabel(f"Camera {camera.upper()}")
        style.set_font(title, 16, bold=True)
        self.picture = PictureLabel()
        self.text = QLabel("-")
        self.text.setWordWrap(True)
        style.set_font(self.text, 16, bold=True)
        layout.addWidget(title)
        layout.addWidget(self.picture, 1)
        layout.addWidget(self.text)

    def clear(self) -> None:
        self.picture.show_view(None)
        self.text.setText("-")
        self.text.setStyleSheet("")

    def show_pose(self, pose: Any) -> None:
        self.picture.show_view(pose.view)
        self.text.setText(pose.text)
        self.text.setStyleSheet(f"color: {style.OK if pose.ok else style.WARNING};")


class BoardCaptureView(QWidget):
    """The tab of the pictures of the board (module text)."""

    #: "Continue": the calibration window sends the start command.
    start_requested = Signal(bool)  # True: with the pictures until now
    #: "Calculate now": the calibration window adds the sizes of the board and sends the command.
    calculate_requested = Signal()

    def __init__(self, proxy: AppProxy) -> None:
        super().__init__()
        self.proxy = proxy
        self.phase = "off"
        #: The window sent a start command: the end must go also before the first event of the core.
        self._started = False
        self._end_ns: int | None = None
        layout = QVBoxLayout(self)
        self.word = QLabel()
        self.word.setAlignment(Qt.AlignmentFlag.AlignCenter)
        style.set_font(self.word, 72, bold=True)
        self.instruction = QLabel()
        self.instruction.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.instruction.setWordWrap(True)
        style.set_font(self.instruction, 20, bold=True)
        self.pose = QLabel()
        self.pose.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pose.setWordWrap(True)
        style.set_font(self.pose, 24, bold=True)
        #: A problem that must stay on the display (a board that is not valid).
        self.notice = QLabel()
        self.notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.notice.setWordWrap(True)
        style.set_font(self.notice, 20, bold=True)
        self.notice.setStyleSheet(f"color: {style.LEVEL_COLOURS['error']};")
        layout.addWidget(self.word)
        layout.addWidget(self.instruction)
        layout.addWidget(self.notice)
        layout.addWidget(self.pose)

        row = QHBoxLayout()
        self.panels = {c: CameraPanel(c) for c in ("a", "b")}
        for panel in self.panels.values():
            row.addWidget(panel, 1)
        layout.addLayout(row, 1)

        self.count = QLabel()
        self.count.setWordWrap(True)  # the text must not make the window wider than the screen
        style.set_font(self.count, 20, bold=True)
        self.progress = QProgressBar()
        self.missing = QLabel()
        self.missing.setWordWrap(True)
        layout.addWidget(self.count)
        layout.addWidget(self.progress)
        layout.addWidget(self.missing)
        self.safety = QLabel(SAFETY_TEXT)
        self.safety.setWordWrap(True)
        style.set_font(self.safety, SAFETY_POINTS, bold=True)
        self.safety.setStyleSheet(f"color: {style.WARNING};")
        layout.addWidget(self.safety)

        buttons = QHBoxLayout()
        self.stop_btn = QPushButton("STOP the strobe (Esc)")
        self.stop_btn.setStyleSheet(style.button_css(style.ARMED))
        self.stop_btn.clicked.connect(self._stop)
        self.continue_btn = QPushButton("Continue with these pictures")
        self.continue_btn.clicked.connect(lambda: self.start_requested.emit(True))
        self.calculate_btn = QPushButton("Calculate now")
        self.calculate_btn.clicked.connect(lambda: self.calculate_requested.emit())
        self.end_btn = QPushButton("End without a result")
        self.end_btn.clicked.connect(self.end)
        for button in (
            self.stop_btn,
            self.continue_btn,
            self.calculate_btn,
            self.end_btn,
        ):
            button.setAutoDefault(False)  # Enter in the window pushes none of them
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            buttons.addWidget(button)
        layout.addLayout(buttons)

        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._show_word)
        self.show_notice("")
        self._show_state()

    # ------------------------------------------------------------------ state

    @property
    def in_work(self) -> bool:
        """The core takes pictures or waits for the user."""
        return self.phase in CYCLE or self.phase in ("paused", "calculating")

    def reset(self) -> None:
        """No session: nothing is in work."""
        self.phase, self._end_ns = "off", None
        self._started = False
        self.show_notice("")
        self.instruction.setText("")
        self.pose.setText("")
        self.missing.setText("")
        self._show_state()

    def end(self) -> None:
        """End the pictures (also when the window closes). After a start command of the window, the
        end always goes: the first event of the core is possibly on its way, and then this display
        does not know the state. The core ignores an end with no effect."""
        if self._started or self.phase != "off":
            self.proxy.command(cmd.EndBoardCapture(False))
        self._started = False

    def started(self) -> None:
        """The window sent a start command."""
        self._started = True
        self.show_notice("")

    def show_notice(self, text: str) -> None:
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    def enable_start(self, enable: bool) -> None:
        """False: a start command waits for the answer of the core."""
        self.continue_btn.setEnabled(enable)

    @property
    def takes_esc(self) -> bool:
        """Esc stops the strobe, but does not close the window: the user continues after the stop,
        or reads the result on this tab."""
        return self.in_work or (self.phase in ("done", "failed") and self.isVisible())

    def _stop(self) -> None:
        result = send_stop(self.proxy)
        if not result.sent:
            self.instruction.setText(result.text)

    # ------------------------------------------------------------------ the events

    def on_board_capture(self, event: Any) -> None:
        before, self.phase = self.phase, event.phase
        self._end_ns = event.phase_end_ns
        self.show_notice("")
        self.instruction.setText(event.text)
        colour = style.OK if event.pose_good else style.LEVEL_COLOURS["error"]
        self.pose.setText(event.pose_text)
        self.pose.setStyleSheet(f"color: {colour};")
        if not event.cameras and event.phase == "start":
            for panel in self.panels.values():
                panel.clear()
        for camera, pose in event.cameras.items():
            self.panels[camera].show_pose(pose)
        self.count.setText(
            f"Good poses: {event.pictures}.  With the two cameras: {event.pairs} of "
            f"{event.pairs_wanted}.  Poses: {event.poses}.  "
            f"Movement not known: {event.unchecked}."
        )
        self.progress.setRange(0, max(1, event.pairs_wanted))
        self.progress.setValue(min(event.pairs, max(1, event.pairs_wanted)))
        if event.result is not None:
            self.missing.setText(result_lines(event.result))
        else:
            self.missing.setText("\n".join(f"- {m}" for m in event.missing[:4]))
        self.continue_btn.setVisible(event.can_continue)
        if self.phase != before:
            self._beep()
        self._show_state()

    def _beep(self) -> None:
        """One beep: hold still. Two: move. Three: the user must do something."""
        times = {"still": 1, "move": 2, "paused": 3, "done": 3, "failed": 3}.get(self.phase, 0)
        for k in range(times):
            QTimer.singleShot(200 * k, self, QApplication.beep)

    # ------------------------------------------------------------------ the display

    def _show_word(self) -> None:
        word, colour = WORDS[self.phase]
        if self._end_ns is not None:
            left = max(0, math.ceil((self._end_ns - self.proxy.now_ns()) / 1e9))
            word = f"{word}  {left}"
        self.word.setText(word)
        self.word.setStyleSheet(style.badge_css(colour))

    def _show_state(self) -> None:
        cycle = self.phase in CYCLE or self.phase in ("paused", "failed")
        self.calculate_btn.setVisible(cycle)
        result = self.phase == "done"
        self.end_btn.setText("End" if result else "End without a result")
        self.end_btn.setVisible(cycle or result)
        if self.phase not in ("paused", "failed"):
            self.continue_btn.setVisible(False)
        if self._end_ns is not None:
            self._timer.start()
        else:
            self._timer.stop()
        self._show_word()
