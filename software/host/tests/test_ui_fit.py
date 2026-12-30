"""Widgets that can be narrower than their text (ui/fit.py) and the arm badge that never cuts
its text (design 10.1: the main window fits a 1366 x 768 screen, also with wide fonts)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QApplication, QHBoxLayout, QWidget
from ui_rig import process_events, qapp

from flopshot.ui import status, style
from flopshot.ui.fit import ELLIPSIS, SCREEN_CHANGES, ElidedButton, ElidedLabel, two_line_width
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


def test_the_arm_badge_measures_its_texts_again_only_after_a_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue #604: the measurement takes some milliseconds. The kept size must follow the font, the
    style and the screen."""
    measured: list[str] = []
    real = status.two_line_width

    def counting(fm: QFontMetrics, text: str) -> int:
        measured.append(text)
        return real(fm, text)

    monkeypatch.setattr(status, "two_line_width", counting)
    badge = ArmBadge()
    badge.setStyleSheet(style.badge_css(style.ARMED))
    small = badge.minimumSizeHint()
    samples = arm_text_samples()
    assert sorted(measured) == sorted(samples) and len(set(samples)) == len(samples)
    measured.clear()
    assert badge.minimumSizeHint() == badge.sizeHint() == small and not measured
    # The padding is not in the kept size.
    badge.setMargin(5)
    assert badge.minimumSizeHint().width() == small.width() + 10
    badge.setMargin(0)
    # The font: the smallest letters keep their pixels, thus the width comes from the spacing here.
    font = badge.font()
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
    badge.setFont(font)
    wide = badge.minimumSizeHint()
    assert measured and wide.width() > small.width()
    fresh = ArmBadge()
    fresh.setFont(font)
    fresh.setStyleSheet(style.badge_css(style.ARMED))
    assert fresh.minimumSizeHint() == wide
    for change in (
        lambda: badge.setStyleSheet("padding: 2px 30px;"),
        lambda: QApplication.sendEvent(badge, QEvent(QEvent.Type.ScreenChangeInternal)),
        lambda: QApplication.sendEvent(badge, QEvent(QEvent.Type.DevicePixelRatioChange)),
    ):
        measured.clear()
        change()
        badge.minimumSizeHint()
        assert measured
    assert badge.minimumSizeHint().width() == wide.width() + 2 * (30 - 8)


def test_the_arm_badge_measures_again_with_a_new_key_and_no_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue #604: Qt does not promise an event for each change of the pixels of the screen."""
    measured: list[str] = []
    real = status.two_line_width

    def counting(fm: QFontMetrics, text: str) -> int:
        measured.append(text)
        return real(fm, text)

    monkeypatch.setattr(status, "two_line_width", counting)
    badge = ArmBadge()
    badge.minimumSizeHint()
    for name in ("logicalDpiX", "logicalDpiY", "devicePixelRatioF"):
        value = getattr(badge, name)() * 2
        monkeypatch.setattr(badge, name, lambda value=value: value)
        measured.clear()
        badge.minimumSizeHint()
        assert sorted(measured) == sorted(arm_text_samples()), name
        measured.clear()
        badge.minimumSizeHint()
        assert not measured, name


@pytest.mark.parametrize("change", SCREEN_CHANGES)
@pytest.mark.parametrize("kind", [ElidedLabel, ElidedButton])
def test_a_screen_change_cuts_the_text_again_and_asks_for_a_new_layout(
    kind: type, change: QEvent.Type, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #604: ``setText`` with the same text does nothing, thus the event must do it."""
    requests: list[QEvent.Type] = []

    class Row(QWidget):
        def event(self, event: QEvent) -> bool:
            if event.type() == QEvent.Type.LayoutRequest:
                requests.append(event.type())
            return super().event(event)

    widget = kind(TEXT)
    row = Row()
    QHBoxLayout(row).addWidget(widget)
    row.show()
    process_events()
    assert widget.shown_text() == TEXT
    requests.clear()
    # The same text stays on the screen: only a new layout.
    QApplication.sendEvent(widget, QEvent(change))
    process_events()
    assert requests and widget.shown_text() == TEXT
    # The text is wider on the new screen: it does not fit now.
    font = QFont(widget.font())
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 20)
    monkeypatch.setattr(widget, "fontMetrics", lambda: QFontMetrics(font))
    widget.setText(TEXT)
    assert widget.shown_text() == TEXT
    QApplication.sendEvent(widget, QEvent(change))
    assert widget.shown_text() != TEXT and widget.text() == TEXT
    row.deleteLater()


@pytest.mark.parametrize("kind", [ElidedLabel, ElidedButton])
def test_the_same_text_makes_no_new_layout_and_a_new_minimum_does(kind: type) -> None:
    requests: list[object] = []

    class Row(QWidget):
        def event(self, event: QEvent) -> bool:
            if event.type() == QEvent.Type.LayoutRequest:
                requests.append(event)
            return super().event(event)

    widget = kind(TEXT, min_text="Con")
    row = Row()
    layout = QHBoxLayout(row)
    layout.addWidget(widget)
    row.show()
    process_events()
    requests.clear()
    widget.min_text = "Con"
    widget.setText(TEXT)
    process_events()
    assert not requests
    least = widget.minimumSizeHint().width()
    widget.min_text = "Controller OK"  # the text stays
    widget.setText(TEXT)
    process_events()
    assert requests and widget.minimumSizeHint().width() > least
    set_width(row, 10)
    assert widget.width() == widget.minimumSizeHint().width()
    assert widget.shown_text().startswith("Controller OK")
    requests.clear()
    widget.setText("OK")
    process_events()
    assert requests and widget.text() == widget.shown_text() == "OK"
    # A larger font: the size and the text on the screen follow with no new ``setText``.
    before = widget.sizeHint().width()
    style.set_font(widget, 40)
    process_events()
    assert widget.sizeHint().width() > before
    row.deleteLater()
