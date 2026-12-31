"""The page frame of the main window (issue #593): the tab bar, the pages, and the keys of each
page. Safety: the top bar with Ready and Stop is one widget outside the pages."""

from __future__ import annotations

import inspect
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton
from test_ui_main_window import SCREEN_HEIGHT, SCREEN_WIDTH, arm, fill_with_long_texts
from ui_rig import UiRig, process_events

from flopshot.core import outputs as out
from flopshot.ui import fake, page_frame
from flopshot.ui.keys import VIEW_ACTIONS, Action, ActionMapper, KeyAction, action_for_key
from flopshot.ui.page_frame import PLAY_ONLY_TEXT, SETUP_ACTIONS, Page

S = 1_000_000_000
KEY = Qt.Key
CTRL = Qt.KeyboardModifier.ControlModifier
NONE = Qt.KeyboardModifier.NoModifier
#: The commands that no page, tab or button of this part may send by itself.
DANGEROUS = {"Ready", "BenchArm", "ManualTrigger", "SetPreview", "Stop"}
#: Each key that has a meaning on the page Play only.
PLAY_KEYS = [
    (KEY.Key_F, NONE),
    (KEY.Key_B, NONE),
    (KEY.Key_Z, CTRL),
    (KEY.Key_C, NONE),
    (KEY.Key_C, Qt.KeyboardModifier.ShiftModifier),
    (KEY.Key_T, NONE),
    (KEY.Key_P, NONE),
    (KEY.Key_L, NONE),
    (KEY.Key_N, NONE),
    (KEY.Key_D, NONE),
    (KEY.Key_D, CTRL),
    (KEY.Key_T, CTRL),
    (KEY.Key_3, NONE),
    (KEY.Key_1, NONE),
]


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


def press(rig: UiRig, key: Qt.Key, modifiers: Qt.KeyboardModifier = NONE) -> None:
    QTest.keyClick(rig.window.centralWidget(), key, modifiers)
    process_events()


def show(rig: UiRig, page: Page) -> None:
    QTest.mouseClick(rig.window.tab_bar.tabs[page], Qt.MouseButton.LeftButton)
    process_events()
    assert rig.window.page is page


def test_the_tabs_and_the_keys_change_the_page_and_send_nothing(rig: UiRig) -> None:
    window, bar = rig.window, rig.window.tab_bar
    assert window.page is Page.PLAY and window.shot_panel.isVisible()
    rig.start()
    rig.clear_sent()
    show(rig, Page.SETUP)
    assert window.session_box.isVisible() and not window.shot_panel.isVisible()
    assert bar.tabs[Page.SETUP].active and not bar.tabs[Page.PLAY].active
    press(rig, KEY.Key_1, CTRL)
    assert window.page is Page.PLAY and window.shot_panel.isVisible()
    press(rig, KEY.Key_2, CTRL)
    assert window.page is Page.SETUP
    show(rig, Page.PLAY)
    assert rig.sent() == []
    assert window.focusWidget() is window.centralWidget()


def test_the_page_keys_are_no_letter_and_give_no_command() -> None:
    assert action_for_key(KEY.Key_1, CTRL) == KeyAction(Action.PAGE_PLAY)
    assert action_for_key(KEY.Key_2, CTRL) == KeyAction(Action.PAGE_SETUP)
    mapper = ActionMapper(lambda: 0, ["7i"], ["Jordan"])
    for action in VIEW_ACTIONS:
        assert mapper.commands_for(KeyAction(action)) == []


def test_the_top_bar_is_the_same_widget_on_each_page_and_in_each_state(rig: UiRig) -> None:
    """Safety: the arm state, the time, Ready and Stop have the same place on each page."""
    window = rig.window
    ready, stop = window.buttons[Action.READY], window.buttons[Action.STOP]
    parts = (window.top_bar, window.top_bar.banner, window.top_bar.arm_label, ready, stop)

    def places() -> list[tuple[int, int, int, int]]:
        spots = [w.mapTo(window, QPoint(0, 0)) for w in parts]
        return [(p.x(), p.y(), w.width(), w.height()) for p, w in zip(spots, parts, strict=True)]

    def look() -> None:
        for size in ((1920, 1040), (SCREEN_WIDTH, SCREEN_HEIGHT), (SCREEN_WIDTH, 650)):
            window.resize(*size)
            window.show_page(Page.PLAY)
            process_events()
            before, text = places(), window.top_bar.arm_label.text()
            for page in (Page.SETUP, Page.SETTINGS):
                window.show_page(page)
                process_events()
                assert places() == before and window.top_bar.arm_label.text() == text, page
                assert all(part.isVisible() for part in parts)
                assert stop.isEnabled() and stop.shown_text() == "Esc  Stop"
                assert not window.pages.isAncestorOf(stop)
                assert not window.pages.isAncestorOf(ready)
            # The question about the changes of the page Settings moves nothing of the top bar.
            settings = window.settings_page
            settings.arm_time.arm_time.setValue(77)
            process_events()
            assert places() == before
            window.show_page(Page.PLAY)
            process_events()
            assert settings.question.isVisible() and places() == before, size
            assert not settings.bar.apply_button.isEnabled()  # one place to answer
            settings.stay()
            assert settings.bar.discard_button.isEnabled()
            settings.discard()

    look()  # no session
    rig.start()
    look()
    now = rig.clock.value
    link = out.LinkStatus(1, True, True, "ready", {"fw": "0.4.0", "proto": 2})
    for event in (
        link,
        arm(now, "idle", can_arm=False, reason="The free disk space is less than 2 GB."),
        arm(now, "armed", arm_end_ns=now + 100 * S),
        fake.tee_event("placed", gate="open"),
        arm(now, "stopped"),
        arm(now, "bench", arm_end_ns=now + 60 * S),
        out.LinkStatus(2, False, False, "port lost"),
    ):
        rig.emit(event)
        look()


@pytest.mark.parametrize("page", list(Page))
def test_r_and_esc_operate_on_each_page(rig: UiRig, page: Page) -> None:
    window = rig.window
    rig.start()
    show(rig, page)
    rig.clear_sent()
    press(rig, KEY.Key_R)
    assert rig.sent() == ["UserActivity", "Ready"]
    rig.clear_sent()
    press(rig, KEY.Key_Escape)
    assert rig.sent() == ["Stop"]
    rig.clear_sent()
    QTest.mouseClick(window.buttons[Action.STOP], Qt.MouseButton.LeftButton)
    assert rig.sent() == ["Stop"]
    rig.clear_sent()
    QTest.mouseClick(window.buttons[Action.READY], Qt.MouseButton.LeftButton)
    assert rig.sent() == ["UserActivity", "Ready"]
    rig.clear_sent()
    held = QKeyEvent(QKeyEvent.Type.KeyPress, KEY.Key_R, NONE, "r", True)
    QApplication.sendEvent(window.centralWidget(), held)
    assert rig.sent() == []
    assert window.page is page  # no key of these changes the page


@pytest.mark.parametrize("page", [Page.SETUP, Page.SETTINGS])
def test_a_key_that_changes_a_record_does_nothing_on_the_other_pages(
    rig: UiRig, page: Page
) -> None:
    """The user does not see the record there. The message tells where the key operates."""
    rig.start()
    rig.emit(fake.completed(fake.make_shot_record(1)))
    show(rig, page)
    for key, modifiers in PLAY_KEYS:
        action = action_for_key(key, modifiers)
        assert action is not None and action.action not in SETUP_ACTIONS
        rig.window.messages.line.setText("")
        rig.clear_sent()
        press(rig, key, modifiers)
        assert rig.sent() == [], action
        assert rig.window.messages.line.text() == PLAY_ONLY_TEXT
        assert rig.window.page is page
        # The same key operates on the page Play.
        show(rig, Page.PLAY)
        press(rig, key, modifiers)
        assert rig.sent()[0] == "UserActivity", action
        press(rig, KEY.Key_Escape)  # leaves a text field
        rig.window.hide_reference_panel()
        show(rig, page)


@pytest.mark.parametrize("page", list(Page))
def test_a_missed_shot_can_be_recorded_on_each_page(rig: UiRig, page: Page) -> None:
    """M makes a new record, and the controller has the radar data only for some seconds."""
    rig.start()
    show(rig, page)
    rig.clear_sent()
    press(rig, KEY.Key_M)
    assert rig.sent() == ["UserActivity", "MissedShot"]


def test_the_menu_entry_for_the_note_shows_the_page_play(rig: UiRig) -> None:
    rig.start()
    rig.emit(fake.completed(fake.make_shot_record(1)))
    show(rig, Page.SETUP)
    rig.window.note_action.trigger()
    process_events()
    assert rig.window.page is Page.PLAY
    assert rig.window.focusWidget() is rig.window.labels_bar.note_edit


def test_a_text_field_of_the_hidden_page_takes_no_key(rig: UiRig) -> None:
    """The focus is in the note field, then the page changes: R arms, and no text gets the "r"."""
    rig.start()
    rig.emit(fake.completed(fake.make_shot_record(1)))
    press(rig, KEY.Key_N)
    note = rig.window.labels_bar.note_edit
    assert rig.window.focusWidget() is note
    show(rig, Page.SETUP)
    assert rig.window.focusWidget() is rig.window.centralWidget()
    rig.clear_sent()
    QTest.keyClick(QApplication.focusWidget(), KEY.Key_R)
    assert rig.sent() == ["UserActivity", "Ready"] and note.text() == ""


def test_the_reference_panel_waits_for_the_page_play(rig: UiRig) -> None:
    """``auto_open`` must not take the focus while the page Setup shows."""
    from flopshot.storage.reference import ReferenceSettings

    rig.start(mode="capture", reference=ReferenceSettings(auto_open=True))
    show(rig, Page.SETUP)
    rig.emit(fake.completed(fake.make_shot_record(1)))
    panel = rig.window.reference_panel
    assert panel.isHidden() and rig.window.focusWidget() is rig.window.centralWidget()
    show(rig, Page.PLAY)
    assert panel.isVisible() and panel.number == 1


def test_no_button_of_the_frame_takes_the_focus(rig: UiRig) -> None:
    """Space and Enter push no tab, no mark and not the button Session."""
    rig.start()
    bar = rig.window.tab_bar
    for button in bar.findChildren(QPushButton):
        assert button.focusPolicy() is Qt.FocusPolicy.NoFocus, button.text()
    for page in Page:
        show(rig, page)
        rig.clear_sent()
        for key in (KEY.Key_Space, KEY.Key_Return, KEY.Key_Enter):
            QTest.keyClick(QApplication.focusWidget(), key)
        assert rig.sent() == [] and rig.window.page is page


def test_only_stop_goes_while_the_session_ends(rig: UiRig) -> None:
    rig.start()
    show(rig, Page.SETUP)
    rig.proxy._state = "ending"  # as end_session() sets it, without the end thread
    rig.clear_sent()
    for key in (KEY.Key_R, KEY.Key_M, KEY.Key_Escape):
        press(rig, key)
    assert rig.sent() == ["Stop"]
    rig.proxy._state = "running"


def test_the_tab_bar_shows_the_session_and_its_menu(rig: UiRig) -> None:
    window, bar = rig.window, rig.window.tab_bar
    assert bar.name_label.text() == "No session" and bar.mode_label.isHidden()
    assert bar.session_button.menu() is window.session_menu
    actions = window.session_menu.actions()
    assert window.start_action in actions and window.end_action in actions
    assert window.mode_menu.menuAction() in actions
    rig.start("driver-tests", mode="opengolfsim")
    assert bar.name_label.text() == "driver-tests"
    assert bar.mode_label.text() == "OpenGolfSim mode"
    rig.emit(out.ModeChanged(1, "capture"))
    assert bar.mode_label.text() == "Capture mode"
    window.end_action.trigger()
    rig.proxy.wait_worker(5)
    rig.drain()
    assert bar.name_label.text() == "No session" and bar.mode_label.isHidden()


def test_esc_in_the_menu_of_the_button_session_is_stop(rig: UiRig) -> None:
    rig.start()
    rig.clear_sent()
    menu = rig.window.session_menu
    menu.popup(rig.window.mapToGlobal(QPoint(10, 10)))
    process_events()
    QTest.keyClick(menu, KEY.Key_Escape)
    process_events()
    assert rig.sent() == ["Stop"] and not menu.isVisible()


def test_the_menu_bar_keeps_all_its_entries(rig: UiRig) -> None:
    """Nothing that a user can open today becomes unreachable (issue #593)."""
    texts = {
        menu.text().replace("&", ""): {a.text() for a in menu.menu().actions() if a.text()}
        for menu in rig.window.menuBar().actions()
    }
    assert set(texts) == {"Session", "Tools", "Connection", "Help"}
    assert {
        "Start a session...",
        "End the session",
        "Note for the last record (N)",
        "Mode",
        "Reference data settings...",
        "Quit",
    } <= texts["Session"]
    assert texts["Tools"] == {
        "Settings...",
        "Unit profile...",
        "Tee zones...",
        "Focus of the lenses...",
        "Shot browser...",
        "Camera calibration...",
        "Session calibration...",
    }
    assert {
        "Connect the controller again",
        "Connect camera A again",
        "Connect camera B again",
        "OpenGolfSim...",
    } <= texts["Connection"]
    assert texts["Help"] == {"Open the log folder", "Save a problem report..."}


@pytest.mark.parametrize("page", [Page.SETUP, Page.SETTINGS])
def test_the_minimum_size_is_not_larger_with_the_other_pages(rig: UiRig, page: Page) -> None:
    """The window fits a 1366 x 768 screen on each page, also with long texts."""
    fill_with_long_texts(rig)
    window = rig.window
    hint = window.minimumSizeHint()
    window.show_page(page)
    process_events()
    assert window.minimumSizeHint() == hint
    assert hint.width() <= SCREEN_WIDTH and hint.height() <= SCREEN_HEIGHT
    for size in ((hint.width(), hint.height()), (SCREEN_WIDTH, SCREEN_HEIGHT)):
        window.resize(*size)
        process_events()
        assert (window.width(), window.height()) == size
        for part in (window.tab_bar, window.pages, window.messages):
            corner = part.mapTo(window, QPoint(part.width(), part.height()))
            assert part.isVisible() and window.rect().contains(corner - QPoint(1, 1)), part
        for tab in window.tab_bar.tabs.values():
            assert tab.shown_text() == tab.text()


def test_the_frame_sends_no_command() -> None:
    source = inspect.getsource(page_frame)
    assert "proxy" not in source and "commands" not in source
