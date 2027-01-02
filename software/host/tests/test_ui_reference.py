"""The reference panel of the main window, and the mode of the session in the windows (issue
#140; design sections 10.1, 10.3 and 11). Qt runs offscreen. The values are made for the tests.
"""

from __future__ import annotations

import dataclasses
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QSettings, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)
from test_ui_main_window import NO_FONTS_CONF, assert_fits_the_screen, fill_with_long_texts
from ui_rig import UiRig, process_events, qapp

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.referencing import CAPTURE_ONLY_TEXT, NO_RECORD_TEXT, OUTPUT_OFF_TEXT
from flopshot.output.opengolfsim import SendKind
from flopshot.output.sendstate import LinkState, RecordSend, RecordSendState, SendAgain
from flopshot.storage import reference as ref
from flopshot.storage.reference import (
    MEASURED,
    NO_READING,
    VALUES,
    Reference,
    ReferenceSettings,
    ReferenceValue,
    State,
)
from flopshot.storage.session import Session
from flopshot.ui import fake
from flopshot.ui import main_window as main_window_module
from flopshot.ui import opengolfsim_again as again_module
from flopshot.ui.app import AppOptions, ask_before_played_shots, start_opengolfsim
from flopshot.ui.bridge import AppProxy
from flopshot.ui.fit import ElidedLabel
from flopshot.ui.keys import Action
from flopshot.ui.main_window import (
    END_TEXT,
    ENDING_TEXT,
    FIELDS_CHANGED_TEXT,
    KEY_AFTER_CLOSE_TEXT,
    KEYS_REST_S,
    NO_SESSION_TEXT,
    MainWindow,
)
from flopshot.ui.opengolfsim_panel import OpenGolfSimControl
from flopshot.ui.opengolfsim_settings import OgsSettings
from flopshot.ui.page_frame import Page
from flopshot.ui.preferences import Preferences
from flopshot.ui.reference_panel import (
    ASK_BACKGROUND,
    CLOSES_TEXT,
    NOTHING_TYPED_TEXT,
    ReferenceField,
    ReferencePanel,
)
from flopshot.ui.reference_settings import fields_text, parse_fields, settings_to_text
from flopshot.ui.session_dialog import SessionDialog
from flopshot.ui.settings_catalog import SectionKey
from flopshot.ui.status import OPENGOLFSIM_OFF_TIP
from flopshot.ui.stop_path import NO_SESSION_STOP_TEXT

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

FIELDS = ("ball_speed", "launch_direction", "spin_rate")
SETTINGS = ReferenceSettings(ball="rpt", fields=FIELDS)
KEY = Qt.Key
CTRL = Qt.KeyboardModifier.ControlModifier
NO_MODIFIER = Qt.KeyboardModifier.NoModifier


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        r.start(reference=SETTINGS)
        r.clear_sent()
        yield r


def panel_of(rig: UiRig) -> ReferencePanel:
    return rig.window.reference_panel


def field(rig: UiRig, key: str = "ball_speed") -> ReferenceField:
    return panel_of(rig).fields.edits[key]


def shot(rig: UiRig, number: int) -> None:
    rig.emit(out.ShotStarted(1, number, number))
    rig.emit(fake.completed(fake.make_shot_record(number, with_images=False)))


def press(rig: UiRig, key: Qt.Key, modifiers: Any = NO_MODIFIER) -> None:
    """A key at the widget that has the focus, as the user does it."""
    widget = rig.window.focusWidget()
    assert widget is not None
    QTest.keyClick(widget, key, modifiers)
    process_events()


def type_text(rig: UiRig, text: str) -> None:
    QTest.keyClicks(rig.window.focusWidget(), text)
    process_events()


def key_events(rig: UiRig, key: Qt.Key, modifiers: Any = NO_MODIFIER, text: str = "") -> None:
    """A held key: one press and its repeats, each one at the widget that has the focus."""
    app = QApplication.instance()
    assert app is not None
    for repeat in (False, True, True, True):
        event = QKeyEvent(QEvent.Type.KeyPress, key, modifiers, text, repeat)
        app.sendEvent(rig.window.focusWidget(), event)
        process_events()


def opened(rig: UiRig, number: int = 1) -> ReferencePanel:
    """A record, then key D."""
    shot(rig, number)
    press(rig, KEY.Key_D)
    panel = panel_of(rig)
    assert panel.isVisible() and panel.active and panel.number == number
    rig.clear_sent()
    return panel


def values_state(**values: float) -> Reference:
    units = {"ball_speed": "mph", "launch_direction": "deg", "spin_rate": "rpm", "carry": "yd"}
    return Reference(
        State(
            VALUES,
            "manual",
            values={k: ReferenceValue(v, units[k], MEASURED) for k, v in values.items()},
        )
    )


def answer(
    rig: UiRig, command: Any, reference: Reference, number: int = 1, error: str = ""
) -> None:
    """The two events of the core for one accepted change."""
    data, request = ref.has_data(reference), command.request
    rig.emit(out.ReferenceChanged(1, number, "shot", reference, data, request, True, "", True))
    if error:
        rig.emit(out.ReferenceChanged(1, number, "shot", None, False, request, False, error))
    else:
        rig.emit(out.ReferenceChanged(1, number, "shot", reference, data, request, True, "x"))


def end(rig: UiRig) -> None:
    rig.proxy.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()


# ---------------------------------------------------------------- Esc is Stop (safety)


@pytest.mark.parametrize("key", FIELDS)
@pytest.mark.parametrize(
    "modifiers",
    [
        NO_MODIFIER,
        Qt.KeyboardModifier.ShiftModifier,
        CTRL,
        Qt.KeyboardModifier.AltModifier,
        Qt.KeyboardModifier.MetaModifier,
    ],
)
@pytest.mark.parametrize("text", ["", "125.3", "not a number"])
def test_esc_in_a_field_of_the_reference_panel_sends_only_stop(
    rig: UiRig, key: str, modifiers: Any, text: str
) -> None:
    """The owner asked for this test: exactly one ``Stop()``, no ``UserActivity()`` before it,
    and the typed text is not saved."""
    panel = opened(rig)
    field(rig, key).setFocus()
    type_text(rig, text)
    press(rig, KEY.Key_Escape, modifiers)
    assert rig.fake_app.commands == [cmd.Stop()]
    assert not panel.active  # the letter keys of the main window operate again
    assert rig.window.focusWidget() is rig.window.centralWidget()
    press(rig, KEY.Key_R)
    assert rig.sent() == ["Stop", "UserActivity", "Ready"]


def test_a_held_esc_sends_only_stop(rig: UiRig) -> None:
    opened(rig)
    type_text(rig, "125")
    key_events(rig, KEY.Key_Escape)
    assert set(rig.sent()) == {"Stop"}


def test_esc_in_the_panel_while_the_session_ends(rig: UiRig) -> None:
    panel = opened(rig)
    type_text(rig, "125.3")
    rig.proxy._state = "ending"  # as end_session() sets it, without the end thread
    press(rig, KEY.Key_Return)  # not sent: the typed text and the focus stay
    assert rig.fake_app.commands == [] and field(rig).text() == "125.3"
    assert ENDING_TEXT in panel.status_label.text() and panel.active
    press(rig, KEY.Key_Escape)
    assert rig.fake_app.commands == [cmd.Stop()]
    rig.proxy._state = "running"


def test_esc_in_a_field_without_a_session_tells_that_stop_was_not_sent(rig: UiRig) -> None:
    opened(rig)
    # The session goes while the field has the focus (the event of its end did not come yet).
    rig.proxy._state = "none"
    press(rig, KEY.Key_Escape)
    assert rig.fake_app.commands == []
    assert rig.window.messages.line.text() == NO_SESSION_STOP_TEXT
    rig.proxy._state = "running"


def test_the_stop_button_operates_while_a_field_has_the_focus(rig: UiRig) -> None:
    opened(rig)
    type_text(rig, "125")
    QTest.mouseClick(rig.window.buttons[Action.STOP], Qt.MouseButton.LeftButton)
    assert rig.fake_app.commands == [cmd.Stop()]


def test_esc_in_the_reference_settings_sends_one_stop(rig: UiRig) -> None:
    rig.window.reference_settings_action.trigger()
    process_events()
    form = rig.window.settings_page.reference.form
    form.behind_edit.setFocus()
    QTest.keyClick(form.behind_edit, KEY.Key_Escape)
    process_events()
    assert rig.fake_app.commands == [cmd.Stop()]


# ---------------------------------------------------------------- the keys


def test_key_d_enter_and_the_focus(rig: UiRig) -> None:
    shot(rig, 1)
    press(rig, KEY.Key_D)
    panel = panel_of(rig)
    assert rig.sent() == ["UserActivity"]
    assert rig.window.focusWidget() is field(rig)  # the first field of the settings
    assert list(panel.fields.edits) == list(FIELDS)
    assert panel.title_label.text() == "Reference entry for #0001: Enter saves"
    focused = panel.styleSheet()
    rig.clear_sent()
    type_text(rig, "125,3")
    press(rig, KEY.Key_Tab)
    type_text(rig, "3.2l")
    press(rig, KEY.Key_Tab)
    type_text(rig, "7100")
    press(rig, KEY.Key_Return)
    assert rig.sent() == ["UserActivity", "EnterReference"]
    command = rig.fake_app.commands[-1]
    assert command.number == 1 and command.request > 0
    assert command.values == {
        "ball_speed": ReferenceValue(125.3, "mph", MEASURED),
        "launch_direction": ReferenceValue(3.2, "deg", MEASURED, "L"),
        "spin_rate": ReferenceValue(7100.0, "rpm", MEASURED),
    }
    assert not panel.active and panel.title_label.text() == "Reference #0001: D opens"
    assert panel.styleSheet() != focused  # the frame shows where the keys go
    answer(rig, command, Reference(State(VALUES, values=command.values)))
    saved = "#0001 saved: ball speed 125.3 mph, launch direction 3.2° L, spin rate 7100 rpm"
    assert panel.status_label.text() == saved
    assert rig.window.messages.line.text() == f"reference: {saved}"
    press(rig, KEY.Key_R)
    assert rig.sent()[-1] == "Ready"
    # Key D again shows the stored values.
    press(rig, KEY.Key_D)
    texts = {"ball_speed": "125.3", "launch_direction": "3.2 L", "spin_rate": "7100"}
    assert panel.fields.texts() == texts and not panel.fields.changed


def test_the_letter_keys_go_to_the_field(rig: UiRig) -> None:
    opened(rig)
    type_text(rig, "rmfbd1c")
    assert rig.fake_app.commands == [] and field(rig).text() == "rmfbd1c"


def test_enter_with_all_the_fields_empty_leaves_the_panel(rig: UiRig) -> None:
    panel = opened(rig)
    press(rig, KEY.Key_Enter)
    assert rig.fake_app.commands == [] and not panel.active
    assert not panel.isVisible()  # the panel hides, and key D shows it again
    assert rig.window.messages.line.text() == f"reference: {NOTHING_TYPED_TEXT}"
    press(rig, KEY.Key_D)
    assert panel.isVisible() and panel.active and panel.number == 1


def test_enter_with_a_bad_text_does_not_save(rig: UiRig) -> None:
    panel = opened(rig)
    type_text(rig, "125")
    press(rig, KEY.Key_Tab)
    type_text(rig, "-3 L")
    press(rig, KEY.Key_Return)
    assert rig.fake_app.commands == []
    assert rig.window.focusWidget() is field(rig, "launch_direction")
    assert panel.fields.marks["launch_direction"] == "error"
    assert "a sign or a side letter" in panel.status_label.text()
    assert field(rig).text() == "125"  # nothing is lost


def test_tab_stays_in_the_panel(rig: UiRig) -> None:
    opened(rig)
    for key in (*FIELDS[1:], FIELDS[0]):
        press(rig, KEY.Key_Tab)
        assert rig.window.focusWidget() is field(rig, key)
    for key in reversed(FIELDS):
        press(rig, KEY.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
        assert rig.window.focusWidget() is field(rig, key)


def test_ctrl_d_in_a_field_and_in_the_main_window(rig: UiRig) -> None:
    panel = opened(rig)
    type_text(rig, "12")
    press(rig, KEY.Key_D, CTRL)
    assert rig.sent() == ["UserActivity", "EnterReference"]
    command = rig.fake_app.commands[-1]
    assert command.values is None and command.number == 1
    assert not panel.active and field(rig).text() == ""  # the typed text is not for the record
    answer(rig, command, Reference(State(NO_READING)))
    assert panel.status_label.text() == "#0001 saved: no reading"
    rig.clear_sent()
    shot(rig, 2)
    press(rig, KEY.Key_D, CTRL)  # no text field is active
    assert rig.sent() == ["UserActivity", "EnterReference"]
    assert rig.fake_app.commands[-1].number == 2 and rig.fake_app.commands[-1].values is None
    # A text field of the main window keeps the key.
    rig.clear_sent()
    rig.window.labels_bar.note_edit.setFocus()
    press(rig, KEY.Key_D, CTRL)
    assert rig.fake_app.commands == []


def test_ctrl_z_in_a_field_is_the_undo_of_the_reference_data(rig: UiRig) -> None:
    panel = opened(rig)
    type_text(rig, "125")
    press(rig, KEY.Key_Return)
    answer(rig, rig.fake_app.commands[-1], values_state(ball_speed=125.0))
    press(rig, KEY.Key_D)
    rig.clear_sent()
    press(rig, KEY.Key_Z, CTRL)
    assert rig.sent() == ["UserActivity", "UndoReference"]
    answer(rig, rig.fake_app.commands[-1], Reference())
    assert panel.active and field(rig).text() == ""  # the focus stays for the next value
    assert panel.status_label.text() == "#0001 undone, now: no reference data"
    # Without a text field: the undo of the labels, as before.
    press(rig, KEY.Key_Return)
    rig.clear_sent()
    press(rig, KEY.Key_Z, CTRL)
    assert rig.sent() == ["UserActivity", "UndoLabel"]


@pytest.mark.parametrize(
    ("key", "modifiers", "name"),
    [
        (KEY.Key_Return, NO_MODIFIER, "EnterReference"),
        (KEY.Key_D, CTRL, "EnterReference"),
        (KEY.Key_Z, CTRL, "UndoReference"),
    ],
)
def test_a_held_key_sends_its_command_one_time(
    rig: UiRig, key: Qt.Key, modifiers: Any, name: str
) -> None:
    opened(rig)
    type_text(rig, "125")
    key_events(rig, key, modifiers)
    assert rig.sent() == ["UserActivity", name]


def test_a_held_d_does_not_write_into_the_field(rig: UiRig) -> None:
    shot(rig, 1)
    key_events(rig, KEY.Key_D, text="d")
    assert field(rig).text() == "" and rig.sent() == ["UserActivity"]
    type_text(rig, "1")
    assert field(rig).text() == "1"


def test_the_buttons_take_no_focus(rig: UiRig) -> None:
    panel = opened(rig)
    for button in panel.findChildren(QPushButton):
        assert button.focusPolicy() is Qt.FocusPolicy.NoFocus
    QTest.mouseClick(panel.undo_button, Qt.MouseButton.LeftButton)
    assert rig.sent() == ["UserActivity", "UndoReference"]
    assert rig.window.focusWidget() is rig.window.centralWidget()  # as the other buttons
    QTest.mouseClick(panel.no_reading_button, Qt.MouseButton.LeftButton)
    assert rig.sent()[2:] == ["UserActivity", "EnterReference"]


def test_key_d_without_a_record_or_a_session(rig: UiRig) -> None:
    press(rig, KEY.Key_D)
    assert not panel_of(rig).isVisible()
    assert rig.window.messages.line.text() == f"reference: {NO_RECORD_TEXT}"
    end(rig)
    press(rig, KEY.Key_D)
    assert rig.window.messages.line.text() == NO_SESSION_TEXT


# ---------------------------------------------------------------- the record of the title


def test_a_new_shot_while_the_user_types_does_not_take_the_values(rig: UiRig) -> None:
    """The panel never saves to a record that its title did not show."""
    panel = opened(rig)
    type_text(rig, "125")
    shot(rig, 2)
    assert panel.number == 1 and field(rig).text() == "125" and panel.active
    assert panel.title_label.text() == "Reference entry for #0001: Enter saves"
    assert panel.status_label.text() == "New record #0002. Enter saves #0001."
    press(rig, KEY.Key_Return)
    assert rig.fake_app.commands[-1].number == 1
    press(rig, KEY.Key_D)
    assert panel.number == 2 and field(rig).text() == ""


def test_a_new_shot_takes_a_panel_without_typed_text(rig: UiRig) -> None:
    panel = opened(rig)
    rig.emit(out.ShotStarted(1, 2, 2))
    assert panel.number == 2 and panel.active
    assert panel.title_label.text() == "Reference entry for #0002: Enter saves"
    type_text(rig, "99")
    press(rig, KEY.Key_Return)
    assert rig.fake_app.commands[-1].number == 2
    # Also without the focus: the button "No reading" applies to the record of the title.
    shot(rig, 3)
    assert panel.number == 3 and not panel.active
    QTest.mouseClick(panel.no_reading_button, Qt.MouseButton.LeftButton)
    assert rig.fake_app.commands[-1].number == 3


def test_a_missed_shot_record_is_the_last_record_too(rig: UiRig) -> None:
    rig.emit(out.DumpProgress(1, 7, 0, None, 0, None, "receiving data"))
    press(rig, KEY.Key_D)
    assert panel_of(rig).number == 7


def test_a_text_that_was_not_saved_stays_for_the_same_record(rig: UiRig) -> None:
    panel = opened(rig)
    type_text(rig, "125")
    press(rig, KEY.Key_Escape)
    press(rig, KEY.Key_D)
    assert field(rig).text() == "125" and panel.number == 1
    press(rig, KEY.Key_Escape)
    # A newer record does not delete the text, also without the focus (review R4).
    for number in (2, 3):
        shot(rig, number)
        assert panel.number == 1 and field(rig).text() == "125" and not panel.active
        assert panel.title_label.text() == "Reference #0001 not saved: D opens"
        text = f"New record #000{number}. The typed text of #0001 is not saved: push D, then Enter."
        assert panel.status_label.text() == text
        assert rig.window.messages.line.text() == f"reference: {text}"
    press(rig, KEY.Key_D)
    assert panel.active and panel.number == 1 and field(rig).text() == "125"
    press(rig, KEY.Key_Return)
    save = rig.fake_app.commands[-1]
    assert save.number == 1 and save.values["ball_speed"].value == 125.0
    assert panel.number == 3 and field(rig).text() == ""


def test_an_empty_enter_leaves_the_text_of_an_older_record(rig: UiRig) -> None:
    panel = opened(rig)
    type_text(rig, "125")
    press(rig, KEY.Key_Escape)
    shot(rig, 2)
    press(rig, KEY.Key_D)
    type_text(rig, "x")
    field(rig).clear()
    press(rig, KEY.Key_Return)
    assert not panel.isVisible() and "EnterReference" not in rig.sent()
    press(rig, KEY.Key_D)
    assert panel.number == 2 and panel.active


@pytest.mark.parametrize("way", ["key D", "Ctrl+D", "No reading", "Undo"])
def test_the_keys_and_the_buttons_use_the_record_of_the_title(rig: UiRig, way: str) -> None:
    """Review R2: record 2 comes while the user types the values of record 1."""
    panel = opened(rig)
    type_text(rig, "125")
    shot(rig, 2)
    press(rig, KEY.Key_Return)
    assert rig.fake_app.commands[-1].number == 1
    assert panel.number == 2 and panel.title_label.text() == "Reference #0002: D opens"
    answer(rig, rig.fake_app.commands[-1], values_state(ball_speed=125.0))
    assert panel.number == 2 and field(rig).text() == ""
    assert panel.status_label.text().startswith("#0001 saved: ball speed 125 mph")
    rig.clear_sent()
    if way == "key D":
        press(rig, KEY.Key_D)
        assert panel.number == 2 and panel.active
        type_text(rig, "99")
        press(rig, KEY.Key_Return)
    elif way == "Ctrl+D":
        press(rig, KEY.Key_D, CTRL)
    else:
        button = panel.no_reading_button if way == "No reading" else panel.undo_button
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert rig.fake_app.commands[-1].number == 2


def test_ctrl_d_applies_to_the_older_record_of_the_title(rig: UiRig) -> None:
    """A typed text keeps the panel at record 1: Ctrl+D without the focus marks record 1."""
    panel = opened(rig)
    type_text(rig, "125")
    press(rig, KEY.Key_Escape)
    shot(rig, 2)
    press(rig, KEY.Key_D, CTRL)
    command = rig.fake_app.commands[-1]
    assert command.values is None and command.number == 1
    assert panel.number == 2 and not panel.typed
    press(rig, KEY.Key_D, CTRL)
    assert rig.fake_app.commands[-1].number == 2


def test_an_undo_of_an_older_record_lets_the_panel_go_to_the_last_record(rig: UiRig) -> None:
    panel = opened(rig)
    type_text(rig, "125")
    press(rig, KEY.Key_Return)
    answer(rig, rig.fake_app.commands[-1], values_state(ball_speed=125.0))
    press(rig, KEY.Key_D)
    type_text(rig, "130")
    shot(rig, 2)
    press(rig, KEY.Key_Z, CTRL)
    undo = rig.fake_app.commands[-1]
    assert undo.number == 1 and panel.number == 1
    answer(rig, undo, Reference())
    assert panel.number == 2 and panel.active and field(rig).text() == ""


def test_a_new_record_after_the_text_was_erased_and_the_focus_left(rig: UiRig) -> None:
    panel = opened(rig)
    type_text(rig, "1")
    shot(rig, 2)
    press(rig, KEY.Key_Backspace)
    assert panel.number == 1 and panel.active  # the user can type again: the record stays
    press(rig, KEY.Key_Escape)
    assert panel.number == 2


def test_a_click_on_a_field_opens_the_panel_for_the_last_record(rig: UiRig) -> None:
    panel = opened(rig)
    press(rig, KEY.Key_Escape)
    rig.clear_sent()
    assert not panel.active
    QTest.mouseClick(field(rig, "spin_rate"), Qt.MouseButton.LeftButton)
    process_events()
    assert panel.active and rig.window.focusWidget() is field(rig, "spin_rate")
    assert rig.sent() == ["UserActivity"]


def test_a_failed_write_keeps_the_texts_for_a_new_try(rig: UiRig) -> None:
    panel = opened(rig)
    type_text(rig, "125")
    press(rig, KEY.Key_Return)
    reference = values_state(ball_speed=125.0)
    answer(rig, rig.fake_app.commands[-1], reference, error="not written: full.")
    assert panel.status_label.text() == "not written: full."
    press(rig, KEY.Key_D)
    assert field(rig).text() == "125"
    press(rig, KEY.Key_Return)
    values = rig.fake_app.commands[-1].values
    assert values["ball_speed"].value == 125.0


def saved_then_new_record(rig: UiRig, typed: str = "") -> tuple[ReferencePanel, Any]:
    """125 for record 1 (its write is not done), then record 2, and a typed text for it."""
    panel = opened(rig)
    type_text(rig, "125")
    press(rig, KEY.Key_Return)
    save = rig.fake_app.commands[-1]
    shot(rig, 2)
    if typed:
        press(rig, KEY.Key_D)
        type_text(rig, typed)
    assert panel.number == 2
    return panel, save


@pytest.mark.parametrize("hidden", [False, True])
def test_a_failed_write_brings_the_panel_back_to_its_record(rig: UiRig, hidden: bool) -> None:
    """Review R4: the panel shows record 2 when the write of record 1 fails."""
    panel, save = saved_then_new_record(rig)
    if hidden:
        press(rig, KEY.Key_D)
        press(rig, KEY.Key_Return)
        assert not panel.isVisible()
    answer(rig, save, values_state(ball_speed=125.0), error="not written: full.")
    assert panel.isVisible() and panel.number == 1 and field(rig).text() == "125"
    assert panel.title_label.text() == "Reference #0001 not saved: D opens"
    assert panel.status_label.text() == "not written: full."
    press(rig, KEY.Key_D)
    press(rig, KEY.Key_Return)
    again = rig.fake_app.commands[-1]
    assert again.number == 1 and again.values == save.values and panel.number == 2


def test_a_failed_write_names_the_values_when_the_user_types_for_a_newer_record(
    rig: UiRig,
) -> None:
    panel, save = saved_then_new_record(rig, "99")
    answer(rig, save, values_state(ball_speed=125.0), error="not written: full.")
    assert panel.number == 2 and field(rig).text() == "99" and panel.active
    text = "Not written for record #0001: ball speed 125 mph. Use the shot browser."
    assert rig.window.messages.line.text() == f"reference: {text}"
    assert "full" in panel.status_label.text()


def test_the_texts_of_the_last_of_the_failed_entries_come_back(rig: UiRig) -> None:
    opened(rig)
    saves = []
    for text in ("101", "102"):
        type_text(rig, text)
        press(rig, KEY.Key_Return)
        saves.append(rig.fake_app.commands[-1])
        press(rig, KEY.Key_D)
    press(rig, KEY.Key_Escape)
    for save, value in zip(saves, (101.0, 102.0), strict=True):
        state = values_state(ball_speed=value)
        rig.emit(out.ReferenceChanged(1, 1, "shot", state, True, save.request, True, "", True))
    for save in saves:
        rig.emit(out.ReferenceChanged(1, 1, "shot", None, False, save.request, False, "full"))
    assert field(rig).text() == "102" and panel_of(rig).typed


def test_two_changes_that_fail_give_the_state_of_the_disk_back(rig: UiRig) -> None:
    opened(rig)
    first, second = values_state(ball_speed=1.0), values_state(ball_speed=2.0)
    for request, reference in ((101, first), (102, second)):
        rig.emit(out.ReferenceChanged(1, 1, "shot", reference, True, request, True, "", True))
    for request in (101, 102):
        rig.emit(out.ReferenceChanged(1, 1, "shot", None, False, request, False, "full"))
    assert rig.window.references[1] == Reference()


def test_a_new_value_in_a_field_with_the_focus_is_selected(rig: UiRig) -> None:
    """After an undo the focus stays: the next typed text replaces the value."""
    opened(rig)
    press(rig, KEY.Key_Z, CTRL)
    undo = rig.fake_app.commands[-1]
    reference = values_state(ball_speed=125.0)
    rig.emit(out.ReferenceChanged(1, 1, "shot", reference, True, undo.request, True, "", True))
    assert field(rig).text() == "125"
    type_text(rig, "130")
    assert field(rig).text() == "130"
    # The result of the write comes later: the typed text stays.
    rig.emit(out.ReferenceChanged(1, 1, "shot", reference, True, undo.request, True, "x"))
    assert field(rig).text() == "130"


def test_the_stored_values_that_the_panel_does_not_show_stay(rig: UiRig) -> None:
    shot(rig, 1)
    stored = values_state(ball_speed=100.0, carry=150.0)
    rig.emit(out.ReferenceChanged(1, 1, "shot", stored, True, 0, True, "browser"))
    press(rig, KEY.Key_D)
    assert field(rig).text() == "100"
    type_text(rig, "101")  # the text of the field is selected: the new text replaces it
    # The shot browser changes the record while the user types: the typed text stays, and the
    # other values are those of the browser.
    changed = values_state(ball_speed=90.0, carry=155.0, spin_rate=5000.0)
    rig.emit(out.ReferenceChanged(1, 1, "shot", changed, True, 0, True, "browser"))
    assert field(rig).text() == "101" and field(rig, "spin_rate").text() == "5000"
    press(rig, KEY.Key_Return)
    values = rig.fake_app.commands[-1].values
    assert {k: v.value for k, v in values.items()} == {
        "ball_speed": 101.0,
        "carry": 155.0,
        "spin_rate": 5000.0,
    }


# ---------------------------------------------------------------- range warnings


def test_a_value_out_of_the_range_gives_an_orange_mark_and_is_saved(rig: UiRig) -> None:
    panel = opened(rig)
    type_text(rig, "1253")
    press(rig, KEY.Key_Tab)
    assert panel.fields.marks["ball_speed"] == "warning"
    assert "not usual" in panel.status_label.text()
    press(rig, KEY.Key_Return)
    command = rig.fake_app.commands[-1]
    assert command.values["ball_speed"].value == 1253.0
    answer(rig, command, Reference(State(VALUES, values=command.values)))
    assert panel.fields.marks["ball_speed"] == "warning"  # the mark stays for the user
    assert panel.status_label.text().startswith("#0001 saved: ball speed 1253 mph. Ball speed:")


# ---------------------------------------------------------------- auto_open


@pytest.fixture
def auto(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        r.start(reference=ReferenceSettings(fields=FIELDS, auto_open=True))
        r.clear_sent()
        yield r


def test_auto_open_after_each_record(auto: UiRig) -> None:
    panel = panel_of(auto)
    auto.emit(out.ShotStarted(1, 1, 1))
    assert not panel.isVisible()  # only when the record is complete
    shot(auto, 1)
    assert panel.active and panel.number == 1 and auto.fake_app.commands == []
    type_text(auto, "120")
    shot(auto, 2)  # the user types: the panel stays, and opens for record 2 after Enter
    assert panel.number == 1 and field(auto).text() == "120"
    press(auto, KEY.Key_Return)
    save = auto.fake_app.commands[-1]
    assert save.number == 1
    assert panel.active and panel.number == 2 and field(auto).text() == ""
    # The answer for record 1 does not change the entry of record 2.
    type_text(auto, "9")
    answer(auto, save, values_state(ball_speed=120.0))
    assert panel.number == 2 and field(auto).text() == "9"


def test_auto_open_does_not_take_the_focus_from_the_note_field(auto: UiRig) -> None:
    shot(auto, 1)
    press(auto, KEY.Key_Return)
    press(auto, KEY.Key_N)
    type_text(auto, "wind")
    shot(auto, 2)
    assert auto.window.focusWidget() is auto.window.labels_bar.note_edit
    press(auto, KEY.Key_Return)
    assert panel_of(auto).active and panel_of(auto).number == 2


def test_after_stop_no_automatic_open_for_the_record_that_waited(auto: UiRig) -> None:
    shot(auto, 1)
    type_text(auto, "120")
    shot(auto, 2)
    press(auto, KEY.Key_Escape)
    assert not panel_of(auto).active
    press(auto, KEY.Key_R)
    assert auto.sent()[-1] == "Ready" and not panel_of(auto).active


@pytest.mark.parametrize("button", [False, True])
def test_no_automatic_open_for_a_shot_that_was_in_work_at_the_stop(
    auto: UiRig, button: bool
) -> None:
    """Review R11: after Stop, R must operate, also when the record is complete later."""
    auto.emit(out.ShotStarted(1, 1, 1))
    if button:
        QTest.mouseClick(auto.window.buttons[Action.STOP], Qt.MouseButton.LeftButton)
    else:
        press(auto, KEY.Key_Escape)
    auto.emit(fake.completed(fake.make_shot_record(1, with_images=False)))
    assert auto.sent() == ["Stop"] and not panel_of(auto).active
    press(auto, KEY.Key_R)
    assert auto.sent()[-1] == "Ready"
    shot(auto, 2)  # the next record opens the panel again
    assert panel_of(auto).active and panel_of(auto).number == 2


def test_the_record_that_waited_at_the_stop_does_not_open_later(auto: UiRig) -> None:
    """Review R12: also not after a later note or Enter."""
    shot(auto, 1)
    press(auto, KEY.Key_Return)
    press(auto, KEY.Key_N)
    shot(auto, 2)  # waits for the note field
    press(auto, KEY.Key_Escape)
    press(auto, KEY.Key_N)
    type_text(auto, "wind")
    press(auto, KEY.Key_Return)
    assert not panel_of(auto).active
    press(auto, KEY.Key_R)
    assert auto.sent()[-1] == "Ready"


# ---------------------------------------------------------------- the next ball (issue #691)


def gate(rig: UiRig, state: str | None, *, known: bool = True) -> None:
    event = fake.tee_event(enabled=True, gate=state)
    rig.emit(dataclasses.replace(event, gate_known=known))


def next_ball(rig: UiRig) -> None:
    gate(rig, "closed")
    gate(rig, "open")


def lines(rig: UiRig) -> list[str]:
    return rig.window.messages.entries()


def test_the_panel_asks_after_a_shot_and_after_a_missed_shot(
    auto: UiRig, clock: list[float]
) -> None:
    gate(auto, "closed")
    shot(auto, 1)
    panel = panel_of(auto)
    assert panel.active and auto.window.focusWidget() is field(auto, FIELDS[0])
    assert panel.title_label.text() == "REFERENCE DATA #0001: Enter saves"
    assert panel.status_label.text() == CLOSES_TEXT and ASK_BACKGROUND in panel.styleSheet()
    next_ball(auto)
    clock[0] += KEYS_REST_S
    auto.emit(fake.completed(fake.make_missed_record(2)))
    assert panel.active and panel.title_label.text().startswith("REFERENCE DATA #0002")
    press(auto, KEY.Key_Return)
    press(auto, KEY.Key_D)  # the user opens it: the usual look
    assert panel.title_label.text().startswith("Reference entry for #0002")
    assert ASK_BACKGROUND not in panel.styleSheet()


def test_the_next_ball_closes_the_panel_and_saves_the_valid_values(auto: UiRig) -> None:
    gate(auto, "closed")
    shot(auto, 1)
    for text in ("120", "3.2R", "28x0"):
        type_text(auto, text)
        press(auto, KEY.Key_Tab)
    auto.clear_sent()
    gate(auto, "open")
    assert not panel_of(auto).isVisible()
    assert auto.window.focusWidget() is auto.window.centralWidget()
    # Only the values: no UserActivity, thus the arm time does not change.
    assert auto.sent() == ["EnterReference"]
    command = auto.fake_app.commands[-1]
    assert command.number == 1 and set(command.values) == {"ball_speed", "launch_direction"}
    assert command.values["ball_speed"].value == 120.0
    assert command.values["launch_direction"].side == "R"
    (told,) = [line for line in lines(auto) if "Not saved for record" in line]
    assert "#0001" in told and "spin rate '28x0'" in told and "WARNING" in told
    gate(auto, "open")  # the same opening: nothing more
    assert auto.sent() == ["EnterReference"]


def test_the_next_ball_with_empty_fields_saves_nothing(auto: UiRig) -> None:
    gate(auto, "closed")
    shot(auto, 1)
    before = lines(auto)
    gate(auto, "open")
    assert not panel_of(auto).isVisible() and auto.sent() == [] and lines(auto) == before


def test_a_text_that_is_no_value_keeps_the_stored_value(auto: UiRig, clock: list[float]) -> None:
    gate(auto, "closed")
    shot(auto, 1)
    type_text(auto, "120")
    press(auto, KEY.Key_Return)
    save = auto.fake_app.commands[-1]
    answer(auto, save, values_state(ball_speed=120.0))
    press(auto, KEY.Key_D)
    type_text(auto, "12o")
    auto.clear_sent()
    gate(auto, "open")
    assert auto.sent() == [] and "ball speed '12o'" in lines(auto)[0]
    press(auto, KEY.Key_Escape)
    gate(auto, "closed")
    clock[0] += KEYS_REST_S
    auto.window.open_reference_panel()
    assert field(auto).text() == "120"
    type_text(auto, "x")
    press(auto, KEY.Key_Tab)
    type_text(auto, "2")
    auto.clear_sent()
    gate(auto, "open")
    values = auto.fake_app.commands[-1].values
    assert values["ball_speed"].value == 120.0 and values["launch_direction"].value == 2.0


def test_an_unusual_value_is_saved_with_a_warning_at_the_next_ball(auto: UiRig) -> None:
    gate(auto, "closed")
    shot(auto, 1)
    type_text(auto, "1253")
    gate(auto, "open")
    assert auto.fake_app.commands[-1].values["ball_speed"].value == 1253.0
    assert "#0001: Ball speed: 1253 mph is not usual" in lines(auto)[0]


def test_values_that_were_not_written_come_back_after_the_next_ball(auto: UiRig) -> None:
    gate(auto, "closed")
    shot(auto, 1)
    type_text(auto, "120")
    gate(auto, "open")
    command = auto.fake_app.commands[-1]
    text = "The disk is full."
    auto.emit(out.ReferenceChanged(1, 1, "shot", None, False, command.request, False, text))
    panel = panel_of(auto)
    assert panel.isVisible() and not panel.active  # the keys stay with the window
    assert field(auto).text() == "120" and panel.typed


def test_a_doubt_about_the_gate_is_no_ball(auto: UiRig) -> None:
    gate(auto, "closed")
    shot(auto, 1)
    gate(auto, "open", known=False)
    assert panel_of(auto).active
    gate(auto, None)
    assert panel_of(auto).active
    gate(auto, "open")
    gate(auto, "open", known=False)
    auto.window.open_reference_panel()
    gate(auto, "open")  # the same opening after a doubt
    assert panel_of(auto).active


def test_without_the_setting_the_next_ball_changes_nothing(rig: UiRig) -> None:
    gate(rig, "closed")
    panel = opened(rig)
    type_text(rig, "120")
    gate(rig, "open")
    assert panel.active and field(rig).text() == "120" and rig.sent() == []


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The time of the key rest: a test changes ``clock[0]``."""
    now = [100.0]
    monkeypatch.setattr(main_window_module.time, "monotonic", lambda: now[0])
    return now


def test_keys_after_the_close_do_nothing_until_a_pause(auto: UiRig, clock: list[float]) -> None:
    """Review of #691, finding 1: the user types on for more than 1 s while another person puts
    the ball on the tee. No command but Stop leaves the window, and no text goes into a field."""
    gate(auto, "closed")
    shot(auto, 1)
    type_text(auto, "145")
    press(auto, KEY.Key_Tab)
    type_text(auto, "10.5")
    gate(auto, "open")
    auto.clear_sent()
    note = auto.window.labels_bar.note_edit
    keys = [KEY.Key_Tab, KEY.Key_3, KEY.Key_Period, KEY.Key_2, KEY.Key_R, KEY.Key_Tab, KEY.Key_M]
    keys += [KEY.Key_Return, KEY.Key_7, KEY.Key_N, KEY.Key_D, KEY.Key_Enter, KEY.Key_Backtab]
    for key in keys * 2:  # 6.5 s
        clock[0] += 0.25
        press(auto, key)
        assert auto.sent() == [], key
        assert auto.window.focusWidget() is auto.window.centralWidget(), key
    assert note.text() == ""
    told = [line for line in lines(auto) if KEY_AFTER_CLOSE_TEXT in line]
    assert len(told) == 1  # it does not hide the other messages
    press(auto, KEY.Key_Escape)  # Stop operates at once
    assert auto.sent() == ["Stop"]
    clock[0] += 0.25
    press(auto, KEY.Key_R)
    assert auto.sent() == ["Stop"]
    clock[0] += KEYS_REST_S
    press(auto, KEY.Key_R)
    assert auto.sent()[-1] == "Ready"


def test_a_click_ends_the_rest_of_the_keys(auto: UiRig, clock: list[float]) -> None:
    gate(auto, "closed")
    shot(auto, 1)
    gate(auto, "open")
    note = auto.window.labels_bar.note_edit
    QTest.mouseClick(note, Qt.MouseButton.LeftButton)
    type_text(auto, "wind")
    assert note.text() == "wind"


def refusals(rig: UiRig) -> list[str]:
    return [line for line in lines(rig) if "Not saved for record" in line]


def test_the_warning_names_key_d_only_for_the_last_record(auto: UiRig, clock: list[float]) -> None:
    """Review of #691, finding 2: key D opens the last record. A value of record 1 must not go to
    record 2."""
    gate(auto, "closed")
    shot(auto, 1)
    type_text(auto, "12o")
    gate(auto, "open")
    assert "#0001" in refusals(auto)[0] and "push D before the next shot" in refusals(auto)[0]
    clock[0] += 2
    press(auto, KEY.Key_D)
    assert panel_of(auto).active and panel_of(auto).number == 1
    gate(auto, "closed")
    type_text(auto, "12x")
    shot(auto, 2)  # the panel stays at record 1
    gate(auto, "open")
    assert "#0001" in refusals(auto)[0] and "push D" not in refusals(auto)[0]
    assert "Use the shot browser" in refusals(auto)[0]


def test_the_panel_opens_for_the_waiting_record_after_the_save(
    auto: UiRig, clock: list[float]
) -> None:
    """Review of #691, finding 4: each shot is asked for."""
    gate(auto, "closed")
    auto.emit(fake.completed(fake.make_missed_record(1)))
    type_text(auto, "120")
    shot(auto, 2)
    panel = panel_of(auto)
    assert panel.number == 1
    auto.clear_sent()
    gate(auto, "open")
    (save,) = auto.fake_app.commands
    assert save.number == 1 and save.values["ball_speed"].value == 120.0
    assert panel.active and panel.asks and panel.number == 2 and field(auto).text() == ""
    assert panel.status_label.text() != CLOSES_TEXT  # the gate is open already
    for _ in range(6):  # the user still types the values of record 1
        clock[0] += 0.25
        press(auto, KEY.Key_5)
        press(auto, KEY.Key_Tab)
    assert not panel.typed and auto.window.focusWidget() is field(auto)
    answer(auto, save, values_state(ball_speed=120.0))
    assert panel.number == 2 and field(auto).text() == ""
    clock[0] += KEYS_REST_S
    type_text(auto, "99")
    assert field(auto).text() == "99"
    next_ball(auto)
    assert auto.fake_app.commands[-1].number == 2 and not panel.isVisible()


def test_a_record_that_waits_for_the_note_opens_after_it(auto: UiRig) -> None:
    gate(auto, "closed")
    shot(auto, 1)
    press(auto, KEY.Key_Return)
    press(auto, KEY.Key_N)
    type_text(auto, "wind")
    shot(auto, 2)
    gate(auto, "open")
    assert auto.window.focusWidget() is auto.window.labels_bar.note_edit
    press(auto, KEY.Key_Return)
    assert panel_of(auto).active and panel_of(auto).number == 2


def test_the_ball_during_a_correction_keeps_the_stored_value(auto: UiRig) -> None:
    """Review of #691, finding 3: the field is empty for a moment."""
    gate(auto, "closed")
    shot(auto, 1)
    type_text(auto, "120")
    press(auto, KEY.Key_Return)
    answer(auto, auto.fake_app.commands[-1], values_state(ball_speed=120.0))
    press(auto, KEY.Key_D)
    press(auto, KEY.Key_Delete)
    press(auto, KEY.Key_Tab)
    type_text(auto, "2")
    assert field(auto).text() == ""
    gate(auto, "open")
    values = auto.fake_app.commands[-1].values
    assert values["ball_speed"].value == 120.0 and values["launch_direction"].value == 2.0


def test_the_text_of_the_close_follows_the_gate(auto: UiRig) -> None:
    """Review of #691, finding 5."""
    status = panel_of(auto).status_label
    gate(auto, "open")
    shot(auto, 1)
    assert panel_of(auto).active and status.text() == ""  # the gate is open
    gate(auto, "closed")
    assert status.text() == CLOSES_TEXT
    type_text(auto, "1")
    assert status.text() == CLOSES_TEXT
    auto.emit(fake.tee_event(enabled=False, gate=None))  # the tee watcher went off
    assert status.text() == ""
    gate(auto, "closed")
    assert status.text() == CLOSES_TEXT
    gate(auto, "open", known=False)
    assert status.text() == "" and panel_of(auto).active


def test_values_that_cannot_be_sent_stay_in_the_panel(
    auto: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate(auto, "closed")
    shot(auto, 1)
    type_text(auto, "120")
    press(auto, KEY.Key_Tab)
    type_text(auto, "x")
    monkeypatch.setattr(auto.window.proxy, "command", lambda _c: False)
    gate(auto, "open")
    panel = panel_of(auto)
    assert panel.active and panel.typed and field(auto).text() == "120"
    assert panel.status_label.text().startswith("Not saved.") and refusals(auto) == []


def test_a_ball_while_the_session_ends_changes_nothing(
    auto: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate(auto, "closed")
    shot(auto, 1)
    type_text(auto, "120")
    auto.clear_sent()
    with monkeypatch.context() as patch:
        patch.setattr(type(auto.window.proxy), "state", "ending")
        auto.window.on_tee_event(fake.tee_event(gate="open"))
    assert auto.sent() == [] and panel_of(auto).typed and panel_of(auto).active


def test_a_new_session_finds_its_first_ball(auto: UiRig) -> None:
    """The last session ended with an open gate."""
    gate(auto, "open")
    auto.window.clear_records()
    shot(auto, 1)
    assert panel_of(auto).active
    gate(auto, "open")
    assert not panel_of(auto).isVisible()


# ---------------------------------------------------------------- the mode in the windows


def test_opengolfsim_mode_has_no_panel(tmp_path: Path) -> None:
    with UiRig(tmp_path) as rig:
        rig.start(mode="opengolfsim", reference=ReferenceSettings(auto_open=True))
        assert rig.window.session_box.mode_label.text() == "OpenGolfSim mode"
        assert rig.window.session_box.reference_label.isHidden()
        rig.clear_sent()
        shot(rig, 1)
        for modifiers in (NO_MODIFIER, CTRL):
            press(rig, KEY.Key_D, modifiers)
            assert rig.sent() == ["UserActivity"] and not panel_of(rig).isVisible()
            assert rig.window.messages.line.text() == f"reference: {CAPTURE_ONLY_TEXT}"
            rig.clear_sent()


def test_the_session_row_and_the_menu_show_the_mode(rig: UiRig) -> None:
    row = rig.window.session_box
    assert row.mode_label.text() == "Capture mode"
    rig.emit(out.ReferenceCount(1, 12, 41))
    assert row.reference_label.text() == "reference 12 of 41"
    actions = rig.window.mode_actions
    assert actions["capture"].isChecked() and not actions["opengolfsim"].isChecked()
    panel = opened(rig)
    actions["opengolfsim"].trigger()
    assert rig.fake_app.commands == [cmd.UserActivity(), cmd.SetMode("opengolfsim")]
    assert actions["capture"].isChecked()  # until the core answers
    rig.emit(out.ModeChanged(1, "opengolfsim"))
    assert actions["opengolfsim"].isChecked() and row.mode_label.text() == "OpenGolfSim mode"
    assert not panel.isVisible() and row.reference_label.isHidden()
    assert rig.window.focusWidget() is rig.window.centralWidget()
    end(rig)
    assert row.mode_label.isHidden() and not rig.window.mode_menu.isEnabled()


def type_into(field: QLineEdit, text: str) -> None:
    """The user types a new text in the field."""
    field.selectAll()
    QTest.keyClicks(field, text)


def test_the_page_settings_of_the_reference_data(rig: UiRig) -> None:
    opened(rig)
    rig.window.reference_settings_action.trigger()
    page = rig.window.settings_page
    assert rig.window.page is Page.SETTINGS and page.section is SectionKey.REFERENCE
    form = page.reference.form
    assert form.ball_combo.currentData() == "rpt"
    type_into(form.fields_edit, "ball_speed, balls")
    page.apply()
    assert "'balls' is not a field" in page.reference.problem_label.text()
    assert rig.fake_app.commands == [] and page.changes()[0].when.blocked
    type_into(form.fields_edit, "carry, ball_speed")
    type_into(form.behind_edit, "2,3")
    type_into(form.offset_edit, "-0.1")
    form.unit_combos["distance"].setCurrentText("m")
    form.auto_open_box.setChecked(True)
    assert len(page.changes()) == 5
    page.bar.apply_button.click()
    assert page.changes() == []
    assert rig.sent() == ["UserActivity", "SetReferenceSettings"]
    settings = rig.fake_app.commands[-1].settings
    assert settings.fields == ("carry", "ball_speed") and settings.auto_open
    assert (settings.behind_ball_m, settings.offset_right_m) == (2.3, -0.1)
    assert settings.units == {"speed": "mph", "distance": "m", "apex": "yd"}
    rig.emit(out.ReferenceSettingsChanged(1, settings))
    assert list(panel_of(rig).fields.edits) == ["carry", "ball_speed"]
    assert panel_of(rig).fields.titles["carry"].text() == "Carry m"
    # Also for the next session, but only what the user changed: not the ball type.
    assert Preferences.load(rig.store).reference == dataclasses.replace(settings, ball=None)


def flush_deleted() -> None:
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        process_events()


def test_new_settings_while_the_user_types(rig: UiRig) -> None:
    """Review R9: the texts of the fields that stay are kept, and no key gives an error."""
    panel = opened(rig)
    type_text(rig, "125")
    press(rig, KEY.Key_Tab)
    press(rig, KEY.Key_Tab)
    type_text(rig, "7000")
    old = field(rig, "spin_rate")
    units = {**SETTINGS.units, "speed": "km/h"}
    settings = ReferenceSettings(ball="rpt", fields=("carry", "ball_speed"), units=units)
    rig.emit(out.ReferenceSettingsChanged(1, settings))
    # Before Qt deletes the old field: keys that arrive there do nothing, Esc is Stop.
    for key in (KEY.Key_1, KEY.Key_Tab, KEY.Key_Return):
        QTest.keyClick(old, key)
    assert rig.sent() == []
    old.clearFocus()
    flush_deleted()
    assert panel.fields.texts() == {"carry": "", "ball_speed": "125"}
    assert panel.fields.titles["ball_speed"].text() == "Ball km/h"
    assert panel.active and rig.window.focusWidget() is field(rig, "carry")
    text = "The units changed: check the typed values of #0001 before you save."
    assert panel.status_label.text() == text
    assert any(text in e for e in rig.window.messages.entries())
    assert any("spin rate 7000" in e for e in rig.window.messages.entries())
    press(rig, KEY.Key_Escape)
    assert rig.fake_app.commands == [cmd.Stop()]


def test_new_settings_without_a_change_of_the_typed_unit_give_no_message(rig: UiRig) -> None:
    panel = opened(rig)
    type_text(rig, "125")
    focused = rig.window.focusWidget()
    units = {**SETTINGS.units, "distance": "m"}
    before = rig.window.messages.entries()
    fields = ("spin_rate", "ball_speed", "carry")
    rig.emit(out.ReferenceSettingsChanged(1, ReferenceSettings(fields=fields, units=units)))
    flush_deleted()
    assert list(panel.fields.edits) == list(fields)
    assert field(rig).text() == "125" and rig.window.focusWidget() is focused
    assert rig.window.messages.entries() == before


def test_new_settings_with_only_other_fields_keep_the_focus_in_the_panel(rig: UiRig) -> None:
    panel = opened(rig)
    type_text(rig, "125")
    rig.emit(out.ReferenceSettingsChanged(1, ReferenceSettings(fields=("carry", "total"))))
    flush_deleted()
    assert panel.active and rig.window.focusWidget() is field(rig, "carry") and not panel.typed
    assert any("ball speed 125" in e for e in rig.window.messages.entries())


def test_the_settings_show_a_distance_with_all_its_digits() -> None:
    from flopshot.ui.reference_settings import ReferenceSettingsForm

    base = ReferenceSettings(behind_ball_m=2.3456789, offset_right_m=-0.00001)
    form = ReferenceSettingsForm(base)
    assert form.offset_edit.text() == "-0.00001" and form.settings() == base


def test_the_settings_keep_the_content_that_the_form_does_not_know() -> None:
    from flopshot.ui.reference_settings import ReferenceSettingsForm

    base = ref.reference_settings_from_json(
        {"device": {"model": "X", "colour": "red"}, "ball": "soft", "later": [1]}
    )[0]
    settings = ReferenceSettingsForm(base).settings()
    assert settings == base and settings.extra == {"later": [1]}
    assert settings.device.extra == {"colour": "red"} and settings.ball == "soft"


def test_a_new_session_starts_without_the_panel(rig: UiRig) -> None:
    opened(rig)
    type_text(rig, "12")
    end(rig)
    assert not panel_of(rig).isVisible()
    rig.start("second", reference=SETTINGS)
    press(rig, KEY.Key_D)
    assert not panel_of(rig).isVisible() and rig.window.last_number is None


def test_a_new_session_does_not_show_the_values_of_the_old_one(rig: UiRig) -> None:
    shot(rig, 1)
    stored = values_state(ball_speed=100.0)
    rig.emit(out.ReferenceChanged(1, 1, "shot", stored, True, 0, True, "browser"))
    press(rig, KEY.Key_D)
    assert field(rig).text() == "100"
    end(rig)
    rig.start("second", reference=SETTINGS)
    opened(rig, 1)
    assert field(rig).text() == ""


@pytest.mark.parametrize("way", ["menu", "close"])
def test_the_end_of_the_session_names_a_typed_text(rig: UiRig, way: str) -> None:
    """Review R5: the question, and a message after the end. Esc has no question."""
    panel, asked = opened(rig), []
    type_text(rig, "125")

    def confirm(text: str) -> bool:
        asked.append(text)
        return len(asked) > 1

    rig.window.confirm = confirm  # type: ignore[method-assign]
    press(rig, KEY.Key_Escape)
    assert asked == [] and rig.fake_app.commands == [cmd.Stop()]
    for _ in range(2):  # "No", then "Yes"
        if way == "menu":
            rig.window.end_action.trigger()
        else:
            rig.window.close()
        assert field(rig).text() == "125" and panel.number == 1
    assert len(asked) == 2
    assert all("not saved, record #0001: ball speed 125" in text for text in asked)
    rig.window.close_after_end = False
    rig.proxy.wait_worker(5.0)
    rig.drain()
    text = "The typed text was not saved, record #0001: ball speed 125"
    assert any(text in e for e in rig.window.messages.entries())


def test_the_end_of_the_session_without_a_typed_text(rig: UiRig) -> None:
    asked: list[str] = []
    rig.window.confirm = lambda text: bool(asked.append(text))  # type: ignore[method-assign]
    opened(rig)
    rig.window.end_action.trigger()
    assert asked == [END_TEXT]


# ---------------------------------------------------------------- the start-session window


def test_the_start_session_window_has_the_mode_and_the_reference_device(tmp_path: Path) -> None:
    dialog = SessionDialog(Preferences(), tmp_path)
    params = dialog.session_params()
    assert params.mode == "capture" and params.reference == ReferenceSettings()
    dialog.mode_combo.setCurrentText("OpenGolfSim mode")
    form = dialog.reference_form
    form.ball_combo.setCurrentText("RPT ball")
    form.serial_edit.setText(" SN1 ")
    form.app_edit.setText("5.0")
    form.firmware_edit.setText("1.2")
    form.unit_combos["speed"].setCurrentText("km/h")
    params = dialog.session_params()
    assert params.mode == "opengolfsim" and params.reference is not None
    device = params.reference.device
    assert (device.model, device.serial, device.app_version, device.firmware_version) == (
        ref.DEFAULT_MODEL,
        "SN1",
        "5.0",
        "1.2",
    )
    assert params.reference.ball == "rpt" and params.reference.units["speed"] == "km/h"
    for edit, text, part in (
        (form.behind_edit, "-1", "cannot be less than 0"),
        (form.behind_edit, "two", "a number of metres"),
        (form.offset_edit, "nan", "a number of metres"),
        (form.fields_edit, "carry, carry", "two times"),
    ):
        edit.setText(text)
        dialog._on_ok()
        assert part in dialog.error_text()
        edit.setText("")
    assert dialog.validate() is None
    # The device, the units and the mode stay for the next start (issue #593).
    store = QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)
    dialog.preferences().save(store)
    again = SessionDialog(Preferences.load(store), tmp_path)
    assert again.session_params().reference == params.reference
    assert again.session_params().mode == "opengolfsim"
    assert dialog.sizeHint().height() <= 698 and dialog.sizeHint().width() <= 1366


def cut_widgets(dialog: QWidget) -> list[str]:
    """The widgets of a window that show less than their text."""
    cut = []
    for widget in dialog.findChildren(QWidget):
        if isinstance(widget, ElidedLabel) or not widget.isVisible():
            continue
        wraps = isinstance(widget, QLabel) and widget.wordWrap()
        if isinstance(widget, QLabel | QCheckBox | QPushButton | QComboBox) and not wraps:
            hint = widget.sizeHint()
            if widget.width() < hint.width() or widget.height() < hint.height():
                cut.append(f"{widget} {widget.size()} {hint}")
    return cut


def dialogs_at_their_opening_size() -> None:
    root = Path("C:/a very long path of a data folder") / ("x" * 80)
    settings = ReferenceSettings(ball="rpt")
    prefs = Preferences(reference=settings)
    with tempfile.TemporaryDirectory() as folder:
        # The start-session window also with the offer to continue a session (issue #428).
        Session.create(Path(folder), "crashed " + "x" * 80).close()
        offered = SessionDialog(prefs, root, offer_root=Path(folder))
        for dialog in (SessionDialog(prefs, root), offered):
            dialog.show()
            if dialog is offered:
                assert offered.offer is not None and offered.offer.wait_idle()
                assert offered.offer.isVisible()
            process_events()
            for size in (dialog.size(), dialog.sizeHint(), dialog.minimumSizeHint()):
                assert size.width() <= 1366 and size.height() <= 698, size
            assert cut_widgets(dialog) == []
            dialog.close()


def test_the_start_session_window_shows_all_its_texts() -> None:
    """Review R7. ``test_the_window_with_the_panel_fits_in_a_child_process`` does it with the
    style of the app and without fonts too."""
    qapp()
    dialogs_at_their_opening_size()


def test_the_field_list() -> None:
    assert parse_fields(" ") == ref.DEFAULT_FIELDS
    assert parse_fields("All") == ref.FIELD_KEYS
    for fields in (ref.DEFAULT_FIELDS, ref.FIELD_KEYS, ("carry", "apex")):
        assert parse_fields(fields_text(fields)) == fields
    assert parse_fields("Carry,\napex,") == ("carry", "apex")
    with pytest.raises(ValueError, match="not a field"):
        parse_fields("carry; apex")


def test_preferences_with_a_damaged_text(tmp_path: Path) -> None:
    store = QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)
    for text in ("{", "[1]", '{"fields": 3}'):
        store.setValue("reference", text)
        assert Preferences.load(store).reference.fields == ref.DEFAULT_FIELDS


def test_a_store_with_the_old_default_of_the_fields_gets_the_new_one(tmp_path: Path) -> None:
    """Issue #691: before it, each store had all the fields, without a choice of the user."""
    store = QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)
    old = ReferenceSettings(ball="rpt", fields=ref.FIELD_KEYS)
    store.setValue("reference", settings_to_text(old))
    prefs = Preferences.load(store)
    assert prefs.reference == dataclasses.replace(old, fields=ref.DEFAULT_FIELDS)
    prefs.reference = old  # now it is the choice of the user
    prefs.save(store)
    assert Preferences.load(store).reference == old
    store.clear()
    chosen = ReferenceSettings(fields=("carry", "apex"))
    store.setValue("reference", settings_to_text(chosen))
    assert Preferences.load(store).reference == chosen


def test_the_window_tells_the_change_of_the_fields_one_time(tmp_path: Path) -> None:
    """Review of #691, finding 7."""
    app = qapp()
    store = QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)
    store.setValue("reference", settings_to_text(ReferenceSettings(fields=ref.FIELD_KEYS)))
    for told in (True, False):
        proxy = AppProxy(lambda *_a: None, autostart_timer=False)
        window = MainWindow(proxy, Preferences.load(store), store=store, data_root=tmp_path)
        entries = window.messages.entries()
        assert any(FIELDS_CHANGED_TEXT in line for line in entries) is told
        assert Preferences.load(store).reference.fields == ref.DEFAULT_FIELDS
        app.removeEventFilter(window)
        window.deleteLater()


def test_the_page_stores_only_the_changed_fields(rig: UiRig) -> None:
    """Review of #691, finding 6: a continued session has old settings."""
    mine = ReferenceSettings(ball="other", behind_ball_m=2.0)
    rig.window.prefs.reference = mine
    old = ReferenceSettings(
        device=ref.Device("MLM2PRO", serial="old"), ball="rpt", fields=ref.FIELD_KEYS
    )
    rig.emit(out.ReferenceSettingsChanged(1, old))
    rig.window.reference_settings_action.trigger()
    page = rig.window.settings_page
    page.reference.form.auto_open_box.setChecked(True)
    page.reference.form.unit_combos["distance"].setCurrentText("m")
    page.reference.form.serial_edit.setText("new")
    page.apply()
    sent = rig.fake_app.commands[-1].settings
    assert sent.fields == ref.FIELD_KEYS and sent.auto_open and sent.ball == "rpt"
    want = dataclasses.replace(
        mine,
        auto_open=True,
        units={**mine.units, "distance": "m"},
        device=dataclasses.replace(mine.device, serial="new"),
    )
    assert Preferences.load(rig.store).reference == want


# ---------------------------------------------------------------- the OpenGolfSim output


def ogs_sent(rig: UiRig) -> list[bool]:
    return [c.config.enabled for c in rig.fake_app.commands if isinstance(c, cmd.SetOpenGolfSim)]


def test_the_option_opengolfsim_and_the_modes_of_the_sessions(tmp_path: Path) -> None:
    with UiRig(tmp_path) as rig:
        assert rig.window.new_session_mode is None
        start_opengolfsim(rig.window, AppOptions(sim=True, opengolfsim=True))
        dialog = SessionDialog(Preferences(), None, mode=rig.window.new_session_mode)
        assert dialog.session_params().mode == "opengolfsim"
        rig.start("one", mode="opengolfsim")
        assert ogs_sent(rig) == [True]
        end(rig)
        # The user selects capture mode: the output stays off, and a message tells why.
        rig.start("two", mode="capture")
        assert ogs_sent(rig) == [] and not rig.window.opengolfsim.wanted
        assert any(OUTPUT_OFF_TEXT in t for t in rig.window.messages.entries())
        rig.emit(out.ModeChanged(1, "opengolfsim"))
        assert ogs_sent(rig) == []  # a change of the mode does not start the output
        end(rig)
        # The next new session in OpenGolfSim mode has the output on again.
        rig.start("three", mode="opengolfsim")
        assert ogs_sent(rig) == [True]
        rig.window.opengolfsim.turn_off()  # Disconnect ends the effect of the option
        end(rig)
        rig.start("four", mode="opengolfsim")
        assert ogs_sent(rig) == []
        control = rig.window.opengolfsim
        assert control.turn_on(control.settings)  # Connect: the option has its effect again
        end(rig)
        rig.start("five", mode="capture")
        end(rig)
        rig.start("six", mode="opengolfsim")
        assert ogs_sent(rig) == [True]


def test_capture_mode_clears_connect_and_the_tab_tells_it(rig: UiRig) -> None:
    rig.window.open_opengolfsim()
    tab = rig.window.settings_page.opengolfsim
    assert tab is not None
    assert tab.mode_note.isVisibleTo(tab)
    tab.connect_button.click()
    assert ogs_sent(rig) == [] and not tab.connect_button.isChecked()
    assert tab.notice.text() == OUTPUT_OFF_TEXT
    rig.emit(out.ModeChanged(1, "opengolfsim"))
    assert not tab.mode_note.isVisibleTo(tab) and ogs_sent(rig) == []  # no automatic start
    tab.connect_button.click()
    assert ogs_sent(rig) == [True] and tab.connect_button.isChecked()
    rig.emit(out.ModeChanged(2, "capture"))
    assert not rig.window.opengolfsim.wanted and not tab.connect_button.isChecked()
    rig.emit(out.ModeChanged(3, "opengolfsim"))
    assert ogs_sent(rig) == [True]  # the user pushes Connect again


def ogs_status(*sends: RecordSend, on: bool = True, **fields: Any) -> out.OpenGolfSimStatus:
    link = LinkState.CONNECTED if on else LinkState.OFF
    state = "connected" if on else "disabled"
    return out.OpenGolfSimStatus(
        1, on, on, "127.0.0.1", 4000, state, "", link=link, sends=sends, **fields
    )


def connected(rig: UiRig) -> OpenGolfSimControl:
    """OpenGolfSim mode, and Connect. The port is not 3111, and nothing connects."""
    rig.emit(out.ModeChanged(1, "opengolfsim"))
    control = rig.window.opengolfsim
    assert control.turn_on(OgsSettings(port=4000))
    rig.clear_sent()
    return control


def test_the_badge_and_send_again_tell_the_mode_and_the_send_states_stay(rig: UiRig) -> None:
    window, badge = rig.window, rig.window.top_bar.opengolfsim_label
    again = window.ogs_again_action
    assert badge.text() == "OGS OFF" and OUTPUT_OFF_TEXT in badge.toolTip()
    assert not again.isEnabled() and again.toolTip() == OUTPUT_OFF_TEXT
    connected(rig)
    shot(rig, 1)
    sent = RecordSend(1, RecordSendState.SENT, kind=SendKind.SENT, again=SendAgain.CONFIRM)
    rig.emit(ogs_status(sent, last_record=1))
    assert badge.text() == "OGS OK" and again.isEnabled()
    send_label = window.shot_header.send_label
    assert send_label.text().startswith("OpenGolfSim: sent")
    rig.emit(out.ModeChanged(2, "capture"), ogs_status(sent, on=False, last_record=1))
    assert badge.text() == "OGS OFF" and OUTPUT_OFF_TEXT in badge.toolTip()
    assert not again.isEnabled() and again.toolTip() == OUTPUT_OFF_TEXT
    assert send_label.text().startswith("OpenGolfSim: sent")  # as after Disconnect
    rig.emit(out.ModeChanged(3, "opengolfsim"))
    assert OPENGOLFSIM_OFF_TIP in badge.toolTip() and again.toolTip() == again_module.OFF_TEXT


def test_a_yes_to_send_again_after_a_change_to_capture_mode_sends_nothing(rig: UiRig) -> None:
    control = connected(rig)
    shot(rig, 1)
    sent = RecordSend(1, RecordSendState.SENT, kind=SendKind.SENT, again=SendAgain.CONFIRM)
    rig.emit(ogs_status(sent, last_record=1))
    rig.clear_sent()

    def ask(_parent: QWidget | None, _text: str) -> bool:
        rig.emit(out.ModeChanged(2, "capture"))  # while the question is open
        return True

    control.again.ask = ask
    assert not control.again.trigger()
    assert rig.fake_app.commands == []


@pytest.mark.parametrize("when", ["during the question", "after the answer"])
def test_capture_mode_ends_the_permission_of_a_played_session(rig: UiRig, when: str) -> None:
    during = when == "during the question"
    asked: list[str] = []

    def ask(text: str) -> bool:
        asked.append(text)
        if during and len(asked) == 1:
            rig.emit(out.ModeChanged(2, "capture"))
        return True

    question = ask_before_played_shots(rig.window, ask)
    assert question is not None
    # The state of a played session in capture mode: no question, no command.
    rig.emit(ogs_status(on=False, played_held=False))
    assert asked == [] and ogs_sent(rig) == []
    control = connected(rig)
    rig.emit(ogs_status(played_held=True))
    assert len(asked) == 1 and ogs_sent(rig) == ([] if during else [True])
    if not during:
        assert control.send_played
        rig.emit(out.ModeChanged(2, "capture"))
    assert not control.send_played and not control.wanted
    rig.clear_sent()
    control.set_options(OgsSettings(allow_estimated=False))
    rig.emit(ogs_status(played_held=True))  # an old status
    assert ogs_sent(rig) == [] and len(asked) == 1
    # The next Connect in OpenGolfSim mode starts without the permission and asks again.
    connected(rig)
    assert not control.config().send_played
    rig.emit(ogs_status(played_held=True))
    assert len(asked) == 2


# ---------------------------------------------------------------- the size of the window


def test_the_window_fits_a_1366_x_768_screen_with_the_panel(tmp_path: Path) -> None:
    panel_in_a_full_window(tmp_path)


def panel_in_a_full_window(tmp_path: Path) -> None:
    with UiRig(tmp_path) as rig:
        fill_with_long_texts(rig)
        rig.emit(out.ReferenceCount(1, 1000, 1000))
        panel = panel_of(rig)
        rig.emit(out.ReferenceSettingsChanged(1, ReferenceSettings(fields=ref.FIELD_KEYS)))
        rig.window.open_reference_panel(asks=True)  # its title is the longest one
        panel.set_status("a long text of the panel " * 10, "warning")
        process_events()
        assert panel.active and len(panel.fields.edits) == len(ref.FIELD_KEYS)
        assert_fits_the_screen(rig.window)
        # The height of the panel comes from the list of the messages, not from the radar plot.
        assert rig.window.radar_plot.height() >= 92
        line = rig.window.messages.line
        assert line.isVisible() and line.height() >= line.minimumSizeHint().height()
        assert_inside(rig.window, line)
        # With the warning of the live calibration too (issue #411). In the app the two do not
        # show together (the output is off in capture mode), but not in the time of a change of
        # the mode.
        status = out.OpenGolfSimStatus(1, True, True, "127.0.0.1", 1, "connected", "")
        rig.emit(status, out.LiveCalibrationStatus(1, "nominal", "", "a reason " * 30, None))
        assert rig.window.calibration_warning_bar.isVisible()
        assert_fits_the_screen(rig.window)
        assert_inside(rig.window, rig.window.calibration_warning_bar)
        rig.emit(out.LiveCalibrationStatus(1, "full", "", "", None))
        assert rig.window.radar_plot.minimumHeight() == 92
        for widget in (panel, *panel.fields.edits.values(), panel.no_reading_button):
            assert_inside(rig.window, widget)
        rig.window.hide_reference_panel()
        assert rig.window.radar_plot.minimumHeight() == 92
        process_events()
        rig.window.resize(1366, 698)
        process_events()
        log = rig.window.messages.log
        assert log.isVisible() and log.height() >= 36
        # Key D at the size of a small screen does not make the window higher.
        rig.window.open_reference_panel()
        process_events()
        assert (rig.window.width(), rig.window.height()) == (1366, 698)
        rig.window.resize(1366, 1000)  # there is space: the list shows with the panel too
        process_events()
        assert log.isVisible() and log.height() >= 36
        assert rig.window.messages.height() <= 140 - panel.height()


def assert_inside(window: QWidget, widget: QWidget) -> None:
    corner = widget.mapTo(window, QPoint(widget.width() - 1, widget.height() - 1))
    assert widget.isVisible() and window.rect().contains(corner)
    assert widget.height() >= widget.minimumSizeHint().height()


#: The child process of the test below. "style": the dark style of the app (``run_app``), which
#: has larger rows than the style of the tests. "no fonts": each character is a box of 1 em, as
#: on the Windows runner of CI (tests/fit_without_fonts.py gives the reason).
FIT_CHILD = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from flopshot.ui.style import apply_dark_style
from test_ui_reference import dialogs_at_their_opening_size, panel_in_a_full_window
from ui_rig import font_boxes, qapp
if "style" in sys.argv[3]:
    apply_dark_style(qapp())
if "no fonts" in sys.argv[3]:
    assert font_boxes()[0]
panel_in_a_full_window(Path(sys.argv[2]))
dialogs_at_their_opening_size()
print("FITS")
"""


@pytest.mark.parametrize("case", ["style", "no fonts", "style, no fonts"])
def test_the_window_with_the_panel_fits_in_a_child_process(tmp_path: Path, case: str) -> None:
    (tmp_path / "fonts").mkdir()
    (tmp_path / "rig").mkdir()
    conf = tmp_path / "fonts.conf"
    text = NO_FONTS_CONF.format(fonts=tmp_path / "fonts", cache=tmp_path / "cache")
    conf.write_text(text, encoding="utf-8", newline="\n")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    if "no fonts" in case:
        env["FONTCONFIG_FILE"] = str(conf)
    tests = str(Path(__file__).resolve().parent)
    result = subprocess.run(
        [sys.executable, "-c", FIT_CHILD, tests, str(tmp_path / "rig"), case],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0 and "FITS" in result.stdout, result.stdout + result.stderr
