"""The step page "Camera calibration" (issue #637): ``ui/calibration_step.py`` with the fake core,
and with the real core, the simulated controller and the test cameras.

SAFETY: the button of this page arms the strobe while a person goes to the unit."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from test_calibration_calframes_e2e import SHUTTERS
from test_ui_camera_step import (  # noqa: F401
    LEAVES,
    LINK,
    close_windows,
    menu_actions,
    no_health_limits,
    windows,
)
from test_ui_end_to_end import EndToEnd
from test_ui_setup_steps import CAL, NO_CAL, TeeWatchConfig, TeeZone
from test_ui_top_bar import armed, idle
from ui_rig import UiRig, font_boxes, process_events

from flopshot.calibration.board import DEFAULT_BOARD, write_board
from flopshot.calibration.capture import CAPTURE_FORMAT
from flopshot.calibration.flash_pictures import (
    NO_BURST,
    NO_BURST_HELP,
    NO_WATCH,
    START_AGAIN,
    CameraPose,
)
from flopshot.calibration.folder import FolderSolve, folder_optics
from flopshot.calibration.result import Optics, Reason
from flopshot.core import board_capture as core_board
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import watch_light as core_light
from flopshot.core.board_capture import PAUSE_KEEPS, PAUSE_TEXT, STOP_TEXT
from flopshot.link.transport import TcpTransport
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import FastBoardRenderer, board_poses, calibration_rig, exact_result
from flopshot.ui import board_capture as bc
from flopshot.ui import calibration_step as cs
from flopshot.ui import focus_step as fs
from flopshot.ui import step_page
from flopshot.ui.board_settings import (
    HEIGHT_KEY,
    SPACING_KEY,
    BoardValues,
    OpticsValues,
    load_board_values,
    load_height_mm,
    load_optics,
    load_spacing_mm,
    save_optics,
)
from flopshot.ui.calibration_values import OPTICS_TEXT, UNLOCKED_TEXT
from flopshot.ui.fit import ElidedButton
from flopshot.ui.hit_state import HitKind
from flopshot.ui.main_window import Page
from flopshot.ui.setup_steps import StepKey

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key
VIEW = np.full((400, 640, 3), 90, dtype=np.uint8)
CAMERAS = {c: out.CameraStatus(1, c, True, "stream", "open") for c in "ab"}
FOCUS_END = cmd.SetFocusStep(False)
END = cmd.EndBoardCapture(False)
TAKE = cmd.StartBoardCapture(
    board=DEFAULT_BOARD,
    optics="provisional",
    optics_note="no IR filters, focus not locked",
    trigger="still",  # the default of the page (issue #665)
    camera_spacing_m=0.25,
    camera_height_m=0.0,
)
#: All that a click on a button that arms sends (issue #638).
ARM = [cmd.UserActivity(), cmd.ArmAndStartBoardCapture(TAKE)]
CONTINUE = [cmd.UserActivity(), cmd.ArmAndStartBoardCapture(replace(TAKE, resume=True))]
#: The start of the text of each refusal of the core.
NOT_STARTED = "Camera calibration not started:"


@pytest.fixture(scope="module")
def board_file(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One time: ``write_board`` also draws the pages for the printer."""
    folder = tmp_path_factory.mktemp("board")
    write_board(DEFAULT_BOARD, folder)
    return folder / "board.json"


def give_board(window: Any, path: Path) -> None:
    """As a user: the file in the field Board."""
    values = window.calibration_page.values
    values.board_edit.setText(str(path))
    values.commit()


@pytest.fixture
def rig(tmp_path: Path, board_file: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        give_board(r.window, board_file)
        yield r


def shown(rig: UiRig) -> cs.CalibrationStepPage:
    if not rig.proxy.running:
        rig.start()
        rig.emit(LINK, *CAMERAS.values(), idle(rig.proxy.now_ns()), NO_CAL)
    rig.window.show_step(StepKey.CAMERA_CALIBRATION)
    process_events()
    page = rig.window.calibration_page
    assert page.isVisible()
    return page


def light(state: str, text: str = "text", refused: str = "", **more: Any) -> out.WatchLightEvent:
    users = () if state == "off" else (cs.STEP,)
    return out.WatchLightEvent(1, state, users, text, refused, **more)  # type: ignore[arg-type]


def event(phase: str, **fields: Any) -> out.BoardCaptureEvent:
    fields.setdefault("text", f"text of {phase}")
    return out.BoardCaptureEvent(1, phase, **fields)  # type: ignore[arg-type]


def wait_event(phase: str = "off", **fields: Any) -> out.BoardCaptureEvent:
    return event(phase, start="waiting", text=core_board.WAIT_LIGHT, **fields)


def refusal(text: str = "the reason.", phase: str = "off", **fields: Any) -> out.BoardCaptureEvent:
    return event(phase, start="refused", text=f"{NOT_STARTED} {text}", **fields)


def clicked(rig: UiRig) -> cs.CalibrationStepPage:
    """After a click, before an answer."""
    page = shown(rig)
    rig.clear_sent()
    page.start_button.click()
    assert rig.fake_app.commands == ARM
    return page


def waiting(rig: UiRig) -> cs.CalibrationStepPage:
    """The core arms, and the light waits."""
    page = clicked(rig)
    rig.emit(wait_event(), light("waiting", core_light.STEP_TEXT))
    assert rig.fake_app.commands == ARM and rig.window.board_step.state == "arming"
    return page


def lit(rig: UiRig) -> cs.CalibrationStepPage:
    """The light is on, and the core did not tell yet that the pictures start."""
    page = waiting(rig)
    rig.emit(armed(rig.proxy.now_ns(), 280, step=cs.STEP), light("on"))
    assert rig.fake_app.commands == ARM and rig.window.board_step.state == "arming"
    return page


def taking(rig: UiRig, phase: str = "start", **fields: Any) -> cs.CalibrationStepPage:
    """The pictures are in work."""
    page = lit(rig)
    rig.emit(event("start"))
    if phase != "start" or fields:
        rig.emit(event(phase, **fields))
    assert rig.window.board_step.state == "idle"
    rig.clear_sent()
    return page


def in_phase(rig: UiRig, phase: str, **fields: Any) -> cs.CalibrationStepPage:
    """A phase of the core that the page did not start."""
    page = shown(rig)
    rig.emit(event(phase, **fields))
    rig.clear_sent()
    return page


def word(page: cs.CalibrationStepPage) -> str:
    return page.card.word_label.text()


def ends(rig: UiRig) -> list[Any]:
    return [c for c in rig.fake_app.commands if c in (FOCUS_END, END)]


def arms(commands: list[Any]) -> int:
    return sum(isinstance(c, cmd.ArmForCalibration | cmd.ArmAndStartBoardCapture) for c in commands)


def starts(commands: list[Any]) -> list[Any]:
    """The starts of the pictures that do not go with the arm: the page never sends one."""
    return [c for c in commands if isinstance(c, cmd.StartBoardCapture)]


def result(*reasons: Reason) -> Any:
    exact = exact_result(synthetic_camera_calibration(calibration_rig(), calibration_id="cam-x"))
    return replace(exact, reasons=reasons)


# ---------------------------------------------------------------- what sends a command


def test_the_page_sends_nothing_before_the_click(rig: UiRig) -> None:
    """Also not after an event of the light or of a start that waits."""
    rig.start()
    rig.clear_sent()
    page = shown(rig)
    for one in (
        light("waiting"),
        light("on"),
        out.FocusEvent(1, True),
        light("on"),
        light("off"),
        out.FocusEvent(1, False),
        event("off"),
        wait_event(),
        light("waiting"),
        light("on"),
        refusal(),
        light("off"),
        *CAMERAS.values(),
        idle(rig.proxy.now_ns()),
        armed(rig.proxy.now_ns()),
        idle(rig.proxy.now_ns()),
    ):
        rig.emit(one)
    rig.window.update_hit_state()  # as the timer of the countdown
    page.stored.refresh_button.click()
    for key in (K.Key_Space, K.Key_Return, K.Key_Enter):
        QTest.keyClick(rig.window.centralWidget(), key)
    rig.window.show_page(Page.PLAY)
    shown(rig)
    rig.window.show_page(Page.SETUP)
    process_events()
    assert rig.fake_app.commands == []


def test_the_click_sends_one_command_that_arms(rig: UiRig) -> None:
    """The user activity and the command of the core (issue #638), and nothing when the light
    comes: the core starts the pictures itself."""
    page = lit(rig)
    page.start_button.click()  # it is not there: a second click sends nothing
    page._start()
    rig.emit(light("on"), light("on", "again"), out.FocusEvent(1, True), light("on"))
    rig.emit(out.FocusEvent(1, False))
    assert rig.fake_app.commands == ARM and not page.start_button.isVisible()
    rig.emit(event("start"), light("on"), event("still"), light("on"))
    assert rig.fake_app.commands == ARM and word(page) == "on"


def test_the_page_waits_for_the_core_and_not_for_the_light(rig: UiRig) -> None:
    """Only ``BoardCaptureEvent`` ends the wait. Until then the user must not go to the unit."""
    page = clicked(rig)
    assert word(page) == "wait" and cs.STARTS_TEXT in page.state_label.text()
    rig.emit(wait_event())
    assert "The pictures start when the light" in page.state_label.text()
    rig.emit(light("waiting", core_light.STEP_TEXT), light("on"), event("off"), light("on"))
    assert word(page) == "wait" and rig.window.board_step.state == "arming"
    text = page.state_label.text()
    assert fs.WAIT_NOTE in text and "a trigger can still start a shot" in text
    assert "Do not go to the unit yet" in page.display.instruction.text()
    assert page.display.word.text() == "WAIT" and not page.start_button.isVisible()
    rig.emit(event("start"))
    assert word(page) == "on" and "GO TO THE UNIT" in page.display.word.text()
    assert rig.fake_app.commands == ARM


def test_a_click_that_did_not_go_waits_for_nothing(rig: UiRig, monkeypatch: Any) -> None:
    page = shown(rig)
    send = rig.proxy.command
    for lost in (cmd.UserActivity, cmd.ArmAndStartBoardCapture):
        with monkeypatch.context() as patch:
            patch.setattr(
                rig.proxy, "command", lambda c, lost=lost: not isinstance(c, lost) and send(c)
            )
            page.start_button.click()
        assert rig.window.board_step.state == "idle" and page.start_button.isEnabled()
    assert not arms(rig.fake_app.commands)


def test_the_button_and_the_complete_warning_are_there_before_the_click(rig: UiRig) -> None:
    page = shown(rig)
    assert page.start_button.isEnabled() and word(page) == "off"
    top = page.start_button.geometry().top()
    for label, text in (
        (page.caution_label, cs.CAUTION_TEXT),
        (page.eyes_label, cs.EYES_TEXT),
        (page.safety_label, bc.SAFETY_TEXT),
    ):
        assert label.isVisible() and label.text() == text and label.geometry().bottom() < top
    for part in ("arms the strobe", "immediately after the click", "calibration flashes", "100 mm"):
        assert part in cs.CAUTION_TEXT
    # The two sentences of docs/safety.md, section 2.5 ("the board" is the calibration target).
    assert "Do not put your head between the board and the unit." in bc.SAFETY_TEXT
    assert "Keep children and animals away." in bc.SAFETY_TEXT
    for text in (cs.START_BUTTON, cs.AGAIN_BUTTON, cs.CONTINUE_BUTTON):
        assert "this arms the strobe" in text


def test_the_buttons_take_no_keyboard_focus(rig: UiRig) -> None:
    page = shown(rig)
    for button in page.findChildren(ElidedButton):
        assert button.focusPolicy() is Qt.FocusPolicy.NoFocus, button.text()


WAYS: dict[str, Callable[[UiRig], object]] = {
    **LEAVES,
    "Back to Setup": lambda r: r.window.calibration_page.back_button.click(),
    "More camera settings": lambda r: r.window.on_setup_action(StepKey.FOCUS, "focus"),
    "Tee zones": lambda r: r.window.tee_zones_action.trigger(),
    "the end button": lambda r: r.window.calibration_page.end_button.click(),
    "close of the app": lambda r: r.window.close(),
}
STATES: dict[str, tuple[Callable[[UiRig], object], list[Any]]] = {
    "clicked": (clicked, [END]),
    "waiting": (waiting, [END]),
    "lit": (lit, [END]),
    "taking": (taking, [END]),
    "not of this page": (lambda r: in_phase(r, "move"), [END]),
    "paused": (lambda r: in_phase(r, "paused", can_continue=True), [END]),
    "failed": (lambda r: in_phase(r, "failed", can_continue=True), [END]),
    "done": (lambda r: in_phase(r, "done"), [END]),
}


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("state", STATES)
def test_each_way_out_ends_the_step_one_time(
    rig: UiRig, way: str, state: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("PySide6.QtGui.QDesktopServices.openUrl", lambda *_a: True)
    rig.window.log_dir = rig.data_root / "log"
    make, wanted = STATES[state]
    if state in cs.KEPT_PHASES and way != "the end button":
        wanted = []  # the core keeps the pictures, and the strobe is off
    make(rig)
    app, before = rig.fake_app, len(rig.fake_app.commands)
    WAYS[way](rig)
    process_events()
    rig.window.end_page_light()  # the next way out sends nothing more
    after = app.commands[before:]
    assert [c for c in after if c in (FOCUS_END, END)] == wanted
    assert not arms(after) and not starts(after)
    names = [type(c).__name__ for c in after if wanted or not isinstance(c, cmd.ReadSettings)]
    first = names.index(type(wanted[0]).__name__) if wanted else len(names)
    assert names[:first] in ([], ["Stop"], ["UserActivity"])
    close_windows(rig)
    rig.proxy.wait_worker(5.0)
    rig.window.close_after_end = False


@pytest.mark.parametrize("way", ["tab Play", "a question", "minimised"])
def test_no_way_out_sends_an_end_without_a_step(rig: UiRig, way: str) -> None:
    shown(rig)
    rig.clear_sent()
    WAYS[way](rig)
    process_events()
    assert ends(rig) == []
    close_windows(rig)


def test_a_way_out_cancels_the_start_that_waits_for_the_light(rig: UiRig) -> None:
    waiting(rig)
    rig.window.show_page(Page.PLAY)
    rig.emit(light("on"), light("on"))
    shown(rig)
    rig.emit(light("on"), refusal("the pictures were ended before the light was on."))
    assert rig.fake_app.commands == [*ARM, END]
    page = rig.window.calibration_page
    assert rig.window.board_step.state == "idle" and page.start_button.isEnabled()


def test_each_menu_action_that_shows_another_window_ends_the_step(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("PySide6.QtGui.QDesktopServices.openUrl", lambda *_a: True)
    rig.window.log_dir = rig.data_root / "log"
    rig.window.log_folder_action.setEnabled(True)
    seen = 0
    for action in menu_actions(rig.window.menuBar()):
        if action.text() in ("Quit", "End the session"):
            continue
        in_phase(rig, "move")
        action.trigger()
        process_events()
        away = bool(windows(rig)) or not rig.window.calibration_page.isVisible()
        if away or action is rig.window.log_folder_action:
            seen += 1
            assert ends(rig) == [END], action.text()
        close_windows(rig)
        rig.window.end_page_light()
        rig.emit(event("off"))
    assert seen >= 9


# ---------------------------------------------------------------- the end needs an answer


def test_an_end_without_an_answer_is_not_an_end(rig: UiRig) -> None:
    """SAFETY: else a new start is possible while the pictures of before still use the strobe."""
    page = taking(rig, "move")
    page.end_button.click()
    assert rig.fake_app.commands == [cmd.UserActivity(), END]
    assert word(page) == "wait" and not page.start_button.isEnabled()
    rig.window.board_step._timer.timeout.emit()
    for arm in (armed(rig.proxy.now_ns(), step=cs.STEP), idle(rig.proxy.now_ns())):
        rig.emit(arm, event("move"))
        assert word(page) == "possibly on" and page.state_label.text() == cs.LOOSE_TEXT
        assert not page.start_button.isVisible() and page.end_button.isVisible()
    page._start()
    rig.clear_sent()
    page.end_button.click()  # the end again
    assert rig.fake_app.commands == [cmd.UserActivity(), END]
    rig.window.board_step._timer.timeout.emit()
    rig.window.show_page(Page.PLAY)
    assert ends(rig) == [END, END]
    shown(rig)
    assert not page.start_button.isEnabled()
    rig.emit(event("off"), light("off"))
    assert word(page) == "off" and page.start_button.isEnabled()
    assert ends(rig) == [END, END] and not page.end_button.isVisible()


def test_the_end_of_the_wait_needs_an_answer(rig: UiRig) -> None:
    page = waiting(rig)
    page.end_button.click()
    rig.emit(event("off"), light("off"))  # not the answer to the click
    assert not page.start_button.isEnabled()
    rig.window.board_step._timer.timeout.emit()
    assert word(page) == "possibly on" and not page.start_button.isEnabled()
    rig.emit(refusal("the pictures were ended before the light was on."))
    assert page.start_button.isEnabled() and ends(rig) == [END]
    # The user ended it: this is no refusal.
    assert word(page) == "off" and cs.ENDED_TEXT in page.state_label.text()


def test_an_end_when_the_pictures_start_needs_the_two_answers(rig: UiRig) -> None:
    """The core starts the pictures before it has the end."""
    page = lit(rig)
    page.end_button.click()
    rig.emit(event("start"))
    assert not page.start_button.isEnabled() and rig.window.board_step.state == "ending"
    rig.emit(event("off"))
    assert page.start_button.isEnabled() and ends(rig) == [END]


def test_an_end_that_did_not_go_is_not_an_end(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    page = taking(rig)

    def fails(_command: Any) -> bool:
        raise ValueError("test")

    with monkeypatch.context() as patch:
        patch.setattr(rig.proxy, "command", fails)
        rig.window.board_step.release()
    rig.window.board_step._timer.timeout.emit()
    assert word(page) == "possibly on" and page.end_button.isVisible()


def test_a_late_event_of_the_step_before_does_not_end_the_new_one(rig: UiRig) -> None:
    page = taking(rig)
    page.end_button.click()
    rig.emit(event("off"), light("off", "ended"))
    rig.clear_sent()
    page.start_button.click()
    rig.emit(out.FocusEvent(1, False), light("off", "the end of before"), event("off"))
    assert rig.fake_app.commands == ARM and rig.window.board_step.state == "arming"
    rig.emit(wait_event(), light("on"), event("start"))
    assert rig.fake_app.commands == ARM and word(page) == "on"


def test_a_start_that_the_page_did_not_send_also_waits_for_its_answer(rig: UiRig) -> None:
    """For example of a script: a way out ends it, and the focus page does not start."""
    page = shown(rig)
    rig.clear_sent()
    rig.emit(wait_event(), light("waiting", core_light.STEP_TEXT))
    step = rig.window.board_step
    assert step.asked and step.state == "arming" and word(page) == "wait"
    rig.window.show_step(StepKey.FOCUS)
    assert rig.fake_app.commands == [END]
    rig.emit(light("off"), idle(rig.proxy.now_ns()))
    assert step.state == "ending" and not rig.window.focus_page.start_button.isEnabled()
    rig.emit(refusal("the pictures were ended before the light was on."))
    assert step.state == "idle" and rig.window.focus_page.start_button.isEnabled()
    assert rig.fake_app.commands == [END]


def test_a_way_out_without_a_core_waits_for_nothing(rig: UiRig, monkeypatch: Any) -> None:
    """The core is gone before the page gets the end of the session: no answer comes."""
    page = waiting(rig)
    step = rig.window.board_step
    with monkeypatch.context() as patch:
        patch.setattr(rig.proxy, "_state", "none")
        assert step.asked and rig.proxy.command(cmd.Stop()) is False
        page.hide()
        assert not step.asked and step.state == "idle" and not step._timer.isActive()
    assert rig.fake_app.commands == ARM


# ---------------------------------------------------------------- a click during the calculation


def after_continue(rig: UiRig) -> cs.CalibrationStepPage:
    page = in_phase(rig, "paused", can_continue=True, pictures=3)
    page.start_button.click()
    assert rig.fake_app.commands == CONTINUE and rig.window.board_step.asked
    return page


def test_continue_after_calculate_now_sends_nothing(rig: UiRig) -> None:
    page = in_phase(rig, "paused", can_continue=True, pictures=3)
    page.calculate_button.click()
    sent = list(rig.fake_app.commands)
    page.start_button.click()
    page._start()
    assert rig.fake_app.commands == sent and not arms(sent)
    assert rig.window.board_step.state == "idle" and not rig.window.board_step.asked
    rig.emit(event("calculating"), event("failed", can_continue=True, pictures=3))
    page.start_button.click()
    assert rig.fake_app.commands == [*sent, *CONTINUE]


@pytest.mark.parametrize("leave", [False, True])
def test_the_calculation_is_the_answer_to_a_click(rig: UiRig, leave: bool) -> None:
    """The core does nothing with the command, and it tells its state one more time."""
    page = after_continue(rig)
    step = rig.window.board_step
    if leave:
        page.end_button.click()
    now = rig.proxy.now_ns()
    rig.emit(replace(event("calculating"), t_ns=now))  # the calculation starts
    assert step.asked and step.state == ("ending" if leave else "arming")
    rig.emit(replace(event("calculating"), t_ns=now))
    assert not step.asked and step.state == "idle" and not step.refused
    assert word(page) == "off" and page.state_label.text() == cs.CALCULATING_TEXT
    assert not page.start_button.isVisible()
    rig.emit(event("failed", can_continue=True, pictures=3))
    assert page.start_button.isEnabled() and arms(rig.fake_app.commands) == 1


def test_an_old_event_of_the_calculation_is_not_the_answer(rig: UiRig) -> None:
    """SAFETY: the calculation is over when the core gets the click, thus the core arms."""
    page = after_continue(rig)
    step = rig.window.board_step
    old = step._asked_ns - 1
    kept = {"can_continue": True, "pictures": 3}
    calculating = replace(event("calculating"), t_ns=old)
    for item in (calculating, calculating, replace(event("failed", **kept), t_ns=old)):
        rig.emit(item)
        assert step.asked and step.state == "arming" and word(page) == "wait"
        assert not page.start_button.isVisible()
    rig.emit(wait_event("failed", **kept), light("waiting", core_light.STEP_TEXT))
    assert step.asked and word(page) == "wait"
    rig.clear_sent()
    rig.window.show_page(Page.PLAY)  # a way out ends the arm
    assert rig.fake_app.commands == [cmd.Stop()]


# ---------------------------------------------------------------- a refusal, the light, a camera


def test_a_refused_arm_shows_the_reason_of_the_core(rig: UiRig) -> None:
    """The core ended the start: the page sends nothing after it."""
    page = clicked(rig)
    text = f"The reason. {cs.CORE_AGAIN}"
    rig.emit(wait_event(), light("off", text, cs.STEP), refusal(text))
    assert rig.fake_app.commands == ARM and word(page) == "refused"
    for part in ("The reason.", cs.AGAIN_BUTTON):
        assert part in page.state_label.text()
    assert page.start_button.isEnabled() and not page.display.isVisible()


#: What the core tells for each cancel before the light (``tests/test_calibration_arms_start.py``).
REASONS = (
    "no light of the watch flashes in 20 s.",
    "Camera B is not connected.",
    "The light of the watch flashes ended: the link to the controller is lost.",
)


@pytest.mark.parametrize("reason", REASONS)
def test_a_cancel_of_the_core_in_the_wait_is_a_refusal(rig: UiRig, reason: str) -> None:
    """The page tells the reason, and never "off" before the arm of the click ended."""
    page = lit(rig)
    rig.emit(refusal(reason))
    assert word(page) == "possibly on" and not page.start_button.isEnabled()
    assert reason in page.state_label.text() and cs.DOUBT_TEXT in page.state_label.text()
    rig.emit(stopping(rig), light("off", "Ended. " + cs.STOP_DOUBT, possibly_on=True))
    assert word(page) == "possibly on" and not page.start_button.isEnabled()
    rig.emit(light("off", "Ended."), idle(rig.proxy.now_ns()))
    assert word(page) == "refused" and page.start_button.isEnabled()
    assert reason in page.state_label.text() and rig.fake_app.commands == ARM


def test_a_refusal_before_the_arm_state_is_not_the_end_of_the_arm(rig: UiRig) -> None:
    """The arm command is possibly on its way: the light still waits for the core."""
    page = waiting(rig)
    rig.emit(refusal(REASONS[0]))
    assert word(page) == "possibly on" and not page.start_button.isEnabled()
    rig.emit(light("off", "Ended."))
    assert word(page) == "refused" and page.start_button.isEnabled()


def test_the_end_of_a_refused_arm_changes_the_page(rig: UiRig) -> None:
    """The arm state is the last event: no other one comes after it."""
    page = lit(rig)
    rig.emit(refusal(REASONS[0]), light("off", "Ended."))
    assert rig.window.board_step.refused_arm and word(page) == "possibly on"
    changes: list[bool] = []
    rig.window.board_step.changed.connect(lambda: changes.append(page.step.refused_arm))
    rig.emit(idle(rig.proxy.now_ns()))
    assert changes == [False]
    assert word(page) == "refused" and page.start_button.isEnabled()


@pytest.mark.parametrize("phase", ["paused", "failed"])
def test_a_refusal_keeps_the_pictures(rig: UiRig, phase: str) -> None:
    page = in_phase(rig, phase, can_continue=True)
    page.start_button.click()
    rig.emit(wait_event(phase, can_continue=True), light("off", "The reason.", cs.STEP))
    rig.emit(refusal("The reason.", phase, can_continue=True))
    assert rig.fake_app.commands == CONTINUE and word(page) == "refused"
    assert page.start_button.text() == cs.CONTINUE_BUTTON and page.start_button.isEnabled()
    assert page.calculate_button.isVisible() and page.end_button.isVisible()


def test_a_lost_camera_ends_the_pictures_one_time(rig: UiRig) -> None:
    page = taking(rig)
    rig.emit(LOST, LOST)
    assert ends(rig) == [END]
    rig.emit(event("off"), *CAMERAS.values())
    assert ends(rig) == [END] and "Camera B is not connected" in page.state_label.text()
    assert page.start_button.isEnabled() and not arms(rig.fake_app.commands)


@pytest.mark.parametrize("state", ["clicked", "waiting", "lit"])
def test_a_lost_camera_in_the_wait_needs_no_command(rig: UiRig, state: str) -> None:
    """The core cancels the start and tells it."""
    STATES[state][0](rig)
    rig.emit(LOST, LOST)
    page = rig.window.calibration_page
    assert rig.fake_app.commands == ARM and word(page) == "wait"
    rig.emit(refusal(REASONS[1]), light("off"), idle(rig.proxy.now_ns()))
    assert word(page) == "refused" and REASONS[1] in page.state_label.text()
    assert not page.start_button.isEnabled()  # the list tells that the camera is missing
    rig.emit(*CAMERAS.values())
    assert page.start_button.isEnabled() and rig.fake_app.commands == ARM


def test_a_lost_camera_keeps_the_pictures_of_a_pause(rig: UiRig) -> None:
    page = in_phase(rig, "paused", can_continue=True)
    rig.emit(out.CameraStatus(1, "b", False, None, "lost"))
    assert ends(rig) == [] and not page.start_button.isEnabled()
    assert "Camera B" in page.conditions_label.text()


# ---------------------------------------------------------------- a start after a pause (#642)


def stopping(rig: UiRig) -> out.ArmState:
    """The core has the stop, and the controller did not confirm it."""
    return replace(armed(rig.proxy.now_ns(), unconfirmed=True), state="stopped")


def confirm_stop(rig: UiRig) -> None:
    rig.emit(stopping(rig), idle(rig.proxy.now_ns()))


def continued(rig: UiRig, phase: str = "paused", start: bool = False) -> cs.CalibrationStepPage:
    """A click on "Continue", and the light waits (``start``: it is on)."""
    page = in_phase(rig, phase, can_continue=True, pictures=3)
    page.start_button.click()
    rig.emit(wait_event(phase, can_continue=True, pictures=3))
    rig.emit(light("waiting", core_light.STEP_TEXT))
    if start:
        rig.emit(armed(rig.proxy.now_ns(), step=cs.STEP), light("on"))
    assert rig.fake_app.commands == CONTINUE
    rig.clear_sent()
    assert rig.window.board_step.state == "arming" and word(page) == "wait"
    return page


def kept_refusal(text: str = "the reason.") -> out.BoardCaptureEvent:
    return refusal(text, "paused", can_continue=True, pictures=3)


LOST = out.CameraStatus(1, "b", False, None, "lost")


@pytest.mark.parametrize("start", [False, True])
@pytest.mark.parametrize("phase", ["paused", "failed"])
def test_a_lost_camera_after_continue(rig: UiRig, phase: str, start: bool) -> None:
    """SAFETY: the core ends the arm of the step (#642). The page shows no "off" and no new start
    before the controller confirmed it, and it sends no second Stop."""
    page = continued(rig, phase, start)
    rig.emit(LOST, LOST, refusal(REASONS[1], phase, can_continue=True, pictures=3))
    assert word(page) == "possibly on" and not page.start_button.isEnabled()
    rig.emit(stopping(rig), light("off", "Ended. " + cs.STOP_DOUBT, possibly_on=True))
    assert word(page) == "possibly on" and page.display.instruction.text() == bc.DOUBT_TEXT
    rig.emit(idle(rig.proxy.now_ns()), light("off", "Ended."))
    assert word(page) == "refused" and rig.window.board_step.state == "idle"
    assert REASONS[1] in page.state_label.text() and not page.start_button.isEnabled()
    rig.emit(*CAMERAS.values())
    assert page.start_button.text() == cs.CONTINUE_BUTTON and page.start_button.isEnabled()
    assert rig.fake_app.commands == []


def test_a_stop_without_an_answer_is_possibly_on(rig: UiRig) -> None:
    page = continued(rig)
    rig.window.board_step.leave()
    assert rig.fake_app.commands == [cmd.Stop()]
    rig.emit(kept_refusal())
    rig.window.board_step._timer.timeout.emit()
    rig.emit(idle(rig.proxy.now_ns()), *CAMERAS.values())  # the core did not show the stop
    assert word(page) == "possibly on" and not page.start_button.isEnabled()
    assert page.state_label.text() == cs.LOOSE_TEXT and page.end_button.isVisible()
    rig.clear_sent()
    page.end_button.click()  # "End without a result": no activity before a Stop
    assert rig.fake_app.commands == [cmd.Stop(), END]
    confirm_stop(rig)
    assert rig.window.board_step.state == "ending"
    rig.emit(event("off"), light("off"))
    assert word(page) == "off" and page.start_button.isEnabled()


def test_a_start_without_an_answer_gets_the_stop_again(rig: UiRig) -> None:
    """The strobe is off, but the core did not tell the end of the start: a way out cancels it one
    more time."""
    page = continued(rig)
    rig.window.board_step.leave()
    confirm_stop(rig)
    rig.window.board_step._timer.timeout.emit()
    assert word(page) == "possibly on" and not page.start_button.isEnabled()
    rig.window.board_step.leave()
    assert rig.fake_app.commands == [cmd.Stop(), cmd.Stop()]
    rig.emit(kept_refusal())
    confirm_stop(rig)
    assert rig.window.board_step.state == "idle" and page.start_button.isEnabled()


SHOWS = [way for way in WAYS if way not in ("the end button", "end of the session")]


@pytest.mark.parametrize("way", [w for w in SHOWS if w != "close of the app"])
@pytest.mark.parametrize("state", ["idle", "armed", "waiting", "lit"])
def test_a_way_out_in_a_pause_keeps_the_pictures(
    rig: UiRig, way: str, state: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The strobe is off after it. When the page shows again, only the click continues."""
    monkeypatch.setattr("PySide6.QtGui.QDesktopServices.openUrl", lambda *_a: True)
    rig.window.log_dir = rig.data_root / "log"
    if state in ("idle", "armed"):
        in_phase(rig, "paused", can_continue=True, pictures=3)
        wanted: list[Any] = []
        if state == "armed":  # for example an arm of the tee watcher
            rig.emit(armed(rig.proxy.now_ns()))
            wanted = [cmd.Stop()]
    else:
        continued(rig, start=state == "lit")
        wanted = [cmd.Stop()]
    WAYS[way](rig)
    process_events()
    rig.window.end_page_light()
    rig.window.board_step.leave()
    assert [c for c in rig.fake_app.commands if c in (cmd.Stop(), *wanted, END)] == wanted
    rig.emit(light("on"))  # late: it starts nothing
    if state in ("waiting", "lit"):
        rig.emit(kept_refusal("the app sent 'stop' (user)."))
    if wanted:
        assert rig.window.board_step.state == "ending"
        confirm_stop(rig)
    rig.emit(light("off"))
    assert rig.window.board_step.state == "idle"
    close_windows(rig)
    rig.clear_sent()
    rig.window.showNormal()
    page = shown(rig)
    assert rig.fake_app.commands == [] and word(page) == "off"
    assert page.display.word.text() == "PAUSED" and "pictures: 3" in page.display.details.text()
    assert page.start_button.text() == cs.CONTINUE_BUTTON and page.start_button.isEnabled()
    assert page.calculate_button.isVisible() and page.end_button.isVisible()
    page.start_button.click()
    rig.emit(wait_event("paused", can_continue=True), light("on"))
    assert rig.fake_app.commands == CONTINUE


def test_only_the_end_button_drops_the_pictures_of_a_pause(rig: UiRig) -> None:
    page = in_phase(rig, "paused", can_continue=True)
    rig.window.show_page(Page.PLAY)
    assert rig.fake_app.commands == []
    for count in (1, 2):  # one message for each way out
        told = [t for t in rig.window.messages.entries() if cs.LEFT_KEPT_TEXT in str(t)]
        assert len(told) == count
        page = shown(rig)
        if count == 1:
            rig.window.show_page(Page.PLAY)
    page.end_button.click()
    assert rig.fake_app.commands == [cmd.UserActivity(), END]


def test_a_way_out_after_the_stop_of_the_user_leaves_no_pause(rig: UiRig) -> None:
    """The first start was on its way: without pictures there is nothing to keep."""
    lit(rig)
    rig.window.send_stop()
    rig.window.show_page(Page.PLAY)
    assert ends(rig) == [END]


def test_continue_while_the_core_examines_the_last_pose(rig: UiRig) -> None:
    """The core refuses it before the arm. The page shows each reason as it is."""
    page = in_phase(rig, "paused", can_continue=True, pictures=4)
    rig.emit(idle(rig.proxy.now_ns()))
    other = "Camera B is not connected."
    for why in (core_board.EXAMINES, other, other):  # the same one again is still this reason
        rig.clear_sent()
        page.start_button.click()
        assert "Do not go to the unit" in page.state_label.text() and word(page) == "wait"
        assert why not in page.state_label.text()
        rig.emit(refusal(why, "paused", can_continue=True, pictures=4))
        text = page.state_label.text()
        assert word(page) == "refused" and f"{NOT_STARTED} {why}" in text
        assert page.start_button.text() == cs.CONTINUE_BUTTON and page.start_button.isEnabled()
        assert rig.fake_app.commands == CONTINUE


def test_a_fault_keeps_the_pictures(rig: UiRig) -> None:
    """The window of a fault opens by itself, not by a click of the user."""
    page = taking(rig, "move")
    fault = replace(idle(rig.proxy.now_ns()), state="fault", can_arm=False)
    rig.emit(armed(rig.proxy.now_ns(), step=cs.STEP), out.FaultRaised(1, "test", False))
    process_events()
    assert rig.fake_app.commands == [cmd.Stop()] and rig.window.board_step.state == "ending"
    rig.emit(fault, event("paused", can_continue=True), light("off"))
    assert rig.window.board_step.state == "idle" and cs.FAULT_TEXT in page.state_label.text()
    assert rig.window.fault_window is not None
    rig.window.fault_window.close_button.click()
    rig.emit(idle(rig.proxy.now_ns()))
    assert ends(rig) == [] and page.isVisible()
    assert page.start_button.text() == cs.CONTINUE_BUTTON and page.start_button.isEnabled()


@pytest.mark.parametrize("pause", [False, True])
def test_a_fault_in_the_wait_ends_the_start(rig: UiRig, pause: bool) -> None:
    """The pictures of a pause stay."""
    page = continued(rig) if pause else waiting(rig)
    rig.clear_sent()
    fault = replace(idle(rig.proxy.now_ns()), state="fault", can_arm=False)
    rig.emit(armed(rig.proxy.now_ns(), step=cs.STEP), out.FaultRaised(1, "test", False))
    process_events()
    step = rig.window.board_step
    assert rig.fake_app.commands == [cmd.Stop() if pause else END] and step.state == "ending"
    reason = "The light ended: a fault."
    rig.emit(fault, kept_refusal(reason) if pause else refusal(reason), light("off"))
    assert step.state == "idle" and not step.asked and step.can_continue is pause
    assert cs.FAULT_TEXT in page.state_label.text()
    assert len(rig.fake_app.commands) == 1


@pytest.mark.parametrize("pause", [False, True])
@pytest.mark.parametrize("start", [False, True])
def test_the_stop_of_the_user_cancels_the_start(rig: UiRig, start: bool, pause: bool) -> None:
    """The light is possibly on its way to the page. It is no refusal, and R is not the next
    step."""
    if pause:
        page = continued(rig, start=start)
    else:
        page = lit(rig) if start else waiting(rig)
        rig.clear_sent()
    rig.window.send_stop()
    assert rig.fake_app.commands == [cmd.Stop()]
    rig.emit(armed(rig.proxy.now_ns(), step=cs.STEP), light("on"), light("on", "again"))
    reason = "The light ended: the app sent 'stop' (user). Then push Ready (R)."
    rig.emit(kept_refusal(reason) if pause else refusal(reason))
    assert word(page) == "wait" and not page.start_button.isEnabled()
    confirm_stop(rig)
    rig.emit(light("off", "Ended: Stop."))
    assert rig.fake_app.commands == [cmd.Stop()]
    text = page.state_label.text()
    assert word(page) == "off" and cs.USER_STOP_TEXT in text and "push Ready" not in text
    assert page.start_button.isEnabled()


def test_the_stop_of_the_user_during_the_pictures_is_a_pause(rig: UiRig) -> None:
    """The core started the pictures before it got the Stop, then it makes a pause."""
    page = lit(rig)
    rig.window.send_stop()
    rig.emit(event("start"))
    confirm_stop(rig)
    assert rig.window.board_step.state == "ending"
    rig.emit(event("paused", can_continue=True), light("off"))
    assert rig.window.board_step.state == "idle" and page.start_button.isEnabled()
    assert ends(rig) == []


# ---------------------------------------------------------------- the words of the strobe


def test_a_refusal_tells_the_state_of_the_strobe(rig: UiRig) -> None:
    page = clicked(rig)
    rig.emit(light("off", "The reason.", cs.STEP), refusal("The reason."))
    assert word(page) == "refused" and cs.ARMED_NOW_TEXT not in page.state_label.text()
    rig.emit(armed(rig.proxy.now_ns()))
    assert word(page) == cs.REFUSED_ARMED_WORD and page.start_button.isEnabled()
    for part in ("The reason.", cs.ARMED_NOW_TEXT, cs.BEFORE_TEXT):
        assert part in page.state_label.text()
    rig.emit(armed(rig.proxy.now_ns(), unconfirmed=True))
    assert word(page) == "possibly on" and not page.start_button.isEnabled()
    assert "The reason." in page.state_label.text() and cs.DOUBT_TEXT in page.state_label.text()
    rig.emit(idle(rig.proxy.now_ns()))
    assert word(page) == "refused" and page.start_button.isEnabled()


def test_r_starts_no_shot_in_a_pause(rig: UiRig) -> None:
    """The core holds the ball gate closed in a pause, also in an arm of the user."""
    page = in_phase(rig, "paused", can_continue=True)
    now = rig.proxy.now_ns()
    for arm in (armed(now), idle(now), replace(armed(now), can_arm=False)):
        rig.emit(arm)
        text = page.state_label.text()
        assert "arms for a shot" not in text
        assert "keeps the ball gate closed until you end this step" in text or not arm.can_arm
        assert (fs.STILL_ARMED_NO_R_TEXT in text) is arm.armed
    rig.emit(event("done"), armed(now))  # possibly the arm from before the result
    assert "arms for a shot" not in page.state_label.text()
    rig.emit(event("off"), idle(now))
    assert fs.R_TEXT in page.state_label.text() or cs.BEFORE_TEXT in page.state_label.text()


def test_a_lost_link_is_never_off(rig: UiRig) -> None:
    page = taking(rig, "move")
    now = rig.proxy.now_ns()
    rig.emit(armed(now, step=cs.STEP), light("on"))
    assert word(page) == "on"
    rig.emit(out.LinkStatus(1, False, False, "lost"), armed(now, unconfirmed=True))
    assert word(page) == "possibly on" and page.state_label.text() == fs.LOST_TEXT
    rig.emit(event("paused", can_continue=True), light("off", "x", possibly_on=True))
    assert word(page) == "possibly on" and not page.start_button.isEnabled()


def test_the_unconfirmed_stop_is_possibly_on(rig: UiRig) -> None:
    page = taking(rig)
    page.end_button.click()
    doubt = armed(rig.proxy.now_ns(), unconfirmed=True)
    rig.emit(doubt, light("off", "Ended. " + cs.STOP_DOUBT, possibly_on=True), event("off"))
    assert word(page) == "possibly on" and not page.start_button.isEnabled()
    rig.emit(light("off"), idle(rig.proxy.now_ns()))
    assert word(page) == "off" and fs.R_TEXT in page.state_label.text()
    assert page.start_button.isEnabled()


def test_a_pause_with_an_unconfirmed_stop_does_not_start_again(rig: UiRig) -> None:
    """The link is good, but the controller did not confirm the stop: found in a screenshot."""
    page = taking(rig, "move")
    doubt = light("off", "Ended. " + cs.STOP_DOUBT, possibly_on=True)
    text = f"Camera calibration paused: {PAUSE_TEXT} {PAUSE_KEEPS}"  # as the core tells it
    paused = replace(event("paused", can_continue=True), text=text)
    rig.emit(armed(rig.proxy.now_ns(), unconfirmed=True), doubt, paused)
    assert word(page) == "possibly on" and not page.start_button.isEnabled()
    assert page.display.instruction.text() == bc.DOUBT_TEXT  # large: a person is at the unit
    rig.clear_sent()
    page.start_button.click()
    assert rig.sent() == [] and page.end_button.isEnabled()
    rig.emit(light("off"), idle(rig.proxy.now_ns()))
    assert word(page) == "off" and page.start_button.isEnabled()
    assert page.display.instruction.text() == text


def test_push_stop_shows_only_while_the_strobe_is_armed(rig: UiRig) -> None:
    """The end of the pictures ends the arm of the step: "Push Stop" of the core is then late."""
    page = taking(rig, "move")
    now = rig.proxy.now_ns()
    text = f"The app calculates. {STOP_TEXT} Then go on."
    rig.emit(armed(now), replace(event("calculating"), text=text))
    assert page.display.instruction.text() == text
    rig.emit(idle(now))
    assert page.display.instruction.text() == "The app calculates. Then go on."


def test_r_only_when_the_core_permits_it(rig: UiRig) -> None:
    now = rig.proxy.now_ns() if rig.proxy.running else 10**9
    page = in_phase(rig, "paused", can_continue=True)
    rig.emit(idle(now, "End the camera calibration or set a tee zone. Then push R."))
    assert fs.NO_R_TEXT in page.state_label.text() and fs.R_TEXT not in page.state_label.text()
    page.end_button.click()
    rig.emit(event("off", text="Camera calibration ended."), idle(now, "The reason."))
    assert f"{fs.NO_R_TEXT} The reason." in page.state_label.text()
    rig.emit(idle(now))
    assert fs.R_TEXT in page.state_label.text()


def test_the_arm_of_the_tee_watcher_goes_on(rig: UiRig) -> None:
    page = taking(rig, "move")
    page.end_button.click()
    rig.emit(event("off"), light("off"), armed(rig.proxy.now_ns()))
    assert word(page) == "armed" and fs.STILL_ARMED_TEXT in page.state_label.text()


def test_less_than_a_minute_tells_to_push_r(rig: UiRig) -> None:
    page = taking(rig, "move")
    rig.emit(light("on"), armed(rig.proxy.now_ns(), 45, step=cs.STEP))
    assert page.keep_label.isVisible() and "45 s" in page.keep_label.text()
    rig.emit(armed(rig.proxy.now_ns(), 200, step=cs.STEP))
    assert not page.keep_label.isVisible() and rig.sent() == []


def test_only_esc_operates_while_a_field_has_the_focus(rig: UiRig) -> None:
    page = shown(rig)
    for field in (
        page.values.board_edit,
        page.values.square_spin,
        page.values.pose_spin,
        page.values.optics_combo,
        page.folder.folder_edit,
        page.folder.report,
    ):
        field.setFocus()
        assert QApplication.focusWidget() is field
        rig.clear_sent()
        for key in (K.Key_R, K.Key_Return, K.Key_1):
            QTest.keyClick(field, key)
        assert rig.sent() == [], field.objectName()
        QTest.keyClick(field, K.Key_Escape)
        process_events()
        assert rig.sent() == ["Stop"] and rig.window.centralWidget().hasFocus()


# ---------------------------------------------------------------- one page and the other


def test_the_focus_step_and_this_step_do_not_overlap(rig: UiRig) -> None:
    rig.window.show_step(StepKey.FOCUS)
    shown(rig)
    rig.window.show_step(StepKey.FOCUS)
    focus = rig.window.focus_page
    rig.clear_sent()
    focus.start_button.click()
    rig.emit(out.FocusEvent(1, True), light("on"))
    page = shown(rig)
    assert ends(rig) == [FOCUS_END]  # the page Focus hides
    assert not page.start_button.isEnabled() and cs.FOCUS_BUSY_TEXT in page.conditions_label.text()
    texts = rig.window.messages.entries()
    assert any(fs.LEFT_TEXT in str(t) for t in texts)
    page._start()
    assert ends(rig) == [FOCUS_END] and arms(rig.fake_app.commands) == 1
    rig.emit(out.FocusEvent(1, False), light("off"))
    assert page.start_button.isEnabled()
    # And back: the light of this page is not a focus step of the other page.
    rig.clear_sent()
    page.start_button.click()
    rig.emit(wait_event(), armed(rig.proxy.now_ns(), step=cs.STEP), light("waiting"))
    assert not rig.window.focus_step.loose
    rig.window.show_step(StepKey.FOCUS)
    assert ends(rig) == [END] and not focus.start_button.isEnabled()
    focus._start()
    assert arms(rig.fake_app.commands) == 1
    rig.emit(refusal("the pictures were ended before the light was on."))
    assert not rig.window.focus_step.loose  # the last arm state is of the start that ended
    rig.emit(idle(rig.proxy.now_ns()), light("off"))
    assert focus.start_button.isEnabled() and ends(rig) == [END]


def test_a_focus_step_without_a_confirmed_end_blocks_this_page(rig: UiRig) -> None:
    page = shown(rig)
    rig.emit(out.FocusEvent(1, True))  # the page did not start it
    assert word(page) == "possibly on" and page.state_label.text() == cs.FOCUS_LOOSE_TEXT
    assert page.end_button.isVisible() and not page.start_button.isEnabled()
    rig.clear_sent()
    page.end_button.click()
    assert rig.fake_app.commands == [cmd.UserActivity(), FOCUS_END]
    rig.emit(out.FocusEvent(1, False))
    assert word(page) == "off" and page.start_button.isEnabled()


def test_the_buttons_between_the_two_pages(rig: UiRig) -> None:
    page = shown(rig)
    rig.clear_sent()
    page.focus_button.click()
    assert rig.window.step_page is StepKey.FOCUS
    rig.window.focus_page.board_button.click()
    assert rig.window.step_page is StepKey.CAMERA_CALIBRATION and rig.sent() == []


# ---------------------------------------------------------------- the display


def test_the_display_of_the_cycle(rig: UiRig) -> None:
    page = shown(rig)
    assert not page.display.isVisible() and page.values.isVisible()
    page.start_button.click()
    assert page.display.word.text() == "WAIT"
    assert "Do not go to the unit yet" in page.display.instruction.text()
    rig.emit(wait_event(), light("on"))
    end = rig.proxy.now_ns() + 3_000_000_000
    rig.emit(event("start", phase_end_ns=end, pairs_wanted=20))
    view = page.display
    assert view.word.text() == "GO TO THE UNIT  3" and not page.values.isVisible()
    rig.clock.advance(1.0)
    view._timer.timeout.emit()
    assert view.word.text() == "GO TO THE UNIT  2"
    rig.emit(event("still", phase_end_ns=end, pairs_wanted=20))
    assert view.word.text().startswith("HOLD STILL") and view.word.font().pixelSize() >= 50
    poses = {
        "a": CameraPose(True, 60, "board found, 60 corners", VIEW),
        "b": CameraPose(False, 0, "board not found", VIEW),
    }
    rig.emit(
        event(
            "move",
            text="Move the board. Next: camera A: tilt the board.",
            pose_good=False,
            pose_text="NOT USED: no camera found the board.",
            cameras=poses,
            pictures=3,
            pairs=2,
            poses=5,
            pairs_wanted=20,
            unchecked=1,
            missing=("one", "two", "three", "four"),
        )
    )
    assert view.word.text() == "MOVE" and "tilt the board" in view.instruction.text()
    assert view.pose.text() == "NOT USED: no camera found the board."
    assert view.pose.font().pixelSize() >= 22 and view.count.font().pixelSize() >= 18
    assert "2 of 20" in view.count.text() and view.progress.value() == 2
    for part in ("Good pictures: 3", "Poses: 5", "Movement not known: 1"):
        assert part in view.details.text()
    assert "- three" in view.missing.text() and "(and 1 more)" in view.missing.text()
    assert view.panels["b"].text.text() == "board not found"
    assert not view.panels["a"].picture.pixmap().isNull()


def test_the_beeps(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    beeps: list[int] = []

    def later(ms: int, _owner: Any, call: Any) -> None:
        if call == bc.QApplication.beep:  # not the places of the page
            beeps.append(ms)

    monkeypatch.setattr(bc.QTimer, "singleShot", later)
    in_phase(rig, "still")
    in_phase(rig, "still")
    assert beeps == [0]
    in_phase(rig, "move")
    assert beeps == [0, 0, 200]


def test_a_pause_offers_to_continue_and_to_calculate(rig: UiRig) -> None:
    page = in_phase(rig, "paused", can_continue=True, pictures=4)
    assert page.start_button.text() == cs.CONTINUE_BUTTON and cs.KEPT_TEXT in (
        page.state_label.text()
    )
    page.values.square_spin.setValue(18.05)
    page.calculate_button.click()
    page.calculate_button.click()
    activity, sent = rig.fake_app.commands
    assert activity == cmd.UserActivity() and sent.calculate
    assert sent.board.square_m == pytest.approx(0.01805)
    rig.emit(event("paused", can_continue=True, text="The core refused it."))
    assert page.calculate_button.isEnabled()
    # The optics are those of the start of the pictures: the fields do not stop the calculation.
    page.values.optics_combo.setCurrentIndex(1)
    assert OPTICS_TEXT in page.conditions_label.text() and not page.start_button.isEnabled()
    rig.clear_sent()
    page.calculate_button.click()
    assert [c for c in rig.fake_app.commands if isinstance(c, cmd.EndBoardCapture)] == [sent]
    page.values.optics_combo.setCurrentIndex(0)
    rig.emit(event("paused", can_continue=True, text="The core refused it."))
    rig.clear_sent()
    page.start_button.click()
    assert rig.fake_app.commands[-1].start.resume
    assert rig.fake_app.commands[-1].start.board.square_m == pytest.approx(0.01805)


def test_the_pause_shows_one_count(rig: UiRig) -> None:
    """The result of the last pose can come after the pause. The text of the core has no count
    (``test_board_capture.py``): the page shows only the count of the event."""
    page = shown(rig)
    text = f"Camera calibration paused: a reason. {PAUSE_KEEPS}"
    rig.emit(event("move"), replace(event("paused", can_continue=True, pictures=3), text=text))
    assert page.display.instruction.text() == text
    assert "Good pictures: 3." in page.display.details.text()


def test_the_file_of_the_board_stays_while_the_core_has_its_pictures(rig: UiRig) -> None:
    """Another layout is refused, and the window of "Browse..." would end the pictures."""
    page = in_phase(rig, "failed", can_continue=True)
    assert not page.values.browse_button.isEnabled() and not page.values.board_edit.isEnabled()
    assert page.values.square_spin.isEnabled() and not page.folder.isVisible()
    rig.emit(event("off"))
    assert page.values.browse_button.isEnabled() and page.folder.isVisible()


def test_a_refused_result_has_a_short_list_of_reasons(rig: UiRig) -> None:
    page = taking(rig, "calculating")
    assert word(page) != "on" and not page.end_button.isVisible()
    many = [
        Reason("refuse", "outlier", f"camera A: the picture {n} has an error", str(n), "a")
        for n in range(9)
    ]
    solved = result(
        Reason("warning", "one_distance", "camera A: show it nearer", camera="a"),
        Reason("refuse", "coverage", "camera B: show the board in the corner", camera="b"),
        *many,
    )
    rig.emit(event("failed", result=solved, status="refused", can_continue=True, folder="x"))
    card = page.result_card
    assert card.isVisible() and "REFUSED: not used" in card.word_label.text()
    lines = card.reasons.text().splitlines()
    assert len(lines) == 3 and "REFUSED: camera B" in lines[0] and "and 8 more" in lines[1]
    assert lines[2].startswith("- Warning:")
    assert "Camera A: error" in card.numbers.text() and "Distance of" in card.numbers.text()
    assert bc.NEXT_TEXT in page.display.instruction.text()
    assert page.display.word.text() == "NO RESULT"
    rig.emit(event("failed", result=solved, status="refused", missing=(START_AGAIN,)))
    assert START_AGAIN in page.display.instruction.text()
    assert bc.NEXT_TEXT not in page.display.instruction.text()
    # The result stays after the end, until the next start.
    page.end_button.click()
    rig.emit(event("off"))
    rig.window.show_page(Page.PLAY)
    shown(rig)
    assert card.isVisible() and solved.calibration_id in page.folder.report.toPlainText()
    page.start_button.click()
    assert not card.isVisible()


def test_a_good_result(rig: UiRig) -> None:
    page = taking(rig, "calculating")
    rig.emit(event("done", result=result(), status="ok", calibration_id="cam-x", folder="x"))
    assert page.display.word.text() == "DONE" and page.end_button.text() == cs.END_BUTTON
    assert "OK: active" in page.result_card.word_label.text()
    assert page.start_button.isEnabled() and page.start_button.text() == cs.AGAIN_BUTTON
    assert rig.sent() == []


def test_the_calculation_goes_on_after_a_way_out(rig: UiRig) -> None:
    """The core gives no answer to an end during the calculation: it is not "late"."""
    page = in_phase(rig, "calculating")
    rig.window.show_page(Page.PLAY)
    rig.window.end_page_light()
    assert ends(rig) == [END]
    shown(rig)
    assert word(page) == "off" and not page.start_button.isEnabled()
    rig.emit(event("done", result=result(), status="ok"))
    assert page.display.word.text() == "DONE"


def test_esc_keeps_the_page_and_the_pictures(rig: UiRig) -> None:
    page = taking(rig, "move")
    QTest.keyClick(rig.window.centralWidget(), K.Key_Escape)
    assert rig.sent() == ["Stop"] and page.isVisible()


def test_the_end_of_the_session_resets_the_page(rig: UiRig) -> None:
    page = taking(rig, "move")
    rig.proxy.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert word(page) == "no session" and not page.display.isVisible()
    assert not page.start_button.isEnabled() and not page.end_button.isVisible()
    assert rig.window.board_step.phase == "off"


def test_the_end_of_the_session_ends_the_wait_for_an_answer(rig: UiRig) -> None:
    """Else the two pages do not start in the next session."""
    waiting(rig)
    step = rig.window.board_step
    assert step.asked and rig.window.focus_step.taken()
    rig.proxy.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert not step.asked and step.state == "idle"
    page = shown(rig)  # a new session
    assert page.start_button.isEnabled()
    rig.window.show_step(StepKey.FOCUS)
    process_events()
    assert rig.window.focus_page.start_button.isEnabled()


# ---------------------------------------------------------------- the values


def test_the_click_sends_the_values_of_the_page(rig: UiRig) -> None:
    page = shown(rig)
    values = page.values
    values.square_spin.setValue(18.05)
    values.pose_spin.setValue(9.0)
    values.uncertainty_check.setChecked(False)
    values.optics_combo.setCurrentIndex(1)
    assert not page.start_button.isEnabled() and OPTICS_TEXT in page.conditions_label.text()
    page._start()
    assert not arms(rig.fake_app.commands)
    values.filters_check.setChecked(True)
    values.focus_check.setChecked(True)
    page.start_button.click()
    sent = rig.fake_app.commands[-1].start
    assert sent.board.square_m == pytest.approx(0.01805) and sent.pose_s == 9.0
    assert (sent.optics, sent.uncertainty, sent.resume) == ("final", False, False)
    assert sent.optics_note == "filters installed, focus locked"
    assert (values.pose_spin.minimum(), values.pose_spin.maximum()) == (8.0, 30.0)


def test_the_list_shows_the_sizes_that_the_click_sends(rig: UiRig) -> None:
    """The arrow of a field, without Enter: the field still has the focus."""
    page = shown(rig)
    page.values.square_spin.setValue(18.02)
    assert "square 18.020 mm (measured)" in page.conditions_label.text()
    page.values.board_edit.clear()
    page.values.commit()
    assert "field Board of this page" in page.conditions_label.text()
    assert "page Camera calibration" not in page.conditions_label.text()


def test_a_board_that_is_not_valid(rig: UiRig, tmp_path: Path) -> None:
    page = shown(rig)
    for path, text in (
        (tmp_path / "none.json", "not there any more"),
        ("", "No board is selected"),
    ):
        page.values.board_edit.setText(str(path))
        rig.clear_sent()
        page._start()  # the field was not complete at the click
        assert rig.sent() == [] and not page.start_button.isEnabled()
        assert text in page.conditions_label.text()


def test_the_app_keeps_the_board_and_its_sizes(rig: UiRig, board_file: Path) -> None:
    page = shown(rig)
    page.values.square_spin.setValue(18.05)
    page.values.square_spin.editingFinished.emit()
    path = str(board_file)
    assert load_board_values(rig.store) == BoardValues(path, 18.05, 0.0)
    rig.window.show_step(StepKey.FOCUS)
    assert "18.050 mm (measured)" in rig.window.focus_page.conditions_label.text()
    again = cs.ValuesCard(rig.store)
    assert again.board_edit.text() == path and again.square_spin.value() == 18.05
    assert again.is_kept and again.square_spin.toolTip()


def spacing_result(measured_m: float, *reasons: Reason) -> Any:
    solved = result(*reasons)
    place = solved.stereo.t_unit_cam_b * (measured_m / solved.stereo.baseline_m)
    status = "refused" if solved.refusals() else "ok"
    return replace(solved, status=status, stereo=replace(solved.stereo, t_unit_cam_b=place))


WRONG_SPACING = Reason("refuse", "baseline", "the distance between the cameras is 349.6 mm")


def test_the_camera_spacing_goes_to_each_calculation(rig: UiRig) -> None:
    page = shown(rig)
    assert page.values.spacing_spin.value() == 250.0
    assert "Expected camera spacing: 250.0 mm" in page.conditions_label.text()
    page.values.spacing_spin.setValue(350.0)
    assert "Expected camera spacing: 350.0 mm" in page.conditions_label.text()
    page.start_button.click()
    take = replace(TAKE, camera_spacing_m=0.35)
    assert rig.fake_app.commands[-1] == cmd.ArmAndStartBoardCapture(take)
    rig.emit(event("start"), event("paused", can_continue=True))
    page.values.spacing_spin.setValue(349.6)
    assert page.values.spacing_spin.isEnabled()
    rig.clear_sent()
    page.calculate_button.click()
    assert rig.fake_app.commands[-1] == cmd.EndBoardCapture(True, DEFAULT_BOARD, 0.3496, 0.0)


@pytest.mark.parametrize("value", [1.0, 39.0])
def test_a_height_that_is_not_permitted_gives_a_message(rig: UiRig, value: float) -> None:
    """Before, the field showed "not known" after the click, without a word."""
    page = shown(rig)
    values = page.values
    values.height_spin.setValue(value)
    assert values.message.isVisible()
    values.complete()
    assert values.height_spin.text() == "not known" and values.height_m() == 0.0
    text = values.message.text()
    assert values.message.isVisible() and f"{value:.0f} mm is not used" in text
    assert "40 mm to 500 mm" in text
    values.height_spin.setValue(94.0)
    values.complete()
    assert not values.message.isVisible() and values.height_mm() == 94.0


def test_the_height_of_the_cameras_goes_to_each_calculation(rig: UiRig) -> None:
    """Issue #679. Empty: not known. The app keeps the value, and another board does not change
    it."""
    page = shown(rig)
    spin = page.values.height_spin
    assert spin.text() == "not known" and page.values.height_m() == 0.0
    spin.setValue(94)
    assert load_height_mm(rig.store) == cs.ValuesCard(rig.store).height_mm() == 94.0
    page.start_button.click()
    take = replace(TAKE, camera_height_m=0.094)
    assert rig.fake_app.commands[-1] == cmd.ArmAndStartBoardCapture(take)
    rig.emit(event("start"), event("paused", can_continue=True))
    assert spin.isEnabled()
    spin.setValue(20)  # below the range of the core: the field tells what the click sends
    rig.clear_sent()
    page.calculate_button.click()
    assert rig.fake_app.commands[-1] == cmd.EndBoardCapture(True, DEFAULT_BOARD, 0.25, 0.0)
    assert spin.text() == "not known" and load_height_mm(rig.store) == 0.0


@pytest.mark.parametrize("value", ["", "text", "nan", "-94", "39", "501"])
def test_a_kept_height_that_is_not_valid_is_not_known(rig: UiRig, value: str) -> None:
    rig.store.setValue(HEIGHT_KEY, value)
    assert load_height_mm(rig.store) == load_height_mm(None) == 0.0


def test_the_display_shows_the_warning_for_a_dark_camera(rig: UiRig) -> None:
    """Issue #680: a warning, not a refusal."""
    page = taking(rig, "move")
    rig.emit(event("move", light_warning="Camera B is dark.", missing=("camera A: tilt",)))
    text = page.display.missing.text()
    assert text.startswith("Warning: Camera B is dark.\nStill missing:")
    assert page.display.missing.isVisible()
    rig.emit(event("move", light_warning="Camera B is dark."))
    assert page.display.missing.text() == "Warning: Camera B is dark."
    rig.emit(event("move"))
    assert not page.display.missing.isVisible()


def test_the_app_keeps_the_camera_spacing(rig: UiRig) -> None:
    page = shown(rig)
    page.values.is_kept = True
    page.values.spacing_spin.setValue(350.0)
    assert page.values.is_kept  # a folder still uses its own board
    assert cs.ValuesCard(rig.store).spacing_mm() == 350.0
    page.values.board_edit.setText("two.json")  # another board, the same unit
    page.values.commit()
    assert page.values.spacing_mm() == load_spacing_mm(rig.store) == 350.0


def test_the_app_keeps_the_optics(rig: UiRig) -> None:
    """Issue #616, part 2."""
    values = shown(rig).values
    assert load_optics(rig.store) is None
    values.optics_combo.setCurrentIndex(1)
    values.filters_check.setChecked(True)
    values.focus_check.setChecked(True)
    store = QSettings(rig.store.fileName(), QSettings.Format.IniFormat)  # from the file
    assert load_optics(store) == OpticsValues("final", True, True)
    again = cs.ValuesCard(store)
    assert again.optics() == ("final", "filters installed, focus locked")
    assert not again.optics_problem()
    again.board_edit.setText("two.json")  # another board, the same unit
    again.commit()
    assert load_optics(store) == OpticsValues("final", True, True)
    again.filters_check.setChecked(False)
    assert load_optics(store) == OpticsValues("final", False, True)


@pytest.mark.parametrize("state", ["", "text", "Final"])
def test_a_kept_state_of_the_optics_that_is_not_valid(rig: UiRig, state: str) -> None:
    rig.store.setValue("camera_calibration/optics", state)
    assert load_optics(rig.store) is None
    assert cs.ValuesCard(rig.store).optics()[0] == "provisional"
    rig.store.setValue("camera_calibration/optics", "final")
    rig.store.setValue("camera_calibration/focus_locked", "text")
    assert load_optics(rig.store) == OpticsValues("final", False, False)


def test_the_focus_step_removes_the_mark_focus_locked(rig: UiRig) -> None:
    """The user possibly turned a lens: a final calibration needs the mark again."""
    page = shown(rig)
    values = page.values
    values.optics_combo.setCurrentIndex(1)
    values.filters_check.setChecked(True)
    values.focus_check.setChecked(True)
    rig.window.show_step(StepKey.FOCUS)
    rig.window.focus_page.start_button.click()
    rig.emit(out.FocusEvent(1, True), light("waiting"))
    assert values.focus_check.isChecked()  # the light is not on: nobody turned a lens
    rig.emit(light("on"))
    assert not values.focus_check.isChecked() and values.filters_check.isChecked()
    assert load_optics(rig.store) == OpticsValues("final", True, False)
    rig.window.focus_page.end_button.click()
    rig.emit(out.FocusEvent(2, False), light("off"))
    shown(rig)
    assert values.message.isVisible() and values.message.text() == UNLOCKED_TEXT
    assert not page.start_button.isEnabled() and OPTICS_TEXT in page.conditions_label.text()
    values.focus_check.setChecked(True)
    assert not values.message.isVisible() and page.start_button.isEnabled()
    assert load_optics(rig.store) == OpticsValues("final", True, True)


def test_the_light_of_the_pictures_keeps_the_mark_focus_locked(rig: UiRig) -> None:
    page = lit(rig)
    page.values.focus_check.setChecked(True)
    rig.emit(light("on"))
    assert page.values.focus_check.isChecked()


@pytest.mark.parametrize("value", ["", "text", "nan", "inf", "0", "-350", "99.9", "35000"])
def test_a_kept_camera_spacing_that_is_not_valid_gives_the_default(rig: UiRig, value: str) -> None:
    rig.store.setValue(SPACING_KEY, value)
    assert load_spacing_mm(rig.store) == load_spacing_mm(None) == 250.0


def test_a_camera_spacing_that_is_not_complete(rig: UiRig) -> None:
    """The field shows the value that the click sends."""
    values = shown(rig).values
    values.spacing_spin.lineEdit().setText("35")
    assert values.take_board() is not None
    assert values.spacing_spin.text() == "250.0"


def test_no_offer_after_a_change_of_the_board(rig: UiRig) -> None:
    """The measured value is for the sizes of its calculation: with the correct sizes it is
    wrong (review of #659)."""
    page = taking(rig, "calculating")
    solved = spacing_result(0.225, WRONG_SPACING)
    rig.emit(event("failed", result=solved, status="refused", can_continue=True, folder="x"))
    assert page.offer.button.isVisible()
    page.values.square_spin.setValue(20.0)
    assert not page.offer.isVisible()
    rig.emit(event("failed", result=solved, status="refused", can_continue=True, folder="x"))
    assert not page.offer.isVisible()
    page.values.square_spin.setValue(0.0)
    assert page.offer.button.isVisible()
    page.values.square_spin.setValue(20.0)  # the next calculation has the new sizes
    again = spacing_result(0.2454)
    rig.emit(event("done", result=again, status="ok", folder="x"))
    assert page.offer.button.text() == "Use 245.4 mm" and page.offer.button.isVisible()


def test_the_measured_camera_spacing_after_a_refusal(rig: UiRig) -> None:
    page = taking(rig, "calculating")
    solved = spacing_result(0.34963, WRONG_SPACING)
    rig.emit(event("failed", result=solved, status="refused", can_continue=True, folder="x"))
    offer = page.offer
    assert offer.isVisible() and offer.button.isVisible() and not page.folder.offer.isVisible()
    assert "349.6 mm" in offer.text.text() and "250.0 mm" in offer.text.text()
    assert "only if the sizes of the board are correct" in offer.text.text()
    assert page.values.spacing_mm() == 250.0  # the app changes nothing by itself
    rig.clear_sent()
    offer.button.click()
    assert rig.sent() == [] and load_spacing_mm(rig.store) == 349.6
    assert not offer.button.isVisible()
    assert f'Push "{cs.CALCULATE_BUTTON}"' in offer.text.text()
    page.calculate_button.click()
    assert rig.fake_app.commands[-1] == cmd.EndBoardCapture(True, DEFAULT_BOARD, 0.3496, 0.0)
    rig.emit(event("calculating"))
    assert not offer.isVisible()


def test_the_measured_camera_spacing_after_a_good_result(rig: UiRig) -> None:
    page = taking(rig, "calculating")
    rig.emit(event("done", result=spacing_result(0.2454), status="warning", folder="x"))
    assert page.offer.button.isVisible() and page.offer.button.text() == "Use 245.4 mm"
    page.offer.button.click()
    assert page.values.spacing_mm() == 245.4 and not page.offer.isVisible()
    page.values.spacing_spin.setValue(250.0)
    assert page.offer.button.isVisible()


@pytest.mark.parametrize(
    "solved",
    [
        spacing_result(0.25),
        spacing_result(0.35, WRONG_SPACING, Reason("refuse", "epipolar", "they do not agree")),
        spacing_result(0.75, WRONG_SPACING),
        replace(spacing_result(0.35), stereo=None),
    ],
    ids=["equal", "another-refusal", "out-of-range", "no-stereo"],
)
def test_no_offer_of_a_camera_spacing(rig: UiRig, solved: Any) -> None:
    """Also not from pictures that are refused for another reason: the number is not reliable."""
    page = taking(rig, "calculating")
    status = "refused" if solved.refused else "ok"
    phase = "failed" if solved.refused else "done"
    rig.emit(event(phase, result=solved, status=status, folder="x"))
    assert page.result_card.isVisible() and not page.offer.isVisible()


def test_another_board_does_not_get_the_measured_sizes_of_before(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = shown(rig)
    page.values.square_spin.setValue(18.05)
    page.values.commit()
    monkeypatch.setattr(
        "flopshot.ui.calibration_values.QFileDialog.getOpenFileName", lambda *_a: ("two.json", "")
    )
    page.values.browse_button.click()
    assert load_board_values(rig.store) == BoardValues("two.json")
    assert page.values.square_spin.value() == page.values.marker_spin.value() == 0.0


def test_a_picture_folder_does_not_get_the_kept_board(
    rig: UiRig, tmp_path: Path, board_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty field was "the board of the folder". A kept value must not change this."""
    page = shown(rig)
    page.values.is_kept = True  # as after a new start of the app
    seen: list[Any] = []

    def solve(_folder: Path, **kwargs: Any) -> None:
        seen.append(kwargs)
        raise ValueError("test")

    monkeypatch.setattr("flopshot.ui.calibration_files.solve_picture_folder", solve)

    def run() -> None:
        page.folder.folder_edit.setText(str(tmp_path))
        page.folder.confirm_check.setChecked(True)
        page.folder.run_button.click()
        assert page.folder.jobs is not None and page.folder.jobs.wait_idle(10.0)

    run()
    assert (seen[0]["board_file"], seen[0]["square_mm"], seen[0]["marker_mm"]) == (None, 0.0, 0.0)
    page.values.square_spin.setValue(18.1)  # the user changed a value: it is for the folder too
    run()
    assert (seen[1]["board_file"], seen[1]["square_mm"]) == (board_file, 18.1)
    assert seen[1]["settings"].mechanical_baseline_m == 0.25
    page.values.spacing_spin.setValue(350.0)
    page.values.spacing_spin.lineEdit().setText("25")  # not complete
    run()
    assert page.values.spacing_spin.text() == "350.0"
    assert seen[2]["settings"].mechanical_baseline_m == 0.35


FILTERS_ONLY = "filters installed, focus not locked"
BOTH_MARKS = "filters installed, focus locked"
NO_MARKS = "no IR filters, focus not locked"


class PictureFolder:
    """The card of the folder with a folder that has ``optics`` in its ``capture.json``. ``solved``:
    the optics of each calculation."""

    def __init__(self, page: Any, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.card, self.path, self.solved = page.folder, folder, []

        def solve(_folder: Path, **kwargs: Any) -> None:
            self.solved.append(kwargs["optics"])
            raise ValueError("test")

        monkeypatch.setattr("flopshot.ui.calibration_files.solve_picture_folder", solve)

    def select(self, optics: dict[str, str] | None) -> None:
        info: dict[str, Any] = {"format": CAPTURE_FORMAT, "rotation": {"a": 0, "b": 0}}
        if optics is not None:
            info["optics"] = optics
        (self.path / "capture.json").write_text(json.dumps(info), "utf-8")
        self.card.folder_edit.clear()
        self.card.folder_edit.setText(str(self.path))

    def run(self) -> str:
        """The text below the button after the click."""
        self.card.run_button.click()
        assert self.card.jobs is None or self.card.jobs.wait_idle(10.0)
        return str(self.card.result_label.text())


@pytest.fixture
def final_rig(tmp_path: Path, board_file: Path) -> Iterator[UiRig]:
    """A new start of the app with the kept optics "Final" and the two marks."""
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)  # that of ``UiRig``
    save_optics(store, OpticsValues("final", True, True))
    del store
    with UiRig(tmp_path) as r:
        give_board(r.window, board_file)
        assert r.window.calibration_page.values.optics() == ("final", BOTH_MARKS)
        yield r


def test_a_final_folder_after_the_focus_step_gives_no_final_calibration(
    final_rig: UiRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of pull request 685, finding 1: the folder uses the optics of the page."""
    page = shown(final_rig)
    card = page.folder
    pictures = PictureFolder(page, tmp_path, monkeypatch)
    pictures.select({"state": "final", "note": BOTH_MARKS})
    assert not card.optics_check.isVisible()
    page.values.unlock_focus()  # the light of the focus step is on
    assert card.optics_check.isVisible() and card.needs_optics_confirmation()
    assert f"final ({FILTERS_ONLY})" in card.optics_label.text()
    assert f"final ({BOTH_MARKS})" in card.optics_label.text()
    card.optics_check.setChecked(True)
    assert pictures.run() == OPTICS_TEXT and pictures.solved == []
    page.values.optics_combo.setCurrentIndex(0)
    assert not card.optics_check.isChecked()  # it was for other optics
    assert pictures.run().startswith("Check the optics and confirm them") and pictures.solved == []
    card.optics_check.setChecked(True)
    pictures.run()
    assert pictures.solved == [Optics("provisional", FILTERS_ONLY)]


@pytest.mark.parametrize(
    "optics", [{"state": "provisional", "note": NO_MARKS}, None], ids=["provisional", "none"]
)
def test_a_folder_does_not_become_final_without_a_confirmation(
    final_rig: UiRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, optics: dict[str, str] | None
) -> None:
    """Review of pull request 685, finding 2: the user sets "Focus locked" again for the next
    pictures, and the folder is of before."""
    page = shown(final_rig)
    card = page.folder
    pictures = PictureFolder(page, tmp_path, monkeypatch)
    page.values.unlock_focus()
    page.values.focus_check.setChecked(True)
    pictures.select(optics)
    assert card.optics_check.isVisible()
    assert f"final ({BOTH_MARKS})" in card.optics_label.text()
    there = "no optics" if optics is None else f"provisional ({NO_MARKS})"
    assert there in card.optics_label.text()
    assert pictures.run().startswith("Check the optics and confirm them") and pictures.solved == []
    card.optics_check.setChecked(True)
    page.values.square_spin.setValue(18.05)  # not the optics: the confirmation stays
    assert card.optics_check.isChecked()
    pictures.select(optics)
    assert not card.optics_check.isChecked()  # a new folder needs a new one
    card.optics_check.setChecked(True)
    pictures.run()
    assert pictures.solved == [Optics("final", BOTH_MARKS)]


@pytest.mark.parametrize(
    ("final", "optics"),
    [
        (True, {"state": "final", "note": BOTH_MARKS}),
        (True, {"state": "final", "note": "lens 6 mm"}),  # a text of ``flopshot-calibrate``
        (False, {"state": "provisional", "note": NO_MARKS}),
        (False, None),
    ],
)
def test_equal_optics_need_no_confirmation(
    request: pytest.FixtureRequest,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    final: bool,
    optics: dict[str, str] | None,
) -> None:
    page = shown(request.getfixturevalue("final_rig" if final else "rig"))
    pictures = PictureFolder(page, tmp_path, monkeypatch)
    pictures.select(optics)
    assert not page.folder.optics_check.isVisible() and not page.folder.optics_label.isVisible()
    pictures.run()
    assert pictures.solved == [Optics("final", BOTH_MARKS) if final else Optics(note=NO_MARKS)]


def test_other_marks_need_a_confirmation(
    rig: UiRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = shown(rig)
    pictures = PictureFolder(page, tmp_path, monkeypatch)
    pictures.select({"state": "provisional", "note": FILTERS_ONLY})
    assert page.folder.optics_check.isVisible()
    page.values.filters_check.setChecked(True)
    assert not page.folder.optics_check.isVisible()


def test_the_list_shows_the_optics_and_the_marks(rig: UiRig) -> None:
    page = shown(rig)
    assert f"Optics: provisional ({NO_MARKS})." in page.conditions_label.text()
    page.values.filters_check.setChecked(True)
    page.values.optics_combo.setCurrentIndex(1)
    assert f"Optics: final ({FILTERS_ONLY}). {OPTICS_TEXT}" in page.conditions_label.text()
    page.values.focus_check.setChecked(True)
    assert f"Optics: final ({BOTH_MARKS})." in page.conditions_label.text()
    assert OPTICS_TEXT not in page.conditions_label.text()


def test_provisional_removes_the_text_of_the_focus_step(final_rig: UiRig) -> None:
    values = shown(final_rig).values
    values.unlock_focus()
    assert values.message.text() == UNLOCKED_TEXT
    values.optics_combo.setCurrentIndex(0)
    assert not values.message.isVisible()
    values.optics_combo.setCurrentIndex(1)
    assert not values.message.isVisible()


@pytest.mark.parametrize(
    ("info", "optics"),
    [
        ({"optics": {"state": "final", "note": "x"}}, Optics("final", "x")),
        ({"optics": {"state": "provisional"}}, Optics()),
        ({"optics": {"state": "good"}}, None),
        ({"optics": "final"}, None),
        ({"optics": None}, None),
        ({}, None),
    ],
)
def test_the_optics_of_a_picture_folder(info: dict[str, Any], optics: Optics | None) -> None:
    assert folder_optics(info) == optics


def test_a_picture_folder_offers_its_measured_camera_spacing(rig: UiRig, tmp_path: Path) -> None:
    page = shown(rig)
    solved = spacing_result(0.35, WRONG_SPACING)
    page.folder._done(FolderSolve(solved, tmp_path / "x.json", None))
    assert page.folder.offer.button.isVisible() and not page.offer.isVisible()
    page.folder.offer.button.click()
    assert page.values.spacing_mm() == 350.0
    assert 'Push "Calculate and keep"' in page.folder.offer.text.text()
    page.folder.folder_edit.setText(str(tmp_path / "other"))
    assert not page.folder.offer.isVisible()


def test_the_mark_of_the_top_bar_shows_what_is_missing(rig: UiRig) -> None:
    rig.start()
    rig.clear_sent()
    mark = rig.window.top_bar.calibration_clicked
    rig.emit(out.CalibrationStatusEvent(1, None, False, None, None))
    mark.emit()
    assert rig.window.step_page is StepKey.CAMERA_CALIBRATION
    rig.window.show_page(Page.PLAY)
    rig.emit(replace(CAL, camera_problem="It is for another rotation."))
    mark.emit()
    assert rig.window.step_page is StepKey.CAMERA_CALIBRATION
    rig.window.show_page(Page.PLAY)
    rig.emit(CAL)
    mark.emit()
    assert rig.window.step_page is StepKey.SESSION_CALIBRATION and rig.sent() == []


# ---------------------------------------------------------------- the layout


def assert_the_calibration_page_is_complete(rig: UiRig) -> None:
    """The start button and the warnings show without a scroll, and no button is cut."""
    page = shown(rig)
    view = page.scroll.viewport()
    for size in ((1366, 768), (1920, 1080)):
        rig.window.resize(*size)
        process_events()
        page.scroll.verticalScrollBar().setValue(0)
        width = max(size[0], rig.window.width())
        assert width == size[0]
        for button in page.findChildren(ElidedButton):
            if button.isVisible():
                assert button.shown_text() == button.text(), (size, button.text())
        for label in page.card.findChildren(QLabel):
            if label.isVisible() and label.wordWrap():
                assert label.heightForWidth(label.width()) <= label.height(), (size, label.text())
        assert page.content.minimumSizeHint().width() <= view.width()


def sizes_of(page: cs.CalibrationStepPage) -> str:
    """The sizes of the card, for the message: the letters of another computer are different."""
    view = page.scroll.viewport()
    lines = [f"viewport {view.width()}x{view.height()}, display {page.display.width()}"]
    for w in page.card.findChildren(QWidget):
        if isinstance(w, QLabel | ElidedButton) and w.isVisible() and w.text():
            fm, top = w.fontMetrics(), w.mapTo(view, w.rect().topLeft()).y()
            lines.append(
                f"y {top} {w.width()}x{w.height()} px {w.font().pixelSize()} line "
                f"{fm.lineSpacing()} em {fm.horizontalAdvance('M')} {w.text()[:20]!r}"
            )
    return "\n".join(lines)


def is_seen(page: cs.CalibrationStepPage, widget: QWidget) -> bool:
    view = page.scroll.viewport()
    top = widget.mapTo(view, widget.rect().topLeft())
    return top.y() >= 0 and view.rect().contains(widget.mapTo(view, widget.rect().bottomRight()))


def test_the_page_is_complete(rig: UiRig) -> None:
    assert_the_calibration_page_is_complete(rig)


@pytest.mark.parametrize("size", [(1366, 768), (1920, 1080)])
def test_what_shows_without_a_scroll(rig: UiRig, size: tuple[int, int]) -> None:
    rig.window.resize(*size)
    page = shown(rig)
    process_events()
    for widget in (page.caution_label, page.eyes_label, page.safety_label, page.start_button):
        assert is_seen(page, widget), size
    text = "board found, 60 corners, moved 0.0 px between the two bursts"
    poses = {c: CameraPose(True, 60, text, VIEW) for c in "ab"}
    fields = {
        "text": "Move the board. Next: camera A: show the board in the left bottom corner.",
        "pose_good": True,
        "pose_text": "GOOD, but only camera A found the board.",
        "cameras": poses,
        "pairs_wanted": 20,
        "missing": ("camera A: tilt the board up or down",) * 5,
    }
    taking(rig, "move", **fields)
    process_events()
    view = page.display
    for widget in (
        page.end_button,
        page.calculate_button,
        view.word,
        view.instruction,
        view.pose,
        view.count,
        *view.panels.values(),
    ):
        assert is_seen(page, widget), (size, widget.objectName())
    rig.emit(event("paused", can_continue=True))
    process_events()
    for panel in view.panels.values():  # the values of the board below them need place too
        assert panel.text.text() == "No picture yet."
        assert panel.picture.geometry().bottom() < panel.text.geometry().top(), size
        assert panel.text.geometry().bottom() <= panel.height(), size
    rig.emit(replace(event("paused", can_continue=True), **fields))
    process_events()
    for panel in view.panels.values():
        assert panel.text.height() >= panel.text.heightForWidth(panel.text.width()), size
        assert panel.picture.geometry().bottom() < panel.text.geometry().top(), size
        assert panel.text.geometry().bottom() <= panel.height(), size
        high = panel.text.minimumHeight()
        panel.show_pose(CameraPose(True, 60, "word " * 60, VIEW))
        assert panel.text.minimumHeight() > high, size
        panel.show_pose(poses["a"])
        assert panel.text.minimumHeight() == high, size  # no empty place stays
    rig.emit(event("failed", can_continue=True, result=result(), status="refused"))
    process_events()
    for widget in (page.start_button, page.calculate_button, page.end_button):
        assert is_seen(page, widget), (size, sizes_of(page))


#: The longest usual texts of the core for one pose.
LONG_POSE = {
    "pose_good": False,
    "pose_text": "NOT USED: the board moved between the two bursts. Hold it still for 2 seconds.",
    "cameras": {
        "a": CameraPose(
            True, 60, "board found, 60 corners, moved 12.0 px between the bursts", VIEW
        ),
        "b": CameraPose(False, 0, NO_BURST, VIEW),
    },
    "pairs_wanted": 20,
    "missing": (
        "camera A: show the board in the top right, bottom left, bottom right of the image",
        "camera A: tilt the board up or down by 20 degrees or more",
        "camera B: show the board in the top right, bottom left, bottom right of the image",
        "camera B: tilt the board up or down by 20 degrees or more",
        "17 more pictures where both cameras see the board (hold it between the cameras)",
    ),
}
LONG_TEXTS = {
    **dict.fromkeys(("start", "still", "picture", "wait"), "Hold the board still in the box."),
    "move": "Move the board. Next: camera A: show the board in the top right, bottom left, "
    "bottom right of the image.",
    # The longest text of ``BoardCaptureManager._failed``: a different reason for each camera.
    "paused": "Camera calibration paused: no picture from 5 poses with the strobe: "
    f"camera A: {NO_BURST}; camera B: {NO_WATCH}. {NO_BURST_HELP} {PAUSE_KEEPS}",
}


#: From here, the change of the heights gives the display another width during the calculation.
MADE_SMALLER = ((1600, 900), (1366, 768))


def assert_the_results_show_without_a_scroll(rig: UiRig) -> None:
    """In each phase with pictures, a person at the unit sees the result of each camera and what is
    missing: also after the window was made smaller, and with wide letters."""
    page = shown(rig)
    view = page.display
    for sizes in (((1366, 768),), ((1920, 1080),), ((1920, 1080), (1366, 768)), MADE_SMALLER):
        for phase, text in LONG_TEXTS.items():
            for size in sizes:
                rig.window.resize(*size)
                process_events(6)
                if size != sizes[0]:
                    continue  # the user made the window smaller: no new event of the core
                fields = {**LONG_POSE, "can_continue": phase == "paused"}
                rig.emit(event(phase, text=text, **fields))
                process_events(6)
            where = (sizes, phase)
            window = (rig.window.width(), rig.window.height())
            assert window == size, (where, "size of the window", window)
            seen = [view.word, view.instruction, view.count, view.missing]
            seen += [view.pose] if phase != "paused" else []
            seen += [p.text for p in view.panels.values()]
            for widget in seen:
                assert widget.isVisible() and is_seen(page, widget), (where, widget.text())
                if widget.wordWrap():
                    needed = widget.heightForWidth(widget.width())
                    assert widget.height() >= needed, (where, widget.text())
            assert view.missing.text().startswith("Still missing:\n- camera A: show the board")
            for panel in view.panels.values():
                if panel.picture.isVisible():
                    places = panel.picture.geometry(), panel.text.geometry()
                    assert places[0].bottom() < places[1].top(), (where, "on the text", places)
            buttons = [page.end_button, page.calculate_button]
            if phase == "paused":
                buttons.append(page.start_button)
            for button in buttons:
                message = (where, button.text(), sizes_of(page))
                assert button.isVisible() and is_seen(page, button), message
    for size in ((1366, 768), (1920, 1080)):
        rig.window.resize(*size)
        rig.emit(event("failed", can_continue=True, result=result(), status="refused"))
        process_events(6)
        for button in (page.end_button, page.calculate_button, page.start_button):
            assert button.isVisible() and is_seen(page, button), (size, "refused", sizes_of(page))
    for label in (page.caution_label, page.eyes_label, page.safety_label):
        assert is_seen(page, label), (label.text(), sizes_of(page))
    rig.emit(event("off"))


def test_the_results_show_without_a_scroll(rig: UiRig) -> None:
    assert_the_results_show_without_a_scroll(rig)


def with_larger_letters(patch: pytest.MonkeyPatch, factor: float) -> None:
    """The letters of the page (not of the top bar) as in a system with larger ones."""
    for module in (step_page, cs, bc):
        usual = module.scaled
        patch.setattr(module, "scaled", lambda *a, f=usual: round(f(*a) * factor))


def test_the_letters_of_the_card_stay(rig: UiRig) -> None:
    """The size that fits does not make a usual text bold, and it keeps the larger line of the arm
    time."""
    page = in_phase(rig, "paused", can_continue=True)
    rig.emit(armed(rig.proxy.now_ns(), unconfirmed=True))  # a text with a bold style sheet
    process_events(6)
    rig.emit(idle(rig.proxy.now_ns()))
    rig.window.resize(1366, 768)
    process_events(6)
    assert not page.state_label.font().bold() and not page.safety_label.font().bold()
    assert page.keep_label.font().bold() and page.card.word_label.font().bold()
    assert page.keep_label.font().pixelSize() > page.state_label.font().pixelSize()


def test_the_results_show_with_larger_letters(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    """The rule does not depend on the letters of this computer (Windows on GitHub: #640)."""
    boxes = font_boxes()[0]  # letters 1 em wide are already the widest ones
    with_larger_letters(monkeypatch, 1.1 if boxes else 1.25)
    assert_the_results_show_without_a_scroll(rig)


# ---------------------------------------------------------------- the real core


@pytest.fixture
def real(
    tmp_path: Path,
    board_file: Path,
    no_health_limits: None,  # noqa: F811
) -> Iterator[EndToEnd]:
    """Stream mode; the watch flashes and the calibration flashes show the board. The clock starts
    the pictures: a board that nobody moves gives only one automatic picture (the tests of the mode
    "still" are in ``test_ui_board_live_view.py``)."""
    poses = board_poses(1, seed=3)
    images = [i for _, i in FastBoardRenderer(calibration_rig()).pictures(poses, seed=1)][0]
    sim: SimSetup = make_sim_setup(seed=13, stream=SHUTTERS, calibration_images=images, proto=9)
    assert sim.stream_scenes is not None
    for camera, scene in sim.stream_scenes.items():
        scene.watch = (images[camera] * 0.3).astype(np.uint8)
    r = EndToEnd(tmp_path, sim)
    try:
        give_board(r.window, board_file)
        r.window.calibration_page.values.mode.combo.setCurrentIndex(1)
        r.start_from_the_dialog()
        yield r
    finally:
        r.close()
        sim.close()
    assert not sim.server.controller.armed


def spied(rig: EndToEnd, monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    commands: list[Any] = []
    send = rig.proxy.command

    def spy(command: Any) -> bool:
        commands.append(command)
        return send(command)

    monkeypatch.setattr(rig.proxy, "command", spy)
    return commands


def no_light(rig: EndToEnd) -> Any:
    """The arm job waits for this lock: in the block, the light does not come."""
    app: Any = rig.proxy._app
    return app.core.settings_lock


def button_real(rig: EndToEnd) -> cs.CalibrationStepPage:
    """The page, before the click."""
    rig.window.show_step(StepKey.CAMERA_CALIBRATION)
    page = rig.window.calibration_page
    rig.wait(page.start_button.isEnabled, what="the button")
    return page


def click_and_wait(rig: EndToEnd, page: cs.CalibrationStepPage) -> None:
    """In ``no_light``: the click, until the core waits for the light."""
    page.start_button.click()
    rig.wait(lambda: page.step.last.start == "waiting", what="the wait of the core")
    assert word(page) == "wait" and not page.start_button.isVisible()


def start_real(rig: EndToEnd) -> cs.CalibrationStepPage:
    page = button_real(rig)
    page.start_button.click()
    step = rig.window.board_step
    rig.wait(lambda: step.phase in bc.CYCLE, what="the pictures")
    return page


#: The two bursts of a pose come 315 ms apart: 21 periods of the test cameras (15 ms). Thus the two
#: come at the same time of an exposure. If the closed shutter (0.7 ms) cuts a part of the 4 flashes
#: of one, it frequently cuts the other one too, and the pose has no complete burst of that camera.
#: The time of the next pose in an exposure is different.
CUT = "NOT USED: no burst with a picture of the two cameras"
POSES = 6


def good_pose(rig: EndToEnd, page: cs.CalibrationStepPage) -> None:
    """Wait for the first good pose. Only a pose that the shutter cut can come before it."""
    texts: list[str] = []
    before = page.step.last.pairs

    def see(event: Any) -> None:
        if event.pose_text and event.pose_text not in texts:
            texts.append(event.pose_text)

    rig.proxy.events.board_capture.connect(see)
    rig.wait(
        lambda: page.step.last.pairs > before or page.step.last.poses > POSES,
        POSES * 15.0,
        "a good pose",
    )
    *cut, good = texts
    assert good.startswith("GOOD") and all(t.startswith(CUT) for t in cut), texts


def readies(rig: EndToEnd) -> int:
    """The arm commands, without the calibration frames."""
    return sum(line.startswith("ready") for line in rig.arm_lines())


def stops_of(rig: EndToEnd) -> int:
    """The ``stop`` commands that the controller got."""
    return sum(line.split()[-1:] == ["stop"] for line in rig.ctl.lines_received)


def r_arms(rig: EndToEnd) -> None:
    rig.window.show_page(Page.PLAY)
    rig.wait(lambda: not rig.arm.unconfirmed and rig.arm.can_arm, what="R is possible")
    count = readies(rig)
    rig.arm_with_r()
    assert readies(rig) == count + 1


def test_the_real_pictures_with_one_click(real: EndToEnd, monkeypatch: pytest.MonkeyPatch) -> None:
    """One click: one arm with the closed gate, the pictures, a pause with Esc, a new click
    continues, and the end stops the strobe."""
    rig = real
    commands = spied(rig, monkeypatch)
    page = start_real(rig)
    assert readies(rig) == 1 and rig.arm.step == cs.STEP and not rig.ctl.gate_open
    assert [type(c).__name__ for c in commands if not isinstance(c, cmd.ReadSettings)] == [
        "UserActivity",
        "ArmAndStartBoardCapture",
    ]
    assert not rig.ctl.inject_shot("radar") and not rig.ctl.inject_shot("mic")  # no shot
    good_pose(rig, page)
    assert page.display.pose.text().startswith("GOOD") and word(page) == "on"
    assert readies(rig) == 1 and arms(commands) == 1
    assert "1 of" in page.display.count.text()
    assert not page.display.panels["a"].picture.pixmap().isNull()
    assert rig.window.top_bar.banner.state.kind is HitKind.NOT_READY
    rig.key(K.Key_Escape)
    rig.wait(lambda: page.step.phase == "paused" and not rig.ctl.armed, what="the pause")
    rig.settle(1.2)
    assert readies(rig) == 1 and PAUSE_TEXT in page.display.instruction.text()
    assert page.start_button.text() == cs.CONTINUE_BUTTON
    rig.wait(page.start_button.isEnabled, what="the button")
    page.start_button.click()
    rig.wait(lambda: page.step.phase in bc.CYCLE, what="the pictures again")
    assert page.step.last.pairs >= 1 and readies(rig) == 2
    page.end_button.click()
    rig.wait(lambda: page.step.phase == "off" and not rig.ctl.armed, what="the end")
    rig.wait(lambda: word(page) == "off", what="the word")
    assert commands.count(END) == 1 and arms(commands) == 2
    assert not rig.window.history.summaries
    r_arms(rig)


def paused_real(rig: EndToEnd) -> cs.CalibrationStepPage:
    """The pictures, then a pause with Esc, until "Continue" is possible."""
    page = start_real(rig)
    rig.key(K.Key_Escape)
    rig.wait(lambda: page.step.phase == "paused" and not rig.ctl.armed, what="the pause")
    rig.settle(1.2)  # the core refuses an arm for 1 s after a Stop
    rig.wait(page.start_button.isEnabled, what="the button")
    return page


def close_fault(rig: EndToEnd) -> None:
    if rig.window.fault_window is not None:
        rig.window.fault_window.close_button.click()


def not_armed_by_the_step(rig: EndToEnd, page: cs.CalibrationStepPage) -> None:
    rig.wait(lambda: page.step.state == "idle", what="the confirmed end")
    assert not rig.ctl.armed and rig.arm.step is None and not rig.arm.unconfirmed
    rig.settle(1.5)
    assert not rig.ctl.armed and page.step.phase == "paused" and page.step.can_continue


@pytest.mark.parametrize("way", ["tab", "window", "minimised", "focus page", "fault", "arming"])
def test_the_real_pause_stays_after_a_way_out(
    real: EndToEnd, way: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Leave in a pause, come back: the strobe is off between, and "Continue" gives pictures."""
    rig = real
    page = start_real(rig)
    good_pose(rig, page)
    rig.key(K.Key_Escape)
    rig.wait(lambda: page.step.phase == "paused" and not rig.ctl.armed, what="the pause")
    rig.settle(1.2)
    rig.wait(page.start_button.isEnabled, what="the button")
    pictures, folder = page.step.last.pictures, page.step.last.folder
    commands = spied(rig, monkeypatch)
    count = readies(rig)
    if way == "arming":
        page.start_button.click()
        rig.window.show_page(Page.PLAY)
    elif way == "tab":
        rig.window.tab_bar.tabs[Page.PLAY].click()
    elif way == "window":
        rig.window.profile_action.trigger()
    elif way == "minimised":
        rig.window.showMinimized()
    elif way == "focus page":
        rig.window.show_step(StepKey.FOCUS)
    else:
        rig.ctl.inject_fault("test")
        rig.wait(lambda: rig.window.fault_window is not None, what="the window of the fault")
        close_fault(rig)
    rig.wait(lambda: page.step.state == "idle", what="the confirmed end")
    rig.settle(1.5)
    assert not rig.ctl.armed and page.step.phase == "paused" and commands.count(END) == 0
    if way != "arming":
        assert readies(rig) == count
    close_windows(rig)
    rig.window.showNormal()
    rig.window.show_step(StepKey.CAMERA_CALIBRATION)
    rig.settle(1.0)
    assert not rig.ctl.armed and page.display.word.text() == "PAUSED"
    assert f"Good pictures: {pictures}." in page.display.details.text()
    rig.wait(page.start_button.isEnabled, what="the button")
    assert page.start_button.text() == cs.CONTINUE_BUTTON and page.calculate_button.isVisible()
    # Another picture of the board: the core does not use the same pose again.
    scenes = rig.sim.stream_scenes
    assert scenes is not None
    poses = board_poses(4, seed=3)
    images = [i for _, i in FastBoardRenderer(calibration_rig()).pictures(poses, seed=1)][-1]
    for camera, scene in scenes.items():
        scene.calibration = images[camera]
        scene.watch = (images[camera] * 0.3).astype(np.uint8)
    page.start_button.click()
    rig.wait(lambda: page.step.phase in bc.CYCLE, what="the pictures again")
    rig.wait(lambda: page.step.last.pictures > pictures, POSES * 15.0, "one more picture")
    assert page.step.last.folder == folder and commands.count(END) == 0
    page.end_button.click()
    rig.wait(lambda: page.step.phase == "off" and not rig.ctl.armed, what="the end")
    r_arms(rig)


def test_the_real_r_during_a_kept_pause(real: EndToEnd) -> None:
    """The core holds the ball gate for the pictures that it keeps, thus it refuses R on the page
    Play. The message tells the way out."""
    rig = real
    page = paused_real(rig)
    rig.window.show_page(Page.PLAY)
    assert any(cs.LEFT_KEPT_TEXT in str(t) for t in rig.window.messages.entries())
    rig.wait(lambda: not rig.arm.unconfirmed, what="the state")
    rig.key(K.Key_R)
    rig.settle(1.0)
    assert not rig.ctl.armed and not rig.arm.can_arm and rig.arm.reason
    rig.window.show_step(StepKey.CAMERA_CALIBRATION)
    page.end_button.click()
    rig.wait(lambda: page.step.phase == "off", what="the end")
    r_arms(rig)


@pytest.mark.parametrize("pause", [False, True])
def test_the_real_lost_camera_before_the_light(
    real: EndToEnd, pause: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SAFETY: the core ends the arm (#642) with one ``stop``: the controller is not armed after
    it. The pictures of the pause stay, and a new click continues."""
    rig = real
    page = paused_real(rig) if pause else button_real(rig)
    phase = page.step.phase
    commands = spied(rig, monkeypatch)
    with no_light(rig):
        click_and_wait(rig, page)
        stops = rig.sent().count("stop")
        rig.sim.layers["b"].unplug()
        rig.wait(lambda: bool(page.step.refused), what="the refusal")
    rig.wait(lambda: word(page) == "refused", what="the confirmed end")
    rig.settle(1.5)
    assert not rig.ctl.armed and rig.arm.step is None and page.step.phase == phase
    assert rig.sent().count("stop") == stops + 1
    assert "Camera B is not connected" in page.state_label.text()
    assert not page.start_button.isEnabled()
    rig.sim.layers["b"].plug()
    rig.wait(page.start_button.isEnabled, what="the button")
    assert (page.start_button.text() == cs.CONTINUE_BUTTON) is pause
    page.start_button.click()
    rig.wait(lambda: page.step.phase in bc.CYCLE, what="the pictures")
    assert [type(c) for c in commands] == [type(c) for c in (*ARM, *ARM)]


@pytest.mark.parametrize("pause", [False, True])
def test_the_real_limit_of_the_light(
    real: EndToEnd, pause: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The core waits 20 s for the light (here less), then it refuses the start."""
    monkeypatch.setattr(core_board, "LIGHT_WAIT_S", 1.0)
    rig = real
    page = paused_real(rig) if pause else button_real(rig)
    commands = spied(rig, monkeypatch)
    with no_light(rig):
        click_and_wait(rig, page)
        rig.wait(lambda: bool(page.step.refused), what="the refusal")
    rig.wait(lambda: word(page) == "refused", what="the confirmed end")
    rig.settle(1.0)
    assert not rig.ctl.armed and "no light of the watch flashes" in page.state_label.text()
    assert [type(c) for c in commands] == [type(c) for c in ARM]
    assert page.step.can_continue is pause and page.start_button.isEnabled()


def test_the_real_lost_link_before_the_light(
    real: EndToEnd, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = real
    page = button_real(rig)
    commands = spied(rig, monkeypatch)
    with no_light(rig):
        click_and_wait(rig, page)
        rig.sim.server.disconnect()
        rig.wait(lambda: bool(page.step.refused), what="the refusal")
    rig.wait(lambda: word(page) == "refused" and page.start_button.isEnabled(), what="the link")
    assert "link to the controller is lost" in page.state_label.text()
    rig.settle(1.0)
    assert not rig.ctl.armed and [type(c) for c in commands] == [type(c) for c in ARM]


def test_the_real_continue_during_the_examination(
    real: EndToEnd, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = real
    examine, go_on, started = core_board._examine_pose, threading.Event(), threading.Event()

    def slow(*args: Any) -> Any:
        started.set()
        go_on.wait(60.0)
        return examine(*args)

    monkeypatch.setattr(core_board, "_examine_pose", slow)
    try:
        page = start_real(rig)
        rig.wait(started.is_set, 80.0, "the examination of a pose")
        rig.key(K.Key_Escape)
        rig.wait(lambda: page.step.phase == "paused" and not rig.ctl.armed, what="the pause")
        rig.settle(1.2)
        rig.wait(page.start_button.isEnabled, what="the button")
        page.start_button.click()
        count = readies(rig)
        rig.wait(lambda: bool(page.step.refused), what="the answer")
        not_armed_by_the_step(rig, page)
        assert word(page) == "refused"
        assert core_board.EXAMINES in page.state_label.text()
        assert readies(rig) == count  # the core refuses it before the arm
    finally:
        go_on.set()


def good_pause(rig: EndToEnd) -> cs.CalibrationStepPage:
    """One good pose, then a pause with Esc, until "Continue" is possible."""
    page = start_real(rig)
    good_pose(rig, page)
    rig.key(K.Key_Escape)
    rig.wait(lambda: page.step.phase == "paused" and not rig.ctl.armed, what="the pause")
    rig.settle(1.2)  # the core refuses an arm for 1 s after a Stop
    rig.wait(page.start_button.isEnabled, what="the button")
    return page


@pytest.mark.parametrize("other", [False, True])
def test_the_real_continue_directly_after_calculate_now(
    real: EndToEnd, other: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The start does not go, and the two pages can be used after it. ``other``: a script sent the
    command to calculate, thus the page sends the click, and the core answers it."""
    rig = real
    solve, go_on = core_board.FlashCapture.solve, threading.Event()

    def slow(*args: Any, **kwargs: Any) -> Any:
        go_on.wait(60.0)
        return solve(*args, **kwargs)

    page = good_pause(rig)
    monkeypatch.setattr(core_board.FlashCapture, "solve", slow)
    count, commands = readies(rig), spied(rig, monkeypatch)
    try:
        if other:
            rig.proxy.command(cmd.EndBoardCapture(True))
        else:
            page.calculate_button.click()
        page.start_button.click()
        assert arms(commands) == other and page.step.asked is other
        rig.wait(lambda: page.step.phase == "calculating", what="the calculation")
        rig.wait(lambda: page.step.state == "idle" and not page.step.asked, what="the answer")
        assert word(page) == "off" and page.state_label.text() == cs.CALCULATING_TEXT
    finally:
        go_on.set()
    rig.wait(lambda: page.step.phase == "failed", what="the result")
    rig.settle(0.5)
    assert page.step.state == "idle" and not page.step.asked and page.step.can_continue
    assert page.start_button.text() == cs.CONTINUE_BUTTON and page.start_button.isEnabled()
    page.end_button.click()
    rig.wait(lambda: page.step.phase == "off" and word(page) == "off", what="the end")
    assert page.step.state == "idle" and page.start_button.isEnabled()
    rig.window.show_step(StepKey.FOCUS)
    focus = rig.window.focus_page
    rig.wait(focus.start_button.isEnabled, what="the button of the focus step")
    assert not rig.ctl.armed and readies(rig) == count
    focus.start_button.click()
    rig.wait(lambda: rig.window.focus_step.state == "active" and rig.ctl.watch_on, what="focus")


@pytest.mark.parametrize("pause", [False, True])
@pytest.mark.parametrize("way", ["limit", "camera", "link", "Stop", "tab"])
def test_the_real_wait_while_the_strobe_is_armed(
    real: EndToEnd, way: str, pause: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SAFETY: the controller is armed, and the light is not confirmed. The controller gets one
    ``stop``, the page never tells "off" before it, and the pictures of a pause stay."""
    rig = real
    page = good_pause(rig) if pause else button_real(rig)
    last = page.step.last
    kept = (last.pictures, last.folder) if pause else (0, None)
    assert bool(kept[0]) is pause
    monkeypatch.setattr(core_light.WatchLight, "confirmed", lambda _light, _user: False)
    commands = spied(rig, monkeypatch)
    shows: list[tuple[str, bool]] = []
    show_word = page.card.show_word

    def seen(text: str, colour: str) -> None:
        shows.append((text, rig.ctl.armed))
        show_word(text, colour)

    monkeypatch.setattr(page.card, "show_word", seen)
    page.start_button.click()
    rig.wait(lambda: rig.ctl.armed and rig.arm.step == cs.STEP, what="the arm of the step")
    rig.settle(0.3)
    assert rig.ctl.armed and page.step.state == "arming" and word(page) == "wait"
    count = stops_of(rig)
    if way == "limit":
        app: Any = rig.proxy._app
        app.core.board._wait_end_ns = rig.proxy.now_ns()  # the 20 s are over
    elif way == "camera":
        rig.sim.layers["b"].unplug()
    elif way == "link":
        opened = TcpTransport.open

        def lost(_transport: Any) -> None:
            raise OSError("the port is not there")

        monkeypatch.setattr(TcpTransport, "open", lost)
        rig.sim.server.disconnect()
        rig.wait(lambda: bool(page.step.refused), what="the refusal")
        rig.settle(0.5)
        assert rig.ctl.armed and word(page) == "possibly on"  # no stop can go
        assert not page.start_button.isEnabled()
        monkeypatch.setattr(TcpTransport, "open", opened)
    elif way == "Stop":
        rig.window.send_stop()
    else:
        rig.window.show_page(Page.PLAY)
    rig.wait(lambda: not rig.ctl.armed, what="the stop")
    rig.wait(lambda: page.step.state == "idle" and not page.step.asked, what="the end")
    rig.window.show_step(StepKey.CAMERA_CALIBRATION)
    by_user = way in ("Stop", "tab")
    rig.wait(lambda: word(page) == ("off" if by_user else "refused"), what="the last word")
    rig.settle(1.2)
    assert not rig.ctl.armed and rig.arm.step is None and not rig.arm.unconfirmed
    assert stops_of(rig) == count + 1 and readies(rig) == (2 if pause else 1)
    assert ("off", True) not in shows and ("refused", True) not in shows
    assert commands[2:] == ([cmd.Stop() if way == "Stop" or pause else END] if by_user else [])
    assert page.step.phase == ("paused" if pause else "off")
    assert page.step.can_continue is pause
    assert (page.step.last.pictures, page.step.last.folder) == kept


def test_the_real_stop_at_once(real: EndToEnd, monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop directly after the click, and after the event that the light waits."""
    rig = real
    page = button_real(rig)
    commands = spied(rig, monkeypatch)
    for later in (False, True):
        rig.wait(page.start_button.isEnabled, what="the button")
        with no_light(rig):
            if later:
                click_and_wait(rig, page)
            else:
                page.start_button.click()
            rig.window.send_stop()
            rig.wait(lambda: not page.step.asked, what="the answer to the click")
        rig.wait(lambda: page.step.state == "idle" and word(page) == "off", what="the end")
        rig.settle(1.2)
        assert not rig.ctl.armed and page.step.phase == "off"
        assert cs.USER_STOP_TEXT in page.state_label.text()
        assert "push Ready" not in page.state_label.text()
    click = [cmd.UserActivity(), cmd.ArmAndStartBoardCapture(replace(TAKE, trigger="time"))]
    assert commands == [*click, cmd.Stop()] * 2 and readies(rig) == 0


def test_the_real_stop_in_the_start_of_the_pictures(real: EndToEnd) -> None:
    """The light and the Stop at the same time: a refusal or a pause, and never an arm."""
    rig = real
    page = button_real(rig)
    page.start_button.click()
    rig.window.send_stop()
    rig.wait(lambda: page.step.state == "idle" and word(page) == "off", what="the end")
    rig.settle(1.2)
    assert not rig.ctl.armed and page.step.phase in ("off", "paused")
    assert cs.USER_STOP_TEXT in page.state_label.text() and not page.step.refused


@pytest.mark.parametrize(
    "way", ["tab", "window", "minimised", "camera", "arm time", "fault", "focus page"]
)
def test_the_real_ways_out(real: EndToEnd, way: str, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = real
    commands = spied(rig, monkeypatch)
    page = start_real(rig)
    if way == "tab":
        rig.window.tab_bar.tabs[Page.PLAY].click()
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
        rig.window.show_step(StepKey.FOCUS)
    rig.wait(lambda: not rig.ctl.armed, what="the strobe is off")
    stays = way in ("arm time", "fault")
    phase = "paused" if stays else "off"
    rig.wait(lambda: page.step.phase == phase, what="the end of the pictures")
    rig.settle(0.3)
    assert commands.count(END) == (0 if stays else 1) and arms(commands) == 1
    close_windows(rig)
    if way == "minimised":
        rig.window.showNormal()
        assert page.isVisible() and fs.R_TEXT in page.state_label.text()
    if stays:  # the core refuses R while it keeps the pictures of a pause
        close_fault(rig)
        page.end_button.click()
        rig.wait(lambda: page.step.phase == "off", what="the end of the pause")
    r_arms(rig)
    assert commands.count(END) == 1


@pytest.mark.parametrize("pause", [False, True])
@pytest.mark.parametrize("way", ["tab", "end button"])
def test_the_real_way_out_before_the_light(
    real: EndToEnd, way: str, pause: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In a pause, ``EndBoardCapture(False)`` would drop the pictures: a way out sends Stop."""
    rig = real
    page = paused_real(rig) if pause else button_real(rig)
    count = readies(rig)
    commands = spied(rig, monkeypatch)
    with no_light(rig):
        click_and_wait(rig, page)
        stops = rig.sent().count("stop")
        if way == "tab":
            rig.window.show_page(Page.PLAY)
        else:
            page.end_button.click()
        rig.wait(lambda: not page.step.asked, what="the answer to the click")
    rig.wait(lambda: page.step.state == "idle", what="the confirmed end")
    rig.settle(1.0)
    keeps = pause and way == "tab"
    assert not rig.ctl.armed and page.step.phase == ("paused" if keeps else "off")
    assert readies(rig) == count and rig.sent().count("stop") == stops + 1
    wanted = [cmd.Stop()] if keeps else [END] if way == "tab" else [cmd.UserActivity(), END]
    assert commands[2:] == wanted
    if keeps:
        rig.window.show_step(StepKey.CAMERA_CALIBRATION)
        page.end_button.click()
        rig.wait(lambda: page.step.phase == "off", what="the end of the pause")
    r_arms(rig)


def test_the_real_focus_step_and_the_pictures(
    real: EndToEnd, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each page ends its step when the other one shows: the two never overlap."""
    rig = real
    button_real(rig)
    commands = spied(rig, monkeypatch)
    rig.window.show_step(StepKey.FOCUS)
    focus = rig.window.focus_page
    rig.wait(focus.start_button.isEnabled, what="the button of the focus step")
    focus.start_button.click()
    rig.wait(lambda: rig.window.focus_step.state == "active" and rig.ctl.watch_on, what="focus")
    rig.window.show_step(StepKey.CAMERA_CALIBRATION)
    page = rig.window.calibration_page
    assert not page.start_button.isEnabled()  # the core did not confirm the end
    page._start()
    rig.wait(page.start_button.isEnabled, what="the button")
    assert not rig.ctl.armed and rig.window.focus_step.state == "idle"
    page.start_button.click()
    rig.wait(lambda: page.step.phase in bc.CYCLE, what="the pictures")
    assert not rig.window.focus_step.loose
    rig.window.show_step(StepKey.FOCUS)
    assert not focus.start_button.isEnabled()
    focus._start()
    rig.wait(focus.start_button.isEnabled, what="the button of the focus step")
    assert not rig.ctl.armed and page.step.phase == "off" and arms(commands) == 2
    assert commands.count(END) == commands.count(FOCUS_END) == 1
    focus.start_button.click()
    rig.wait(lambda: rig.window.focus_step.state == "active" and rig.ctl.watch_on, what="focus")


def test_the_real_end_of_the_session(real: EndToEnd) -> None:
    start_real(real)
    real.window.end_session()
    real.wait(lambda: real.proxy.state == "none", 30.0, "the end")
    assert not real.ctl.armed and real.window.board_step.state == "idle"
    assert real.window.board_step.phase == "off"


def test_the_real_words_after_a_lost_link(real: EndToEnd, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = real
    page = start_real(rig)
    opened = TcpTransport.open

    def lost(_transport: Any) -> None:
        raise OSError("the port is not there")

    monkeypatch.setattr(TcpTransport, "open", lost)
    words: list[str] = []
    rig.window.board_step.changed.connect(lambda: words.append(word(page)))
    rig.sim.server.disconnect()
    rig.wait(lambda: not rig.window.top_bar.link_status.connected, what="the lost link")
    rig.wait(lambda: page.step.phase not in bc.CYCLE, what="the pause of the pictures")
    rig.settle(0.2)
    assert word(page) == "possibly on" and rig.ctl.armed and "off" not in words
    assert "cannot stop the strobe" in page.state_label.text()
    assert not page.start_button.isEnabled()
    monkeypatch.setattr(TcpTransport, "open", opened)
    rig.wait(lambda: not rig.ctl.armed, what="the stop after the link is back")
    rig.wait(lambda: word(page) == "off", what="the confirmed stop")
    page.end_button.click()  # the pause: the core refuses R while it keeps its pictures
    rig.wait(lambda: page.step.phase == "off", what="the end of the pause")
    r_arms(rig)


def test_the_real_click_while_the_strobe_is_armed(real: EndToEnd) -> None:
    """A normal arm without a tee zone has an open gate: the app stops it first."""
    rig = real
    rig.arm_with_r()
    rig.window.show_step(StepKey.CAMERA_CALIBRATION)
    page = rig.window.calibration_page
    rig.wait(page.start_button.isEnabled, what="the button")
    stops = rig.sent().count("stop")
    page.start_button.click()
    rig.wait(lambda: rig.sent().count("stop") > stops, what="the stop of the old arm")
    rig.wait(lambda: page.step.phase in bc.CYCLE or word(page) == "refused", what="an answer")
    if word(page) == "refused":
        rig.wait(lambda: not rig.ctl.armed and page.start_button.isEnabled(), what="off")
        rig.settle(1.1)
        page.start_button.click()
        rig.wait(lambda: page.step.phase in bc.CYCLE, what="the pictures")
    assert rig.ctl.armed and not rig.ctl.gate_open and rig.arm.step == cs.STEP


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
    page.end_button.click()
    rig.wait(lambda: page.step.phase == "off", what="the end")
    rig.settle(0.4)
    assert rig.ctl.armed and word(page) == "armed"
    assert "Push Stop (Esc)" in page.state_label.text()


def test_the_real_refusal_of_an_old_firmware(tmp_path: Path, board_file: Path) -> None:
    sim = make_sim_setup(seed=13, tee_scene=True, proto=2)  # the trigger mode
    rig = EndToEnd(tmp_path, sim)
    try:
        give_board(rig.window, board_file)
        rig.start_from_the_dialog()
        rig.window.show_step(StepKey.CAMERA_CALIBRATION)
        page = rig.window.calibration_page
        rig.wait(page.start_button.isEnabled, what="the button")
        page.start_button.click()
        rig.wait(lambda: word(page) == "refused", what="the refusal")
        rig.wait(lambda: page.step.state == "idle", what="the end")
        assert "0.8.0" in page.state_label.text() and not rig.arm_lines()
        r_arms(rig)
    finally:
        rig.close()
        sim.close()
