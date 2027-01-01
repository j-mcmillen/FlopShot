"""The warning that stays in the main window: the live analysis gives OpenGolfSim shots
without the full calibration (issue #411).

The core gives the calibration of the live analysis (``LiveCalibrationStatus``) and the state
of the OpenGolfSim output (``OpenGolfSimStatus.enabled``). The warning shows while the output
is on and the mode is "nominal" (no camera calibration applies) or "no_session" (a camera
calibration, but no session calibration). It also shows for the mode "full" when the session
calibration still uses an old camera calibration (``REASON_SESSION_CALIBRATION_OLD_CAMERA``).

The two states are different (opengolfsim-output.md, section 4.1):

- "nominal": the shots have no ball values, and no shot goes to OpenGolfSim (owner decision of 31
  December 2026, issue #627). The first line tells it, and what to do.
- "no_session", and "full" with the old camera calibration: the state does not block a shot. The
  rules of the output decide what is sent: a missing horizontal launch angle goes as 0, and an
  estimated value goes only with the switch "Send estimated values". Thus the two lines tell the
  effect on the values, and the tooltip tells the rule of the output.

While the output is off, the bar does not show: the hit state (ui/hit_state.py) then tells that the
shots have no ball values. The bar would tell the same thing a second time.

``calibration_warning`` decides and makes the texts, without a widget. ``CalibrationWarningBar``
shows them; without a warning it is hidden and takes no space in the window.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtWidgets import QFrame, QVBoxLayout, QWidget

from flopshot.core.analysis import (
    MODE_FULL,
    MODE_NO_SESSION,
    MODE_NOMINAL,
    REASON_SESSION_CALIBRATION_OLD_CAMERA,
)
from flopshot.core.outputs import LiveCalibrationStatus
from flopshot.ui import style
from flopshot.ui.fit import ElidedLabel

#: The first line for each mode that has a warning. The effect on the shot data comes before
#: the details: a narrow window shows only the start of the line.
HEADLINES: dict[str, str] = {
    MODE_NOMINAL: "NO CAMERA CALIBRATION: No shot goes to OpenGolfSim. Calibrate the cameras.",
    MODE_NO_SESSION: (
        "NO SESSION CALIBRATION: no horizontal launch angle (the camera calibration is used)"
    ),
}
#: The reason code of a session calibration that still uses the old camera calibration, because
#: the app could not solve it again for the new one (owner decision of 25 December 2026).
SESSION_CALIBRATION_OLD_CAMERA = REASON_SESSION_CALIBRATION_OLD_CAMERA
#: The first line for "full" with this reason code. The shots have a horizontal launch angle.
#: It gives no instruction: the second line (the text of the event) tells what the user must
#: do. That is a new session calibration, or first the correction of the new camera calibration.
OLD_CAMERA_HEADLINE = "SESSION CALIBRATION USES THE OLD CAMERA CALIBRATION"

#: The rules of the OpenGolfSim output, for the tooltip.
NOTHING_SENT_TEXT = (
    "Without a camera calibration a shot has no ball speed and no launch angles. No setting of the "
    "OpenGolfSim output sends such a shot."
)
HLA_AS_ZERO_TEXT = "The OpenGolfSim output sends a missing horizontal launch angle as 0."
ESTIMATED_ON_TEXT = (
    'The switch "Send estimated values" is on: the OpenGolfSim output also sends estimated values.'
)
ESTIMATED_OFF_TEXT = (
    'The switch "Send estimated values" is off: the OpenGolfSim output does not send a shot with '
    "an estimated ball speed or launch angle."
)


@dataclass(frozen=True, slots=True)
class CalibrationWarning:
    headline: str  # the state and its effect on the shot data
    reason: str  # the sentence of the analysis that tells the reason, or ""
    output_rule: str  # what the OpenGolfSim output does with these values

    @property
    def detail(self) -> str:
        """The full text (the tooltip)."""
        return "\n".join(t for t in (self.headline, self.reason, self.output_rule) if t)


def _headline(status: LiveCalibrationStatus) -> str | None:
    """The first line, or None: no warning ("synthetic", "unknown", or "full" with the present
    camera calibration)."""
    if status.mode == MODE_FULL and status.reason_code == SESSION_CALIBRATION_OLD_CAMERA:
        return OLD_CAMERA_HEADLINE
    return HEADLINES.get(status.mode)


def _has_hla(status: LiveCalibrationStatus) -> bool:
    """True if a session calibration applies: the analysis can give a horizontal launch angle."""
    return status.mode == MODE_FULL


def calibration_warning(
    status: LiveCalibrationStatus | None, output_on: bool, allow_estimated: bool
) -> CalibrationWarning | None:
    """The warning for the last status of the live calibration (None: no status in this
    session) and the OpenGolfSim output, or None: no warning. ``allow_estimated``: the switch
    "Send estimated values" of the output."""
    if status is None or not output_on:
        return None
    headline = _headline(status)
    if headline is None:
        return None
    if status.mode == MODE_NOMINAL:
        rules = [NOTHING_SENT_TEXT]
    else:
        rules = [] if _has_hla(status) else [HLA_AS_ZERO_TEXT]
        rules.append(ESTIMATED_ON_TEXT if allow_estimated else ESTIMATED_OFF_TEXT)
    return CalibrationWarning(headline, " ".join(status.text.split()), "\n".join(rules))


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
