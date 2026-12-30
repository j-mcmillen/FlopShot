"""The keys on the page Settings while one of its controls has the focus (issue #599).

Safety: while a control of the page has the focus, only Esc operates (design section 11). The rule
is about the place of the control and not about its kind: a new kind of control obeys it with no
change of a list. The last test walks over all the controls that the page has.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QRadioButton,
    QSlider,
    QWidget,
)
from test_ui_settings_page import CAMERA, click, controller, opened
from ui_rig import UiRig, forbid_confirmation_windows, process_events

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.ui import bench_arm
from flopshot.ui.keys import Action
from flopshot.ui.main_window import field_key_text
from flopshot.ui.page_frame import Page
from flopshot.ui.settings_catalog import SectionKey
from flopshot.ui.settings_page import SettingsPage

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key
NONE, CTRL = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier
#: The keys of the main window that arm, trigger, or change a record or the next shots.
LETTERS = (K.Key_R, K.Key_M, K.Key_F, K.Key_B, K.Key_C, K.Key_T, K.Key_P, K.Key_L, K.Key_N, K.Key_D)
KEYS = (
    *((key, NONE) for key in LETTERS),
    *((key, CTRL) for key in (K.Key_T, K.Key_Z, K.Key_D)),
    *((key, NONE) for key in (K.Key_1, K.Key_0)),
)


@pytest.fixture(autouse=True)
def no_confirmation_window(monkeypatch: pytest.MonkeyPatch) -> None:
    forbid_confirmation_windows(monkeypatch)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r
        r.window.settings_page.discard()


def focus(rig: UiRig, widget: QWidget) -> QWidget:
    rig.window.activateWindow()
    assert QTest.qWaitForWindowActive(rig.window)
    widget.setFocus(Qt.FocusReason.TabFocusReason)
    got = QApplication.focusWidget()
    assert got is not None
    return got


def push(key: Qt.Key, modifiers: Qt.KeyboardModifier = NONE) -> None:
    """As the platform does it: the widget with the focus gets the key."""
    widget = QApplication.focusWidget()
    assert widget is not None
    QTest.keyClick(widget, key, modifiers)
    process_events()


def in_section(section: SectionKey, find: Callable[[SettingsPage], Any]) -> Any:
    return section, find


def added(kind: type[QWidget]) -> Callable[[SettingsPage], QWidget]:
    """A kind of control that the page does not have now."""

    def make(page: SettingsPage) -> QWidget:
        widget = kind()
        page.views[SectionKey.TRIGGER].add(widget)
        widget.show()
        return widget

    return make


CONTROLS = {
    "text": in_section(SectionKey.REFERENCE, lambda p: p.reference.form.fields_edit),
    "read only text": in_section(SectionKey.SESSION, lambda p: p.arm_time.data_root),
    "whole number": in_section(SectionKey.SESSION, lambda p: p.arm_time.arm_time),
    "number": in_section(SectionKey.CAMERAS, lambda p: p.cameras.boxes["a"].editors["gain"]),
    "choice": in_section(SectionKey.REFERENCE, lambda p: p.reference.form.ball_combo),
    "unit": in_section(SectionKey.REFERENCE, lambda p: p.reference.form.unit_combos["speed"]),
    "rotation": in_section(SectionKey.CAMERAS, lambda p: p.cameras.boxes["a"].rotation),
    "check box": in_section(SectionKey.TEE, lambda p: p.tee_box.enabled),
    "button": in_section(SectionKey.BENCH, lambda p: p.bench.bench_button),
    "new: slider": in_section(SectionKey.TRIGGER, added(QSlider)),
    "new: list": in_section(SectionKey.TRIGGER, added(QListWidget)),
    "new: radio button": in_section(SectionKey.TRIGGER, added(QRadioButton)),
    "new: plain widget": in_section(SectionKey.TRIGGER, added(QWidget)),
}


@pytest.mark.parametrize("name", CONTROLS)
def test_only_esc_operates_while_a_control_has_the_focus(rig: UiRig, name: str) -> None:
    section, find = CONTROLS[name]
    page = opened(rig, section)
    widget = focus(rig, find(page))
    assert page.isAncestorOf(widget)
    for key, modifiers in KEYS:
        push(key, modifiers)
        assert rig.sent() == [], (key, modifiers)
        assert QApplication.focusWidget() is widget and rig.window.page is Page.SETTINGS
    push(K.Key_Escape)
    assert rig.sent() == ["Stop"]
    assert QApplication.focusWidget() is rig.window.centralWidget()
    push(K.Key_R)
    assert rig.sent() == ["Stop", "UserActivity", "Ready"]


@pytest.mark.parametrize(("key", "letter"), [(K.Key_R, "R"), (K.Key_M, "M")])
def test_a_message_tells_why_the_key_did_not_operate(rig: UiRig, key: Qt.Key, letter: str) -> None:
    page = opened(rig, SectionKey.TEE)
    messages = rig.window.messages
    focus(rig, page.tee_box.enabled)
    before = len(messages.entries())
    for _ in range(3):
        push(key)
    text = field_key_text(letter)
    assert len(messages.entries()) == before + 1 and text in messages.line.text()
    assert not text.lower().startswith("ready") and "Click beside the field" in text
    # What the message tells: a click beside the field, then the key operates.
    title = page.tee_box.enabled_row.name_label
    QTest.mouseClick(title, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
    process_events()
    assert QApplication.focusWidget() is rig.window.centralWidget()
    push(key)
    assert rig.sent()[0] == "UserActivity" and len(rig.sent()) == 2


def test_an_open_list_takes_the_keys(rig: UiRig) -> None:
    page = opened(rig, SectionKey.REFERENCE)
    combo = page.reference.form.ball_combo
    focus(rig, combo)
    combo.showPopup()
    process_events()
    for key, modifiers in KEYS:
        QTest.keyClick(combo.view(), key, modifiers)
    assert rig.sent() == [] and field_key_text("R") in "\n".join(rig.window.messages.entries())
    QTest.keyClick(combo.view(), K.Key_Escape)
    QTest.qWait(60)
    assert rig.sent() == ["Stop"] and not combo.view().isVisible()
    assert QApplication.focusWidget() is rig.window.centralWidget()


def choose_with_the_mouse(combo: QComboBox, index: int) -> None:
    QTest.mouseClick(combo, Qt.MouseButton.LeftButton)
    process_events()
    view = combo.view()
    assert view.isVisible()
    QTest.qWait(QApplication.doubleClickInterval() + 50)  # Qt ignores a very fast second click
    place = view.visualRect(combo.model().index(index, 0)).center()
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=place)
    QTest.qWait(60)
    assert not view.isVisible()


@pytest.mark.parametrize("focused_before", [False, True])
def test_the_mouse_gives_the_keys_back_to_the_window(rig: UiRig, focused_before: bool) -> None:
    """After a selection with the mouse, or a click on a check box, R arms."""
    page = opened(rig, SectionKey.REFERENCE)
    combo = page.reference.form.unit_combos["speed"]
    page.views[SectionKey.REFERENCE].ensureWidgetVisible(combo)
    if focused_before:
        focus(rig, combo)
    choose_with_the_mouse(combo, 1)
    assert combo.currentIndex() == 1
    push(K.Key_R)
    assert rig.sent() == ["UserActivity", "Ready"]
    rig.clear_sent()
    page.show_section(SectionKey.TEE)
    box = page.tee_box.lit
    if focused_before:
        focus(rig, box)
    was = box.isChecked()
    QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(8, box.height() // 2))
    process_events()
    assert box.isChecked() is not was
    push(K.Key_R)
    assert rig.sent() == ["UserActivity", "Ready"]


def test_a_click_into_a_field_keeps_the_focus_there(rig: UiRig) -> None:
    page = opened(rig, SectionKey.SESSION)
    spin = page.arm_time.arm_time
    QTest.mouseClick(spin, Qt.MouseButton.LeftButton, pos=QPoint(8, spin.height() // 2))
    process_events()
    assert QApplication.focusWidget() is spin
    push(K.Key_R)
    assert rig.sent() == []


def test_the_question_and_the_button_do_not_need_the_rule(rig: UiRig) -> None:
    """The question takes no focus: R arms while it shows. The Ready button always operates."""
    page = opened(rig, SectionKey.SESSION)
    spin = page.arm_time.arm_time
    focus(rig, spin)
    spin.setValue(77)
    click(rig.window.buttons[Action.READY])
    assert rig.sent() == ["UserActivity", "Ready"]
    focus(rig, spin)
    click(rig.window.tab_bar.tabs[Page.PLAY])
    assert page.asking
    QTest.keyClick(QApplication.focusWidget() or rig.window, K.Key_R)
    assert rig.sent() == ["UserActivity", "Ready"] * 2 and page.asking


def test_each_control_of_each_section_obeys_the_rule(rig: UiRig) -> None:
    """The controls are found at run time: a new control needs no new test."""
    page = opened(rig)
    # A setting that this app does not know has a text field.
    event = controller(new_text="x")
    rig.emit(event)
    seen: dict[str, int] = {}
    wrong: list[str] = []
    for section in SectionKey:
        page.show_section(section)
        for view in page.views.values():
            view.more.set_open(True)
        for box in page.cameras.boxes.values():
            box.more.set_open(True)
        process_events()
        for widget in page.findChildren(QWidget):
            takes_focus = widget.focusPolicy() is not Qt.FocusPolicy.NoFocus
            if not (takes_focus or isinstance(widget, QAbstractButton)):
                continue
            if not (widget.isVisible() and widget.isEnabled()):
                continue
            has = focus(rig, widget)
            if not page.isAncestorOf(has):
                wrong.append(f"{widget}: the focus is in {has}")
                continue
            for key, modifiers in KEYS:
                QTest.keyClick(has, key, modifiers)
            if rig.sent():
                wrong.append(f"{section.value}, {widget}: {rig.sent()}")
                rig.clear_sent()
            QTest.keyClick(has, K.Key_Escape)
            if rig.sent() != ["Stop"]:
                wrong.append(f"{section.value}, {widget}, Esc: {rig.sent()}")
            if QApplication.focusWidget() is not rig.window.centralWidget():
                wrong.append(f"{section.value}, {widget}: Esc keeps the focus")
            rig.clear_sent()
            kind = type(widget).__name__
            seen[kind] = seen.get(kind, 0) + 1
    print("\nThe kinds of the controls:", dict(sorted(seen.items())))
    assert wrong == []
    assert {"QSpinBox", "QDoubleSpinBox", "QComboBox", "OnOff", "QLineEdit"} <= set(seen)
    assert sum(seen.values()) >= 60


def test_a_widget_that_accepts_esc_itself_still_gives_one_stop(rig: UiRig) -> None:
    """Review A2 of #384, for the page: the event filter of the window sees Esc before the widget
    that would take it."""

    class EscField(QLineEdit):
        keys = 0

        def keyPressEvent(self, event: Any) -> None:  # noqa: N802 (Qt name)
            if event.key() == K.Key_Escape:
                self.keys += 1
                event.accept()  # the key does not go to the window
                return
            super().keyPressEvent(event)

    page = opened(rig)
    field = EscField()
    page.views[SectionKey.TRIGGER].add(field)
    field.show()
    focus(rig, field)
    push(K.Key_Escape)
    assert rig.sent() == ["Stop"] and field.keys == 0
    assert rig.window.page is Page.SETTINGS and rig.window.isVisible()


def test_the_other_pages_keep_their_rule(rig: UiRig) -> None:
    """The page Play: a choice of the labels takes no letter, thus R operates there as before."""
    rig.start()
    rig.proxy.camera_settings = lambda _camera: dict(CAMERA)  # type: ignore[method-assign]
    rig.emit(out.LinkStatus(1, True, True, "Ready", {"fw": "0.7.0", "proto": 4}, "COM3"))
    rig.clear_sent()
    rig.window.centralWidget().setFocus()
    push(K.Key_R)
    assert rig.sent() == ["UserActivity", "Ready"]


# ---------------------------------------------------------------- the confirmation of the bench arm


#: The key sequences that could give "Yes" without the mouse.
SEQUENCES = {
    "Enter": [(K.Key_Return, NONE)],
    "Space": [(K.Key_Space, NONE)],
    "Tab, Space": [(K.Key_Tab, NONE), (K.Key_Space, NONE)],
    "Tab, Enter": [(K.Key_Tab, NONE), (K.Key_Return, NONE)],
    "Shift+Tab, Space": [(K.Key_Backtab, Qt.KeyboardModifier.ShiftModifier), (K.Key_Space, NONE)],
    "Left, Space": [(K.Key_Left, NONE), (K.Key_Space, NONE)],
    "Right, Enter": [(K.Key_Right, NONE), (K.Key_Return, NONE)],
    "Up, Space": [(K.Key_Up, NONE), (K.Key_Space, NONE)],
    "Down, Enter": [(K.Key_Down, NONE), (K.Key_Enter, NONE)],
    "Y": [(K.Key_Y, NONE)],
    "Alt+Y": [(K.Key_Y, Qt.KeyboardModifier.AltModifier)],
    "R": [(K.Key_R, NONE)],
}


def bench_question(rig: UiRig, monkeypatch: pytest.MonkeyPatch, act: Callable[[Any], None]) -> Any:
    """Push the button of the bench arm. ``act`` gets the confirmation window. The window shows
    without its own event loop: a fault of the app fails the test and does not hold it."""
    page = opened(rig, SectionKey.BENCH)
    boxes: list[Any] = []
    errors: list[BaseException] = []

    def run(box: Any) -> bool:
        boxes.append(box)
        box.open()
        process_events()
        try:
            act(box)
        except BaseException as exc:  # Qt does not give the error of a slot to the test
            errors.append(exc)
        process_events()
        yes = bench_arm.is_yes(box)
        box.close()
        return yes

    monkeypatch.setattr(bench_arm, "run_confirm_box", run)
    click(page.bench.bench_button)
    if errors:
        raise errors[0]
    assert len(boxes) == 1
    return page


@pytest.mark.parametrize("name", SEQUENCES)
def test_no_key_gives_yes_in_the_confirmation_of_the_bench_arm(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    def act(box: Any) -> None:
        yes = box.button(QMessageBox.StandardButton.Yes)
        assert not yes.isDefault()
        assert box.defaultButton() is box.button(QMessageBox.StandardButton.No)
        for key, modifiers in SEQUENCES[name]:
            if box.isVisible():
                QTest.keyClick(box.focusWidget() or box, key, modifiers)
                process_events()

    bench_question(rig, monkeypatch, act)
    assert rig.sent() == []


def test_only_a_click_with_the_mouse_gives_yes(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    def act(box: Any) -> None:
        yes = box.button(QMessageBox.StandardButton.Yes)
        QTest.mouseClick(yes, Qt.MouseButton.LeftButton)

    bench_question(rig, monkeypatch, act)
    assert rig.fake_app.commands == [cmd.UserActivity(), cmd.BenchArm(30, confirmed=True)]


def test_esc_in_the_confirmation_is_stop_and_closes_it(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    visible: list[bool] = []

    def act(box: Any) -> None:
        QTest.keyClick(box.focusWidget() or box, K.Key_Escape)
        process_events()
        visible.append(box.isVisible())

    bench_question(rig, monkeypatch, act)
    assert rig.sent() == ["Stop"] and visible == [False]
