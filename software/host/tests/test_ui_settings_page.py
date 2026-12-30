"""The page Settings in the main window (issue #599): the changes that are not applied, the question
when the user leaves the page, the keys, the user activity and the sizes. A fake core records the
commands. ``test_ui_settings_core.py`` has the texts "when does it take effect" with the real
core."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QLabel,
    QPushButton,
    QWidget,
)
from test_ui_main_window import NO_FONTS_CONF
from test_ui_opengolfsim import status
from ui_rig import UiRig, forbid_confirmation_windows, process_events

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.sim.settings import default_settings, ranges
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.ui import bench_arm, fake
from flopshot.ui import settings_catalog as cat
from flopshot.ui.fit import ElidedButton, ElidedLabel
from flopshot.ui.keys import Action, KeyAction, action_for_key
from flopshot.ui.page_frame import PLAY_ONLY_TEXT, Page
from flopshot.ui.settings_catalog import SectionKey
from flopshot.ui.settings_page import SettingsPage

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

S = 1_000_000_000
KEY = Qt.Key
CTRL = Qt.KeyboardModifier.ControlModifier
CAMERA = {
    "exposure": -6.0,
    "gain": 10.0,
    "brightness": 0.0,
    "exposure_unit": "log2 s",
    "ranges": {"exposure": [-13, -1], "gain": [0, 100]},
}
ZONES = TeeWatchConfig(zones={"a": TeeZone(640.0, 400.0, 80.0)})


@pytest.fixture(autouse=True)
def no_confirmation_window(monkeypatch: pytest.MonkeyPatch) -> None:
    forbid_confirmation_windows(monkeypatch)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r
        r.window.settings_page.discard()  # else the close of the window asks


def controller(text: str = "", **values: Any) -> out.ControllerSettings:
    return out.ControllerSettings(1, default_settings() | values, ranges(), text)


def opened(rig: UiRig, section: SectionKey = SectionKey.TRIGGER) -> SettingsPage:
    """A session with a ready controller, and the page Settings with this section."""
    if not rig.proxy.running:
        rig.start(mode="opengolfsim")
    rig.proxy.camera_settings = lambda _camera: dict(CAMERA)  # type: ignore[method-assign]
    now = rig.proxy.now_ns()
    rig.emit(
        out.LinkStatus(1, True, True, "Ready", {"fw": "0.7.0", "proto": 4}, "COM3"),
        out.ArmState(now, False, "Not armed.", "idle", can_arm=True, arm_time_s=300),
        *(out.CameraStatus(1, c, True, "stream", "") for c in ("a", "b")),
        controller(),
    )
    rig.window.open_settings(section)
    process_events()
    rig.clear_sent()
    return rig.window.settings_page


def armed(rig: UiRig) -> None:
    now = rig.proxy.now_ns()
    rig.emit(
        out.ArmState(
            now, True, "armed", "armed", can_arm=True, arm_end_ns=now + 100 * S, arm_time_s=300
        )
    )


def change(page: SettingsPage, name: str = "radar_threshold", value: float = 8.0) -> Any:
    widget: Any = page.controller.editors[name].widget
    widget.setValue(value)
    process_events()
    return widget


def click(button: QPushButton) -> None:
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    process_events()


# ---------------------------------------------------------------- the texts of the settings


def test_each_setting_of_the_firmware_has_its_words_and_its_place(rig: UiRig) -> None:
    page = opened(rig)
    assert set(cat.CONTROLLER_TEXTS) == set(default_settings())
    for name, words in cat.CONTROLLER_TEXTS.items():
        row = page.controller.rows[name]
        assert words.title != name and words.help, name
        info = row.info_label.text()
        assert row.name_label.text() == words.title
        assert name in info  # the documents and the logs use this name
        view = page.views[words.section]
        assert view.isAncestorOf(row) and view.more.isAncestorOf(row) is words.more, name
        if words.applies is not cat.Applies.BY_APP:
            assert "efault" in info, name
    titles = [(w.section, w.title) for w in cat.CONTROLLER_TEXTS.values()]
    assert len(set(titles)) == len(titles)


def test_more_settings_are_closed_until_the_user_opens_them(rig: UiRig) -> None:
    page = opened(rig)
    row = page.controller.rows["radar_blocks"]
    more = page.views[SectionKey.TRIGGER].more
    assert not row.isVisible() and more.button.isVisible()
    click(more.button)
    assert row.isVisible() and rig.sent() == []


def test_the_page_makes_no_window_for_a_moment(rig: UiRig) -> None:
    """A widget that shows before it has a parent is a window: it takes the focus of the keyboard
    from the main window, and then R and Esc do not operate there."""

    class Watch(QObject):
        seen: list[str] = []  # noqa: RUF012 (one test)

        def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt name)
            if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
                self.seen.append(repr(obj))
            return False

    watch = Watch()
    QApplication.instance().installEventFilter(watch)  # type: ignore[union-attr]
    try:
        page = SettingsPage(
            rig.proxy,
            rig.store,
            opengolfsim=rig.window.opengolfsim,
            firmware=rig.window.firmware,
            parent=rig.window,
        )
        page.on_controller_settings(controller())
        for camera in ("a", "b"):
            page.cameras.boxes[camera].refresh()
        opened(rig)
    finally:
        QApplication.instance().removeEventFilter(watch)  # type: ignore[union-attr]
    assert watch.seen == []
    page.deleteLater()


def test_the_page_reads_the_settings_one_time_for_each_connection(rig: UiRig) -> None:
    """The core gives the settings only to a request. No user activity goes with it."""
    rig.start()
    link = out.LinkStatus(1, True, True, "Ready", {"fw": "0.7.0", "proto": 4}, "COM3")
    rig.emit(link)
    assert rig.sent() == []  # the page does not show
    rig.window.open_settings()
    assert rig.sent() == ["ReadSettings"]
    rig.emit(controller(), link)
    rig.window.show_page(Page.PLAY)
    rig.window.open_settings(SectionKey.FLASHES)
    assert rig.sent() == ["ReadSettings"]
    rig.emit(out.LinkStatus(2, False, False, "port lost"))
    rig.emit(link)  # connected again: the controller can have other values
    assert rig.sent() == ["ReadSettings"] * 2


# ---------------------------------------------------------------- the table old control -> new


Do = Callable[[SettingsPage], None]


def spin(find: Callable[[SettingsPage], Any], value: float) -> Do:
    return lambda page: find(page).setValue(value)


#: Each kind of setting of the old settings window: a change on the page, and the command that Apply
#: sends. The old window gave the same commands for the same changes (compared in issue #599).
KINDS: dict[str, tuple[Do, Any]] = {
    "controller number": (
        spin(lambda p: p.controller.editors["radar_threshold"].widget, 7.5),
        cmd.ChangeSetting("radar_threshold", 7.5),
    ),
    "controller whole number": (
        spin(lambda p: p.controller.editors["flash_count"].widget, 5),
        cmd.ChangeSetting("flash_count", 5),
    ),
    "controller choice": (
        lambda p: p.controller.editors["camera_sync"].widget.setCurrentIndex(1),  # type: ignore[attr-defined]
        cmd.ChangeSetting("camera_sync", "delay"),
    ),
    "controller on and off": (
        lambda p: p.controller.editors["mic_enable"].widget.setCurrentIndex(0),  # type: ignore[attr-defined]
        cmd.ChangeSetting("mic_enable", 0),
    ),
    "camera a": (
        spin(lambda p: p.cameras.boxes["a"].editors["gain"], 30.0),
        cmd.SetCameraControls(camera="a", controls={"gain": 30.0}),
    ),
    "camera b": (
        spin(lambda p: p.cameras.boxes["b"].editors["exposure"], -5.0),
        cmd.SetCameraControls(camera="b", controls={"exposure": -5.0}),
    ),
    "arm time": (spin(lambda p: p.arm_time.arm_time, 200), cmd.SetArmTime(200)),
}


@pytest.mark.parametrize("kind", KINDS)
def test_apply_sends_the_command_of_the_setting_after_one_user_activity(
    rig: UiRig, kind: str
) -> None:
    do, command = KINDS[kind]
    page = opened(rig)
    do(page)
    process_events()
    assert rig.fake_app.commands == []  # an edit is only a change on the page
    assert len(page.changes()) == 1 and page.bar.apply_button.isEnabled()
    click(page.bar.apply_button)
    assert rig.fake_app.commands == [cmd.UserActivity(), command]


def test_apply_of_the_tee_watcher_the_output_and_the_reference(rig: UiRig) -> None:
    page = opened(rig)
    rig.proxy.command(cmd.SetTeeWatch(False, ZONES))
    rig.clear_sent()
    page.tee_box.enabled.setChecked(True)
    click(page.bar.apply_button)
    assert rig.fake_app.commands == [cmd.UserActivity(), cmd.SetTeeWatch(True, ZONES)]
    rig.clear_sent()
    page.reference.form.auto_open_box.setChecked(True)
    click(page.bar.apply_button)
    assert rig.sent() == ["UserActivity", "SetReferenceSettings"]
    # The output: a switch goes to the core only while the output is on.
    assert page.opengolfsim is not None
    page.opengolfsim.port.setText("3999")
    rig.clear_sent()
    click(page.opengolfsim.connect_button)
    assert rig.sent() == ["UserActivity", "SetOpenGolfSim"]
    rig.clear_sent()
    page.opengolfsim.estimated.setChecked(False)
    assert rig.sent() == []
    click(page.bar.apply_button)
    assert rig.sent() == ["UserActivity", "SetOpenGolfSim"]
    config = rig.fake_app.commands[-1].config
    assert config.allow_estimated is False and config.port == 3999


def test_one_apply_for_the_changes_of_all_the_sections(rig: UiRig) -> None:
    page = opened(rig)
    for do, _command in KINDS.values():
        do(page)
    assert page.bar.count_label.text() == "7 changes are not applied"
    texts = {key: page.list_buttons[key].text() for key in SectionKey}
    assert texts[SectionKey.CAMERAS] == "Cameras (2)"
    assert texts[SectionKey.TRIGGER] == "Trigger (2)" and texts[SectionKey.FLASHES] == "Flashes (2)"
    assert texts[SectionKey.TEE] == "Tee watcher"
    for key in SectionKey:  # another section: no question, and no change is lost
        click(page.list_buttons[key])
        assert page.section is key and not page.asking
    assert rig.sent() == [] and len(page.changes()) == 7
    click(page.bar.apply_button)
    sent = rig.fake_app.commands
    assert sent[0] == cmd.UserActivity() and rig.sent().count("UserActivity") == 1
    assert sorted(map(repr, sent[1:])) == sorted(repr(command) for _do, command in KINDS.values())
    # The controller comes first, in its order: the core compares an exposure with the flashes.
    names = [c.name for c in sent if isinstance(c, cmd.ChangeSetting)]
    assert names == [n for n in default_settings() if n in names]
    assert rig.sent()[5:] == ["SetCameraControls", "SetCameraControls", "SetArmTime"]
    assert page.changes() == []


def test_discard_shows_the_values_in_use_and_sends_nothing(rig: UiRig) -> None:
    page = opened(rig)
    for do, _command in KINDS.values():
        do(page)
    page.tee_box.still.setValue(2.0)
    page.reference.form.auto_open_box.setChecked(True)
    assert page.opengolfsim is not None
    page.opengolfsim.estimated.setChecked(False)
    page.cameras.boxes["b"].rotation.setCurrentIndex(1)
    assert len(page.changes()) == 11
    click(page.bar.discard_button)
    assert page.changes() == [] and rig.sent() == []
    assert page.controller.editors["flash_count"].value() == 8
    assert page.cameras.boxes["a"].editors["gain"].value() == 10.0
    assert page.arm_time.arm_time.value() == 300 and page.tee_box.still.value() == 1.0
    assert page.opengolfsim.estimated.isChecked()
    assert not page.bar.discard_button.isEnabled() and not page.bar.apply_button.isEnabled()


def test_a_change_that_is_not_possible_now_stays_and_the_others_go(rig: UiRig) -> None:
    page = opened(rig, SectionKey.FLASHES)
    armed(rig)
    change(page, "club_delay_us", 20000)
    change(page, "flash_count", 5)
    blocked = page.controller.rows["club_delay_us"].note_label.text()
    assert cat.ARMED_TEXT in blocked and "1 not possible now" in page.bar.detail.text()
    click(page.bar.apply_button)
    assert rig.fake_app.commands == [cmd.UserActivity(), cmd.ChangeSetting("flash_count", 5)]
    rig.emit(controller("flash_count 5 applies from the next shot", flash_count=5))
    assert [c.title for c in page.changes()] == [cat.controller_text("club_delay_us").title]
    assert not page.bar.apply_button.isEnabled()  # only a change that is not possible now
    now = rig.proxy.now_ns()
    rig.emit(out.ArmState(now, False, "Not armed.", "idle", can_arm=True, arm_time_s=300))
    assert page.bar.apply_button.isEnabled()  # the strobe is off: possible


def test_a_refused_camera_control_shows_the_reason_at_the_camera(rig: UiRig) -> None:
    page = opened(rig, SectionKey.CAMERAS)
    box = page.cameras.boxes["a"]
    box.editors["exposure"].setValue(-5.0)
    click(page.bar.apply_button)
    assert page.changes() == []
    reason = "Exposure too short. Nothing was set."
    rig.emit(out.Message(2, "error", "camera_a", reason), out.CameraStatus(2, "a", True, "s", ""))
    assert reason in box.rows["exposure"].problem_label.text()
    assert box.editors["exposure"].value() == -5.0 and len(page.changes()) == 1


def test_no_link_and_a_firmware_update_block_the_controller_settings(rig: UiRig) -> None:
    page = opened(rig)
    change(page)
    rig.emit(out.LinkStatus(2, False, False, "port lost"))
    note = page.controller.rows["radar_threshold"].note_label
    assert cat.NO_LINK_TEXT in note.text() and not page.bar.apply_button.isEnabled()
    page.apply()
    assert rig.sent() == [] and len(page.changes()) == 1


# ---------------------------------------------------------------- the question


def ask_by(rig: UiRig, way: str) -> None:
    window = rig.window
    if way == "tab":
        click(window.tab_bar.tabs[Page.PLAY])
    elif way == "mark":
        click(window.tab_bar.mark_button)
    elif way == "Ctrl+1":
        QTest.keyClick(window.centralWidget(), KEY.Key_1, CTRL)
    elif way == "Ctrl+2":
        QTest.keyClick(window.centralWidget(), KEY.Key_2, CTRL)
    elif way == "hit state":
        window.on_banner_action("calibration")
    elif way == "note":
        window.note_action.trigger()
    elif way == "end":
        window.end_session_from_menu()
    elif way == "close":
        window.close()
    process_events()


WAYS = ("tab", "mark", "Ctrl+1", "Ctrl+2", "hit state", "note", "end", "close")


def left(rig: UiRig, way: str) -> bool:
    """The thing that the user wanted occurred."""
    if way == "end":
        return rig.proxy.state != "running"
    if way == "close":
        return rig.proxy.state != "running" or not rig.window.isVisible()
    return rig.window.page is (Page.PLAY if way in ("tab", "Ctrl+1", "note") else Page.SETUP)


@pytest.mark.parametrize("answer", ["Apply", "Discard", "Stay"])
@pytest.mark.parametrize("way", WAYS)
def test_the_question_at_each_way_to_leave(rig: UiRig, way: str, answer: str) -> None:
    page = opened(rig)
    rig.emit(fake.completed(fake.make_shot_record(1)))
    questions: list[str] = []
    rig.window.confirm = lambda text: questions.append(text) or True  # type: ignore[method-assign]
    rig.clear_sent()
    change(page)
    ask_by(rig, way)
    assert page.asking and page.question.isVisible() and rig.window.page is Page.SETTINGS
    assert not left(rig, way) and rig.sent() == [] and questions == []
    assert "1 change is not applied" in page.question.label.text()
    q = page.question
    click({"Apply": q.apply_button, "Discard": q.discard_button, "Stay": q.stay_button}[answer])
    assert not page.asking and not page.question.isVisible()
    changes = [c for c in rig.fake_app.commands if isinstance(c, cmd.ChangeSetting)]
    assert changes == ([cmd.ChangeSetting("radar_threshold", 8.0)] if answer == "Apply" else [])
    assert left(rig, way) is (answer != "Stay")
    if answer == "Stay":
        assert len(page.changes()) == 1 and rig.sent() == []
    if way == "note" and answer != "Stay":
        assert rig.window.focusWidget() is rig.window.labels_bar.note_edit
    rig.proxy.wait_worker(5.0)
    rig.drain()


@pytest.mark.parametrize("way", WAYS)
def test_no_question_without_a_change(rig: UiRig, way: str) -> None:
    page = opened(rig)
    rig.emit(fake.completed(fake.make_shot_record(1)))
    ask_by(rig, way)
    assert left(rig, way) and not page.asking
    rig.proxy.wait_worker(5.0)
    rig.drain()


def test_the_question_stays_while_a_change_is_not_possible(rig: UiRig) -> None:
    page = opened(rig, SectionKey.FLASHES)
    armed(rig)
    change(page, "club_delay_us", 20000)
    ask_by(rig, "tab")
    assert not page.question.apply_button.isEnabled()
    assert "Not possible now: 1" in page.question.label.text()
    change(page, "flash_count", 5)
    click(page.question.apply_button)
    assert rig.sent() == ["UserActivity", "ChangeSetting"]
    assert page.asking and rig.window.page is Page.SETTINGS  # the other change is not lost
    click(page.question.discard_button)
    assert rig.window.page is Page.PLAY


def test_ctrl_c_in_the_console_does_not_ask(rig: UiRig) -> None:
    page = opened(rig)
    change(page)
    rig.window.end_and_close("Ctrl+C in the console")
    assert not page.asking and rig.proxy.state == "ending"
    rig.proxy.wait_worker(5.0)
    rig.drain()
    process_events()
    assert not rig.window.isVisible()


# ---------------------------------------------------------------- the keys


@pytest.mark.parametrize("question", [False, True])
def test_r_esc_and_the_buttons_operate_on_the_page_and_in_the_question(
    rig: UiRig, question: bool
) -> None:
    page = opened(rig)
    change(page)
    if question:
        ask_by(rig, "tab")
    window = rig.window
    QTest.keyClick(window.centralWidget(), KEY.Key_R)
    click(window.buttons[Action.READY])
    assert rig.sent() == ["UserActivity", "Ready"] * 2
    assert page.asking is question and len(page.changes()) == 1
    rig.clear_sent()
    click(window.buttons[Action.STOP])
    assert rig.sent() == ["Stop"] and page.asking is question
    rig.clear_sent()
    QTest.keyClick(window.centralWidget(), KEY.Key_Escape)
    process_events()
    # Esc is Stop, one time. It answers "Stay": the page and the changes stay.
    assert rig.sent() == ["Stop"] and not page.asking
    assert window.page is Page.SETTINGS and len(page.changes()) == 1


@pytest.mark.parametrize("question", [False, True])
def test_esc_in_a_field_is_stop_and_keeps_the_typed_value(rig: UiRig, question: bool) -> None:
    page = opened(rig)
    widget = change(page)
    if question:
        ask_by(rig, "tab")
    rig.window.activateWindow()
    assert QTest.qWaitForWindowActive(rig.window)
    widget.setFocus()
    widget.selectAll()
    QTest.keyClicks(widget, "9.5")
    QTest.keyClick(widget, KEY.Key_Escape)
    process_events()
    assert rig.sent() == ["Stop"] and not page.asking
    assert rig.window.focusWidget() is rig.window.centralWidget()
    assert widget.value() == 9.5 and len(page.changes()) == 1
    QTest.keyClick(rig.window.centralWidget(), KEY.Key_R)  # the focus is not in the field
    assert rig.sent() == ["Stop", "UserActivity", "Ready"]


def test_a_popup_of_a_choice_does_not_block_stop(rig: UiRig) -> None:
    page = opened(rig, SectionKey.FLASHES)
    combo: Any = page.controller.editors["camera_sync"].widget
    page.views[SectionKey.FLASHES].more.set_open(True)
    combo.setFocus()
    combo.showPopup()
    process_events()
    QTest.keyClick(combo.view(), KEY.Key_Escape)
    process_events()
    assert rig.sent() == ["Stop"]
    combo.hidePopup()


def test_no_key_acts_while_the_user_types(rig: UiRig) -> None:
    page = opened(rig, SectionKey.REFERENCE)
    field = page.reference.form.fields_edit
    field.setFocus()
    text = "rmfbclptnd0123456789"
    QTest.keyClicks(field, text)
    assert field.text() == text and rig.sent() == []
    for key in (KEY.Key_1, KEY.Key_2, KEY.Key_3):
        QTest.keyClick(field, key, CTRL)
    assert rig.window.page is Page.SETTINGS and rig.sent() == []
    number: Any = page.controller.editors["radar_threshold"].widget
    page.show_section(SectionKey.TRIGGER)
    number.setFocus()
    number.selectAll()
    QTest.keyClicks(number, "R7m")
    assert number.text() == "7" and rig.sent() == []


def test_the_keys_of_the_page_play_do_nothing_and_m_operates(rig: UiRig) -> None:
    opened(rig)
    for key in (KEY.Key_F, KEY.Key_B, KEY.Key_C, KEY.Key_T, KEY.Key_P, KEY.Key_N, KEY.Key_D):
        rig.window.messages.line.setText("")
        QTest.keyClick(rig.window.centralWidget(), key)
        assert rig.sent() == [] and rig.window.messages.line.text() == PLAY_ONLY_TEXT
    QTest.keyClick(rig.window.centralWidget(), KEY.Key_M)
    assert rig.sent() == ["UserActivity", "MissedShot"]


def test_ctrl_3_shows_the_page(rig: UiRig) -> None:
    assert action_for_key(KEY.Key_3, CTRL) == KeyAction(Action.PAGE_SETTINGS)
    rig.start()
    rig.clear_sent()
    QTest.keyClick(rig.window.centralWidget(), KEY.Key_3, CTRL)
    assert rig.window.page is Page.SETTINGS and rig.sent() == []


def test_no_key_pushes_a_button_of_the_page(rig: UiRig) -> None:
    """Also after a click on it: Space or Enter must not apply, connect, update or arm."""
    page = opened(rig)
    change(page)
    for button in page.findChildren(QPushButton):
        assert button.focusPolicy() is Qt.FocusPolicy.NoFocus, button.text()
        assert not button.isDefault() and not button.autoDefault(), button.text()
    widget = change(page)
    widget.setFocus()
    for key in (KEY.Key_Return, KEY.Key_Enter, KEY.Key_Space):
        QTest.keyClick(widget, key)
    assert rig.sent() == [] and len(page.changes()) == 1


def test_the_wheel_changes_no_value(rig: UiRig) -> None:
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QWheelEvent

    page = opened(rig)
    for key in SectionKey:
        page.show_section(key)
        page.views[key].more.set_open(True)
        for kind in (QAbstractSpinBox, QComboBox):
            for widget in page.views[key].findChildren(kind):
                event = QWheelEvent(
                    QPointF(3, 3),
                    QPointF(3, 3),
                    QPoint(0, 0),
                    QPoint(0, -120),
                    Qt.MouseButton.NoButton,
                    Qt.KeyboardModifier.NoModifier,
                    Qt.ScrollPhase.NoScrollPhase,
                    False,
                )
                QApplication.sendEvent(widget, event)
    assert page.changes() == [] and rig.sent() == []


# ---------------------------------------------------------------- the user activity


def test_the_actions_send_the_user_activity_and_the_views_do_not(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = opened(rig)
    for key in SectionKey:
        click(page.list_buttons[key])
        if page.views[key].more.rows:
            click(page.views[key].more.button)
    click(rig.window.tab_bar.tabs[Page.PLAY])
    click(rig.window.tab_bar.tabs[Page.SETTINGS])
    assert rig.sent() == []

    page.read_settings()
    assert rig.sent() == ["UserActivity", "ReadSettings"]
    rig.clear_sent()
    monkeypatch.setattr(bench_arm, "run_confirm_box", lambda _box: True)
    page.show_section(SectionKey.BENCH)
    click(page.bench.bench_button)
    assert rig.fake_app.commands == [cmd.UserActivity(), cmd.BenchArm(30, confirmed=True)]
    rig.clear_sent()
    box = page.opengolfsim
    assert box is not None
    page.show_section(SectionKey.OPENGOLFSIM)
    box.port.setText("3999")
    for _ in ("on", "off"):
        click(box.connect_button)
    assert rig.sent() == ["UserActivity", "SetOpenGolfSim"] * 2
    click(box.connect_button)
    rig.emit(status("connected", connected=True))
    rig.clear_sent()
    page.views[SectionKey.OPENGOLFSIM].ensureWidgetVisible(box.test_button)
    click(box.test_button)
    assert rig.sent() == ["UserActivity", "TestOpenGolfSim"]


# ---------------------------------------------------------------- the size


def cut_texts(page: SettingsPage) -> list[str]:
    """The texts of the shown section and of the bar that the user cannot read completely."""
    cut = []
    for widget in page.findChildren(QWidget):
        if not widget.isVisible() or not isinstance(widget, QLabel | QPushButton | QCheckBox):
            continue
        if isinstance(widget, ElidedLabel):
            continue  # the count and the list of the bar: checked below
        if isinstance(widget, ElidedButton):
            if widget.is_elided():
                cut.append(f"button {widget.text()!r} shows {widget.shown_text()!r}")
            continue
        if isinstance(widget, QLabel) and widget.wordWrap():
            words = widget.text().split()
            fm = widget.fontMetrics()
            width = max((fm.horizontalAdvance(w) for w in words), default=0)
            height = widget.heightForWidth(widget.width())
            if width > widget.width() + 1 or height > widget.height():
                cut.append(f"{widget.text()!r}: {widget.size()} needs {width} x {height}")
            continue
        hint = widget.sizeHint()
        if widget.text() and (widget.width() < hint.width() or widget.height() < hint.height()):
            cut.append(f"{widget.text()!r}: {widget.size()} needs {hint}")
    if page.bar.count_label.is_elided() and page.changes():
        cut.append(page.bar.count_label.shown_text())
    return cut


def inside(view: QWidget, widget: QWidget) -> bool:
    spot = widget.mapTo(view, QPoint(0, 0))
    return QRect(0, 0, view.width(), 1).contains(QRect(spot.x(), 0, widget.width(), 1))


def assert_the_page_can_be_read(rig: UiRig) -> None:
    """Each section, with "More settings" open and with changes, at three sizes. The page scrolls
    only up and down: no part of it is out of the window at the right."""
    page = opened(rig)
    window = rig.window
    minimum = window.minimumSizeHint()
    assert minimum.width() <= 1366 and minimum.height() <= 698
    for size in ((1920, 1040), (1366, 698), (minimum.width(), minimum.height())):
        window.resize(*size)
        process_events()
        for key in SectionKey:
            page.show_section(key)
            view = page.views[key]
            view.more.set_open(True)
            for box in page.cameras.boxes.values():
                box.more.set_open(True)
            process_events()
            content = view.widget()
            assert content.width() == view.viewport().width(), (key, size)
            assert content.minimumSizeHint().width() <= content.width(), (key, size)
            for widget in content.findChildren(QWidget):
                if widget.isVisible() and isinstance(widget, QLabel | QPushButton | QComboBox):
                    assert inside(content, widget), (key, size, widget)
            assert cut_texts(page) == [], (key, size)
            assert view.viewport().height() >= 60, (key, size)
        change(page, "flash_count", 5)
        ask_by(rig, "tab")
        assert page.question.isVisible() and cut_texts(page) == [], size
        click(page.question.stay_button)
        click(page.bar.discard_button)
    assert window.size().width() == minimum.width()  # the page does not make the window larger


def test_the_page_can_be_read_at_each_size(rig: UiRig) -> None:
    assert_the_page_can_be_read(rig)


def test_the_page_can_be_read_with_one_em_for_each_character(tmp_path: Path) -> None:
    """As ``test_the_window_fits_with_one_em_for_each_character`` (the Windows runner of CI)."""
    conf = tmp_path / "fonts.conf"
    text = NO_FONTS_CONF.format(fonts=tmp_path / "fonts", cache=tmp_path / "cache")
    conf.write_text(text, encoding="utf-8")
    env = {**os.environ, "FONTCONFIG_FILE": str(conf), "QT_QPA_PLATFORM": "offscreen"}
    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), str(tmp_path)],
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _child(folder: Path) -> int:
    from ui_rig import font_boxes

    if not font_boxes()[0]:
        print("NOT WITHOUT FONTS")
        return 2
    with UiRig(folder) as rig:
        assert_the_page_can_be_read(rig)
    return 0


if __name__ == "__main__":
    sys.exit(_child(Path(sys.argv[1])))


def test_an_event_of_the_core_does_not_hold_the_window(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Esc comes in the same thread. A new style for each row took 200 ms for one link event. The
    test counts the styles, not the time, because the time depends on the load."""
    page = opened(rig)
    rig.window.show_page(Page.PLAY)
    styles: list[object] = []
    old = QWidget.setStyleSheet
    monkeypatch.setattr(QWidget, "setStyleSheet", lambda w, css: (styles.append(w), old(w, css)))
    page.show_state()
    page.on_controller_settings(controller())
    assert styles == []
