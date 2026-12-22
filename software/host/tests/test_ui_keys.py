"""The keys of the main window (design 11) and the buttons: UserActivity first, Esc stops."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QVBoxLayout
from ui_rig import UiRig, process_events

from flopshot.core import commands as cmd
from flopshot.ui import fake, preview_window, settings_window
from flopshot.ui.keys import DEFAULT_CLUBS, Action, ActionMapper, KeyAction, action_for_key
from flopshot.ui.main_window import BUTTONS

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key
NO = Qt.KeyboardModifier.NoModifier
CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


# ---------------------------------------------------------------- key table (no window)


@pytest.mark.parametrize(
    ("key", "mods", "action", "slot"),
    [
        (K.Key_R, NO, Action.READY, None),
        (K.Key_Escape, NO, Action.STOP, None),
        (K.Key_Escape, CTRL, Action.STOP, None),
        (K.Key_M, NO, Action.MISSED, None),
        (K.Key_F, NO, Action.FALSE_TRIGGER, None),
        (K.Key_B, NO, Action.BAD_CAPTURE, None),
        (K.Key_Z, CTRL, Action.UNDO, None),
        (K.Key_1, NO, Action.CLUB_SLOT, 0),
        (K.Key_9, NO, Action.CLUB_SLOT, 8),
        (K.Key_0, NO, Action.CLUB_SLOT, 9),
        (K.Key_5, Qt.KeyboardModifier.KeypadModifier, Action.CLUB_SLOT, 4),
        (K.Key_C, NO, Action.CLUB_NEXT, None),
        (K.Key_C, SHIFT, Action.CLUB_PREVIOUS, None),
        (K.Key_T, NO, Action.BALL_TOGGLE, None),
        (K.Key_P, NO, Action.PLAYER_NEXT, None),
        (K.Key_L, NO, Action.APPLY, None),
        (K.Key_N, NO, Action.NOTE, None),
        (K.Key_T, CTRL, Action.MANUAL_TRIGGER, None),
    ],
)
def test_design_11_keys(
    key: K, mods: Qt.KeyboardModifier, action: Action, slot: int | None
) -> None:
    assert action_for_key(key, mods) == KeyAction(action, slot)


@pytest.mark.parametrize(
    ("key", "mods"),
    [
        (K.Key_Z, NO),
        (K.Key_R, CTRL),
        (K.Key_R, SHIFT),
        (K.Key_M, Qt.KeyboardModifier.AltModifier),
        (K.Key_Space, NO),
        (K.Key_Return, NO),
        (K.Key_Q, NO),
        (K.Key_Z, CTRL | SHIFT),
    ],
)
def test_other_keys_do_nothing(key: K, mods: Qt.KeyboardModifier) -> None:
    assert action_for_key(key, mods) is None


def test_mapper_sends_user_activity_first_and_stop_alone() -> None:
    mapper = ActionMapper(lambda: 77, DEFAULT_CLUBS, ["Jordan", "Pete"])
    mapper.current = {"club": "7i", "ball": "normal", "player": "Pete"}
    expect = {
        Action.READY: cmd.Ready(),
        Action.MISSED: cmd.MissedShot(77),
        Action.FALSE_TRIGGER: cmd.ToggleReport("false_trigger"),
        Action.BAD_CAPTURE: cmd.ToggleReport("bad_capture"),
        Action.UNDO: cmd.UndoLabel(),
        Action.APPLY: cmd.ApplyCurrent(),
        Action.MANUAL_TRIGGER: cmd.ManualTrigger(),
        Action.CLUB_NEXT: cmd.SetCurrent("club", "8i"),
        Action.CLUB_PREVIOUS: cmd.SetCurrent("club", "6i"),
        Action.BALL_TOGGLE: cmd.SetCurrent("ball", "radar"),
        Action.PLAYER_NEXT: cmd.SetCurrent("player", "Jordan"),  # wraps to the first
    }
    for action, command in expect.items():
        assert mapper.commands_for(KeyAction(action)) == [cmd.UserActivity(), command]
    assert mapper.commands_for(KeyAction(Action.STOP)) == [cmd.Stop()]
    assert mapper.commands_for(KeyAction(Action.NOTE)) == [cmd.UserActivity()]
    assert mapper.commands_for(KeyAction(Action.CLUB_SLOT, 0))[1] == cmd.SetCurrent("club", "Dr")
    assert mapper.commands_for(KeyAction(Action.CLUB_SLOT, 9))[1] == cmd.SetCurrent("club", "9i")


def test_mapper_club_edges() -> None:
    mapper = ActionMapper(lambda: 0, ["Dr", "7i"], [])
    mapper.current = {"club": "7i", "ball": None, "player": None}
    assert mapper.commands_for(KeyAction(Action.CLUB_NEXT))[1] == cmd.SetCurrent("club", "Dr")
    mapper.current["club"] = None
    assert mapper.commands_for(KeyAction(Action.CLUB_PREVIOUS))[1] == cmd.SetCurrent("club", "7i")
    # A slot past the end of the list, and a player key without players: only the activity.
    assert mapper.commands_for(KeyAction(Action.CLUB_SLOT, 5)) == [cmd.UserActivity()]
    assert mapper.commands_for(KeyAction(Action.PLAYER_NEXT)) == [cmd.UserActivity()]
    assert mapper.commands_for(KeyAction(Action.BALL_TOGGLE))[1] == cmd.SetCurrent("ball", "normal")


def test_key_t_steps_through_the_ball_types() -> None:
    """Key T: the next ball type of BALL_TYPES; after the last, the first (issue #135)."""
    mapper = ActionMapper(lambda: 0, ["7i"], [])
    seen = []
    ball: str | None = None
    for _ in range(5):
        mapper.current = {"club": None, "ball": ball, "player": None}
        command = mapper.commands_for(KeyAction(Action.BALL_TOGGLE))[1]
        assert isinstance(command, cmd.SetCurrent) and command.field == "ball"
        ball = command.value
        seen.append(ball)
    assert seen == ["normal", "radar", "marked", "radar-marked", "normal"]
    # A ball type that the app does not know (a later app): the first.
    mapper.current = {"club": None, "ball": "future-ball", "player": None}
    assert mapper.commands_for(KeyAction(Action.BALL_TOGGLE))[1] == cmd.SetCurrent("ball", "normal")


# ---------------------------------------------------------------- keys in the main window


@pytest.mark.parametrize(
    ("key", "mods", "command"),
    [
        (K.Key_R, NO, cmd.Ready()),
        (K.Key_F, NO, cmd.ToggleReport("false_trigger")),
        (K.Key_B, NO, cmd.ToggleReport("bad_capture")),
        (K.Key_Z, CTRL, cmd.UndoLabel()),
        (K.Key_1, NO, cmd.SetCurrent("club", "Dr")),
        (K.Key_0, NO, cmd.SetCurrent("club", "9i")),
        (K.Key_C, NO, cmd.SetCurrent("club", "8i")),
        (K.Key_C, SHIFT, cmd.SetCurrent("club", "6i")),
        (K.Key_T, NO, cmd.SetCurrent("ball", "radar")),
        (K.Key_P, NO, cmd.SetCurrent("player", "Pete")),
        (K.Key_L, NO, cmd.ApplyCurrent()),
        (K.Key_T, CTRL, cmd.ManualTrigger()),
    ],
)
def test_each_key_sends_user_activity_then_its_command(
    rig: UiRig, key: K, mods: Qt.KeyboardModifier, command: object
) -> None:
    app = rig.start()
    QTest.keyClick(rig.window.centralWidget(), key, mods)
    assert app.commands == [cmd.UserActivity(), command]


def test_missed_shot_key_gives_the_key_time(rig: UiRig) -> None:
    app = rig.start()
    rig.clock.value = 5_000_000_000
    QTest.keyClick(rig.window.centralWidget(), K.Key_M)
    assert app.commands == [cmd.UserActivity(), cmd.MissedShot(5_000_000_000)]


def test_esc_sends_only_stop(rig: UiRig) -> None:
    app = rig.start()
    QTest.keyClick(rig.window.centralWidget(), K.Key_Escape)
    assert app.commands == [cmd.Stop()]


def test_esc_in_a_text_field_stops_and_other_keys_type_text(rig: UiRig) -> None:
    app = rig.start()
    note = rig.window.labels_bar.note_edit
    note.setFocus()
    process_events()
    QTest.keyClicks(note, "rmfb")
    assert note.text() == "rmfb"
    assert app.commands == []
    QTest.keyClick(note, K.Key_Escape)
    assert app.commands == [cmd.Stop()]
    assert not note.hasFocus()


def test_key_n_opens_the_note_field_and_enter_sends_the_note(rig: UiRig) -> None:
    app = rig.start()
    QTest.keyClick(rig.window.centralWidget(), K.Key_N)
    note = rig.window.labels_bar.note_edit
    assert note.hasFocus()
    assert app.commands == [cmd.UserActivity()]
    app.commands.clear()
    QTest.keyClicks(note, "topped it")
    QTest.keyClick(note, K.Key_Return)
    assert app.commands == [cmd.UserActivity(), cmd.SetNote("topped it")]
    assert not note.hasFocus()


def test_a_held_key_sends_one_time(rig: UiRig) -> None:
    app = rig.start()
    target = rig.window.centralWidget()
    QApplication.sendEvent(target, QKeyEvent(QEvent.Type.KeyPress, K.Key_R, NO, "r", False))
    QApplication.sendEvent(target, QKeyEvent(QEvent.Type.KeyPress, K.Key_R, NO, "r", True))
    assert app.commands == [cmd.UserActivity(), cmd.Ready()]


def test_keys_of_another_window_do_not_operate_but_esc_stops(rig: UiRig) -> None:
    app = rig.start()
    dialog = QDialog(rig.window)
    QVBoxLayout(dialog).addWidget(QLineEdit())
    dialog.show()
    process_events()
    QTest.keyClick(dialog, K.Key_R)
    QTest.keyClick(dialog, K.Key_M)
    assert app.commands == []
    QTest.keyClick(dialog, K.Key_Escape)
    assert app.commands == [cmd.Stop()]
    assert not dialog.isVisible()  # the dialog got Esc too
    dialog.deleteLater()


@pytest.mark.parametrize(("action", "text", "tip"), BUTTONS)
def test_buttons(rig: UiRig, action: Action, text: str, tip: str) -> None:
    app = rig.start()
    rig.window.buttons[action].click()
    if action is Action.STOP:
        assert app.commands == [cmd.Stop()]
    else:
        assert len(app.commands) == 2 and app.commands[0] == cmd.UserActivity()
        names = {
            Action.READY: "Ready",
            Action.MISSED: "MissedShot",
            Action.FALSE_TRIGGER: "ToggleReport",
            Action.BAD_CAPTURE: "ToggleReport",
            Action.UNDO: "UndoLabel",
        }
        assert type(app.commands[1]).__name__ == names[action]


def test_reconnect_buttons_and_selectors_send_user_activity_first(rig: UiRig) -> None:
    app = rig.start()
    rig.window.status_row.reconnect_buttons["b"].click()
    assert app.commands == [cmd.UserActivity(), cmd.Reconnect("b")]
    app.commands.clear()
    combo = rig.window.labels_bar.combos["club"]
    combo.setCurrentText("PW")
    combo.activated.emit(combo.currentIndex())
    assert app.commands == [cmd.UserActivity(), cmd.SetCurrent("club", "PW")]
    app.commands.clear()
    rig.window.labels_bar.apply_button.click()
    assert app.commands == [cmd.UserActivity(), cmd.ApplyCurrent()]


def test_keys_without_a_session_send_nothing(rig: UiRig) -> None:
    QTest.keyClick(rig.window.centralWidget(), K.Key_R)
    QTest.keyClick(rig.window.centralWidget(), K.Key_Escape)
    assert rig.factory.apps == []
    assert "No session" in rig.window.messages.line.text()


def test_keys_follow_the_current_values_of_the_core(rig: UiRig) -> None:
    app = rig.start(clubs=["Dr", "7i", "PW"])
    rig.emit(fake_current("PW", "radar", "Pete"))
    QTest.keyClick(rig.window.centralWidget(), K.Key_C)
    QTest.keyClick(rig.window.centralWidget(), K.Key_T)
    QTest.keyClick(rig.window.centralWidget(), K.Key_P)
    assert app.commands[1::2] == [
        cmd.SetCurrent("club", "Dr"),
        cmd.SetCurrent("ball", "marked"),  # key T: the next ball type after "radar"
        cmd.SetCurrent("player", "Jordan"),
    ]
    assert rig.window.labels_bar.current("club") == "PW"


def fake_current(club: str, ball: str, player: str) -> object:
    from flopshot.core.outputs import CurrentValues

    return CurrentValues(1, club, ball, player)


def test_the_core_has_all_contract_names() -> None:
    """The UI uses the real commands and outputs of the contract (no stand-ins)."""
    from flopshot.core import commands, outputs

    for name in (
        "Ready",
        "UserActivity",
        "Stop",
        "SetArmTime",
        "BenchArm",
        "AcknowledgeFault",
        "SetPreview",
        "ReadSettings",
        "ChangeSetting",
        "SetCameraControls",
        "Reconnect",
    ):
        assert hasattr(commands, name), name
    for name in ("FaultRaised", "FaultCleared", "ControllerSettings", "SessionCountsEvent"):
        assert hasattr(outputs, name), name
    fields = outputs.ArmState.__dataclass_fields__
    for name in ("state", "arm_end_ns", "auto_end_ns", "can_arm", "reason", "arm_time_s"):
        assert name in fields, name
    assert not hasattr(fake, "install_stand_ins")


def test_esc_in_the_settings_window_sends_one_stop_and_keeps_it_open(rig: UiRig) -> None:
    app = rig.start()
    rig.window.settings_action.trigger()
    process_events()
    window = settings_window.find_settings(rig.window)
    assert window is not None and window.isVisible()
    app.commands.clear()
    QTest.keyClick(window, K.Key_Escape)
    process_events()
    assert app.commands == [cmd.Stop()]  # the main window sends no second Stop
    assert window.isVisible()
    window.close()


def test_esc_in_the_preview_stops_and_closes_it(rig: UiRig) -> None:
    app = rig.start()
    rig.window.preview_action.trigger()
    process_events()
    window = preview_window.find_preview(rig.window)
    assert window is not None and window.isVisible()
    assert app.commands == [cmd.SetPreview(open=True)]
    QTest.keyClick(window, K.Key_Escape)
    process_events()
    assert app.commands == [cmd.SetPreview(open=True), cmd.Stop(), cmd.SetPreview(open=False)]
    assert preview_window.find_preview(rig.window) is None  # closed (and deleted)


def test_the_stop_path_never_raises(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    rig.start()

    def broken(command: object) -> bool:
        raise ValueError("broken core")

    monkeypatch.setattr(rig.proxy, "command", broken)
    QTest.keyClick(rig.window.centralWidget(), K.Key_Escape)
    rig.window.buttons[Action.STOP].click()
    process_events()
    assert "Stop was not sent: broken core" in rig.window.messages.line.text()


# ---------------------------------------------------------------- review fixes


@pytest.mark.filterwarnings("ignore:.*setActiveWindow.*:DeprecationWarning")
def test_r_operates_while_a_hidden_dialog_field_has_the_focus(rig: UiRig) -> None:
    """Review ui-runtime 1 / main-verify 4 (inverted): after the start-session dialog closed,
    the platform could report the hidden dialog as active, with the focus in its text field.
    The main window then dropped R. Only a text field of the main window takes the keys."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialogButtonBox

    from flopshot.ui.preferences import Preferences
    from flopshot.ui.session_dialog import SessionDialog

    app = rig.start()
    dialog = SessionDialog(Preferences(), None, rig.window)

    def ok() -> None:
        dialog.name_edit.setFocus()
        box = dialog.findChild(QDialogButtonBox)
        assert box is not None
        box.button(QDialogButtonBox.StandardButton.Ok).click()

    QTimer.singleShot(50, ok)
    dialog.exec()
    if hasattr(QApplication, "setActiveWindow"):
        QApplication.setActiveWindow(dialog)  # the late activation of the dialog
    app.commands.clear()
    QTest.keyClick(rig.window.centralWidget(), K.Key_R)
    assert app.commands == [cmd.UserActivity(), cmd.Ready()]
    app.commands.clear()
    QTest.keyClick(rig.window.centralWidget(), K.Key_Escape)
    assert app.commands == [cmd.Stop()]
    dialog.deleteLater()


def test_the_start_dialog_is_deleted_after_its_close(rig: UiRig) -> None:
    """No hidden start-session dialog stays (with a text field that has the focus)."""
    import shiboken6
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialogButtonBox

    from flopshot.ui.session_dialog import SessionDialog

    seen: list[SessionDialog] = []

    def ok() -> None:
        (dialog,) = [d for d in rig.window.findChildren(SessionDialog) if d.isVisible()]
        seen.append(dialog)
        dialog.name_edit.setText("s")
        box = dialog.findChild(QDialogButtonBox)
        assert box is not None
        box.button(QDialogButtonBox.StandardButton.Ok).click()

    QTimer.singleShot(50, ok)
    rig.window.start_session_dialog()
    rig.proxy.wait_worker(5)
    rig.drain()
    process_events()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert seen and not shiboken6.isValid(seen[0])
    assert rig.window.findChildren(SessionDialog) == []
    assert rig.proxy.running
