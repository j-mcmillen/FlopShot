"""The warning that stays in the main window: OpenGolfSim gets shots without the full
calibration (issue #411).

The core gives the calibration of the live analysis (``LiveCalibrationStatus``) and the state
of the OpenGolfSim output (``OpenGolfSimStatus.enabled``). The warning shows while the output
is on and the mode is "nominal" (no camera calibration is used) or "no_session" (a camera
calibration, but no session calibration). It only informs: the shots are still sent.

``calibration_warning`` decides and makes the texts, without a widget. ``CalibrationWarningBar``
shows them; without a warning it is hidden and takes no space in the window.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtWidgets import QFrame, QVBoxLayout, QWidget

from flopshot.core.analysis import MODE_NO_SESSION, MODE_NOMINAL
from flopshot.core.outputs import LiveCalibrationStatus
from flopshot.ui import style
from flopshot.ui.fit import ElidedLabel

#: The first line for each mode that has a warning. The effect on the shot data comes before
#: the details: a narrow window shows only the start of the line.
HEADLINES: dict[str, str] = {
    MODE_NOMINAL: (
        "CAMERA CALIBRATION NOT USED: shot data estimated, horizontal launch angle sent as 0 "
        "(default lens of another unit, one camera)"
    ),
    MODE_NO_SESSION: (
        "NO SESSION CALIBRATION: horizontal launch angle not measured, sent as 0 "
        "(the camera calibration is used)"
    ),
}
STILL_SENT_TEXT = "The app still sends the shots to OpenGolfSim."


@dataclass(frozen=True, slots=True)
class CalibrationWarning:
    headline: str  # the state and its effect on the shot data, one of HEADLINES
    reason: str  # the sentence of the analysis that tells the reason, or ""

    @property
    def detail(self) -> str:
        """The full text (the tooltip)."""
        return "\n".join(t for t in (self.headline, self.reason, STILL_SENT_TEXT) if t)


def calibration_warning(
    status: LiveCalibrationStatus | None, output_on: bool
) -> CalibrationWarning | None:
    """The warning for the last status of the live calibration (None: no status in this
    session) and the OpenGolfSim output, or None: no warning."""
    if status is None or not output_on:
        return None
    headline = HEADLINES.get(status.mode)
    if headline is None:  # "full", "synthetic" or "unknown"
        return None
    return CalibrationWarning(headline, " ".join(status.text.split()))


class CalibrationWarningBar(QFrame):
    """The warning in two lines: the state, then the reason. A line that is too long shows its
    start and "..."; the tooltip gives the full text."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.warning: CalibrationWarning | None = None
        self.setObjectName("calibrationWarning")
        self.setStyleSheet(
            f"#calibrationWarning {{ background-color: {style.WARNING}; border-radius: 4px; }}"
            f"#calibrationWarning QLabel {{ color: {style.BACKGROUND}; }}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 2, 8, 2)
        layout.setSpacing(0)
        self.headline_label = ElidedLabel()
        style.set_font(self.headline_label, 12, bold=True)
        self.reason_label = ElidedLabel()
        style.set_font(self.reason_label, 11)
        layout.addWidget(self.headline_label)
        layout.addWidget(self.reason_label)
        self.setVisible(False)

    def show_warning(self, warning: CalibrationWarning | None) -> None:
        """Show this warning, or hide the bar (None)."""
        if warning == self.warning:
            return
        self.warning = warning
        if warning is not None:
            self.headline_label.setText(warning.headline)
            self.reason_label.setText(warning.reason)
            self.reason_label.setVisible(bool(warning.reason))
            # The labels too: an elided label shows its own tooltip, not that of the bar.
            for widget in (self, self.headline_label, self.reason_label):
                widget.setToolTip(warning.detail)
        self.setVisible(warning is not None)
