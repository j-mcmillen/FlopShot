"""The step page "Focus of the lenses" (issue #630): ``ui/focus_step.py`` with the fake core, and
with the real core, the simulated controller and the test cameras.

SAFETY: the button of this page arms the strobe while a person goes to the unit."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QMessageBox, QToolTip, QWidget
from test_calibration_arms import SETS
from test_calibration_calframes_e2e import SHUTTERS
from test_ui_camera_step import (  # noqa: F401
    CTRL,
    LEAVES,
    LINK,
    close_windows,
    menu_actions,
    no_health_limits,
    windows,
)
from test_ui_end_to_end import EndToEnd
from test_ui_setup_steps import NO_CAL, TeeWatchConfig, TeeZone
from test_ui_top_bar import armed, idle
from ui_rig import UiRig, process_events

from flopshot.calibration.board import DEFAULT_BOARD, write_board
from flopshot.calibration.lens_focus import FocusReading
from flopshot.core import board_capture as core_board
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import watch_light as core_light
from flopshot.link.transport import TcpTransport
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.synth.camcal import FastBoardRenderer, board_poses, calibration_rig
from flopshot.ui import focus_step as fs
from flopshot.ui import hit_state as hs
from flopshot.ui import status
from flopshot.ui.board_settings import (
    GONE_TEXT,
    NOT_READ_TEXT,
    WHERE_TEXT,
    WRONG_TEXT,
    BoardValues,
    save_board_values,
)
from flopshot.ui.fake import tee_event
from flopshot.ui.fit import ElidedButton
from flopshot.ui.hit_state import HitKind
from flopshot.ui.main_window import Page
from flopshot.ui.setup_light import EYES_TEXT
from flopshot.ui.setup_steps import StepKey, StepState

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key
VIEW = np.full((400, 640, 3), 90, dtype=np.uint8)
CAMERAS = {c: out.CameraStatus(1, c, True, "stream", "open") for c in "ab"}
START = [cmd.UserActivity(), cmd.SetFocusStep(True, DEFAULT_BOARD), cmd.ArmForCalibration(fs.STEP)]
END = cmd.SetFocusStep(False)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    write_board(DEFAULT_BOARD, tmp_path)
    with UiRig(tmp_path) as r:
        save_board_values(r.store, BoardValues(str(tmp_path / "board.json")))
        yield r


def shown(rig: UiRig) -> fs.FocusStepPage:
    if not rig.proxy.running:
        rig.start()
        rig.emit(LINK, *CAMERAS.values(), idle(rig.proxy.now_ns()), NO_CAL)
    rig.window.show_step(StepKey.FOCUS)
    process_events()
    page = rig.window.focus_page
    assert page.isVisible()
    return page


def light(state: str, text: str = "text", refused: str = "", **more: Any) -> out.WatchLightEvent:
    users = () if state == "off" else (fs.STEP,)
    return out.WatchLightEvent(1, state, users, text, refused, **more)  # type: ignore[arg-type]


def started(rig: UiRig) -> fs.FocusStepPage:
    """After a click and the answer of the core: the light waits."""
    page = shown(rig)
    rig.clear_sent()
    page.start_button.click()
    assert rig.fake_app.commands == START
    rig.emit(out.FocusEvent(1, True), light("waiting", core_light.STEP_TEXT))
    rig.clear_sent()
    return page


def reading(value: float, source: Any = "board", trend: Any = "same") -> FocusReading:
    return FocusReading(source, value, value, trend, VIEW)


def lit(rig: UiRig, seconds: float = 280, **values: FocusReading) -> fs.FocusStepPage:
    page = started(rig)
    now = rig.proxy.now_ns()
    values = values or {"a": reading(431.0), "b": reading(206.0)}
    rig.emit(armed(now, seconds, step=fs.STEP), light("on"), out.FocusEvent(now, True, values))
    return page


def word(page: fs.FocusStepPage) -> str:
    return page.card.word_label.text()


def ends(rig: UiRig) -> int:
    return rig.fake_app.commands.count(END)


# ---------------------------------------------------------------- what sends a command


def test_the_page_sends_nothing_before_the_click(rig: UiRig) -> None:
    rig.start()
    rig.clear_sent()
    page = shown(rig)
    for event in (
        light("waiting"),
        light("on"),
        light("off"),
        out.FocusEvent(1, True),
        out.FocusEvent(1, False),
        out.BoardCaptureEvent(1, "off", ""),
        *CAMERAS.values(),
        idle(rig.proxy.now_ns()),
    ):
        rig.emit(event)
    rig.window.update_hit_state()  # as the timer of the countdown
    page.reset_button.click()
    rig.window.show_page(Page.PLAY)
    shown(rig)
    rig.window.show_page(Page.SETUP)
    process_events()
    assert rig.fake_app.commands == []


def test_the_click_sends_the_start_and_the_arm_in_the_sequence_of_the_core(rig: UiRig) -> None:
    page = started(rig)
    page.start_button.click()  # it is not there: a second click sends nothing
    page._start()
    assert not page.start_button.isVisible() and rig.sent() == []


def test_the_button_and_the_complete_warning_are_there_before_the_click(rig: UiRig) -> None:
    page = shown(rig)
    assert "this arms the strobe" in page.start_button.text() and page.start_button.isEnabled()
    top = page.start_button.geometry().top()
    for label, text in (
        (page.caution_label, fs.CAUTION_TEXT),
        (page.eyes_label, EYES_TEXT),
        (page.safety_label, fs.SAFETY_TEXT),
    ):
        assert label.isVisible() and label.text() == text and label.geometry().bottom() < top
    for part in ("arms the strobe", "immediately after the click", "some seconds", "100 mm"):
        assert part in fs.CAUTION_TEXT
    assert "arms the strobe" in fs.AGAIN_BUTTON


@pytest.mark.parametrize("way", [*LEAVES, "Tee zones", "Camera pictures", "close of the app"])
def test_each_way_out_ends_the_step_one_time(
    rig: UiRig, way: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("PySide6.QtGui.QDesktopServices.openUrl", lambda *_a: True)
    rig.window.log_dir = rig.data_root / "log"
    page = started(rig)
    app = rig.fake_app
    more: dict[str, Callable[[UiRig], object]] = {
        "Back to Setup": lambda _r: page.back_button.click(),
        "More camera settings": lambda _r: page.board_button.click(),  # the button of this page
        "Tee zones": lambda r: r.window.tee_zones_action.trigger(),
        "Camera pictures": lambda r: r.window.show_step(StepKey.PICTURES),
        "close of the app": lambda r: r.window.close(),
    }
    if way == "More camera settings":
        rig.window.on_setup_action(StepKey.FOCUS, "camera_calibration")
    else:
        (more.get(way) or LEAVES[way])(rig)
    process_events()
    assert app.commands.count(END) == 1 and not rig.window.focus_step.held
    names = [type(c).__name__ for c in app.commands]
    assert "ArmForCalibration" not in names and "SetPreview" not in names
    assert names[: names.index("SetFocusStep")] in ([], ["Stop"])  # Stop first at the end
    # The answer of the core and the next way out send nothing more.
    rig.window.end_page_light()
    assert app.commands.count(END) == 1
    close_windows(rig)
    rig.proxy.wait_worker(5.0)
    rig.window.close_after_end = False


def test_each_menu_action_that_shows_another_window_ends_the_step(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("PySide6.QtGui.QDesktopServices.openUrl", lambda *_a: True)
    rig.window.log_dir = rig.data_root / "log"
    rig.window.log_folder_action.setEnabled(True)
    shown(rig)
    seen = 0
    for action in menu_actions(rig.window.menuBar()):
        if action.text() in ("Quit", "End the session"):
            continue
        started(rig)
        action.trigger()
        process_events()
        away = bool(windows(rig)) or not rig.window.focus_page.isVisible()
        if away or action is rig.window.log_folder_action:
            seen += 1
            assert ends(rig) == 1, action.text()
        close_windows(rig)
        rig.window.end_page_light()
        rig.emit(out.FocusEvent(1, False), light("off"))
        rig.window.focus_step.forget_end()
    assert seen >= 9


@pytest.mark.parametrize(
    "event",
    [
        light("off", "The light of the watch flashes ended: the arm time ended."),
        out.CameraStatus(1, "b", False, None, "lost"),
    ],
)
def test_the_end_of_the_light_and_a_lost_camera_end_the_step_one_time(
    rig: UiRig, event: Any
) -> None:
    page = lit(rig)
    rig.emit(event, idle(rig.proxy.now_ns()))
    assert rig.fake_app.commands == [END]
    rig.emit(light("off", "again"), event)
    assert rig.fake_app.commands == [END] and not page.start_button.isEnabled()
    rig.emit(out.FocusEvent(1, False, {}, "The focus step ended."))
    rig.emit(*CAMERAS.values())
    # The button is a new click: nothing started again by itself.
    assert rig.fake_app.commands == [END]
    assert page.start_button.isEnabled() and page.start_button.text() == fs.AGAIN_BUTTON
    assert fs.R_TEXT in page.state_label.text() and word(page) == "off"


def late(rig: UiRig) -> fs.FocusStepPage:
    """The core did not confirm the end in the time limit."""
    page = lit(rig)
    page.end_button.click()
    assert rig.sent() == ["UserActivity", "SetFocusStep"] and not page.start_button.isEnabled()
    rig.window.focus_step._timer.timeout.emit()
    rig.clear_sent()
    return page


def test_an_end_without_an_answer_is_not_an_end(rig: UiRig) -> None:
    """SAFETY: else a new start is possible while the step of before still arms the strobe."""
    page = late(rig)
    for arm in (armed(rig.proxy.now_ns(), step=fs.STEP), idle(rig.proxy.now_ns())):
        rig.emit(arm)
        assert word(page) == "possibly on" and page.state_label.text() == fs.LOOSE_TEXT
        assert not page.start_button.isVisible() and not page.start_button.isEnabled()
        assert page.end_button.isVisible() and not page.done_button.isVisible()
    page._start()
    assert rig.sent() == []
    page.end_button.click()  # the end again
    assert rig.fake_app.commands == [cmd.UserActivity(), END]
    assert word(page) == "wait" and not page.start_button.isEnabled()
    rig.window.focus_step._timer.timeout.emit()
    assert word(page) == "possibly on" and page.end_button.isVisible()
    rig.emit(out.FocusEvent(1, False), light("off"))
    assert word(page) == "off" and page.start_button.isEnabled()
    assert not page.end_button.isVisible() and ends(rig) == 1


def test_an_end_that_did_not_go_is_not_an_end(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    page = lit(rig)

    def fails(_command: Any) -> bool:
        raise ValueError("test")

    with monkeypatch.context() as patch:
        patch.setattr(rig.proxy, "command", fails)
        rig.window.focus_step.release()
    rig.window.focus_step._timer.timeout.emit()
    assert word(page) == "possibly on" and page.end_button.isVisible()


WAYS_OUT: dict[str, Callable[[UiRig], object]] = {
    name: LEAVES[name]
    for name in ("tab Play", "minimised", "unit profile", "a question", "end of the session")
} | {"close of the app": lambda r: r.window.close()}


@pytest.mark.parametrize("way", WAYS_OUT)
@pytest.mark.parametrize("shows", ["no answer", "focus event", "arm state"])
def test_each_way_out_ends_a_step_that_the_page_does_not_hold(
    rig: UiRig, way: str, shows: str
) -> None:
    now = 10**9
    if shows == "no answer":
        page = late(rig)
    else:
        page = shown(rig)
        now = rig.proxy.now_ns()
        rig.emit(out.FocusEvent(1, True) if shows == "focus event" else armed(now, step=fs.STEP))
        rig.clear_sent()
    assert not rig.window.focus_step.held and rig.window.focus_step.loose
    assert page.end_button.isVisible() and not page.start_button.isEnabled()
    assert word(page) == "possibly on"
    app = rig.fake_app
    WAYS_OUT[way](rig)
    process_events()
    rig.window.end_page_light()
    assert app.commands.count(END) == 1
    assert not any(isinstance(c, cmd.ArmForCalibration) for c in app.commands)
    if rig.proxy.running:
        rig.emit(idle(now) if shows == "arm state" else out.FocusEvent(1, False))
        assert rig.window.focus_step.state == "idle" and not rig.window.focus_step.loose
        rig.window.end_page_light()
        assert app.commands.count(END) == 1
    close_windows(rig)
    rig.proxy.wait_worker(5.0)
    rig.window.close_after_end = False


def test_the_arm_of_the_pictures_of_the_board_is_not_a_step_of_the_page(rig: UiRig) -> None:
    """The pictures use the arm of the step (``ArmState.step``): the page does not end them."""
    page = lit(rig)
    now = rig.proxy.now_ns()
    rig.emit(
        out.FocusEvent(1, False, {}, "The focus step ended."),
        out.BoardCaptureEvent(1, "start", "Take the board."),
        armed(now, step=fs.STEP),
    )
    assert not rig.window.focus_step.loose and not page.end_button.isVisible()
    rig.window.show_page(Page.PLAY)
    rig.emit(out.BoardCaptureEvent(1, "off", "ended"))
    rig.window.end_page_light()
    assert rig.sent() == []


def test_events_of_the_step_before_do_not_end_a_new_one(rig: UiRig) -> None:
    page = lit(rig)
    page.end_button.click()
    rig.emit(out.FocusEvent(1, False))
    rig.clear_sent()
    page.start_button.click()
    rig.emit(light("off", "The light of before ended."))  # it was on its way
    assert rig.fake_app.commands == START and rig.window.focus_step.held


def test_a_late_end_of_the_step_before_does_not_end_a_new_one(rig: UiRig) -> None:
    """The scenario of the review of #631, with the events in the sequence of the core."""
    page = shown(rig)
    page.start_button.click()
    rig.clear_sent()
    rig.emit(light("on"))  # of before: it is not the light of this step
    assert word(page) == "wait" and fs.WAIT_NOTE in page.state_label.text()
    rig.emit(out.FocusEvent(1, False, {}, "The focus step ended."), light("off", "ended"))
    assert rig.window.focus_step.held and page.end_button.isVisible() and word(page) == "wait"
    now = rig.proxy.now_ns()
    rig.emit(
        out.FocusEvent(1, True),
        light("waiting"),
        armed(now, 280, step=fs.STEP),
        light("on"),
        out.FocusEvent(now, True, {"a": reading(5.0)}),
    )
    assert word(page) == "on" and page.panels["a"].value.text() == "5.0" and rig.sent() == []
    rig.window.show_page(Page.PLAY)
    assert rig.fake_app.commands == [END]


def test_a_start_that_the_core_refused_waits_for_no_end(rig: UiRig) -> None:
    """The step never was in the core: ``SetFocusStep(False)`` has no answer then."""
    page = shown(rig)
    page.start_button.click()
    rig.clear_sent()
    rig.emit(light("off", AGAIN, refused=fs.STEP))
    assert rig.fake_app.commands == [END] and rig.window.focus_step.state == "idle"
    assert word(page) == "refused" and page.start_button.isEnabled()


def bring_to_the_front(rig: UiRig, window: QWidget) -> None:
    window.raise_()
    window.activateWindow()
    process_events()
    assert window.isActiveWindow()


@pytest.mark.parametrize("key", [StepKey.FOCUS, StepKey.PICTURES, StepKey.TEE_ZONES])
@pytest.mark.parametrize("use", ["light", "lamp"])
def test_an_open_window_that_comes_to_the_front_ends_the_light(
    rig: UiRig, key: StepKey, use: str
) -> None:
    """docs/safety.md: "when another window of the app opens or comes to the front"."""
    shown(rig)
    rig.window.profile_action.trigger()
    (other,) = windows(rig)
    rig.window.show_step(key)
    bring_to_the_front(rig, rig.window)
    if key is StepKey.FOCUS:
        page = started(rig)
        held, end = rig.window.focus_step, END
    else:
        page = rig.window.step_pages[key]
        held, end = rig.window.setup_light, cmd.SetPreview(False)
        held.ask() if use == "light" else held.look()
    rig.clear_sent()
    menu = QMenu(page)
    menu.addAction("x")
    menu.popup(page.mapToGlobal(page.rect().center()))
    QToolTip.showText(page.mapToGlobal(page.rect().center()), "tip", page)
    process_events()
    menu.close()
    QToolTip.hideText()
    bring_to_the_front(rig, rig.window)
    assert held.held and rig.sent() == []  # a menu, a tool tip and this window itself
    bring_to_the_front(rig, other)
    assert not held.held and rig.fake_app.commands == [end]
    close_windows(rig)


def test_the_app_ends_the_step_before_a_question_and_before_the_browser(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The system can draw a question, and an open browser gives no new window: the event filter
    then sees nothing."""
    seen: list[int] = []

    def question(*_args: Any) -> Any:
        seen.append(ends(rig))
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", question)
    monkeypatch.setattr(
        "flopshot.ui.browser_window.open_browser", lambda *_a: seen.append(ends(rig))
    )
    started(rig)
    assert not type(rig.window).confirm(rig.window, "?")
    rig.emit(out.FocusEvent(1, False), light("off"))
    started(rig)
    rig.window.open_browser()
    assert seen == [1, 1]


def test_the_keyboard_never_pushes_the_start_button(rig: UiRig) -> None:
    page = shown(rig)
    assert page.start_button.isEnabled()
    assert page.start_button.focusPolicy() is Qt.FocusPolicy.NoFocus
    assert page.start_button.shortcut().isEmpty() and "&" not in page.start_button.text()
    rig.clear_sent()
    page.start_button.setFocus()  # it does not take it
    QTest.mouseClick(page.card, Qt.MouseButton.LeftButton)
    for _ in range(40):
        focus = QApplication.focusWidget() or rig.window
        assert focus is not page.start_button
        if focus in (rig.window, rig.window.centralWidget()) or page.isAncestorOf(focus):
            for key in (K.Key_Space, K.Key_Return, K.Key_Enter):
                QTest.keyClick(focus, key)
        QTest.keyClick(focus, K.Key_Tab)
    assert not {"SetFocusStep", "ArmForCalibration"} & set(rig.sent())


# ---------------------------------------------------------------- refusals


NO_WAY = core_light.STEP_REFUSED.format(
    name="the camera calibration",
    reason=core_light.MIXED_MODES,
    again=core_light.NO_WAY.format(close="end the focus step and the pictures of the board"),
)
AGAIN = core_light.STEP_REFUSED.format(
    name="the camera calibration", reason="The free disk space is low.", again=core_light.AGAIN
)


@pytest.mark.parametrize(
    ("text", "reason", "way_out"),
    [
        (NO_WAY, core_light.MIXED_MODES, fs.NO_WAY_TEXT),
        (AGAIN, "The free disk space is low.", fs.AGAIN_TEXT),
    ],
)
def test_a_refused_start_shows_the_reason_and_ends_the_step(
    rig: UiRig, text: str, reason: str, way_out: str
) -> None:
    page = shown(rig)
    page.start_button.click()
    rig.clear_sent()
    rig.emit(out.FocusEvent(1, True), light("off", text, refused=fs.STEP))
    assert rig.fake_app.commands == [END]
    rig.emit(out.FocusEvent(1, False), light("off", text))
    shows = page.state_label.text()
    assert word(page) == "refused" and reason in shows and way_out in shows
    assert core_light.AGAIN not in shows and "end the focus step and the" not in shows
    assert rig.fake_app.commands == [END] and page.start_button.isEnabled()


def test_the_pictures_of_the_board_block_the_start(rig: UiRig) -> None:
    """Else the arm of this button would be for the pictures, not for the focus step."""
    page = shown(rig)
    for phase in ("start", "move", "paused", "calculating"):
        rig.emit(out.BoardCaptureEvent(1, phase, "text"))  # type: ignore[arg-type]
        assert not page.start_button.isEnabled(), phase
        assert fs.BOARD_BUSY_TEXT in page.conditions_label.text()
    rig.clear_sent()
    page._start()
    assert rig.sent() == []
    rig.emit(out.BoardCaptureEvent(1, "off", "ended"))
    assert page.start_button.isEnabled()
    # The race: the pictures started, and the event comes after the click.
    page.start_button.click()
    rig.clear_sent()
    rig.emit(out.BoardCaptureEvent(1, "move", "End the pictures of the board before."))
    assert rig.fake_app.commands == [END] and "End the pictures" in page.state_label.text()


def test_what_is_missing_blocks_the_start(rig: UiRig, tmp_path: Path) -> None:
    page = shown(rig)
    (tmp_path / "bad.json").write_text("{}[", "utf-8")
    for event, back, text in (
        (out.LinkStatus(1, False, False, "lost"), LINK, fs.NO_LINK_TEXT),
        (out.CameraStatus(1, "b", False, None, "lost"), CAMERAS["b"], "Camera B"),
    ):
        rig.emit(event)
        assert not page.start_button.isEnabled() and text in page.conditions_label.text()
        rig.emit(back)
        assert page.start_button.isEnabled()
    for values, text in (
        (BoardValues(), "No board is selected."),
        (BoardValues(str(tmp_path / "none.json")), "none.json is not valid"),
        (
            BoardValues(str(tmp_path / "board.json"), 5.0, 12.9),
            "square 5.000 mm, marker 12.900 mm. The marker must be more than 0 mm and less than "
            "the square.",
        ),
        (BoardValues(str(tmp_path / "board.json"), 10.0), "square 10.000 mm, marker 13.000 mm."),
        (
            BoardValues(str(tmp_path / "bad.json"), 5.0, 12.9),
            f"bad.json is not valid: {WRONG_TEXT}",
        ),
    ):
        save_board_values(rig.store, values)
        rig.window.update_setup()
        shows = page.conditions_label.text()
        assert not page.start_button.isEnabled() and text in shows
        assert "page Camera calibration" in shows and str(tmp_path) not in shows
        rig.clear_sent()
        page._start()
        assert rig.sent() == []
    save_board_values(rig.store, BoardValues(str(tmp_path / "board.json"), 18.05))
    rig.window.update_setup()
    assert "18.050 mm (measured)" in page.conditions_label.text()
    page.start_button.click()
    assert rig.fake_app.commands[1].board.square_m == pytest.approx(0.01805)


def test_the_step_starts_with_the_kept_board_of_the_last_run(tmp_path: Path) -> None:
    """Issue #676: a new start of the app, and no visit of the page Camera calibration."""
    write_board(DEFAULT_BOARD, tmp_path)
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)  # that of ``UiRig``
    save_board_values(store, BoardValues(str(tmp_path / "board.json"), 17.93, 12.9))
    del store
    with UiRig(tmp_path) as rig:
        page = shown(rig)
        assert "17.930 mm (measured)" in page.conditions_label.text()
        rig.clear_sent()
        page.start_button.click()
        sent = rig.fake_app.commands
        assert [type(c) for c in sent] == [type(c) for c in START]
        assert (sent[1].board.square_m, sent[1].board.marker_m) == (
            pytest.approx(0.01793),
            pytest.approx(0.0129),
        )


def test_a_focus_value_tells_that_the_lenses_are_open(rig: UiRig) -> None:
    """The mark "Focus locked" goes also when the event of the light is not there."""
    page = shown(rig)
    focus_check = rig.window.calibration_page.values.focus_check
    focus_check.setChecked(True)
    page.start_button.click()
    rig.emit(out.FocusEvent(1, True), light("waiting"))
    assert focus_check.isChecked()
    rig.emit(out.FocusEvent(2, True, {"a": reading(5.0)}))
    assert not focus_check.isChecked()


def test_the_text_beside_the_state_tells_that_the_board_is_missing(
    rig: UiRig, tmp_path: Path
) -> None:
    """Issue #676: no board file was kept, and "see the list below" was not clear."""
    page = shown(rig)
    for path, text in (("", "No board is selected."), ("none.json", GONE_TEXT)):
        save_board_values(rig.store, BoardValues(str(tmp_path / path) if path else ""))
        rig.window.update_setup()
        shows = page.state_label.text()
        assert shows.startswith(fs.NO_START_TEXT) and text in shows and WHERE_TEXT in shows
        assert page.board_button.isVisible() and not page.start_button.isEnabled()
    rig.emit(out.LinkStatus(1, False, False, "lost"))  # more than one: the list has them
    assert "see the list below" in page.state_label.text()


def test_a_board_file_that_was_not_readable_is_read_again(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Another program had the file open. Its time and its size did not change after that."""
    read = Path.read_bytes

    def locked(path: Path) -> bytes:
        if path.name == "board.json":
            raise PermissionError("locked")
        return read(path)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", locked)
        page = shown(rig)
        rig.window.update_setup()
        assert NOT_READ_TEXT in page.conditions_label.text()
        assert not page.start_button.isEnabled()
        assert sum("the kept board" in r.message for r in caplog.records) == 1
    rig.window.update_setup()
    assert page.start_button.isEnabled()


# ---------------------------------------------------------------- the display


def test_the_values_the_best_and_the_reset(rig: UiRig) -> None:
    page = lit(rig)
    panel = page.panels["a"]
    now = rig.proxy.now_ns()
    rig.emit(out.FocusEvent(now, True, {"a": reading(215.5, trend="worse")}))
    assert panel.value.text() == "216" and "WORSE" in panel.word.text()
    assert "431" in panel.best.text() and panel.bar.part == pytest.approx(0.5)
    assert panel.picture.isVisible() and not panel.reason.isVisible()
    sizes = [label.font().pixelSize() for label in page.findChildren(fs.ElidedLabel)]
    assert panel.value.font().pixelSize() == max(sizes) >= 2 * panel.word.font().pixelSize()
    rig.emit(out.FocusEvent(now, True, {"a": reading(5.4, "centre")}))
    assert "best 5.4" in panel.best.text()  # the numbers of the two sources are not comparable
    assert "NO BOARD FOUND" in panel.source.text()
    rig.emit(out.FocusEvent(now, True, {"a": reading(215.5)}))
    page.reset_button.click()
    assert rig.sent() == [] and "best 216" in panel.best.text()
    # A new start of the step keeps the best value: the lens is the same.
    page.end_button.click()
    rig.emit(out.FocusEvent(1, False), light("off"))
    page.start_button.click()
    now = rig.proxy.now_ns()
    rig.emit(out.FocusEvent(1, True), light("on"))
    rig.emit(out.FocusEvent(now, True, {"a": reading(100.0)}))
    assert "best 216" in panel.best.text()


def test_the_light_of_a_second_start_in_an_arm_of_the_tee_watcher(rig: UiRig) -> None:
    """The core sends ``possibly_on`` with the state "on", because the arm of before goes on. The
    light is confirmed: the values show."""
    page = lit(rig)
    now = rig.proxy.now_ns()
    rig.emit(armed(now, 280), light("on", core_light.ON_TEXT, possibly_on=True))
    assert word(page) == "on" and fs.ON_TEXT in page.state_label.text()
    assert page.panels["a"].value.text() == "431" and page.panels["a"].picture.isVisible()
    rig.emit(light("waiting", core_light.GATE_TEXT, possibly_on=True))
    assert word(page) == "possibly on" and page.panels["a"].value.text() == "-"


def test_the_session_end_forgets_the_step(rig: UiRig) -> None:
    lit(rig)
    step = rig.window.focus_step
    step.done = True
    rig.window.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert rig.proxy.state == "none"  # without an answer of the core to the end of the step
    assert (step.state, step.loose, step.light, step.done) == ("idle", False, None, False)
    assert not step.best and not step.run.values and not step._timer.isActive()


def test_the_focus_is_set_marks_the_row(rig: UiRig) -> None:
    def row() -> StepState:
        return next(s for s in rig.window.setup_page.steps if s.key is StepKey.FOCUS).state

    page = started(rig)
    assert not page.done_button.isEnabled() and row() is StepState.OPTIONAL
    rig.emit(light("on"), out.FocusEvent(rig.proxy.now_ns(), True, {"a": reading(1.0)}))
    page.done_button.click()
    assert rig.fake_app.commands == [cmd.UserActivity(), END] and row() is StepState.DONE
    rig.emit(out.FocusEvent(1, False), light("off"))
    assert fs.DONE_TEXT in page.state_label.text() and not page.done_button.isVisible()
    rig.window.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert row() is StepState.OPTIONAL


def test_the_focus_is_set_after_the_end_of_the_arm_time(rig: UiRig) -> None:
    """The user was at the unit when the arm time ended: the button only marks the row."""
    page = lit(rig)
    rig.emit(light("off", "ended"), out.FocusEvent(1, False), idle(rig.proxy.now_ns()))
    rig.clear_sent()
    page.done_button.click()
    assert rig.sent() == [] and rig.window.focus_step.done
    assert not page.done_button.isVisible()


def test_each_black_picture_has_its_reason(rig: UiRig) -> None:
    page = rig.window.focus_page
    rig.window.show_step(StepKey.FOCUS)
    reasons = [page.panels["a"].reason.text()]

    def add(*events: Any) -> str:
        rig.emit(*events)
        panel = page.panels["a"]
        assert not panel.picture.isVisible() and panel.value.text() == "-"
        assert panel.word.text() == "NO VALUE"
        reasons.append(panel.reason.text())
        return reasons[-1]

    page = shown(rig)
    assert "did not start" in add()
    page.start_button.click()
    assert "not on yet" in add(out.FocusEvent(1, True), light("waiting"))
    dark = f"{core_light.ON_TEXT} {core_light.CAMERA_DARK.format(cameras='A')}"
    text = add(light("on", dark))
    assert "exposure" in text and "camera A" in text
    assert "exposure" not in page.panels["b"].reason.text()
    assert page.state_label.text().startswith("No light in the pictures of camera A:")
    assert "core text" in add(light("on"), out.FocusEvent(1, True, {}, "core text"))
    now = rig.proxy.now_ns()
    rig.emit(out.FocusEvent(now, True, {"a": reading(3.0)}))
    assert page.panels["a"].picture.isVisible()
    rig.clock.advance(fs.FRESH_NS / 1e9 + 0.1)  # no value after it: the old one goes away
    rig.window.update_setup()
    assert "No new picture" in add()
    add(light("off", "ended"), out.FocusEvent(1, False))
    assert "ended" in reasons[-1]
    assert "not connected" in add(out.CameraStatus(1, "a", False, None, "lost"))
    assert len(set(reasons)) == len(reasons) and all(reasons)


def test_the_words_of_the_waiting_light(rig: UiRig) -> None:
    page = started(rig)
    text = page.state_label.text()
    assert word(page) == "wait" and fs.WAIT_NOTE in text and "a trigger can still" in text
    rig.emit(light("waiting", core_light.GATE_WAIT))
    assert page.state_label.text().count("rigger can still start a shot") == 1
    rig.emit(light("on"))
    assert word(page) == "on" and "no shot" in page.state_label.text()


def test_keep_the_light(rig: UiRig) -> None:
    page = lit(rig, 59)
    assert "Push R to keep the light" in page.keep_label.text() and page.keep_label.isVisible()
    rig.emit(armed(rig.proxy.now_ns(), 200))
    assert not page.keep_label.isVisible()
    rig.clear_sent()
    QTest.keyClick(rig.window.centralWidget(), K.Key_R)
    assert rig.sent() == ["UserActivity", "Ready"] and rig.window.focus_step.held


BASE = fs.FocusInputs("running", True, board_ok=True, board_text="board", can_arm=True)


@pytest.mark.parametrize("state", ["idle", "starting", "active", "ending"])
@pytest.mark.parametrize("ended", ["", "The light ended."])
def test_the_word_is_never_off_while_the_strobe_possibly_flashes(state: str, ended: str) -> None:
    lost = replace(BASE, connected=False, armed=True, state=state, ended=ended)
    doubt = replace(BASE, light=light("off", possibly_on=True), state=state, ended=ended)
    for inputs in (lost, doubt, replace(doubt, refused="no")):
        view = fs.focus_view(inputs)
        assert view.word == "possibly on" and fs.R_TEXT not in view.text
    assert "cannot stop" in fs.focus_view(lost).text
    armed_ = fs.focus_view(replace(BASE, armed=True, state=state, ended=ended))
    assert armed_.word != "off"


def test_the_confirmed_end_has_no_doubt_in_its_text() -> None:
    ended = f"The app sent 'stop' (user). {fs.STOP_DOUBT}"
    text = fs.focus_view(replace(BASE, ended=ended)).text
    assert text == f"The app sent 'stop' (user). {fs.R_TEXT}"


def test_an_arm_that_goes_on_after_the_step(rig: UiRig) -> None:
    """The arm of the tee watcher from before the step goes on: a trigger can start a shot."""
    view = fs.focus_view(replace(BASE, armed=True, ended=core_light.ARM_GOES_ON))
    assert view.word == "armed" and fs.STILL_ARMED_TEXT in view.text


def test_the_text_about_r_is_true() -> None:
    """R is refused, for example by a fault window that is open: the page tells the reason."""
    reason = "A fault occurred. Close the fault window first."
    no_r = replace(BASE, can_arm=False, no_arm=reason, ended="The focus step ended.")
    text = fs.focus_view(no_r).text
    assert text == f"The focus step ended. {fs.NO_R_TEXT} {reason}"
    text = fs.focus_view(replace(no_r, armed=True)).text
    assert "R now arms" not in text and reason in text and "Push Stop (Esc)" in text


def test_the_page_gets_the_reason_why_r_does_not_arm(rig: UiRig) -> None:
    page = lit(rig)
    reason = "A fault occurred. Close the fault window first."
    rig.emit(light("off", "ended"), out.FocusEvent(1, False), idle(rig.proxy.now_ns(), reason))
    assert page.state_label.text() == f"ended {fs.NO_R_TEXT} {reason}"
    rig.emit(idle(rig.proxy.now_ns()))
    assert page.state_label.text() == f"ended {fs.R_TEXT}"


def test_the_pictures_of_the_board_use_the_arm_of_the_step(rig: UiRig) -> None:
    page = lit(rig)
    rig.emit(
        out.FocusEvent(1, False, {}, "The focus step ended."),
        out.BoardCaptureEvent(1, "start", "Take the board."),
        armed(rig.proxy.now_ns(), step=fs.STEP),
    )
    text = page.state_label.text()
    assert word(page) == "armed" and not page.start_button.isEnabled()
    assert text == f"{fs.BOARD_ARMED_TEXT} {fs.GATE_CLOSED_TEXT} {fs.BOARD_END_TEXT}"
    assert page.panels["a"].reason.text() == fs.BOARD_REASON
    rig.emit(armed(rig.proxy.now_ns()))  # the gate is not known to be closed
    assert fs.GATE_CLOSED_TEXT not in page.state_label.text()
    rig.emit(idle(rig.proxy.now_ns()))
    assert page.state_label.text() == fs.BOARD_BUSY_TEXT and word(page) == "off"


def test_the_text_before_the_click_in_an_arm_of_the_tee_watcher(rig: UiRig) -> None:
    page = shown(rig)
    now = rig.proxy.now_ns()
    lit_config = TeeWatchConfig(lit=True)
    rig.emit(tee_event(config=lit_config), armed(now))
    assert fs.TEE_BEFORE_TEXT in page.state_label.text()
    assert fs.BEFORE_TEXT not in page.state_label.text() and word(page) == "armed"
    # The gate is open for a ball: no watch frames now, and the core does not stop this arm.
    rig.emit(tee_event("placed", gate="open", watch=False, lit=False, config=lit_config))
    assert fs.TEE_BEFORE_TEXT in page.state_label.text()
    # The core stops each of these arms.
    dark = TeeWatchConfig(lit=False)
    for tee, arm in (
        (tee_event(lit=False, config=dark), armed(now)),
        (tee_event(None, enabled=False, gate=None, watch=False, lit=False), armed(now)),
        (tee_event(config=lit_config), armed(now, state="bench")),
    ):
        rig.emit(tee, arm)
        text = page.state_label.text()
        assert fs.BEFORE_TEXT in text and fs.TEE_BEFORE_TEXT not in text
    rig.emit(idle(now))
    assert page.state_label.text() == fs.BEFORE_TEXT


def test_an_arm_state_that_is_not_confirmed_before_the_click(rig: UiRig) -> None:
    page = shown(rig)
    for arm in (
        armed(rig.proxy.now_ns(), unconfirmed=True),
        replace(idle(rig.proxy.now_ns()), state="stopped", unconfirmed=True),
    ):
        rig.emit(arm)
        assert word(page) == "not known"
    rig.emit(idle(rig.proxy.now_ns()))
    assert word(page) == "off"


def test_a_firmware_update_blocks_the_start(rig: UiRig) -> None:
    view = fs.focus_view(replace(BASE, firmware_busy=True))
    assert not view.start_enabled and (False, fs.FIRMWARE_TEXT) in view.conditions


# ---------------------------------------------------------------- the hit state


def test_the_hit_state_of_the_step(rig: UiRig) -> None:
    """Never "TEE READY" and never "A trigger starts a shot"."""
    page = shown(rig)
    page.start_button.click()
    now = rig.proxy.now_ns()
    banner = rig.window.top_bar.banner
    rig.emit(out.FocusEvent(1, True), light("waiting", core_light.STEP_TEXT))
    assert hs.STEP_WAITS_TEXT in f"{banner.state.text} {banner.state.detail}"
    assert "Push R" not in f"{banner.state.text} {banner.state.detail}"
    for events in (
        [armed(now)],
        [armed(now, step=fs.STEP), light("on")],
        [light("off")],
    ):
        rig.emit(*events)
        assert banner.state.kind not in (HitKind.READY, HitKind.ARMED_NOT_WATCHED)
        assert hs.NOT_WATCHED_TEXT not in banner.state.text


def test_a_question_of_the_app_ends_the_step(rig: UiRig) -> None:
    started(rig)
    QMessageBox(parent=rig.window).show()
    assert ends(rig) == 1
    close_windows(rig)


# ---------------------------------------------------------------- the sizes


def fits(rig: UiRig, page: fs.FocusStepPage, size: tuple[int, int], name: str) -> None:
    """The page scrolls in one direction only, and no text is cut."""
    rig.window.resize(*size)
    process_events(6)
    assert rig.window.width() <= max(size[0], 1366), (name, size)
    assert rig.window.height() <= max(size[1], 768), (name, size)
    view = page.scroll.viewport()
    assert page.content.width() <= view.width(), (name, size)
    for widget in page.content.findChildren(QWidget):
        if widget.isVisible() and widget.width():
            left = widget.mapTo(page.content, widget.rect().topLeft()).x()
            assert left >= 0 and left + widget.width() <= view.width() + 1, (name, size, widget)
    for label in page.content.findChildren(QLabel):
        if label.isVisible() and label.wordWrap() and label.text():
            assert label.height() >= label.heightForWidth(label.width()), (name, size, label.text())
    for button in page.content.findChildren(ElidedButton):
        assert not (button.isVisible() and button.is_elided()), (name, size, button.text())
    for panel in page.panels.values():
        assert not panel.value.is_elided(), (name, size)


def assert_the_focus_page_is_complete(rig: UiRig) -> None:
    smallest = rig.window.minimumSizeHint().expandedTo(rig.window.minimumSize())
    small = (smallest.width(), smallest.height())
    sizes = [
        (max(w, small[0]), max(h, small[1]))
        for w, h in (small, (1366, 698), (1366, 768), (1920, 1080))
    ]

    def all_sizes(page: fs.FocusStepPage, name: str) -> None:
        for size in sizes:
            fits(rig, page, size, name)

    rig.window.show_step(StepKey.FOCUS)
    all_sizes(rig.window.focus_page, "no session")
    page = shown(rig)
    all_sizes(page, "before")
    rig.emit(tee_event(), armed(rig.proxy.now_ns()))
    all_sizes(page, "before, in an arm of the tee watcher")
    rig.emit(idle(rig.proxy.now_ns()), out.FocusEvent(1, True))
    all_sizes(page, "the end is not confirmed")
    rig.emit(out.FocusEvent(1, False))
    lit(rig, 40, a=reading(8431.0, "centre", "worse"), b=reading(206.0))
    all_sizes(page, "on")
    dark = core_light.CAMERA_DARK.format(cameras="A, B")
    rig.emit(light("on", f"{core_light.ON_TEXT} {dark}"))
    rig.clock.advance(5)
    rig.window.update_setup()
    all_sizes(page, "dark")
    rig.emit(light("off", NO_WAY, refused=fs.STEP), out.FocusEvent(1, False))
    all_sizes(page, "refused")
    rig.emit(out.BoardCaptureEvent(1, "move", "x"), armed(rig.proxy.now_ns(), step=fs.STEP))
    rig.window.focus_step.forget_end()
    all_sizes(page, "pictures of the board")
    rig.emit(out.BoardCaptureEvent(1, "off", "x"), idle(rig.proxy.now_ns()))
    save_board_values(rig.store, BoardValues())
    rig.emit(out.LinkStatus(1, False, False, "lost"), out.CameraStatus(1, "a", False, None, "x"))
    all_sizes(page, "missing")


def test_the_page_is_complete(rig: UiRig) -> None:
    """With letters of 1 em: ``fit_step_pages_without_fonts.py``."""
    assert_the_focus_page_is_complete(rig)


def test_the_first_view_has_what_the_user_needs(rig: UiRig) -> None:
    """Without a scroll at 1366 x 698: before the click the warning and the button, and during the
    step the values, the pictures and the buttons that end it."""
    page = shown(rig)
    rig.window.resize(1366, 698)
    process_events(6)

    def whole(widget: QWidget) -> bool:
        view = page.scroll.viewport()
        corner = widget.mapTo(view, widget.rect().bottomRight())
        return widget.isVisible() and view.rect().contains(corner)

    assert whole(page.eyes_label) and whole(page.caution_label) and whole(page.start_button)
    lit(rig, 40)
    process_events(6)
    for panel in page.panels.values():
        assert whole(panel.value) and whole(panel.bar) and whole(panel.best)
    assert whole(page.done_button) and whole(page.end_button) and whole(page.keep_label)


# ---------------------------------------------------------------- the real core


@pytest.fixture
def real(tmp_path: Path, no_health_limits: None) -> Iterator[EndToEnd]:  # noqa: F811
    """Stream mode; the watch flashes show the board."""
    poses = board_poses(1, seed=3)
    images = [i for _, i in FastBoardRenderer(calibration_rig()).pictures(poses, seed=1)][0]
    sim: SimSetup = make_sim_setup(seed=13, stream=SHUTTERS, calibration_images=images, proto=9)
    assert sim.stream_scenes is not None
    for camera, scene in sim.stream_scenes.items():
        scene.watch = (images[camera] * 0.3).astype(np.uint8)
    write_board(DEFAULT_BOARD, tmp_path)
    r = EndToEnd(tmp_path, sim)
    save_board_values(r.store, BoardValues(str(tmp_path / "board.json")))
    try:
        r.start_from_the_dialog()
        yield r
    finally:
        r.close()
        sim.close()
    assert not sim.server.controller.armed


def start_real(rig: EndToEnd) -> fs.FocusStepPage:
    rig.window.show_step(StepKey.FOCUS)
    page = rig.window.focus_page
    rig.wait(page.start_button.isEnabled, what="the button")
    page.start_button.click()
    rig.wait(lambda: word(page) == "on", what=f"the light ({page.state_label.text()})")
    return page


def r_arms(rig: EndToEnd) -> None:
    """R on the page Play arms for a shot: a normal arm, not one for a step."""
    rig.window.show_page(Page.PLAY)
    rig.wait(lambda: not rig.ctl.armed, what="the stop")
    rig.wait(lambda: rig.arm.can_arm and rig.arm.state == "idle", what="R operates again")
    rig.arm_with_r()
    assert rig.arm.step is None


def test_the_real_step(real: EndToEnd) -> None:
    rig = real
    # The start of the session ends with this line: no later line of it is in the count.
    rig.wait(lambda: "set camera_sync delay" in rig.sent(), what="the last line of the start")
    before = len(rig.sent())
    rig.window.show_step(StepKey.FOCUS)
    rig.settle(0.4)
    assert len(rig.sent()) == before and not rig.ctl.armed  # to show the page: nothing
    page = start_real(rig)
    rig.wait(
        lambda: all(p.picture.isVisible() for p in page.panels.values()), what="the two values"
    )
    assert all("board found" in p.source.text() for p in page.panels.values())
    lines = [x for x in rig.sent()[before:] if x.startswith(("set ", "ready", "stop", "ball"))]
    assert lines[: len(SETS)] == SETS and lines[len(SETS)].startswith("ready ")  # the gate first
    assert len(rig.arm_lines()) == 1 and rig.arm.step == fs.STEP
    # No trigger starts a shot.
    assert not rig.ctl.inject_shot("radar") and not rig.ctl.inject_shot("mic")
    gated = rig.ctl.gated_triggers
    rig.proxy.command(cmd.ManualTrigger())
    rig.wait(lambda: rig.ctl.gated_triggers > gated, what="the blocked manual trigger")
    assert rig.ctl.armed and not rig.ctl.gate_open
    assert rig.window.top_bar.banner.state.kind is HitKind.NOT_READY
    # R keeps the light; the user activity does not.
    rig.push_ready()
    assert rig.window.focus_step.held and word(page) == "on"
    page.done_button.click()
    rig.wait(lambda: not rig.ctl.armed, what="the end")
    rig.wait(lambda: rig.window.focus_step.state == "idle", what="the answer")
    assert rig.window.focus_step.done and not rig.window.history.summaries
    r_arms(rig)


@pytest.mark.parametrize(
    "way", ["tab", "Esc", "window", "minimised", "camera", "arm time", "fault", "end"]
)
def test_the_real_ways_out(real: EndToEnd, way: str, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = real
    commands: list[Any] = []
    send = rig.proxy.command

    def spy(command: Any) -> bool:
        commands.append(command)
        return send(command)

    monkeypatch.setattr(rig.proxy, "command", spy)
    page = start_real(rig)
    if way == "tab":
        rig.window.tab_bar.tabs[Page.PLAY].click()
    elif way == "Esc":
        rig.key(K.Key_Escape)
    elif way == "window":
        rig.window.profile_action.trigger()
    elif way == "minimised":
        rig.window.showMinimized()
    elif way == "camera":
        rig.proxy.events.camera_status.emit(out.CameraStatus(1, "a", False, None, "lost"))
    elif way == "arm time":
        with rig.ctl._lock:
            rig.ctl._arm_end_us = rig.ctl.clock.now_us()
    elif way == "fault":
        rig.ctl.inject_fault("test")
    else:
        page.end_button.click()
    rig.wait(lambda: not rig.window.focus_step.held, what="the end of the step")
    rig.wait(lambda: not rig.ctl.armed, what="the strobe is off")
    rig.settle(0.3)
    assert commands.count(END) == 1
    assert sum(isinstance(c, cmd.ArmForCalibration) for c in commands) == 1
    close_windows(rig)
    if way == "minimised":
        rig.window.showNormal()
        assert page.isVisible() and fs.R_TEXT in page.state_label.text()
    if way != "fault":
        r_arms(rig)


def test_the_real_end_of_the_session_and_the_next_one(real: EndToEnd) -> None:
    start_real(real)
    real.window.end_session()
    real.wait(lambda: real.proxy.state == "none", 30.0, "the end")
    assert not real.ctl.armed and real.window.focus_step.state == "idle"


def test_the_real_words_after_a_lost_link(real: EndToEnd, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = real
    page = start_real(rig)
    opened = TcpTransport.open

    def lost(_transport: Any) -> None:
        raise OSError("the port is not there")

    monkeypatch.setattr(TcpTransport, "open", lost)
    words: list[str] = []
    rig.window.focus_step.changed.connect(lambda: words.append(word(page)))
    rig.sim.server.disconnect()
    rig.wait(lambda: not rig.window.top_bar.link_status.connected, what="the lost link")
    rig.wait(lambda: not rig.window.focus_step.held, what="the end of the step")
    rig.settle(0.2)
    assert word(page) == "possibly on" and rig.ctl.armed and "off" not in words
    assert "cannot stop the strobe" in page.state_label.text()
    monkeypatch.setattr(TcpTransport, "open", opened)
    rig.wait(lambda: not rig.ctl.armed, what="the stop after the link is back")
    rig.wait(lambda: word(page) == "off", what="the confirmed stop")
    r_arms(rig)


def test_the_real_click_while_the_strobe_is_armed(real: EndToEnd) -> None:
    """A normal arm without a tee zone has no light and an open gate: the app stops it first. No
    arm of before goes on, and the light is not on without the closed gate."""
    rig = real
    rig.arm_with_r()
    rig.window.show_step(StepKey.FOCUS)
    page = rig.window.focus_page
    rig.wait(page.start_button.isEnabled, what="the button")
    stops = rig.sent().count("stop")
    page.start_button.click()
    rig.wait(lambda: rig.sent().count("stop") > stops, what="the stop of the old arm")
    rig.wait(lambda: word(page) in ("on", "refused"), what="the light, or the reason")
    if word(page) == "refused":
        rig.wait(lambda: not rig.ctl.armed and page.start_button.isEnabled(), what="off")
        rig.settle(1.1)
        page.start_button.click()
        rig.wait(lambda: word(page) == "on", what="the light")
    assert rig.ctl.armed and not rig.ctl.gate_open and rig.arm.step == fs.STEP


def test_the_real_arm_of_the_tee_watcher_goes_on(real: EndToEnd) -> None:
    rig = real
    config = TeeWatchConfig(
        zones={c: TeeZone(640, 400, 100) for c in "ab"},
        rotations={"a": 0, "b": 0},
        image_sizes=dict.fromkeys("ab", (1280, 800)),
    )
    rig.wait(lambda: not rig.arm.unconfirmed, what="the first stop")
    rig.proxy.command(cmd.SetTeeWatch(True, config))
    rig.wait(lambda: bool(getattr(rig.proxy.tee_event.config, "zones", None)), what="the zones")
    rig.arm_with_r()
    rig.wait(lambda: rig.ctl.watch_on, what="the watch flashes")
    lines = [x for x in rig.arm_lines() if x.startswith("ready 3")]
    page = start_real(rig)
    assert [x for x in rig.arm_lines() if x.startswith("ready 3")] == lines  # no second arm
    for _ in range(2):  # the second start of the step in the same arm shows the values too
        rig.wait(
            lambda: all(p.picture.isVisible() for p in page.panels.values()), what="the values"
        )
        page.end_button.click()
        rig.wait(lambda: rig.window.focus_step.state == "idle", what="the end")
        rig.settle(0.3)
        assert rig.ctl.armed and word(page) == "armed"
        assert "Push Stop (Esc)" in page.state_label.text()
        assert status.can_be_armed(rig.arm)
        rig.window.show_step(StepKey.PICTURES)
        rig.window.show_step(StepKey.FOCUS)
        assert fs.TEE_BEFORE_TEXT in page.state_label.text()
        page.start_button.click()
        rig.wait(lambda: word(page) == "on", what=f"the light ({page.state_label.text()})")
    rig.window.show_page(Page.PLAY)
    rig.settle(0.5)
    assert rig.ctl.armed and [x for x in rig.arm_lines() if x.startswith("ready 3")] == lines


def test_the_real_core_answers_the_end_late(
    real: EndToEnd, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The scenario of the review of #631: the core does the end after the time limit."""
    rig = real
    monkeypatch.setattr(fs, "END_ANSWER_MS", 100)
    page = start_real(rig)
    step = rig.window.focus_step
    step._timer.setInterval(100)
    old, go = core_board.BoardCaptureManager.set_focus, threading.Event()

    def slow(manager: Any, command: cmd.SetFocusStep) -> None:
        if not command.active:
            go.wait(10.0)
        old(manager, command)

    monkeypatch.setattr(core_board.BoardCaptureManager, "set_focus", slow)
    page.end_button.click()
    rig.wait(lambda: step.state == "late", what="the time limit")
    assert rig.ctl.armed and word(page) == "possibly on" and not page.start_button.isEnabled()
    page._start()
    assert step.state == "late"
    go.set()
    rig.wait(lambda: page.start_button.isEnabled() and not rig.ctl.armed, what="the end")
    page.start_button.click()
    rig.wait(lambda: word(page) in ("on", "refused"), what="the light")
    assert word(page) == "on" and step.held and rig.arm.step == fs.STEP
    rig.window.show_page(Page.PLAY)
    r_arms(rig)


def test_a_real_window_of_the_app_comes_to_the_front(real: EndToEnd) -> None:
    rig = real
    rig.window.browser_action.trigger()
    (window,) = windows(rig)
    rig.window.activateWindow()  # as the click of the user does
    process_events()
    page = start_real(rig)
    window.raise_()
    window.activateWindow()
    rig.wait(lambda: not rig.window.focus_step.held, what="the end of the step")
    rig.wait(lambda: not rig.ctl.armed, what="the strobe is off")
    rig.wait(lambda: fs.R_TEXT in page.state_label.text(), what="the text")
    window.close()


def test_the_real_pictures_of_the_board_use_the_arm(real: EndToEnd) -> None:
    """The core permits this sequence. (A window that comes to the front ends the step: here the
    command goes without the window.)"""
    rig = real
    page = start_real(rig)
    rig.proxy.command(cmd.StartBoardCapture(board=DEFAULT_BOARD))
    rig.wait(lambda: rig.window.focus_step.phase in fs.BUSY_PHASES, what="the pictures")
    rig.wait(lambda: fs.BOARD_ARMED_TEXT in page.state_label.text(), what="the text")
    assert rig.arm.step == fs.STEP and not rig.window.focus_step.loose
    assert fs.R_TEXT not in page.state_label.text() and "R now" not in page.state_label.text()
    assert fs.GATE_CLOSED_TEXT in page.state_label.text() and not rig.ctl.gate_open
    rig.proxy.command(cmd.EndBoardCapture(False))
    rig.wait(lambda: not rig.ctl.armed, what="the strobe is off")


def test_the_real_refusal_of_an_old_firmware(tmp_path: Path) -> None:
    sim = make_sim_setup(seed=13, tee_scene=True, proto=2)  # the trigger mode
    write_board(DEFAULT_BOARD, tmp_path)
    rig = EndToEnd(tmp_path, sim)
    save_board_values(rig.store, BoardValues(str(tmp_path / "board.json")))
    try:
        rig.start_from_the_dialog()
        rig.window.show_step(StepKey.FOCUS)
        page = rig.window.focus_page
        rig.wait(page.start_button.isEnabled, what="the button")
        page.start_button.click()
        rig.wait(lambda: word(page) == "refused", what="the refusal")
        rig.wait(lambda: rig.window.focus_step.state == "idle", what="the end")
        text = page.state_label.text()
        assert "0.5.0" in text and fs.NO_WAY_TEXT in text and not rig.arm_lines()
        r_arms(rig)
    finally:
        rig.close()
        sim.close()
