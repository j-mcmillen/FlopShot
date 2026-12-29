"""Colours, fonts and the dark style of the windows (readable from the mat, design 10.1)."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QWidget

PASS = "#1e9e48"
FAIL = "#d0312d"
MISSED = "#e67e22"
ARMED = "#d0312d"
WARNING = "#e6a118"
OK = "#2fb35a"
#: The colours of the hit state (ui/hit_state.py) that no other part has: a shot in progress, a
#: result with values, and the armed strobe without the tee watcher.
SHOT = "#2d6cdf"
RESULT = "#0f7683"
NOT_WATCHED = "#7446b8"
MUTED = "#8a8f98"
NEUTRAL = "#3a3f47"
BACKGROUND = "#16181c"
PANEL = "#20232a"
TEXT = "#e8e8e8"
#: A control that is not enabled (dark style): dim text on a darker button.
DISABLED_TEXT = "#6b6f76"
DISABLED_BUTTON = "#2a2d33"

LEVEL_COLOURS = {"info": TEXT, "warning": WARNING, "error": "#ff5a52"}


def apply_dark_style(app: QApplication) -> None:
    """The Fusion style with a dark palette and a larger base font."""
    app.setStyle("Fusion")
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: BACKGROUND,
        QPalette.ColorRole.WindowText: TEXT,
        QPalette.ColorRole.Base: PANEL,
        QPalette.ColorRole.AlternateBase: BACKGROUND,
        QPalette.ColorRole.Text: TEXT,
        QPalette.ColorRole.Button: NEUTRAL,
        QPalette.ColorRole.ButtonText: TEXT,
        QPalette.ColorRole.ToolTipBase: PANEL,
        QPalette.ColorRole.ToolTipText: TEXT,
        QPalette.ColorRole.Highlight: "#2d6cdf",
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.PlaceholderText: MUTED,
    }
    for role, colour in roles.items():
        palette.setColor(role, QColor(colour))
    disabled = {
        QPalette.ColorRole.WindowText: DISABLED_TEXT,
        QPalette.ColorRole.Text: DISABLED_TEXT,
        QPalette.ColorRole.ButtonText: DISABLED_TEXT,
        QPalette.ColorRole.Button: DISABLED_BUTTON,
        QPalette.ColorRole.Base: BACKGROUND,
        QPalette.ColorRole.Highlight: NEUTRAL,
        QPalette.ColorRole.HighlightedText: DISABLED_TEXT,
    }
    for role, colour in disabled.items():  # a disabled control must look disabled
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(colour))
    app.setPalette(palette)
    font = app.font()
    font.setPointSize(max(font.pointSize(), 11))
    app.setFont(font)


def set_font(widget: QWidget, point_size: int, bold: bool = False) -> None:
    font = QFont(widget.font())
    font.setPointSize(point_size)
    font.setBold(bold)
    widget.setFont(font)


def badge_css(background: str, foreground: str = "#ffffff") -> str:
    return (
        f"background-color: {background}; color: {foreground}; border-radius: 4px; "
        "padding: 2px 8px;"
    )


def button_css(background: str, foreground: str = "#ffffff", padding: int = 6) -> str:
    """A flat push button with a strong colour (Stop, Missed shot)."""
    return (
        f"QPushButton {{ background-color: {background}; color: {foreground}; "
        f"border: 1px solid #000000; border-radius: 4px; padding: {padding}px; }}"
        "QPushButton:pressed { background-color: #555555; }"
    )
