"""The step "Camera pictures" as a page (issue #613): the values of the cameras (one model with the
page Settings), the rotation during a session, the light for the pictures and each way that gives it
back, the keys, and the sizes. The last tests use the real core with the simulated controller."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QLabel,
    QMessageBox,
    QToolTip,
    QWidget,
)
from test_calibration_calframes_e2e import SHUTTERS
from test_ui_end_to_end import EndToEnd
from test_ui_settings_keys import KEYS
from test_ui_setup_steps import CAL, CAMERAS, LINK, NO_CAL, NO_ZONES, tee
from test_ui_top_bar import armed, idle
from ui_rig import UiRig, font_boxes, process_events

from flopshot.calibration.store import save_camera_calibration
from flopshot.cameras.interface import Frame
from flopshot.cameras.rotation import load_rotations, save_rotation
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import tee as tee_core
from flopshot.core import watch_light
from flopshot.core.rotation import AFTER_ARM_NS
from flopshot.link.transport import TcpTransport
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import exact_result
from flopshot.synth.sets import profiles
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.ui import hit_state as hs
from flopshot.ui import settings_catalog as cat
from flopshot.ui import setup_light as sl
from flopshot.ui import style
from flopshot.ui.camera_step import CameraStepPage
from flopshot.ui.main_window import field_key_text
from flopshot.ui.page_frame import Page
from flopshot.ui.rotation_notes import GENERAL_TEXT, rotation_effects
from flopshot.ui.settings_catalog import SectionKey
from flopshot.ui.setup_steps import StepKey

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key
NONE, CTRL = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier
SETTINGS = {"mode": "trigger", "rotation": 0, "exposure": -6.0, "gain": 10.0}
SETTINGS |= {"exposure_unit": "log2 s", "ranges": {"exposure": [-13, -1], "gain": [0, 100]}}
PAGE = hs.LightPage("Camera pictures")
ASK = ["UserActivity", "SetPreview", "SetWatchLight"]


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r
        r.window.settings_page.discard()


def shown(rig: UiRig) -> CameraStepPage:
    if not rig.proxy.running:
        rig.start()
        rig.cameras = {c: dict(SETTINGS) for c in "ab"}  # type: ignore[attr-defined]
        rig.proxy.camera_settings = lambda c: dict(rig.cameras[c])  # type: ignore
        now = rig.proxy.now_ns()
        rig.emit(LINK, *CAMERAS.values(), idle(now), NO_CAL)
        rig.window.settings_page.cameras.refresh()
    rig.window.show_step(StepKey.PICTURES)
    process_events()
    rig.clear_sent()
    page = rig.window.camera_page
    assert page.isVisible()
    return page


def answer(rig: UiRig, camera: str, rotation: int, reason: str = "") -> None:
    if not reason:
        rig.cameras[camera]["rotation"] = rotation  # type: ignore[attr-defined]
    rig.emit(out.CameraRotationChanged(1, camera, rotation, not reason, reason))


def light(state: str, text: str = "text", **more: Any) -> out.WatchLightEvent:
    users = () if state == "off" else ("preview",)
    return out.WatchLightEvent(1, state, users, text, **more)  # type: ignore[arg-type]


# ---------------------------------------------------------------- one value, two views


def test_the_two_places_show_the_same_value_and_the_same_change(rig: UiRig) -> None:
    page = shown(rig)
    box, here = rig.window.settings_page.cameras.boxes["a"], page.values["a"]
    here.exposure.setValue(-4)
    here.rotation.setCurrentIndex(1)
    assert box.editors["exposure"].value() == -4 and box.selected_rotation() == 180
    assert rig.sent() == [] and page.changes() == 2
    assert rig.window.tab_bar.changes_button.text() == "2 to apply"
    box.editors["exposure"].setValue(-3)
    box.rotation.setCurrentIndex(0)
    assert here.exposure.value() == -3 and here.rotation.currentData() == 0
    for mine, theirs in (
        (here.exposure_row, box.rows["exposure"]),
        (here.rotation_row, box.rotation_row),
    ):
        assert mine.note_label.text() == theirs.note_label.text()
        assert mine.changed is theirs.changed
    assert (here.exposure.minimum(), here.exposure.maximum()) == (
        box.editors["exposure"].minimum(),
        box.editors["exposure"].maximum(),
    )


def test_apply_sends_only_the_values_of_the_page(rig: UiRig) -> None:
    page = shown(rig)
    settings = rig.window.settings_page
    settings.cameras.boxes["a"].editors["gain"].setValue(33)
    page.values["a"].exposure.setValue(-4)
    page.values["b"].rotation.setCurrentIndex(1)
    page.bar.apply_button.click()
    assert rig.fake_app.commands == [
        cmd.UserActivity(),
        cmd.SetCameraControls("a", {"exposure": -4.0}),
        cmd.SetCameraRotation("b", 180),
    ]
    # The gain is a change of the page Settings only: it waits there.
    assert page.changes() == 0 and [c.title for c in settings.changes()] == ["Camera A: gain"]
    page.values["a"].exposure.setValue(-5)
    page.bar.discard_button.click()
    assert [c.title for c in settings.changes()] == ["Camera A: gain"]


def test_a_change_stays_when_the_user_leaves_the_page(rig: UiRig) -> None:
    page = shown(rig)
    page.values["a"].exposure.setValue(-4)
    rig.window.show_page(Page.SETUP)
    row = rig.window.setup_page.rows[StepKey.PICTURES]
    assert "1 change is not applied" in row.text_label.text()
    rig.window.show_page(Page.PLAY)
    assert rig.window.page is Page.PLAY and rig.sent() == []
    assert rig.window.tab_bar.changes_button.text() == "1 to apply"
    # The end of the session asks, as for each change of the page Settings.
    rig.window.end_session_from_menu()
    assert rig.window.page is Page.SETTINGS and rig.window.settings_page.asking
    assert rig.proxy.running


# ---------------------------------------------------------------- the rotation


def test_the_rotation_changes_after_the_answer_and_then_it_is_stored(rig: UiRig) -> None:
    page = shown(rig)
    here, box = page.values["a"], page.values["a"].box
    here.rotation.setCurrentIndex(1)
    assert cat.ROTATION_NOW_TEXT in here.rotation_row.note_label.text()
    assert page.rotation_warning.text().startswith("After Apply, camera A turns")
    page.bar.apply_button.click()
    assert rig.sent() == ["UserActivity", "SetCameraRotation"]
    assert load_rotations(rig.store) == {"a": 0, "b": 0} and box.waiting() == 1
    assert page.changes() == 0 and "waits for the answer" in here.rotation_row.note_label.text()
    answer(rig, "a", 180)
    assert load_rotations(rig.store) == {"a": 180, "b": 0} and box.waiting() == 0
    assert here.rotation_row.note_label.text() == "" and box.rotation_in_use() == 180
    assert page.rotation_warning.text().startswith("Camera A turns its frames by 180 degrees")


def test_a_refusal_shows_at_the_control_in_the_two_places(rig: UiRig) -> None:
    page = shown(rig)
    here = page.values["a"]
    here.rotation.setCurrentIndex(1)
    page.bar.apply_button.click()
    answer(rig, "a", 180, "The app still works on a shot.")
    for row in (here.rotation_row, here.box.rotation_row):
        assert row.problem_label.text() == "Not changed. The app still works on a shot."
        assert row.changed
    assert load_rotations(rig.store)["a"] == 0 and page.changes() == 1
    page.bar.discard_button.click()
    assert here.rotation.currentData() == 0 and here.rotation_row.problem_label.text() == ""


@pytest.mark.parametrize("unconfirmed", [False, True])
def test_the_rotation_is_not_possible_while_armed(rig: UiRig, unconfirmed: bool) -> None:
    page = shown(rig)
    page.values["a"].rotation.setCurrentIndex(1)
    rig.emit(replace(armed(rig.proxy.now_ns()), unconfirmed=unconfirmed))
    row = page.values["a"].rotation_row
    text = cat.UNCONFIRMED_TEXT if unconfirmed else cat.ROTATION_ARMED_TEXT
    assert text in row.note_label.text() and row.blocked
    assert not page.bar.apply_button.isEnabled()
    page.settings.apply()  # also not from the page Settings
    assert rig.sent() == []


def test_the_rotation_is_locked_until_the_answer(rig: UiRig) -> None:
    """An edit in this time would be lost: the answer sets the field."""
    page = shown(rig)
    here, box = page.values["a"], page.values["a"].box
    here.rotation.setCurrentIndex(1)
    page.bar.apply_button.click()
    for combo, row in ((here.rotation, here.rotation_row), (box.rotation, box.rotation_row)):
        assert not combo.isEnabled()
        assert "waits for the answer" in row.note_label.text()
    assert page.values["b"].rotation.isEnabled() and here.exposure.isEnabled()
    page.settings.cameras.refresh()  # another event does not unlock it
    assert not here.rotation.isEnabled()
    answer(rig, "a", 180)
    assert here.rotation.isEnabled() and box.rotation.isEnabled()
    assert here.rotation.currentData() == 180 and page.changes() == 0
    here.rotation.setCurrentIndex(0)
    page.bar.apply_button.click()
    answer(rig, "a", 0, "The app still works on a shot.")
    assert here.rotation.isEnabled() and "Not changed" in here.rotation_row.problem_label.text()


def test_the_lock_of_the_rotation_has_a_time_limit(rig: UiRig) -> None:
    page = shown(rig)
    here, box = page.values["a"], page.values["a"].box
    assert box.rotation_limit.interval() == 5000
    box.rotation_limit.setInterval(50)
    here.rotation.setCurrentIndex(1)
    page.bar.apply_button.click()
    assert not here.rotation.isEnabled()
    QTest.qWait(150)
    assert here.rotation.isEnabled() and box.rotation.isEnabled() and page.changes() == 1
    assert "no answer in the time limit" in here.rotation_row.problem_label.text()


def test_the_bar_tells_only_about_this_page(rig: UiRig) -> None:
    page = shown(rig)
    rig.window.settings_page.cameras.boxes["a"].editors["gain"].setValue(33)
    assert page.bar.count_label.text() == "No changes on this page."
    assert rig.window.tab_bar.changes_button.text() == "1 to apply"


def test_a_late_answer_counts_too(rig: UiRig) -> None:
    page = shown(rig)
    box = page.values["a"].box
    page.values["a"].rotation.setCurrentIndex(1)
    page.bar.apply_button.click()
    box.give_up()
    assert "no answer" in box.rotation_row.problem_label.text() and page.changes() == 1
    answer(rig, "a", 180)
    assert load_rotations(rig.store)["a"] == 180 and page.changes() == 0
    assert box.rotation_row.problem_label.text() == ""


def test_without_a_session_the_value_is_for_the_next_one(rig: UiRig) -> None:
    rig.window.show_step(StepKey.PICTURES)
    page = rig.window.camera_page
    page.values["b"].rotation.setCurrentIndex(1)
    note = page.values["b"].rotation_row.note_label.text()
    assert cat.ROTATION_NEXT_TEXT in note and GENERAL_TEXT in note
    page.bar.apply_button.click()
    assert load_rotations(rig.store) == {"a": 0, "b": 180} and page.changes() == 0


def test_another_stored_value_shows_as_the_value_of_the_next_session(rig: UiRig) -> None:
    """For example a unit profile that changes the store during the session."""
    page = shown(rig)
    save_rotation(rig.store, "a", 180)
    page.settings.cameras.refresh()
    here = page.values["a"]
    assert here.rotation.currentData() == 0 and page.changes() == 0
    assert "next session starts with 180 degrees" in here.rotation_row.note_label.text()


def zones(*used: str, rotation: int = 0) -> Any:
    both = {c: TeeZone(100, 100, 20) for c in "ab"}
    saved = TeeWatchConfig(zones=both, rotations={"a": rotation, "b": 0})
    config = TeeWatchConfig(zones={c: both[c] for c in used}, rotations=dict(saved.rotations))
    return tee(config, saved=saved)


@pytest.mark.parametrize(
    ("event", "calibration", "parts"),
    [
        (None, None, []),
        (tee(NO_ZONES), NO_CAL, []),
        (zones("a", "b"), NO_CAL, ["is for 0 degrees", "step 5"]),
        (zones("b", rotation=180), None, ["was set with 180 degrees", "use it again"]),
        (zones("b"), None, ["stays out of use"]),
        (None, CAL, ["camera calibration is for 0 degrees", "step 4 and then step 7"]),
        (None, replace(CAL, session_calibration_id=None), ["Do step 4 again"]),
        (None, replace(CAL, camera_problem="x"), ["examines the camera calibration"]),
    ],
)
def test_what_a_rotation_makes_necessary(event: Any, calibration: Any, parts: list[str]) -> None:
    text = " ".join(rotation_effects("a", 0, 180, event, calibration))
    assert all(part in text for part in parts) and bool(text) is bool(parts)
    assert rotation_effects("a", 0, 0, event, calibration) == ()


# ---------------------------------------------------------------- the light


def test_the_page_sends_nothing_before_the_button(rig: UiRig) -> None:
    page = shown(rig)
    rig.emit(armed(rig.proxy.now_ns()))
    text = page.light_label.text()
    assert text.startswith(sl.ARMED_NOW_TEXT) and sl.BEFORE_TEXT in text
    assert "Stop the strobe" in page.ask_button.text()
    rig.window.show_page(Page.PLAY)
    rig.window.show_step(StepKey.PICTURES)
    process_events()
    assert rig.sent() == []


def ask(rig: UiRig) -> CameraStepPage:
    page = shown(rig)
    page.ask_button.click()
    assert rig.sent() == ASK and rig.window.setup_light.held
    assert rig.fake_app.commands[1:] == [cmd.SetPreview(True), cmd.SetWatchLight("preview", True)]
    rig.clear_sent()
    return page


LEAVES: dict[str, Callable[[UiRig], object]] = {
    "tab Play": lambda r: r.window.tab_bar.tabs[Page.PLAY].click(),
    "tab Setup": lambda r: r.window.tab_bar.tabs[Page.SETUP].click(),
    "tab Settings": lambda r: r.window.tab_bar.tabs[Page.SETTINGS].click(),
    "mark of Setup": lambda r: r.window.tab_bar.mark_button.click(),
    "Ctrl+1": lambda r: QTest.keyClick(r.window.centralWidget(), K.Key_1, CTRL),
    "Ctrl+2": lambda r: QTest.keyClick(r.window.centralWidget(), K.Key_2, CTRL),
    "Ctrl+3": lambda r: QTest.keyClick(r.window.centralWidget(), K.Key_3, CTRL),
    "Back to Setup": lambda r: r.window.camera_page.back_button.click(),
    "More camera settings": lambda r: r.window.camera_page.settings_button.click(),
    "button of the hit state": lambda r: r.window.on_banner_action("calibration"),
    "note": lambda r: r.window.open_note(),
    "minimised": lambda r: r.window.showMinimized(),
    "calibration window": lambda r: r.window.open_calibration(),
    "end of the session": lambda r: r.window.end_session(),
    "shot browser": lambda r: r.window.browser_action.trigger(),
    "problem report": lambda r: r.window.problem_report_action.trigger(),
    "unit profile": lambda r: r.window.profile_action.trigger(),
    "log folder": lambda r: r.window.open_log_folder(),
    "a question": lambda r: QMessageBox(parent=r.window).show(),
    "fault window": lambda r: r.emit(out.FaultRaised(1, "Strobe on time", False)),
}


@pytest.mark.parametrize("way", LEAVES)
def test_each_way_out_gives_the_light_back_one_time(
    rig: UiRig, way: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("flopshot.ui.calibration_window.open_calibration", lambda *a, **k: None)
    monkeypatch.setattr("PySide6.QtGui.QDesktopServices.openUrl", lambda *_a: True)
    rig.window.log_dir = rig.data_root / "log"
    ask(rig)
    LEAVES[way](rig)
    process_events()
    sent = [c for c in rig.fake_app.commands if isinstance(c, cmd.SetPreview | cmd.SetWatchLight)]
    assert sent == [cmd.SetPreview(False)] and not rig.window.setup_light.held
    names = rig.sent()
    assert names[: names.index("SetPreview")] in ([], ["Stop"])  # Stop first at the end
    assert "UserActivity" not in names[: names.index("SetPreview")]
    close_windows(rig)


def windows(rig: UiRig | EndToEnd) -> list[QWidget]:
    """The windows and the dialogs of the app that show, without the main window."""
    kinds = (Qt.WindowType.Window, Qt.WindowType.Dialog, Qt.WindowType.Sheet)
    return [
        w
        for w in QApplication.topLevelWidgets()
        if w.isVisible() and w is not rig.window and w.windowType() in kinds
    ]


def close_windows(rig: UiRig | EndToEnd) -> None:
    for window in windows(rig):
        window.close()
    process_events()


def menu_actions(menu: Any) -> list[Any]:
    found = []
    for action in menu.actions():
        if action.menu() is not None:
            found += menu_actions(action.menu())
        elif not action.isSeparator():
            found.append(action)
    return found


def test_each_menu_action_that_shows_another_window_ends_the_light(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The actions are found at run time: a new one with a window obeys the rule too."""
    monkeypatch.setattr("PySide6.QtGui.QDesktopServices.openUrl", lambda *_a: True)
    rig.window.log_dir = rig.data_root / "log"
    rig.window.log_folder_action.setEnabled(True)
    shown(rig)
    ended, kept = set(), set()
    for action in menu_actions(rig.window.menuBar()):
        name = action.text()
        if name in ("Quit", "End the session"):
            continue  # they end the session: the test above
        rig.window.show_step(StepKey.PICTURES)
        rig.clear_sent()
        rig.window.camera_page.ask_button.click()
        assert rig.window.setup_light.held, name
        rig.clear_sent()
        action.trigger()
        process_events()
        away = bool(windows(rig)) or not rig.window.camera_page.isVisible()
        sent = [c for c in rig.fake_app.commands if c == cmd.SetPreview(False)]
        if away:
            assert len(sent) == 1 and not rig.window.setup_light.held, name
        (ended if sent else kept).add(name)
        close_windows(rig)
        rig.window.setup_light.release()
    assert {
        "Note for the last record (N)",
        "Reference data settings...",
        "Settings...",
        "Unit profile...",
        "Tee zones...",
        "Focus of the lenses...",
        "Shot browser...",
        "Camera calibration...",
        "Session calibration...",
        "OpenGolfSim...",
        "Open the log folder",
        "Save a problem report...",
    } == ended
    assert "Connect the controller again" in kept  # no window: the light stays


def test_an_open_window_that_comes_to_the_front_ends_the_light(rig: UiRig) -> None:
    shown(rig)
    for action in (
        rig.window.browser_action,
        rig.window.problem_report_action,
        rig.window.profile_action,
    ):
        action.trigger()
        process_events()
        assert windows(rig)
        rig.window.camera_page.ask_button.click()
        rig.clear_sent()
        action.trigger()
        assert rig.fake_app.commands.count(cmd.SetPreview(False)) == 1, action.text()
        close_windows(rig)


def test_a_menu_a_list_and_a_tooltip_do_not_end_the_light(rig: UiRig) -> None:
    page = ask(rig)
    page.values["a"].rotation.showPopup()
    process_events()
    page.values["a"].rotation.hidePopup()
    rig.window.session_menu.popup(rig.window.mapToGlobal(rig.window.rect().center()))
    process_events()
    rig.window.session_menu.hide()
    QToolTip.showText(rig.window.mapToGlobal(rig.window.rect().center()), "text", rig.window)
    process_events()
    assert rig.sent() == [] and rig.window.setup_light.held


def test_the_end_of_a_session_forgets_the_request(rig: UiRig) -> None:
    """The session can end without ``end_session`` of the window (an error of the core)."""
    page = shown(rig)
    now = rig.proxy.now_ns()
    rig.emit(armed(now))
    page.ask_button.click()  # the request waits for the stop
    rig.emit(light("on"))
    assert rig.window.setup_light.held
    rig.proxy.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert not rig.window.setup_light.held and rig.window.setup_light.event is None
    assert page.light_label.text() == sl.NO_SESSION_TEXT and not page.end_button.isVisible()
    assert page.light_card.word_label.text() == "no session"
    # Nothing of the old request goes to the next session, and its page does not block the arm.
    rig.start("second")
    rig.emit(LINK, *CAMERAS.values(), idle(now), NO_CAL)
    assert "SetWatchLight" not in rig.sent() and "SetPreview" not in rig.sent()
    assert page.light_card.word_label.text() == "off" and page.ask_button.isEnabled()


def test_the_close_of_the_app_gives_the_light_back(rig: UiRig) -> None:
    ask(rig)
    app = rig.fake_app
    rig.window.close()
    names = app.command_names()
    assert names[:2] == ["Stop", "SetPreview"] and not rig.window.setup_light.held
    rig.proxy.wait_worker(5.0)
    rig.window.close_after_end = False
    rig.drain()


def test_the_states_of_the_light(rig: UiRig) -> None:
    page = ask(rig)
    assert page.light_label.text() == sl.ASKED_TEXT and page.end_button.isVisible()
    rig.emit(light("waiting", watch_light.WAIT_TEXT))
    assert page.light_card.word_label.text() == "push R" and not page.ask_button.isVisible()
    # R does not start a normal arm now: the hit state tells it too.
    assert hs.LIGHT_WAITS_TEXT in rig.window.top_bar.banner.state.text
    in_light = replace(tee(NO_ZONES, enabled=True, on=False), gate="closed", lit=True)
    rig.emit(armed(rig.proxy.now_ns()), in_light)  # the light is still "waiting"
    assert hs.LIGHT_COMES_TEXT in rig.window.top_bar.banner.state.text
    rig.emit(light("on", watch_light.ON_TEXT))
    assert page.light_card.word_label.text() == "on"
    assert hs.LIGHT_ON_TEXT in rig.window.top_bar.banner.state.text
    blocked = replace(idle(rig.proxy.now_ns()), can_arm=False, reason=hs.PREVIEW_REASON)
    rig.emit(light("off", "The light ended.", possibly_on=True), blocked)
    assert page.light_card.word_label.text() == "possibly on"
    rig.emit(light("off", "The light ended."))
    assert page.light_card.word_label.text() == "ended"
    assert page.light_label.text() == f"The light ended. {sl.ENDED_TEXT}"
    assert PAGE.way_out in rig.window.top_bar.banner.state.text
    # The app does not ask again by itself.
    assert rig.sent() == []
    page.ask_button.click()
    assert rig.sent() == ["UserActivity", "SetWatchLight"]
    rig.clear_sent()
    page.end_button.click()
    assert rig.fake_app.commands == [cmd.UserActivity(), cmd.SetPreview(False)]


def test_a_click_while_armed_asks_after_the_confirmed_stop(rig: UiRig) -> None:
    """Found with the real core: the user activity can extend the arm time, and the core refuses
    the light while that command is on its way."""
    page = shown(rig)
    now = rig.proxy.now_ns()
    rig.emit(armed(now))
    page.ask_button.click()
    assert rig.sent() == ASK[:2] and page.light_label.text() == sl.ASKED_TEXT
    rig.emit(replace(armed(now), unconfirmed=True))
    assert rig.sent() == ASK[:2]
    rig.emit(idle(now), idle(now))
    assert rig.sent() == ASK  # one time
    # The user leaves before the stop is confirmed: no request comes later.
    page.end_button.click()
    rig.emit(armed(now))
    page.ask_button.click()
    rig.window.show_page(Page.PLAY)
    rig.clear_sent()
    rig.emit(idle(now))
    assert rig.sent() == []


LIGHT_TEXTS = [
    (light("waiting"), "waiting"),
    (light("on"), "on"),
]


@pytest.mark.parametrize(("event", "name"), LIGHT_TEXTS)
def test_the_banner_shows_all_of_the_text_for_the_light(rig: UiRig, event: Any, name: str) -> None:
    """At the smallest window (only with real fonts) and at 1366 x 768, also without a
    calibration."""
    ask(rig)
    in_light = replace(tee(NO_ZONES, enabled=True, on=False), gate="closed", lit=True)
    rig.emit(armed(rig.proxy.now_ns()), in_light, event)
    banner = rig.window.top_bar.banner
    if name == "on":
        assert banner.state.detail == (
            "Push Stop (Esc) to end it. To hit, leave this page, then push R."
        )
    smallest = rig.window.minimumSizeHint().expandedTo(rig.window.minimumSize())
    sizes = [(1366, 768)] if font_boxes()[0] else [(smallest.width(), smallest.height())]
    for size in [*sizes, (1366, 768)]:
        rig.window.resize(*size)
        process_events(6)
        assert banner.complete, size


REFUSED = "The app does not arm the strobe: The setup preview is open."
NOT_EXTENDED = "Extension by a key not sent: The setup preview is open."


@pytest.mark.parametrize("text", [REFUSED, NOT_EXTENDED])
def test_a_refused_arm_names_the_page_that_has_the_light(rig: UiRig, text: str) -> None:
    ask(rig)
    line = rig.window.messages.line
    rig.emit(out.Message(1, "warning", "arm", text))
    assert "setup preview" not in line.text() and text.split(":")[0] in line.text()
    assert "The page Camera pictures is open." in line.text()
    assert "Ask for the light again, or leave Camera pictures." in line.text()
    # The page gave the cameras back a moment ago: no name of a window that does not exist.
    rig.window.show_page(Page.PLAY)
    rig.emit(out.Message(1, "warning", "arm", text))
    assert line.text().endswith(text.replace("setup preview", "page with the pictures"))


def blocked_by(rig: UiRig, reason: str = "not_watched", source: Any = "radar") -> Any:
    now = rig.proxy.now_ns()
    return out.TriggerBlocked(
        now, now - 1_000_000_000, 1, source, reason, "", None, "armed", (reason,)
    )  # type: ignore[arg-type]


def test_a_trigger_during_the_light_has_the_light_as_its_cause(rig: UiRig) -> None:
    rig_page = light_on(rig)
    bar, line = rig.window.top_bar, rig.window.messages.line
    rig.clock.advance(2)
    rig.emit(blocked_by(rig), blocked_by(rig, "no_ball", None))
    assert rig.window.blocked_hit is None and hs.LIGHT_ON_TEXT in bar.banner.state.text
    assert line.text().endswith("the light for the pictures was on, thus no shot.")
    entries = len(rig.window.messages.entries())
    rig.emit(blocked_by(rig, "no_ball", None))  # each second: one line
    assert len(rig.window.messages.entries()) == entries
    # After the end: the event of a trigger from before it.
    now = rig.proxy.now_ns()
    blocked = replace(idle(now), can_arm=False, reason=hs.PREVIEW_REASON)
    rig.emit(replace(light("off"), t_ns=now), blocked)
    rig.clock.advance(0.5)
    rig.emit(blocked_by(rig))
    assert PAGE.way_out in bar.banner.state.text and rig.window.blocked_hit is None
    # Later, without the light: the usual text.
    rig_page.end_button.click()
    rig.clock.advance(3)
    rig.emit(armed(rig.proxy.now_ns()), blocked_by(rig, "no_ball"))
    assert rig.window.blocked_hit is not None


def test_a_refusal_of_the_light_shows_its_reason(rig: UiRig) -> None:
    page = ask(rig)
    rig.emit(armed(rig.proxy.now_ns()))
    rig.emit(light("off", watch_light.OTHER_ARM, refused="preview"))
    assert "a trigger can start a shot now" in page.light_label.text()
    assert page.light_card.word_label.text() == "refused"
    assert "#ffb0ab" in page.light_label.styleSheet() and "bold" in page.light_label.styleSheet()
    assert page.ask_button.isVisible() and page.end_button.isVisible()


@pytest.mark.parametrize(
    ("inputs", "text"),
    [
        (sl.LightInputs(), sl.NO_SESSION_TEXT),
        (sl.LightInputs("running"), sl.NO_LINK_TEXT),
        (sl.LightInputs("running", True, firmware_busy=True), sl.FIRMWARE_TEXT),
    ],
)
def test_the_light_that_is_not_possible(inputs: sl.LightInputs, text: str) -> None:
    view = sl.light_view(inputs)
    assert view.text == text and not view.ask_enabled and not view.end


def test_the_doubt_and_the_strobe_that_possibly_flashes_show_before_the_click() -> None:
    inputs = sl.LightInputs("running", True, unconfirmed=True)
    assert sl.light_view(inputs).text.startswith(sl.DOUBT_NOW_TEXT)
    view = sl.light_view(replace(inputs, event=light("off", "possibly", possibly_on=True)))
    assert view.text == "possibly" and view.problem and view.ask_enabled
    assert (view.word, view.colour) == ("possibly on", style.WARNING)


@pytest.mark.parametrize("held", [False, True])
@pytest.mark.parametrize("connected", [False, True])
def test_the_word_is_never_off_while_the_strobe_possibly_flashes(
    held: bool, connected: bool
) -> None:
    inputs = sl.LightInputs("running", connected, held=held)
    event = light("off", "The strobe possibly still flashes.", possibly_on=True)
    view = sl.light_view(replace(inputs, event=event))
    assert (view.word, view.colour) == ("possibly on", style.WARNING)
    assert "possibly still flashes" in view.text and view.problem
    end = sl.light_view(replace(inputs, event=replace(event, possibly_on=False)))
    assert end.word == ("ended" if held else "off")


# ---------------------------------------------------------------- the warning for the eyes


def test_the_page_has_all_of_the_warning_for_the_eyes_above_the_button(rig: UiRig) -> None:
    """docs/safety.md, section 2.3, "The setup light"."""
    page = shown(rig)
    smallest = rig.window.minimumSizeHint().expandedTo(rig.window.minimumSize())
    for size in ((smallest.width(), smallest.height()), (1366, 768), (1920, 1080)):
        rig.window.resize(*size)
        process_events(6)
        labels = [w for w in page.light_card.findChildren(QLabel) if w.isVisible()]
        (label,) = [w for w in labels if "100 mm" in w.text()]
        text = label.text().lower()
        for part in (
            "while the strobe is armed",
            "keep 100 mm or more between the emitters and the eyes of persons and animals",
            "also when you turn a lens",
            "you cannot see the flashes",
            "keep children and animals away",
        ):
            assert part in text, part
        assert label.height() >= label.heightForWidth(label.width()), size
        assert label.y() + label.height() <= page.ask_button.y(), size


def test_the_text_of_the_button_tells_that_it_cuts_a_shot(rig: UiRig) -> None:
    assert "stops the strobe, also a shot that is in work" in shown(rig).light_label.text()


# ---------------------------------------------------------------- the pictures in the light


def give(rig: UiRig, level: int, age_s: float = 0.0, ball: int | None = None) -> None:
    """A new frame of the two cameras with this grey level, with a ball at 100, 100."""
    now = rig.proxy.now_ns() - round(age_s * 1e9)
    for camera in "ab":
        image = np.full((800, 1280), level, np.uint8)
        if ball is not None:
            image[90:110, 90:110] = ball
        frame = Frame(camera, now, now, image, "png-gray8", 1280, 800)  # type: ignore[arg-type]
        rig.fake_app.frames[camera] = frame


def light_on(rig: UiRig) -> CameraStepPage:
    page = ask(rig)
    in_light = replace(tee(NO_ZONES, enabled=True, on=False), gate="closed", lit=True)
    rig.emit(armed(rig.proxy.now_ns()), in_light, light("on", watch_light.ON_TEXT))
    return page


@pytest.mark.parametrize("zone", [False, True])
@pytest.mark.parametrize("level", [0, 8, 14, 20, 30])
def test_a_dark_picture_shows_with_its_text_while_the_light_is_on(
    rig: UiRig, level: int, zone: bool
) -> None:
    page = light_on(rig)
    if zone:
        rig.emit(zones("a", "b"))
    give(rig, level)
    page.pictures.look()
    for view in page.pictures.views.values():
        assert view.shows_picture and view.in_use is zone
        assert int(view.look.image.max()) == level  # type: ignore[union-attr]
        dark = "The picture is dark: make the exposure time longer."
        assert view.text() == view.toolTip() == (dark if level < 24 else "")


def test_a_bright_ball_on_a_dark_mat_is_no_dark_picture(rig: UiRig) -> None:
    page = light_on(rig)
    rig.emit(zones("a"))  # the centre 100, 100 and the radius 20
    give(rig, 8, ball=200)
    page.pictures.look()
    assert page.pictures.views["a"].text() == ""
    rig.emit(zones("b"))  # without its zone, the ball is less than 0.5 % of the image
    rig.clock.advance(0.1)
    give(rig, 8, ball=200)
    page.pictures.look()
    assert page.pictures.views["a"].text().startswith("The picture is dark")


def test_the_newest_frame_replaces_a_brighter_one_and_no_old_frame_shows(rig: UiRig) -> None:
    page = light_on(rig)
    view = page.pictures.views["a"]
    give(rig, 90)
    page.pictures.look()
    assert view.shows_picture and view.text() == ""
    rig.clock.advance(0.1)
    give(rig, 10)  # the user made the exposure shorter
    page.pictures.look()
    assert int(view.look.image.max()) == 10  # type: ignore[union-attr]
    rig.clock.advance(1.1)
    page.pictures.look()
    assert not view.shows_picture
    assert view.text() == "No new picture came from the camera in the last second."
    give(rig, 90, age_s=1.1)
    page.pictures.look()
    assert not view.shows_picture
    give(rig, 10)
    page.pictures.look()
    assert view.shows_picture
    # After the light: the rule of the page Setup, and no picture of the light stays.
    rig.emit(light("off"))
    page.pictures.look()
    assert not view.shows_picture and view.text() != ""


def test_the_page_setup_keeps_its_rule_for_a_dark_picture(rig: UiRig) -> None:
    light_on(rig)
    rig.window.resize(1366, 768)
    rig.window.show_page(Page.SETUP)
    process_events()
    give(rig, 14)
    pictures = rig.window.setup_page.pictures
    pictures.look()
    assert not pictures.views["a"].shows_picture


# ---------------------------------------------------------------- the keys


@pytest.mark.parametrize(
    "key",
    [
        StepKey.CONNECTION,
        StepKey.PICTURES,
        StepKey.FOCUS,
        StepKey.TEE_ZONES,
        StepKey.CAMERA_CALIBRATION,
    ],
)
def test_each_control_of_the_step_pages_obeys_the_rule(rig: UiRig, key: StepKey) -> None:
    """While a control has the focus, only Esc operates. The controls are found at run time."""
    shown(rig)
    rig.emit(out.CameraStatus(1, "a", False, None, "lost"))  # "Connect again" shows
    rig.window.show_step(key)
    page = rig.window.step_pages[key]
    process_events()
    rig.clear_sent()
    seen: set[str] = set()
    for widget in page.findChildren(QWidget):
        takes = widget.focusPolicy() is not Qt.FocusPolicy.NoFocus
        if not (takes or isinstance(widget, QAbstractButton)):
            continue
        if not (widget.isVisible() and widget.isEnabled()):
            continue
        rig.window.activateWindow()
        widget.setFocus(Qt.FocusReason.TabFocusReason)
        has = QApplication.focusWidget()
        assert has is not None and page.isAncestorOf(has), widget
        for letter, modifiers in KEYS:
            QTest.keyClick(has, letter, modifiers)
        assert rig.sent() == [] and rig.window.step_page is key, widget
        QTest.keyClick(has, K.Key_Escape)
        assert rig.sent() == ["Stop"], widget
        assert QApplication.focusWidget() is rig.window.centralWidget(), widget
        rig.clear_sent()
        seen.add(type(widget).__name__)
    assert "ElidedButton" in seen
    if key is StepKey.PICTURES:
        assert {"QComboBox", "QDoubleSpinBox"} <= seen
    QTest.keyClick(rig.window.centralWidget(), K.Key_R)
    assert rig.sent() == ["UserActivity", "Ready"]


def test_the_message_names_the_page_and_the_mouse_gives_the_keys_back(rig: UiRig) -> None:
    page = shown(rig)
    combo = page.values["a"].rotation
    combo.setFocus()
    QTest.keyClick(combo, K.Key_R)
    assert field_key_text("R", "Camera pictures") in rig.window.messages.line.text()
    combo.showPopup()
    process_events()
    QTest.keyClick(combo.view(), K.Key_R)
    combo.hidePopup()
    QTest.mouseClick(combo, Qt.MouseButton.LeftButton)
    combo.hidePopup()
    QTest.qWait(80)
    assert QApplication.focusWidget() is rig.window.centralWidget() and rig.sent() == []


# ---------------------------------------------------------------- the sizes


def assert_the_step_pages_fit(rig: UiRig) -> None:
    """Each step page at the smallest window and at 1366 x 768: the window keeps its size, no part
    is wider than the page, and each control can be reached by a scroll in one direction."""
    page = shown(rig)
    long = "a long text of the core " * 12
    rig.emit(
        out.CameraStatus(1, "a", False, None, long),
        out.LinkStatus(1, False, False, long, None, "COM12"),
    )
    page.values["a"].rotation.setCurrentIndex(1)
    page.values["b"].exposure.setValue(-3)
    smallest = rig.window.minimumSizeHint().expandedTo(rig.window.minimumSize())
    for size in ((smallest.width(), smallest.height()), (1366, 768)):
        for key, step_page in rig.window.step_pages.items():
            rig.window.resize(*size)
            rig.window.show_step(key)
            process_events(6)
            assert rig.window.width() <= max(size[0], 1366), key
            assert rig.window.height() <= max(size[1], 768), key
            view = step_page.scroll.viewport()
            assert step_page.content.width() <= view.width(), (key, size)
            for widget in step_page.content.findChildren(QWidget):
                if widget.isVisible() and widget.width() and not widget.isWindow():
                    left = widget.mapTo(step_page.content, widget.rect().topLeft()).x()
                    right = left + widget.width()
                    assert left >= 0 and right <= view.width() + 1, (key, size, widget)
            for label in step_page.content.findChildren(QLabel):
                if label.isVisible() and label.wordWrap() and label.text():
                    needed = label.heightForWidth(label.width())
                    assert label.height() >= needed, (key, size, label.text())
            for button in step_page.findChildren(QAbstractButton):
                if button.isVisible():
                    assert button.height() >= 12 and button.width() >= 12, (key, size)


def test_the_pages_fit(rig: UiRig) -> None:
    assert_the_step_pages_fit(rig)


def test_the_pages_fit_with_letters_of_one_em(tmp_path: Path) -> None:
    """As on the Windows runner of CI, which has no fonts (see ``fit_without_fonts.py``)."""
    config = tmp_path / "fonts.conf"
    config.write_text("<fontconfig></fontconfig>", encoding="utf-8")
    script = Path(__file__).with_name("fit_step_pages_without_fonts.py")
    result = subprocess.run(
        [sys.executable, str(script), str(tmp_path)],
        env={**os.environ, "FONTCONFIG_FILE": str(config)},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# ---------------------------------------------------------------- the real core


@pytest.fixture
def no_health_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """The core stops the strobe when the watch frames or their light do not come for 1 s to 4 s.
    These limits are for a fault of the cameras or of the strobe. On a busy computer the threads of
    the simulator and of the detector are late for longer, and the strobe of a test stops. The tests
    of the limits: test_tee_core.py, test_tee_review_fixes2.py and test_watch_light.py.
    ``HEALTH_DARK_S`` stays: after it, the core also corrects its count of the lit frames, and
    without this correction the gate does not open."""
    for module, name in (
        (tee_core, "HEALTH_NO_FRAMES_S"),
        (tee_core, "DROPPED_FAULT_S"),
        (watch_light, "DARK_S"),
    ):
        assert getattr(module, name) < 5.0
        monkeypatch.setattr(module, name, 120.0)


@pytest.fixture
def tee_e2e(tmp_path: Path, no_health_limits: None) -> Iterator[EndToEnd]:
    sim: SimSetup = make_sim_setup(seed=13, tee_scene=True)
    rig = EndToEnd(tmp_path, sim)
    try:
        yield rig
    finally:
        rig.window.settings_page.discard()
        rig.close()
        sim.close()
    assert not sim.server.controller.armed


def test_the_real_light_gives_pictures_and_no_shot_and_ends_with_the_page(
    tee_e2e: EndToEnd,
) -> None:
    rig = tee_e2e
    rig.start_from_the_dialog()
    rig.arm_with_r()
    before = len(rig.sent())
    rig.window.show_step(StepKey.PICTURES)
    rig.settle(0.4)
    page = rig.window.camera_page
    assert len(rig.sent()) == before and rig.ctl.armed  # to show the page: nothing on the link
    assert page.light_label.text().startswith(sl.ARMED_NOW_TEXT)

    page.ask_button.click()
    rig.wait(lambda: not rig.ctl.armed, what="the button stops the strobe, as its text tells")
    rig.wait(lambda: page.light_card.word_label.text() == "push R", what="waiting")
    rig.settle(0.3)
    assert not rig.ctl.armed  # the app never arms
    rig.arm_with_r()
    rig.wait(lambda: page.light_card.word_label.text() == "on", what="the light")
    rig.wait(
        lambda: all(v.shows_picture for v in page.pictures.views.values()), what="the pictures"
    )
    assert rig.ctl.watch_on and not rig.ctl.gate_open
    assert not rig.ctl.inject_shot("radar") and not rig.ctl.inject_shot("mic")
    # An exposure operates while the strobe is armed: the arm stays.
    page.values["a"].exposure.setValue(-5)
    page.apply()
    rig.wait(lambda: rig.proxy.camera_settings("a")["exposure"] == -5, what="the exposure")
    assert rig.ctl.armed

    rig.window.show_page(Page.PLAY)
    rig.wait(lambda: not rig.ctl.armed, what="the light ends with the page")
    rig.wait(lambda: rig.arm.can_arm and rig.arm.state == "idle", what="R operates again")
    assert not rig.window.history.summaries


def after_the_first_stop(rig: EndToEnd) -> None:
    """A session starts with a ``stop``: the core takes no rotation in the 2 s after it."""
    rig.settle(AFTER_ARM_NS / 1e9 + 0.3)


def test_the_real_rotation_and_its_zone(tee_e2e: EndToEnd) -> None:
    rig = tee_e2e
    rig.start_from_the_dialog()
    after_the_first_stop(rig)
    config = TeeWatchConfig(zones={c: TeeZone(640, 400, 100) for c in "ab"})
    config = replace(
        config, rotations={"a": 0, "b": 0}, image_sizes=dict.fromkeys("ab", (1280, 800))
    )
    rig.proxy.command(cmd.SetTeeWatch(True, config))
    rig.wait(lambda: "a" in getattr(rig.proxy.tee_event.config, "zones", ()), what="the zones")
    rig.window.show_step(StepKey.PICTURES)
    page = rig.window.camera_page
    here, box = page.values["a"], page.values["a"].box

    def turn(rotation: int) -> str:
        here.rotation.setCurrentIndex(rotation // 180)
        note = here.rotation_row.note_label.text()
        page.bar.apply_button.click()
        rig.wait(lambda: box.waiting() == 0, what="the answer")
        return note

    assert "the app then does not use it" in turn(180)
    assert box.rotation_in_use() == 180 and load_rotations(rig.store)["a"] == 180
    rig.wait(lambda: "a" not in rig.proxy.tee_event.config.zones, what="the zone is not used")
    assert "b" in rig.proxy.tee_event.config.zones
    assert "the app can use it again" in turn(0)
    rig.wait(lambda: "a" in rig.proxy.tee_event.config.zones, what="the zone is back")
    # While armed: the page does not send it, and the core would refuse it.
    rig.arm_with_r()
    here.rotation.setCurrentIndex(1)
    assert cat.ROTATION_ARMED_TEXT in here.rotation_row.note_label.text()
    assert not page.bar.apply_button.isEnabled()
    rig.proxy.command(cmd.SetCameraRotation("a", 180))
    rig.wait(lambda: "armed" in here.rotation_row.problem_label.text(), what="the refusal")
    assert rig.ctl.armed and rig.proxy.camera_settings("a")["rotation"] == 0
    # Directly after the stop the core still refuses it: the reason shows at the control.
    rig.key(K.Key_Escape)
    rig.wait(lambda: not rig.ctl.armed and page.bar.apply_button.isEnabled(), what="the stop")
    page.bar.apply_button.click()
    rig.wait(lambda: box.waiting() == 0, what="the second answer")
    assert here.rotation_row.problem_label.text().startswith("Not changed. ")


def test_the_real_rotation_and_the_camera_calibration(tee_e2e: EndToEnd) -> None:
    rig = tee_e2e
    unit, _ = profiles.unit(profiles.PROFILES["default"], 0.55)
    camera = synthetic_camera_calibration(unit, calibration_id="cam-test")
    save_camera_calibration(exact_result(camera), rig.tmp_path / "calibrations", active=True)
    rig.start_from_the_dialog()
    after_the_first_stop(rig)

    def status() -> Any:
        return rig.window.top_bar.cal_status

    rig.wait(lambda: status().camera_calibration_id is not None, what="the calibration")
    assert status().camera_problem == ""
    rig.window.show_step(StepKey.PICTURES)
    page = rig.window.camera_page
    here = page.values["a"]
    here.rotation.setCurrentIndex(1)
    note = here.rotation_row.note_label.text()
    assert "the app then does not use it. Do step 4 again." in note and "tee zone" not in note
    page.bar.apply_button.click()
    rig.wait(lambda: "rotation" in status().camera_problem, what="the calibration is not used")
    here.rotation.setCurrentIndex(0)
    page.bar.apply_button.click()
    rig.wait(lambda: status().camera_problem == "", what="the calibration is used again")


def test_the_two_places_agree_with_the_real_core(tee_e2e: EndToEnd) -> None:
    rig = tee_e2e
    rig.start_from_the_dialog()
    after_the_first_stop(rig)
    rig.window.open_settings(SectionKey.CAMERAS)
    settings = rig.window.settings_page
    box = settings.cameras.boxes["b"]
    box.rotation.setCurrentIndex(1)
    assert cat.ROTATION_NOW_TEXT in box.rotation_row.note_label.text()
    settings.apply()
    rig.wait(lambda: rig.proxy.camera_settings("b")["rotation"] == 180, what="the rotation")
    rig.wait(lambda: box.waiting() == 0, what="the answer")
    rig.window.show_step(StepKey.PICTURES)
    assert rig.window.camera_page.values["b"].rotation.currentData() == 180
    assert settings.changes() == []


# ---------------------------------------------------------------- the real light


def ask_and_arm(rig: EndToEnd) -> CameraStepPage:
    rig.window.show_step(StepKey.PICTURES)
    page = rig.window.camera_page
    page.ask_button.click()
    rig.wait(lambda: page.light_card.word_label.text() == "push R", what="waiting")
    rig.arm_with_r()
    rig.wait(lambda: page.light_card.word_label.text() == "on", what="the light")
    return page


@pytest.mark.parametrize("zone", [False, True])
def test_the_real_light_shows_a_dark_picture(tmp_path: Path, zone: bool) -> None:
    sim = make_sim_setup(seed=13, stream=SHUTTERS)
    rig = EndToEnd(tmp_path, sim)
    try:
        rig.start_from_the_dialog()
        if zone:
            after_the_first_stop(rig)
            config = TeeWatchConfig(
                zones={c: TeeZone(640, 400, 100) for c in "ab"},
                rotations={"a": 0, "b": 0},
                image_sizes=dict.fromkeys("ab", (1280, 800)),
            )
            rig.proxy.command(cmd.SetTeeWatch(True, config))
            rig.wait(  # the config is None until the core reports it
                lambda: bool(getattr(rig.proxy.tee_event.config, "zones", None)), what="the zones"
            )
        assert sim.stream_scenes is not None
        for item in sim.stream_scenes.values():
            item.watch = np.full((800, 1280), 8, np.uint8)
        page = ask_and_arm(rig)
        for level in (8, 14, 20, 30):
            for item in sim.stream_scenes.values():
                item.watch = np.full((800, 1280), level, np.uint8)
            dark = "" if level >= 24 else "The picture is dark: make the exposure time longer."
            rig.wait(
                lambda level=level, dark=dark: all(
                    v.shows_picture and int(v.look.image.max()) == level and v.text() == dark
                    for v in page.pictures.views.values()
                ),
                what=f"the picture with the grey level {level}",
            )
            assert all(v.in_use is zone for v in page.pictures.views.values())
        assert page.light_card.word_label.text() == "on"
    finally:
        rig.close()
        sim.close()


def test_the_real_words_after_a_lost_link(
    tee_e2e: EndToEnd, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The strobe flashes, and no stop can go: the card never tells "off"."""
    rig = tee_e2e
    rig.start_from_the_dialog()
    page = ask_and_arm(rig)
    word = page.light_card.word_label
    real = TcpTransport.open

    def lost(_transport: Any) -> None:
        raise OSError("the port is not there")

    monkeypatch.setattr(TcpTransport, "open", lost)
    rig.sim.server.disconnect()
    rig.wait(lambda: not rig.window.top_bar.link_status.connected, what="the lost link")
    rig.wait(lambda: rig.window.setup_light.event.possibly_on, what="the doubt")
    rig.settle(0.1)
    assert word.text() == "possibly on" and rig.ctl.armed and rig.ctl.watch_on
    page.end_button.click()
    rig.settle(0.3)
    assert word.text() == "possibly on" and "possibly still flashes" in page.light_label.text()
    rig.window.show_page(Page.PLAY)
    rig.settle(0.1)
    rig.window.show_step(StepKey.PICTURES)
    rig.settle(0.1)
    assert word.text() == "possibly on" and rig.ctl.armed
    # The link is back: the app sends stop, and the controller confirms it.
    monkeypatch.setattr(TcpTransport, "open", real)
    rig.wait(lambda: word.text() == "off", what="the confirmed stop")
    assert not rig.ctl.armed


def test_the_real_word_while_a_stop_has_no_answer(tee_e2e: EndToEnd) -> None:
    rig = tee_e2e
    rig.start_from_the_dialog()
    page = ask_and_arm(rig)
    word, server = page.light_card.word_label, rig.sim.server
    held: list[str] = []
    real = server._on_line

    def no_stop(line: str) -> None:
        if line.split(" ", 1)[-1].strip() == "stop":
            held.append(line)
        else:
            real(line)

    server._on_line = no_stop  # type: ignore[method-assign]
    page.end_button.click()
    rig.wait(lambda: bool(held), what="the stop")
    rig.settle(0.2)
    assert word.text() == "possibly on" and rig.ctl.armed
    server._on_line = real  # type: ignore[method-assign]
    for line in held:
        real(line)
    rig.wait(lambda: word.text() == "off", what="the confirmed stop")
    assert not rig.ctl.armed


def test_the_real_texts_of_a_trigger_and_of_a_refused_arm(tee_e2e: EndToEnd) -> None:
    rig = tee_e2e
    rig.start_from_the_dialog()
    bar, line = rig.window.top_bar, rig.window.messages.line
    page = ask_and_arm(rig)
    on = hs.LIGHT_ON_TEXT
    assert on in bar.banner.state.text
    assert not rig.ctl.inject_shot("radar")
    rig.wait(lambda: "the light for the pictures was on" in line.text(), what="the cause")
    assert on in bar.banner.state.text and rig.window.blocked_hit is None
    assert not rig.ctl.inject_shot("mic")  # just before the stop: its event comes after it
    rig.key(K.Key_Escape)
    rig.wait(lambda: page.light_card.word_label.text() == "ended", what="the end of the light")
    for _ in range(15):
        rig.settle(0.1)
        assert PAGE.way_out in bar.banner.state.text, bar.banner.state
    assert rig.window.blocked_hit is None
    # R and the extension by the click: the core refuses, and the line names this page.
    lines = len(rig.arm_lines())
    rig.key(K.Key_R)
    rig.wait(lambda: PAGE.reason in line.text(), what="the refusal")
    assert "setup preview" not in line.text() and len(rig.arm_lines()) == lines
    rig.window.show_page(Page.PLAY)
    rig.wait(lambda: rig.arm.can_arm, what="R operates again")
    rig.arm_with_r()
    assert not rig.window.history.summaries


@pytest.mark.parametrize("way", ["shot browser", "problem report", "unit profile"])
def test_the_real_strobe_stops_when_a_window_opens(tee_e2e: EndToEnd, way: str) -> None:
    rig = tee_e2e
    rig.start_from_the_dialog()
    page = ask_and_arm(rig)
    action = {
        "shot browser": rig.window.browser_action,
        "problem report": rig.window.problem_report_action,
        "unit profile": rig.window.profile_action,
    }[way]
    action.trigger()
    rig.wait(lambda: not rig.ctl.armed, what="the stop")
    rig.wait(lambda: page.light_card.word_label.text() == "off", what="the word")
    close_windows(rig)
    rig.wait(lambda: rig.arm.can_arm and rig.arm.state == "idle", what="R operates again")
