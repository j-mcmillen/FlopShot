"""Widgets that can be narrower than their text (ui/fit.py) and the arm badge that never cuts
its text (design 10.1: the main window fits a 1366 x 768 screen, also with wide fonts)."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QHBoxLayout, QWidget
from ui_rig import process_events, qapp

from flopshot.ui import style
from flopshot.ui.fit import ELLIPSIS, ElidedButton, ElidedLabel, two_line_width
from flopshot.ui.status import ArmBadge, arm_text_samples

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

TEXT = "Controller OK fw 0.4.0"


@pytest.fixture(autouse=True)
def app() -> QApplication:
    return qapp()


def in_a_row(widget: QWidget) -> QWidget:
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(widget)
    row.show()
    process_events()
    return row


def set_width(row: QWidget, width: int) -> None:
    row.resize(width, row.height())
    process_events()


def test_a_label_shows_the_start_of_a_long_text_and_keeps_the_full_text() -> None:
    label = ElidedLabel(min_text="Controller")
    style.set_font(label, 14, bold=True)
    label.setStyleSheet(style.badge_css(style.OK))
    label.setText(TEXT)
    label.setToolTip("controller ready")
    row = in_a_row(label)
    set_width(row, label.sizeHint().width())
    assert label.shown_text() == label.text() == TEXT and not label.is_elided()
    assert label.tooltip_text() == "controller ready"
    set_width(row, label.sizeHint().width() - 20)
    shown = label.shown_text()
    assert shown.endswith(ELLIPSIS) and TEXT.startswith(shown[:-1].rstrip())
    assert label.text() == TEXT and label.toolTip() == "controller ready"
    assert label.tooltip_text() == f"{TEXT}\ncontroller ready"
    # The minimum width shows min_text and the ellipsis; the layout does not go below it.
    minimum = label.minimumSizeHint().width()
    assert minimum < label.sizeHint().width()
    set_width(row, 10)
    assert label.width() == minimum
    assert label.shown_text() == f"Controller{ELLIPSIS}"
    label.setText("OK")  # a short text: not elided, minimum = the text
    process_events()
    assert label.shown_text() == "OK" and label.minimumSizeHint() == label.sizeHint()
    row.deleteLater()


def test_a_button_shows_the_start_of_a_long_text_and_keeps_the_full_text() -> None:
    button = ElidedButton("M  Missed shot", min_text="M")
    style.set_font(button, 16, bold=True)
    button.setStyleSheet(style.button_css(style.MISSED))
    clicks: list[bool] = []
    button.clicked.connect(lambda: clicks.append(True))
    row = in_a_row(button)
    set_width(row, button.sizeHint().width())
    assert button.shown_text() == "M  Missed shot"
    set_width(row, 10)
    assert button.width() == button.minimumSizeHint().width() < button.sizeHint().width()
    assert button.shown_text() == f"M{ELLIPSIS}" and button.text() == "M  Missed shot"
    assert button.tooltip_text().startswith("M  Missed shot")
    button.click()
    assert clicks == [True]
    row.deleteLater()
    stop = ElidedButton("Esc  Stop", min_text="Esc  Stop")  # the full text is the minimum
    row = in_a_row(stop)
    set_width(row, 10)
    assert stop.width() == stop.minimumSizeHint().width()
    assert stop.shown_text() == "Esc  Stop"
    row.deleteLater()


def test_two_line_width_puts_a_text_in_two_lines() -> None:
    label = ArmBadge()
    style.set_font(label, 20, bold=True)
    fm = label.fontMetrics()
    text = "MAYBE ARMED until 14:36:05 (stop not confirmed) (link lost)"
    width = two_line_width(fm, text)
    assert fm.horizontalAdvance(text) / 2 <= width < fm.horizontalAdvance(text)
    assert two_line_width(fm, "ARMED") == fm.horizontalAdvance("ARMED ")


def test_the_arm_badge_shows_each_arm_text_in_two_lines_at_its_minimum_size() -> None:
    """The arm badge can wrap, but it is never cut (no word wider than the badge, no third
    line), also at the minimum width of the window."""
    samples = arm_text_samples()
    for text in (
        "Arm state not known (no session)",
        "NOT ARMED",
        "ARMED 599 s",
        "ARMED (bench test) 599 s (link lost)",
        "STOP SENT - STILL ARMED 10 min (link lost)",
        "FAULT - STOP NOT CONFIRMED (link lost)",
        "MAYBE ARMED (stop not confirmed) (link lost)",
    ):
        assert text in samples
    assert any(t.startswith("MAYBE ARMED until ") and "(link lost)" in t for t in samples)
    badge = ArmBadge()
    badge.setStyleSheet(style.badge_css(style.ARMED))
    row = in_a_row(badge)
    minimum = badge.minimumSizeHint()
    set_width(row, 10)
    assert badge.width() == minimum.width() and badge.height() >= minimum.height()
    fm = badge.fontMetrics()
    room = badge.contentsRect().width()
    for text in samples:
        badge.setText(text)
        assert badge.heightForWidth(badge.width()) <= minimum.height(), text
        assert max(fm.horizontalAdvance(word) for word in text.split()) <= room, text
    row.deleteLater()
