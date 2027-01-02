"""The page "Session calibration" (issue #655): the one click that arms, each way out, the state of
the strobe, the results, the end of the calibration state by hand, and the layout. The last part
uses the real core with the simulated controller and test cameras."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from test_calibration_calframes_e2e import _setup, _store, source  # noqa: F401
from test_calibration_integration import _write_test_fixture
from test_ui_camera_step import (  # noqa: F401
    LEAVES,
    LINK,
    close_windows,
    menu_actions,
    no_health_limits,
    windows,
)
from test_ui_end_to_end import EndToEnd
from test_ui_setup_steps import CAL, NO_CAL, tee
from test_ui_top_bar import armed, idle
from ui_rig import UiRig, font_boxes, process_events

from flopshot.calibration.store import default_fixture_file
from flopshot.core import calibration as core_calibration
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import watch_light as core_light
from flopshot.core.arm import CAL_FRAMES_PROTO
from flopshot.core.calibration import NOT_SEEN_TEXT
from flopshot.link.transport import TcpTransport
from flopshot.synth.objects.watch import WatchSettings
from flopshot.synth.replay import watch_images
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.ui import focus_step as fs
from flopshot.ui import hit_state as hs
from flopshot.ui import session_results as sr
from flopshot.ui import session_step as ss
from flopshot.ui import step_page
from flopshot.ui.fit import ElidedButton
from flopshot.ui.main_window import Page
from flopshot.ui.setup_steps import StepKey

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key
CAMERAS = {c: out.CameraStatus(1, c, True, "stream", "open") for c in "ab"}
LOST = out.CameraStatus(1, "b", False, None, "lost")
STOP = cmd.Stop()
STATE_ON, STATE_OFF = cmd.SetSessionCalibrationState(True), cmd.SetSessionCalibrationState(False)
ARM = [cmd.UserActivity(), STATE_ON, cmd.ArmForCalibration(ss.STEP)]
FLASH = WatchSettings(watch_flash_width_us=40)
RUN = cmd.RunSessionCalibration(level_reference="mat")
#: The camera calibration is there; no session calibration in this session.
FIRST = replace(CAL, session_calibration_id=None, status=None, distance_m=None, text="")
ACTIVE_TEXT = "Session calibration active: ball gate locked."
ACTIVE = replace(FIRST, session_cal_active=True, text=ACTIVE_TEXT)
FRAMES = replace(ACTIVE, frames_running=True)
SOLVES = replace(ACTIVE, text=f"{sr.SOLVES}: the app calculates the result.")
#: The core ended the pictures: no result comes.
NOT_DONE = replace(ACTIVE, text="Session calibration #1 not done: the strobe was stopped (Stop).")
GOOD = replace(
    ACTIVE,
    session_calibration_id="sc-1",
    status="ok",
    distance_m=0.612,
    aim_deg=1.25,
    aim_sigma_deg=0.036,
    level_deg=0.5,
    level_sigma_deg=0.032,
    level_reference="mat",
    movement="not_moved",
    text="Session calibration ok (0.612 m)",
)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        root = r.window.calibration_root()
        root.mkdir(parents=True, exist_ok=True)
        _write_test_fixture(root)
        yield r


def shown(rig: UiRig) -> ss.SessionStepPage:
    if not rig.proxy.running:
        rig.start()
        rig.emit(LINK, *CAMERAS.values(), idle(rig.proxy.now_ns()), FIRST)
    rig.window.show_step(StepKey.SESSION_CALIBRATION)
    process_events()
    page = rig.window.session_page
    assert page.isVisible()
    return page


def light(state: str, text: str = "text", refused: str = "", **more: Any) -> out.WatchLightEvent:
    users = () if state == "off" else (ss.STEP,)
    return out.WatchLightEvent(1, state, users, text, refused or None, **more)  # type: ignore[arg-type]


def on(rig: UiRig, **more: Any) -> out.ArmState:
    return armed(rig.proxy.now_ns(), 280, step=ss.STEP, **more)


def stopping(rig: UiRig) -> out.ArmState:
    """The core has the stop, and the controller did not confirm it."""
    return replace(armed(rig.proxy.now_ns(), unconfirmed=True), state="stopped")


def confirm_stop(rig: UiRig) -> None:
    rig.emit(stopping(rig), light("off", "ended"), idle(rig.proxy.now_ns()))


def clicked(rig: UiRig) -> ss.SessionStepPage:
    """After a click, before an answer."""
    page = shown(rig)
    rig.clear_sent()
    page.start_button.click()
    assert rig.fake_app.commands == ARM
    return page


def waiting(rig: UiRig) -> ss.SessionStepPage:
    page = clicked(rig)
    rig.emit(ACTIVE, light("waiting", core_light.STEP_TEXT))
    assert rig.fake_app.commands == ARM and rig.window.session_step.state == "arming"
    return page


def sent_start(rig: UiRig) -> ss.SessionStepPage:
    page = waiting(rig)
    rig.emit(on(rig), light("on"))
    assert rig.fake_app.commands == [*ARM, RUN] and rig.window.session_step.state == "starting"
    return page


def running(rig: UiRig) -> ss.SessionStepPage:
    page = sent_start(rig)
    rig.emit(ACTIVE)  # the core tells the lock first: not a refusal
    assert rig.window.session_step.state == "starting"
    rig.emit(FRAMES)
    assert rig.window.session_step.state == "running"
    return page


def not_of_this_page(rig: UiRig) -> ss.SessionStepPage:
    page = shown(rig)
    rig.emit(ACTIVE, on(rig))
    assert rig.window.session_step.loose
    return page


def solving(rig: UiRig) -> ss.SessionStepPage:
    page = running(rig)
    rig.emit(SOLVES)
    assert rig.window.session_step.state == "ending"
    confirm_stop(rig)
    assert rig.window.session_step.state == "idle" and rig.window.session_step.solving
    return page


def with_result(rig: UiRig, event: Any = GOOD) -> ss.SessionStepPage:
    page = solving(rig)
    rig.emit(event)
    rig.clear_sent()
    return page


def word(page: ss.SessionStepPage) -> str:
    return page.card.word_label.text()


def text_of(page: ss.SessionStepPage) -> str:
    return page.state_label.text()


def now_step(page: ss.SessionStepPage) -> int | None:
    """The number of the present step of the user."""
    titles = [label.text() for label in page.steps_card.titles]
    found = [n for n, text in enumerate(titles, 1) if text.endswith(": now")]
    assert len(found) <= 1, titles
    return found[0] if found else None


def stops(rig: UiRig) -> int:
    return rig.fake_app.commands.count(STOP)


def arms(commands: list[Any]) -> int:
    return sum(isinstance(c, cmd.ArmForCalibration) for c in commands)


def late(rig: UiRig) -> None:
    rig.window.session_step._timer.timeout.emit()


# ---------------------------------------------------------------- what sends a command


def test_the_page_sends_nothing_before_the_click(rig: UiRig) -> None:
    """No event, no key and no page that shows starts the calibration or arms."""
    rig.start()
    rig.clear_sent()
    shown(rig)
    for one in (
        light("waiting"),
        light("on"),
        ACTIVE,
        light("on"),
        light("off"),
        GOOD,
        FIRST,
        *CAMERAS.values(),
        idle(rig.proxy.now_ns()),
        armed(rig.proxy.now_ns()),
        idle(rig.proxy.now_ns()),
    ):
        rig.emit(one)
    rig.window.update_hit_state()  # as the timer of the countdown
    for key in (K.Key_Space, K.Key_Return, K.Key_Enter):
        QTest.keyClick(rig.window.centralWidget(), key)
    rig.window.show_page(Page.PLAY)
    shown(rig)
    rig.window.show_page(Page.SETUP)
    process_events()
    assert rig.fake_app.commands == []


def test_the_click_sends_the_sequence_of_the_core(rig: UiRig) -> None:
    """The activity, the lock of the gate and the arm go with the click. The start of the pictures
    goes one time, when the light is on: the core refuses it before that."""
    page = sent_start(rig)
    page.start_button.click()
    page._start()
    rig.emit(light("on"), light("on", "again"), ACTIVE, FRAMES, light("on"), FRAMES)
    assert rig.fake_app.commands == [*ARM, RUN] and not page.start_button.isVisible()
    assert word(page) == "on" and "no shot" in text_of(page) and now_step(page) == 2


def test_the_start_waits_for_the_light_of_this_click(rig: UiRig) -> None:
    clicked(rig)
    rig.emit(replace(light("on"), users=("calibration",)))  # of another step
    rig.emit(light("on"))  # the core did not tell yet that the calibration state is active
    assert rig.fake_app.commands == ARM
    rig.emit(ACTIVE, light("waiting"))
    assert rig.fake_app.commands == ARM and rig.window.session_step.state == "arming"
    rig.emit(light("on"))
    assert rig.fake_app.commands == [*ARM, RUN]


def test_the_light_of_another_user_does_not_start_the_pictures(rig: UiRig) -> None:
    """The core told that the calibration state is active: only the user of the light is missing."""
    clicked(rig)
    rig.emit(ACTIVE)
    for other in ("calibration", "preview"):
        rig.emit(replace(light("on"), users=(other,)))
        assert rig.fake_app.commands == ARM and rig.window.session_step.state == "arming"
    rig.emit(replace(light("on"), users=("preview", ss.STEP)))
    assert rig.fake_app.commands == [*ARM, RUN]


def test_the_step_does_not_start_while_another_step_is_in_work(rig: UiRig) -> None:
    """Not only the button: the function that arms looks at the other steps too."""
    shown(rig)
    step = rig.window.session_step
    for event in (out.FocusEvent(1, True), out.BoardCaptureEvent(1, "paused", text="x")):
        rig.emit(event)
        rig.clear_sent()
        step.start("mat")
        assert rig.fake_app.commands == [] and step.state == "idle", event


def test_the_level_reference_of_the_page_goes_with_the_start(rig: UiRig) -> None:
    page = shown(rig)
    page.level_combo.setCurrentIndex(1)
    sent = [*ARM, cmd.RunSessionCalibration(level_reference="spirit_level_adjusted")]
    rig.clear_sent()
    page.start_button.click()
    rig.emit(ACTIVE, light("on"))
    assert rig.fake_app.commands == sent


#: docs/safety.md, section 2.5, word for word (finding S1 of pull request #471). The first one is in
#: the CAUTION, which has capital letters. If the document changes, change the page and this list.
SAFETY_SENTENCES = (
    "Keep children and animals away from the unit during the session calibration.",
    "The calibration flashes do not change the distances: 100 mm or more between the emitters "
    "and the eyes of persons and animals, and 77 mm for the failure condition (section 2.1).",
    "Do not put your head between the unit and the fixture.",
    "During the calibration frames, the lamp IR ON (D8) blinks approximately 4 times per second.",
    "A continuous light still shows a fault (section 2.1).",
    "Disconnect the USB-C power supply immediately.",
    # Of the app.
    "Keep hands and eyes clear of the strobe emitters.",
)


def test_the_button_and_the_complete_warning_are_there_before_the_click(rig: UiRig) -> None:
    page = shown(rig)
    assert page.start_button.isEnabled() and word(page) == "off"
    top = page.start_button.geometry().top()
    for label, text in ((page.caution_label, ss.CAUTION_TEXT), (page.safety_label, ss.SAFETY_TEXT)):
        assert label.isVisible() and label.text() == text and label.geometry().bottom() < top
    for part in ("arms the strobe", "immediately after the click", "calibration flashes", "100 mm"):
        assert part in ss.CAUTION_TEXT
    for sentence in SAFETY_SENTENCES:
        assert sentence in ss.SAFETY_TEXT
    assert len(ss.SAFETY_TEXT) == len(" ".join(SAFETY_SENTENCES))  # no other sentence
    first = page.steps_card.texts[0]
    assert first.isVisible() and first.text() == ss.FIXTURE_STEP_TEXT and now_step(page) == 1
    for part in (
        "The strobe must not be armed while you put, point or move the fixture.",
        "push Stop (Esc) first",
        "0.50 m to 0.78 m from camera A is permitted, 0.60 m to 0.70 m is best.",
        "The ball mark of enclosure version 2 (0.703 m) is correct.",
        "Point the fixture before you arm the strobe. Then go to the computer.",
    ):
        assert part in first.text()
    for text in (ss.START_BUTTON, ss.AGAIN_BUTTON):
        assert "this arms the strobe" in text


def test_the_buttons_take_no_keyboard_focus(rig: UiRig) -> None:
    page = shown(rig)
    for button in page.findChildren(ElidedButton):
        assert button.focusPolicy() is Qt.FocusPolicy.NoFocus, button.text()


def test_only_esc_operates_while_a_control_has_the_focus(rig: UiRig) -> None:
    page = shown(rig)
    rig.window.activateWindow()
    page.level_combo.setFocus()
    process_events()
    rig.clear_sent()
    for key in (K.Key_R, K.Key_Return, K.Key_Space):
        QTest.keyClick(page.level_combo, key)
        QTest.keyClick(page.level_combo, K.Key_Escape) if key == K.Key_Space else None
    assert [c for c in rig.fake_app.commands if c != STOP] == [] and stops(rig) >= 1


# ---------------------------------------------------------------- each way out

NOT_AWAY = ("button of the hit state", "session calibration")  # they show this page
WAYS: dict[str, Callable[[UiRig], object]] = {
    **{name: way for name, way in LEAVES.items() if name not in NOT_AWAY},
    "Back to Setup": lambda r: r.window.session_page.back_button.click(),
    "More camera settings": lambda r: r.window.open_settings(),
    "Focus of the lenses": lambda r: r.window.focus_action.trigger(),
    "Camera calibration": lambda r: r.window.camera_calibration_action.trigger(),
    "Tee zones": lambda r: r.window.tee_zones_action.trigger(),
    "the end button": lambda r: r.window.session_page.end_button.click(),
    "Esc": lambda r: QTest.keyClick(r.window.centralWidget(), K.Key_Escape),
    "lost camera": lambda r: r.emit(LOST, LOST),
    "close of the app": lambda r: r.window.close(),
}
#: The number of the Stop commands of a way out.
STATES: dict[str, tuple[Callable[[UiRig], object], int]] = {
    "clicked": (clicked, 1),
    "waiting": (waiting, 1),
    "sent": (sent_start, 1),
    "running": (running, 1),
    "not of this page": (not_of_this_page, 1),
    "solving": (solving, 0),
    "result": (with_result, 0),
    "nothing": (shown, 0),
}


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("state", STATES)
def test_each_way_out_ends_the_step_one_time(
    rig: UiRig, way: str, state: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One Stop before the end of the pictures, with no activity before it, and nothing after them.
    The calibration state stays: the fixture is on the mat (issue #647)."""
    monkeypatch.setattr("PySide6.QtGui.QDesktopServices.openUrl", lambda *_a: True)
    rig.window.log_dir = rig.data_root / "log"
    make, wanted = STATES[state]
    make(rig)
    app, before = rig.fake_app, len(rig.fake_app.commands)
    WAYS[way](rig)
    process_events()
    if way == "lost camera" and state == "not of this page":
        wanted = 0  # the page does not hold this step: the core ends it
    first = app.commands.count(STOP)
    if wanted:
        rig.window.end_page_light()  # the next way out sends nothing more
    after = app.commands[before:]
    assert app.commands.count(STOP) == first
    if way == "Esc":
        wanted = 1  # the Stop of the user, and no second one
    if way in ("end of the session", "close of the app"):
        wanted = 1  # the end of a session always sends one
    assert after.count(STOP) == wanted, after
    assert STATE_OFF not in after and not arms(after) and RUN not in after
    if wanted:
        assert not [c for c in after[: after.index(STOP)] if isinstance(c, cmd.UserActivity)]
    close_windows(rig)
    rig.proxy.wait_worker(5.0)
    rig.window.close_after_end = False


def test_a_way_out_cancels_the_start_that_waits_for_the_light(rig: UiRig) -> None:
    waiting(rig)
    rig.window.show_page(Page.PLAY)
    rig.emit(on(rig), light("on"), ACTIVE, light("on"))
    shown(rig)
    rig.emit(light("on"))
    assert rig.fake_app.commands == [*ARM, STOP]
    assert rig.window.session_step.state == "ending"
    confirm_stop(rig)
    assert rig.window.session_step.state == "idle" and rig.fake_app.commands == [*ARM, STOP]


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
        shown(rig)
        rig.emit(FRAMES)
        rig.clear_sent()
        action.trigger()
        process_events()
        away = bool(windows(rig)) or not rig.window.session_page.isVisible()
        if away or action is rig.window.log_folder_action:
            seen += 1
            assert stops(rig) == 1, action.text()
        close_windows(rig)
        rig.window.end_page_light()
        rig.emit(ACTIVE)
        confirm_stop(rig)
    assert seen >= 9


def test_the_message_after_a_way_out_tells_the_lock(rig: UiRig) -> None:
    running(rig)
    rig.window.show_page(Page.PLAY)
    assert rig.window.messages.line.text().endswith(ss.LEFT_TEXT)


# ---------------------------------------------------------------- the end needs an answer


def test_an_end_without_an_answer_is_not_an_end(rig: UiRig) -> None:
    """SAFETY: the strobe is possibly armed, and no new start is possible."""
    page = running(rig)
    rig.clear_sent()
    page.end_button.click()
    assert rig.fake_app.commands == [STOP]
    assert word(page) == "wait" and not page.start_button.isEnabled()
    late(rig)
    for arm in (on(rig), idle(rig.proxy.now_ns())):  # the core did not show the stop
        rig.emit(arm, ACTIVE)
        assert word(page) == "possibly on" and text_of(page) == ss.LOOSE_TEXT
        assert not page.start_button.isVisible() and page.end_button.isVisible()
        assert not page.leave_button.isVisible()
        assert page.steps_card.texts[1].text() == ss.LATE_STEP_TEXT
    page._start()
    assert rig.fake_app.commands == [STOP]
    page.end_button.click()
    late(rig)
    rig.window.show_page(Page.PLAY)
    assert rig.fake_app.commands == [STOP] * 3
    shown(rig)
    confirm_stop(rig)
    assert word(page) == "off" and page.start_button.isEnabled()
    assert rig.fake_app.commands == [STOP] * 3 and not page.end_button.isVisible()


def test_the_arm_state_of_before_the_click_does_not_confirm_the_end(rig: UiRig) -> None:
    """The Stop goes directly after the click: "not armed" can be of before, and the arm command is
    on its way. The end needs the end of the light too."""
    page = clicked(rig)
    page.end_button.click()
    rig.emit(idle(rig.proxy.now_ns()))
    rig.emit(stopping(rig), idle(rig.proxy.now_ns()))
    assert rig.window.session_step.state == "ending" and not page.start_button.isEnabled()
    rig.emit(light("waiting"), light("off", "ended"))
    assert rig.window.session_step.state == "idle" and page.start_button.isEnabled()


def test_the_page_waits_for_the_stop_of_the_core_after_the_pictures(rig: UiRig) -> None:
    page = running(rig)
    rig.clear_sent()
    rig.emit(SOLVES)
    assert word(page) == "wait" and ss.STROBE_ENDS_TEXT in text_of(page)
    late(rig)
    assert word(page) == "possibly on" and page.end_button.isVisible()
    assert rig.fake_app.commands == []  # the core sends this stop
    rig.window.show_page(Page.PLAY)
    assert rig.fake_app.commands == [STOP]  # but the end is not confirmed
    confirm_stop(rig)
    shown(rig)
    assert word(page) == "off" and ss.SOLVING_TEXT in text_of(page)


def test_a_late_event_of_the_step_before_does_not_end_the_new_one(rig: UiRig) -> None:
    page = running(rig)
    page.end_button.click()
    rig.emit(replace(ACTIVE, text="Session calibration #1 not done: stop."))
    confirm_stop(rig)
    rig.clear_sent()
    page.start_button.click()
    rig.emit(light("off", "the end of before"), replace(ACTIVE, text="old"), light("off"))
    assert rig.fake_app.commands == ARM and rig.window.session_step.state == "arming"
    rig.emit(ACTIVE, light("on"))
    assert rig.fake_app.commands == [*ARM, RUN]


def test_an_end_that_did_not_go_is_not_an_end(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    page = running(rig)

    def fails(_command: Any) -> bool:
        raise ValueError("test")

    with monkeypatch.context() as patch:
        patch.setattr(rig.proxy, "command", fails)
        rig.window.session_step.release()
    late(rig)
    assert word(page) == "possibly on" and page.end_button.isVisible()


# ---------------------------------------------------------------- a refusal, the light, a camera


def test_a_refused_arm_shows_the_reason(rig: UiRig) -> None:
    page = clicked(rig)
    refusal = light("off", f"The reason. {fs.CORE_AGAIN}", ss.STEP)
    rig.emit(ACTIVE, refusal)
    assert rig.fake_app.commands == ARM and word(page) == "refused"  # the strobe is known to be off
    assert "The reason." in text_of(page) and ss.AGAIN_BUTTON in text_of(page)
    assert page.start_button.isEnabled() and now_step(page) == 1


def test_a_refused_arm_with_an_armed_strobe_sends_a_stop(rig: UiRig) -> None:
    page = shown(rig)
    rig.emit(armed(rig.proxy.now_ns()))
    rig.clear_sent()
    page.start_button.click()
    rig.emit(ACTIVE, light("off", "The reason.", ss.STEP))
    assert rig.fake_app.commands == [*ARM, STOP] and word(page) == "wait"
    confirm_stop(rig)
    assert word(page) == "refused" and "The reason." in text_of(page)
    rig.emit(armed(rig.proxy.now_ns()))  # the user armed: the word tells it
    assert word(page) == "refused, but armed" and fs.ARMED_LOCKED_TEXT in text_of(page)
    rig.emit(armed(rig.proxy.now_ns(), unconfirmed=True))
    assert word(page) == "possibly on" and not page.start_button.isEnabled()


@pytest.mark.parametrize(
    "text",
    [
        "Session calibration not started: the reason.",
        "No camera calibration exists.",
        "It is for another rotation.",
    ],
)
def test_a_refused_start_of_the_pictures_stops_the_strobe(rig: UiRig, text: str) -> None:
    page = sent_start(rig)
    problem = text if text.startswith("It") else ""
    rig.emit(replace(ACTIVE, text=text, camera_problem=problem))
    assert rig.fake_app.commands == [*ARM, RUN, STOP]
    confirm_stop(rig)
    assert word(page) == "refused" and text in text_of(page)
    assert rig.fake_app.commands == [*ARM, RUN, STOP]


def test_a_start_without_an_answer_ends(rig: UiRig) -> None:
    """The timer never starts anything: it ends the step."""
    page = sent_start(rig)
    late(rig)
    assert rig.fake_app.commands == [*ARM, RUN, STOP]
    confirm_stop(rig)
    assert word(page) == "refused" and ss.NO_ANSWER_TEXT in text_of(page)


def test_the_time_of_the_answer_runs_after_the_start_of_the_pictures(rig: UiRig) -> None:
    """SAFETY: without the timer, a start without an answer keeps the strobe armed. Here the timer
    itself ends the step (a short time), not the signal of the test."""
    timer = rig.window.session_step._timer
    assert timer.interval() == fs.END_ANSWER_MS == 3000 and timer.isSingleShot()
    waiting(rig)
    assert not timer.isActive()
    timer.setInterval(20)
    rig.emit(on(rig), light("on"))
    assert rig.fake_app.commands[:4] == [*ARM, RUN]
    QTest.qWait(200)
    assert rig.fake_app.commands == [*ARM, RUN, STOP]
    assert rig.window.session_step.refused == ss.NO_ANSWER_TEXT


def test_the_time_of_the_answer_ends_with_the_answer(rig: UiRig) -> None:
    sent_start(rig)
    timer = rig.window.session_step._timer
    assert timer.isActive()
    rig.emit(FRAMES)
    assert not timer.isActive()


def test_the_end_of_the_light_before_the_pictures_ends_the_step(rig: UiRig) -> None:
    page = waiting(rig)
    rig.emit(idle(rig.proxy.now_ns()), light("off", "The light ended: the arm time."))
    assert rig.window.session_step.state == "idle"
    rig.emit(light("on"))
    assert RUN not in rig.fake_app.commands and "The light ended: the arm time." in text_of(page)


def test_a_lost_camera_ends_the_step_and_blocks_the_start(rig: UiRig) -> None:
    page = running(rig)
    rig.emit(LOST, LOST, NOT_DONE)
    confirm_stop(rig)
    assert stops(rig) == 1 and "Camera B is not connected" in text_of(page)
    assert not page.start_button.isEnabled()
    rig.emit(*CAMERAS.values())
    assert page.start_button.isEnabled()


def test_the_stop_of_the_user_is_not_a_refusal(rig: UiRig) -> None:
    page = waiting(rig)
    rig.window.send_stop()
    rig.emit(light("off", "A stop waits.", ss.STEP))
    confirm_stop(rig)
    assert word(page) == "off" and ss.USER_STOP_TEXT in text_of(page)
    assert "A stop waits" not in text_of(page) and stops(rig) == 1


def test_a_stop_after_the_last_picture_keeps_the_calculation(rig: UiRig) -> None:
    page = running(rig)
    rig.window.send_stop()
    rig.emit(SOLVES)
    confirm_stop(rig)
    assert ss.SOLVING_TEXT in text_of(page) and ss.USER_STOP_TEXT not in text_of(page)
    rig.emit(GOOD)
    assert ss.RESULT_TEXT in text_of(page)


#: The ways that end the pictures and keep the page, or come back to it.
ENDS: dict[str, Callable[[UiRig], object]] = {
    "Stop": lambda r: r.window.send_stop(),
    "the end button": lambda r: r.window.session_page.end_button.click(),
    "lost camera": lambda r: r.emit(LOST, *CAMERAS.values()),
    "tab": lambda r: (r.window.show_page(Page.PLAY), shown(r)),
}


def second_run(rig: UiRig) -> ss.SessionStepPage:
    """The pictures run again, and the result of before is there."""
    page = with_result(rig)
    page.start_button.click()
    rig.emit(replace(GOOD, text=ACTIVE_TEXT), on(rig), light("on"))
    rig.emit(replace(GOOD, text=ACTIVE_TEXT, frames_running=True))
    assert rig.window.session_step.state == "running"
    return page


@pytest.mark.parametrize("way", ENDS)
@pytest.mark.parametrize("before", [False, True])
def test_a_confirmed_end_after_the_last_picture_keeps_the_new_result(
    rig: UiRig, way: str, before: bool
) -> None:
    """After the last flash, the core waits for the last pictures. An end in this time does not
    cancel the calculation, and its confirmation can come before the core tells the calculation.
    Until the core tells the end of the pictures, no start and no end of the state by hand."""
    page = second_run(rig) if before else running(rig)
    old = GOOD if before else ACTIVE
    ENDS[way](rig)
    confirm_stop(rig)
    step = rig.window.session_step
    rig.clear_sent()
    rig.emit(replace(old, text="", frames_running=True))  # the core repeats its state
    assert step.state == "idle" and word(page) == "off"
    assert text_of(page) == ss.LAST_PICTURES_TEXT and now_step(page) == 2
    for event in (None, replace(old, text=SOLVES.text)):
        if event is not None:
            rig.emit(event)
            assert text_of(page) == ss.SOLVING_TEXT and now_step(page) == 3
        assert not page.start_button.isVisible() and not page.hand_card.isVisible()
        assert not page.result_card.isVisible()
        page._start()
        step.leave_state()
    rig.emit(replace(GOOD, session_calibration_id="sc-2"))
    assert rig.fake_app.commands == []  # no event and no blocked button sent a command
    assert step.has_new and ss.RESULT_TEXT in text_of(page) and now_step(page) == 4
    assert page.result_card.word_label.text() == "ok" and page.start_button.isEnabled()
    for text in (ss.USER_STOP_TEXT, ss.OLD_RESULT_TEXT, ss.ENDED_TEXT):
        assert text not in text_of(page)


def test_no_end_by_hand_with_a_light_in_doubt_during_the_last_pictures(rig: UiRig) -> None:
    """The word is "possibly on" until the last event of the light, also after the stop."""
    page = running(rig)
    rig.window.send_stop()
    rig.emit(stopping(rig), light("off", "ended", possibly_on=True), idle(rig.proxy.now_ns()))
    assert rig.window.session_step.state == "idle" and word(page) == "possibly on"
    assert not page.hand_card.isVisible() and not page.start_button.isVisible()
    rig.emit(NOT_DONE)
    assert page.hand_card.isVisible()


@pytest.mark.parametrize("way", ENDS)
def test_an_end_before_the_last_picture_keeps_the_old_result_old(rig: UiRig, way: str) -> None:
    """The other direction: the core ends the pictures without a calculation."""
    page = second_run(rig)
    ENDS[way](rig)
    confirm_stop(rig)
    assert not page.start_button.isVisible()
    rig.emit(replace(GOOD, text=NOT_DONE.text))
    step = rig.window.session_step
    assert not step.has_new and not step.solving and page.start_button.isEnabled()
    assert page.result_card.word_label.text() == "ok (from before)"
    if way == "Stop":
        assert ss.USER_STOP_TEXT in text_of(page) and ss.OLD_RESULT_TEXT in text_of(page)
    rig.emit(replace(GOOD, text=""))  # a later event of the old result
    assert page.result_card.word_label.text() == "ok (from before)"


def test_the_core_ends_the_pictures_without_a_result(rig: UiRig) -> None:
    page = running(rig)
    text = "Session calibration #1 not done: Each camera needs 4 or more."
    rig.emit(replace(ACTIVE, text=text))
    confirm_stop(rig)
    assert word(page) == "off" and text in text_of(page) and now_step(page) == 1
    assert not page.result_card.isVisible() and page.start_button.isEnabled()


def test_a_lost_link_is_never_off(rig: UiRig) -> None:
    page = running(rig)
    words = []
    rig.window.session_step.changed.connect(lambda: words.append(word(page)))
    lost = replace(LINK, connected=False, ready=False)
    rig.emit(lost, light("off", "The link is lost.", possibly_on=True))
    rig.emit(on(rig, unconfirmed=True), replace(ACTIVE, text="Session calibration #1 not done: x."))
    late(rig)
    assert word(page) == "possibly on" and text_of(page) == fs.LOST_TEXT
    assert not page.start_button.isEnabled() and "off" not in words
    rig.emit(LINK)
    confirm_stop(rig)
    assert word(page) == "off"


def test_a_step_that_the_page_does_not_hold_gets_the_end_button(rig: UiRig) -> None:
    page = not_of_this_page(rig)
    assert word(page) == "possibly on" and page.end_button.isVisible()
    assert not page.start_button.isVisible()
    page.end_button.click()
    confirm_stop(rig)
    assert word(page) == "off" and stops(rig) == 1


# ---------------------------------------------------------------- the texts after the pictures


def test_the_result_and_the_words_after_it(rig: UiRig) -> None:
    page = with_result(rig)
    assert word(page) == "off" and ss.RESULT_TEXT in text_of(page) and now_step(page) == 4
    assert fs.R_LOCKED_TEXT in text_of(page) and fs.R_TEXT not in text_of(page)
    card = page.result_card
    assert card.isVisible() and card.word_label.text() == "ok"
    for part in (
        "aim 1.25 deg",
        "sigma 0.036",
        "level 0.50 deg",
        "0.612 m",
        "sc-1",
        "not adjusted",
    ):
        assert part in card.values_label.text()
    assert "did not move" in card.movement_label.text()
    assert page.steps_card.texts[3].text() == ss.REMOVE_STEP_TEXT
    assert page.start_button.text() == ss.AGAIN_BUTTON and page.start_button.isEnabled()
    blocked = replace(idle(rig.proxy.now_ns()), can_arm=False, reason="The reason of the core.")
    rig.emit(blocked)
    assert f"{fs.NO_R_TEXT} The reason of the core." in text_of(page)
    rig.emit(idle(rig.proxy.now_ns()), replace(GOOD, session_cal_active=False))
    assert fs.R_TEXT in text_of(page) and now_step(page) is None


def test_an_arm_of_the_tee_watcher_goes_on(rig: UiRig) -> None:
    page = running(rig)
    rig.emit(armed(rig.proxy.now_ns()), SOLVES)  # no ``step``: not of this step
    step = rig.window.session_step
    assert step.state == "idle" and step.solving and word(page) == "armed"
    assert fs.ARMED_LOCKED_TEXT in text_of(page)
    rig.emit(light("off", "The arm of the tee watcher goes on.", possibly_on=True), GOOD)
    assert word(page) == "armed" and fs.ARMED_LOCKED_TEXT in text_of(page)
    assert stops(rig) == 0


def test_a_new_start_waits_for_the_result(rig: UiRig) -> None:
    page = solving(rig)
    assert now_step(page) == 3 and not page.start_button.isVisible()
    page._start()
    rig.emit(SOLVES)  # the core repeats its last text
    assert arms(rig.fake_app.commands) == 1
    rig.emit(replace(ACTIVE, text="Session calibration error: division"))
    assert "division" in text_of(page) and page.start_button.isEnabled()


def test_the_result_of_before_is_not_the_new_one(rig: UiRig) -> None:
    page = with_result(rig)
    page.start_button.click()
    rig.emit(replace(GOOD, text=ACTIVE_TEXT), on(rig), light("on"))
    rig.emit(replace(GOOD, text=ACTIVE_TEXT, frames_running=True))
    assert not page.result_card.isVisible()
    rig.emit(replace(GOOD, text="Session calibration #2 not done: x."))
    confirm_stop(rig)
    assert ss.OLD_RESULT_TEXT in text_of(page)
    assert page.result_card.word_label.text() == "ok (from before)" and now_step(page) == 1


SOLVER = Path(ss.__file__).parents[1] / "calibration" / "fixture_solver.py"
#: The codes of ``docs/calibration-fixture-spec.md``, sections 14.3 and 14.4.
CODES = (
    "accuracy_below_target",
    "ball_ambiguous",
    "ball_missing",
    "distance_out_of_range",
    "epipolar_error_high",
    "epipolar_warning",
    "fit_residual_high",
    "fixture_direction",
    "fixture_not_found",
    "fixture_not_measured",
    "mirror",
    "no_fixture_definition",
    "not_upright",
    "print_scale",
    "saturated",
    "scale_check_weak",
    "scale_corrected",
    "scale_error_high",
    "uncertainty_high",
    "unit_side",
)


def test_each_code_of_the_solver_has_a_text() -> None:
    """The codes of the source: a new one must get a text here."""
    import ast

    tree = ast.parse(SOLVER.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and ast.unparse(node.func).endswith("_reasons.append"):
            found |= {a.value for a in node.args if isinstance(a, ast.Constant)}
            others = [ast.unparse(a) for a in node.args if not isinstance(a, ast.Constant)]
            assert all(a.startswith("print_scale_reason(") for a in others), others
        if (
            isinstance(node, ast.Tuple)
            and len(node.elts) == 1
            and isinstance(node.elts[0], ast.Constant)
        ):
            found.add(node.elts[0].value)  # of ``_failed_result``
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple):
            found |= {e.value for e in node.value.elts if isinstance(e, ast.Constant) and e.value}
        if (  # the code that has a value (``print_scale_reason``)
            isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "PRINT_SCALE_REASON"
        ):
            found.add(ast.literal_eval(node.value))
    codes = {c for c in found if isinstance(c, str) and "_" in c or c in ("mirror", "saturated")}
    assert codes == set(CODES) == set(sr.CODES)
    for code, (meaning, action) in sr.CODES.items():
        assert meaning.endswith(".") and action.endswith("."), code


def test_the_page_tells_the_distance_and_the_direction(rig: UiRig) -> None:
    far = replace(GOOD, status="fail", reasons=("distance_out_of_range",), distance_m=0.812)
    text = with_result(rig, far).result_card.codes_label.text()
    assert "0.812 m from camera A: too far" in text and "nearer to the unit by 5 cm" in text


@pytest.mark.parametrize("code", CODES)
def test_the_page_tells_what_a_code_means_and_what_to_do(rig: UiRig, code: str) -> None:
    status = "warning" if code in sr.WARNED else "fail"
    page = with_result(rig, replace(GOOD, status=status, reasons=(code,)))
    text = page.result_card.codes_label.text()
    assert all(part in text for part in (*sr.CODES[code], code))
    assert page.result_card.word_label.text() == sr.STATUS[status][0]
    fourth = ss.REMOVE_STEP_TEXT if status == "warning" else ss.FAILED_STEP_TEXT
    title = ss.REMOVE_TITLE if status == "warning" else ss.CORRECT_TITLE
    assert title in page.steps_card.titles[3].text()
    assert page.steps_card.texts[3].text() == fourth


@pytest.mark.parametrize(
    ("status", "reasons"),
    [
        ("ok", ("new_code",)),
        ("warning", ("new_code",)),
        ("fail", ("new_code",)),
        ("great", ()),
        ("ok", ("ball_missing",)),
    ],
)
def test_an_unknown_code_or_status_is_never_good(
    rig: UiRig, status: str, reasons: tuple[str, ...]
) -> None:
    event = replace(GOOD, status=status, reasons=reasons)
    page = with_result(rig, event)
    card = page.result_card
    for code in (status if status == "great" else "", *reasons):
        assert code in card.word_label.text() + card.codes_label.text()
    assert card.word_label.text() not in ("ok", "ok, with a warning")
    assert sr.status_words(event)[2] != sr.STATUS["ok"][2]
    assert "Do not trust" in card.meaning_label.text() + card.codes_label.text()


def test_a_failed_result_without_a_calculation_shows_no_values(rig: UiRig) -> None:
    """The solver gives such a result 0.6 m and 5 degrees: it measured nothing."""
    event = replace(
        GOOD, status="fail", reasons=("ball_missing",), distance_m=0.6, aim_sigma_deg=5.0
    )
    page = with_result(rig, event)
    assert "0.600" not in page.result_card.values_label.text()
    assert "No values" in page.result_card.values_label.text()


CAMERA_PROBLEM = (
    "The camera calibration cam-1 does not apply to the cameras: camera A has the rotation 0, the "
    "calibration has 180."
)
#: A result that was good -> the key of ``PROBLEMS``, the text at the left, the text of step 1.
SPOILED: dict[str, tuple[Any, str, str, str]] = {
    "moved": (replace(GOOD, movement="moved"), "moved", ss.MOVED_RESULT_TEXT, ss.FIXTURE_STEP_TEXT),
    "moved, warning": (
        replace(GOOD, movement="moved", status="warning", reasons=("scale_corrected",)),
        "moved",
        ss.MOVED_RESULT_TEXT,
        ss.FIXTURE_STEP_TEXT,
    ),
    "moved and camera": (
        replace(GOOD, movement="moved", camera_problem=CAMERA_PROBLEM),
        "moved",
        ss.MOVED_RESULT_TEXT,
        ss.FIXTURE_STEP_TEXT,
    ),
    "camera": (
        replace(GOOD, camera_problem=CAMERA_PROBLEM),
        "camera",
        ss.CAMERA_RESULT_TEXT,
        ss.CAMERA_STEP_TEXT,
    ),
    "no camera calibration": (
        replace(GOOD, camera_calibration_id=None),
        "camera",
        ss.CAMERA_RESULT_TEXT,
        ss.CAMERA_STEP_TEXT,
    ),
}


@pytest.mark.parametrize("active", [True, False])
@pytest.mark.parametrize("name", SPOILED)
def test_a_result_that_does_not_apply_is_never_good(rig: UiRig, name: str, active: bool) -> None:
    """The word, the sentence, the four steps and the card at the left tell the same as the line of
    the movement and as the list of what is missing."""
    page = with_result(rig)
    event, problem, left, first = SPOILED[name]
    rig.emit(replace(event, session_cal_active=active))
    card = page.result_card
    assert (card.word_label.text(), card.meaning_label.text()) == sr.PROBLEMS[problem]
    assert sr.BAD in card.word_label.styleSheet() and "ok" not in card.word_label.text().split()
    for good in ("good", "uses this result"):
        assert good not in card.meaning_label.text()
    assert left in text_of(page) and ss.RESULT_TEXT not in text_of(page)
    assert now_step(page) == 1 and page.steps_card.texts[0].text() == first
    assert not [x for x in page.steps_card.titles if x.text().endswith(": done")]
    assert ("MOVED" in card.movement_label.text()) is (problem == "moved")
    assert page.start_button.isEnabled() is (problem == "moved" and not event.camera_problem)
    rig.emit(GOOD)
    assert card.word_label.text() == "ok" and ss.RESULT_TEXT in text_of(page)


def test_a_movement_that_the_page_does_not_know_is_not_good(rig: UiRig) -> None:
    page = with_result(rig, replace(GOOD, movement="new_word"))
    assert page.result_card.word_label.text() == sr.PROBLEMS["movement"][0]
    assert "Do not trust" in page.result_card.meaning_label.text()
    assert page.steps_card.texts[3].text() == ss.FAILED_STEP_TEXT


def test_a_failed_result_after_the_state_is_not_done(rig: UiRig) -> None:
    page = with_result(rig, replace(LONG, session_cal_active=False))
    assert now_step(page) == 1 and page.result_card.word_label.text() == "failed"


def test_an_ok_result_with_a_warning_code_shows_the_warning(rig: UiRig) -> None:
    page = with_result(rig, replace(GOOD, reasons=("scale_corrected",)))
    card = page.result_card
    assert (card.word_label.text(), card.meaning_label.text()) == sr.STATUS["warning"][:2]


def test_the_word_is_not_known_without_a_confirmed_state(rig: UiRig) -> None:
    """Without a step: not "off", and also not "armed"."""
    page = shown(rig)
    rig.emit(stopping(rig))
    assert word(page) == "not known" and not page.start_button.isEnabled()
    rig.emit(idle(rig.proxy.now_ns()))
    assert word(page) == "off" and page.start_button.isEnabled()


def test_the_text_before_the_click_with_an_arm_of_the_tee_watcher(rig: UiRig) -> None:
    """The button does not stop this arm: the usual text would tell that it does."""
    page = shown(rig)
    assert text_of(page) == ss.BEFORE_TEXT and "stops an arm that is on" in ss.BEFORE_TEXT
    rig.emit(replace(tee(), lit=True, gate="closed"), armed(rig.proxy.now_ns()))
    assert ss.TEE_BEFORE_TEXT in text_of(page) and ss.BEFORE_TEXT not in text_of(page)
    assert ss.ARMED_NOW_TEXT in text_of(page)


# ---------------------------------------------------------------- what is necessary


def missing(page: ss.SessionStepPage) -> list[str]:
    return [ln for ln in page.conditions_label.text().splitlines() if "MISSING" in ln]


@pytest.mark.parametrize(
    ("event", "text"),
    [
        (replace(LINK, connected=False, ready=False), "controller"),
        (LOST, "Camera B"),
        (replace(LINK, hello={"fw": "0.7.0", "proto": 5}), "0.8.0 or later"),
        (replace(LINK, hello=None), "0.8.0 or later"),
        (NO_CAL, ss.NO_CAMERA_CALIBRATION_TEXT),
        (replace(FIRST, camera_problem="It is for another rotation."), "another rotation"),
        (replace(FIRST, camera_waiting=True), "second camera"),
        (replace(CAMERAS["a"], mode="trigger"), "trigger mode"),
        (out.BoardCaptureEvent(1, "move", text="x"), "Camera calibration"),
        (out.BoardCaptureEvent(1, "paused", text="x"), "Camera calibration"),
        (out.BoardCaptureEvent(1, "failed", text="x"), "Camera calibration"),
        (out.FocusEvent(1, True), "Another calibration step"),
    ],
)
def test_what_is_missing_blocks_the_start(rig: UiRig, event: Any, text: str) -> None:
    page = shown(rig)
    assert missing(page) == [] and page.start_button.isEnabled()
    rig.emit(event)
    assert len(missing(page)) == 1 and text in missing(page)[0]
    assert not page.start_button.isEnabled()
    page.start_button.click()
    assert not arms(rig.fake_app.commands)


def test_the_list_shows_the_firmware_only_with_a_link(rig: UiRig) -> None:
    assert ss.FRAMES_PROTO == CAL_FRAMES_PROTO  # the rule of the core
    page = shown(rig)
    assert ss.FIRMWARE_OK_TEXT.format(fw=LINK.hello["fw"]) in page.conditions_label.text()
    rig.emit(replace(LINK, connected=False, ready=False, hello=None))
    assert "firmware" not in page.conditions_label.text()


def test_the_other_calibration_pages_wait_for_this_step(rig: UiRig) -> None:
    """One step has the strobe at a time: the way to another page ends this one, and the button
    there operates after the confirmed end."""
    running(rig)
    for key, page in (
        (StepKey.FOCUS, rig.window.focus_page),
        (StepKey.CAMERA_CALIBRATION, rig.window.calibration_page),
    ):
        rig.window.show_step(key)
        process_events()
        assert stops(rig) == 1 and fs.SESSION_BUSY_TEXT in page.conditions_label.text()
        assert not page.start_button.isEnabled()
    confirm_stop(rig)
    for key, page in (
        (StepKey.FOCUS, rig.window.focus_page),
        (StepKey.CAMERA_CALIBRATION, rig.window.calibration_page),
    ):
        rig.window.show_step(key)
        assert fs.SESSION_BUSY_TEXT not in page.conditions_label.text()


def test_the_r_text_of_the_other_pages_tells_the_lock(rig: UiRig) -> None:
    """While the calibration state is active, R does not arm for a shot."""
    with_result(rig)
    rig.window.show_step(StepKey.FOCUS)
    step = rig.window.focus_step
    step.ended = "Ended."
    step.changed.emit()
    text = rig.window.focus_page.state_label.text()
    assert fs.R_LOCKED_TEXT in text and fs.R_TEXT not in text


# ---------------------------------------------------------------- the fixture file


def test_the_page_shows_the_fixture_file_and_selects_one(rig: UiRig, tmp_path: Path) -> None:
    page = shown(rig)
    path = default_fixture_file(rig.window.calibration_root())
    data = json.loads(path.read_text("utf-8"))
    path.unlink()
    rig.window.show_page(Page.PLAY)
    shown(rig)
    assert page.fixture_label.text() == ss.NO_FIXTURE_TEXT
    assert ss.NO_FIXTURE_LINE in page.conditions_label.text()
    assert page.start_button.isEnabled()  # the core permits it: the result is a failed one
    design = tmp_path / "design.json"
    design.write_text(json.dumps(data | {"measured_positions_m": None, "measurement": None}))
    assert page.select_fixture_file(design) and "only the design positions" in (
        page.fixture_label.text()
    )
    assert path.read_bytes() == design.read_bytes()
    design.write_text("no JSON")
    assert not page.select_fixture_file(design)
    assert "did not keep design.json" in page.fixture_label.text()
    path.write_text("no JSON")
    rig.clear_sent()
    page.start_button.click()  # it looks at the file again
    assert rig.fake_app.commands == [] and not page.start_button.isEnabled()
    assert "not valid" in page.conditions_label.text()


def test_the_user_enters_the_size_of_the_print(
    rig: UiRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #681: the factor goes into the fixture file of the store, and the page tells it."""
    page = shown(rig)
    path = default_fixture_file(rig.window.calibration_root())
    data = json.loads(path.read_text("utf-8"))
    page.refresh_fixture()
    assert page.scale_button.isHidden()  # measured positions do not use it
    before = path.read_bytes()
    assert not page.enter_print_scale(0.9965) and path.read_bytes() == before
    assert "measured positions" in page.fixture_label.text()
    design = tmp_path / "design.json"
    design.write_text(json.dumps(data | {"measured_positions_m": None, "measurement": None}))
    assert page.select_fixture_file(design) and not page.scale_button.isHidden()
    assert "size factor" not in page.fixture_label.text()
    rig.clear_sent()
    answers = [(0.9965, False), (0.9965, True)]
    monkeypatch.setattr(ss.QInputDialog, "getDouble", lambda *_a, **_k: answers.pop(0))
    page.scale_button.click()  # the user cancels
    assert path.read_bytes() == design.read_bytes()
    page.scale_button.click()
    assert json.loads(path.read_text("utf-8"))["print_scale"] == 0.9965
    assert "size factor 0.9965" in page.fixture_label.text()
    assert not page.enter_print_scale(0.9) and "did not keep the size" in page.fixture_label.text()
    assert rig.fake_app.commands == []


def test_the_result_tells_the_size_factor(rig: UiRig) -> None:
    reasons = ("fixture_not_measured", "print_scale=0.9965")
    page = with_result(rig, replace(GOOD, status="warning", reasons=reasons))
    text = page.result_card.codes_label.text()
    assert sr.CODES["print_scale"][0] in text and "(print_scale=0.9965)" in text
    assert page.result_card.word_label.text() == sr.STATUS["warning"][0]
    # Only this code has a value.
    assert sr.UNKNOWN_CODE in sr.code_text("scale_corrected=1")


def test_the_page_reads_the_fixture_file_each_time_it_shows(rig: UiRig) -> None:
    page = rig.window.session_page
    page.refresh_fixture()  # the page was made before the file of this test
    shown(rig)
    assert "measured positions" in page.fixture_label.text()
    path = default_fixture_file(rig.window.calibration_root())
    data = path.read_bytes()
    rig.window.show_page(Page.PLAY)
    path.unlink()
    shown(rig)
    assert page.fixture_label.text() == ss.NO_FIXTURE_TEXT
    rig.window.show_page(Page.PLAY)
    path.write_bytes(data)
    shown(rig)
    assert "measured positions" in page.fixture_label.text()


# ---------------------------------------------------------------- the calibration state


def test_the_lock_of_the_ball_gate_before_the_fixture(rig: UiRig) -> None:
    page = shown(rig)
    assert not page.hand_card.isVisible()
    rig.clear_sent()
    page.lock_button.click()
    assert rig.fake_app.commands == [STATE_ON]
    rig.emit(ACTIVE)
    assert not page.lock_button.isEnabled() and page.hand_card.isVisible() and now_step(page) == 1


def test_the_end_by_hand_asks_and_tells_the_truth(rig: UiRig) -> None:
    """Issue #647: with the fixture on the mat, the core opens the ball gate for its ball."""
    page = with_result(rig)
    asked: list[str] = []
    answers = [False, True, True]

    def confirm(text: str) -> bool:
        asked.append(text)
        return answers.pop(0)

    page.confirm = confirm  # type: ignore[method-assign]
    for text in (page.hand_label.text(), ss.LEAVE_QUESTION):
        for part in ("fixture", "golf ball", "gate", "starts a shot"):
            assert part in text
    page.leave_button.click()
    assert rig.fake_app.commands == [] and asked == [ss.LEAVE_QUESTION]
    page.leave_button.click()
    assert rig.fake_app.commands == [STATE_OFF]
    rig.emit(armed(rig.proxy.now_ns()))
    page.leave_button.click()
    assert asked[-1].endswith(ss.LEAVE_ARMED_TEXT)


def test_the_question_looks_at_the_state_again(rig: UiRig) -> None:
    """The state can end, or a new session can start, while the question is open."""
    page = with_result(rig)

    def confirm(_text: str) -> bool:
        rig.emit(replace(GOOD, session_cal_active=False))
        return True

    page.confirm = confirm  # type: ignore[method-assign]
    page.leave_button.click()
    assert rig.fake_app.commands == []


def test_the_default_answer_is_no(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    seen: list[Any] = []
    box = QMessageBox.StandardButton
    monkeypatch.setattr(QMessageBox, "question", lambda *a: seen.append(a) or box.No)
    page = with_result(rig)
    page.leave_button.click()
    assert seen[0][-1] == box.No and rig.fake_app.commands == []


@pytest.mark.parametrize("state", ["waiting", "sent", "running", "solving"])
def test_no_end_by_hand_while_the_step_is_in_work(rig: UiRig, state: str) -> None:
    """The end of the state would not stop the strobe."""
    STATES[state][0](rig)
    rig.clear_sent()
    page = rig.window.session_page
    assert not page.hand_card.isVisible()
    page.confirm = lambda _text: pytest.fail("a question")  # type: ignore[method-assign]
    page.leave_button.click()
    rig.window.session_step.leave_state()
    assert rig.fake_app.commands == []


def test_the_texts_of_the_core_name_the_page(rig: UiRig) -> None:
    page = with_result(rig)
    rig.emit(replace(GOOD, text=NOT_SEEN_TEXT))
    note = page.steps_card.note_label
    assert note.isVisible() and "on the page Session calibration" in note.text()
    assert "window" not in note.text() and "Leave calibration state" in note.text()
    assert page.leave_button.text().startswith("Leave calibration state")
    rig.emit(replace(GOOD, text="A text that the page does not know."))
    assert note.text() == "A text that the page does not know."


def test_no_text_tells_to_push_a_button_that_does_not_show(rig: UiRig) -> None:
    """The end by hand is not possible while the strobe is possibly on."""
    page = with_result(rig)
    rig.emit(replace(GOOD, text=NOT_SEEN_TEXT))
    assert tells_to_leave(page) and page.leave_button.isVisible()
    rig.emit(on(rig))
    assert rig.window.session_step.loose and not page.leave_button.isVisible()
    assert not tells_to_leave(page) and page.steps_card.texts[1].text() == ss.LATE_STEP_TEXT


def test_the_mark_and_the_menu_show_the_page(rig: UiRig) -> None:
    shown(rig)
    for show in (
        rig.window.top_bar.calibration_clicked.emit,
        rig.window.calibration_action.trigger,
        lambda: rig.window.on_setup_action(StepKey.SESSION_CALIBRATION, "session_calibration"),
    ):
        rig.window.show_page(Page.PLAY)
        rig.clear_sent()
        show()
        assert rig.window.step_page is StepKey.SESSION_CALIBRATION and not rig.sent()


def test_the_hit_state_tells_what_to_do_with_the_fixture(rig: UiRig) -> None:
    running(rig)
    banner = rig.window.top_bar.banner
    assert banner.state.action == hs.SESSION_LIGHT_TEXT
    rig.emit(SOLVES)
    confirm_stop(rig)
    assert hs.SESSION_SOLVES_TEXT in (banner.state.action, banner.state.detail)
    rig.emit(GOOD)
    assert hs.FIXTURE_TEXT in (banner.state.action, banner.state.detail)
    rig.window.show_page(Page.PLAY)
    rig.window.on_banner_action("calibration")
    assert rig.window.step_page is StepKey.SESSION_CALIBRATION


def test_the_end_of_the_session_forgets_all(rig: UiRig) -> None:
    page = with_result(rig)
    rig.window.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    step = rig.window.session_step
    assert (step.state, step.status, step.solving, step.active) == ("idle", None, False, False)
    shown_again = rig.window.session_page
    rig.window.show_step(StepKey.SESSION_CALIBRATION)
    assert word(shown_again) == "no session" and not page.start_button.isEnabled()
    assert not page.hand_card.isVisible() and not page.result_card.isVisible()


# ---------------------------------------------------------------- the layout


def is_seen(page: ss.SessionStepPage, widget: QWidget) -> bool:
    view = page.scroll.viewport()
    top = widget.mapTo(view, widget.rect().topLeft())
    return top.y() >= 0 and view.rect().contains(widget.mapTo(view, widget.rect().bottomRight()))


#: A failed result with the longest texts of two codes.
LONG = replace(
    GOOD,
    status="fail",
    reasons=("fixture_not_found", "scale_error_high"),
    distance_m=0.6,
    aim_sigma_deg=5.0,
)
SIZES = (((1366, 768),), ((1920, 1080),), ((1920, 1080), (1366, 768)), ((1600, 900), (1366, 768)))
FAILED_TEXT = (
    "Session calibration #1 not done: Good pictures: 2 of 8 of camera A, 8 of 8 of camera B. Frame "
    "0: camera A: no light. Each camera needs 4 or more. Examine the lenses, the exposure, the "
    "gain and the strobe."
)


def tells_to_leave(page: ss.SessionStepPage) -> bool:
    """A text that shows tells the user to push "Leave calibration state..."."""
    texts = [w.text().lower() for w in page.content.findChildren(QLabel) if w.isVisible()]
    return any("leave calibration state" in t or "leave the calibration state" in t for t in texts)


def layout_states(rig: UiRig) -> Iterator[str]:
    """The states of the page, one after the other, with their longest texts."""
    page = shown(rig)
    rig.emit(idle(rig.proxy.now_ns()), FIRST)
    yield "start"
    rig.emit(ACTIVE)
    yield "locked"
    page.start_button.click()
    rig.emit(ACTIVE, light("waiting", core_light.STEP_OLD_ARM))
    yield "waiting"
    rig.emit(on(rig), light("on"), FRAMES)
    yield "running"
    rig.emit(SOLVES)
    confirm_stop(rig)
    yield "solving"
    rig.emit(GOOD)
    yield "result"
    rig.emit(replace(GOOD, status="warning", reasons=("scale_corrected", "fixture_not_measured")))
    yield "warning"
    rig.emit(replace(GOOD, text=NOT_SEEN_TEXT), armed(rig.proxy.now_ns()))
    yield "not seen"
    rig.emit(replace(GOOD, status="warning", reasons=("fixture_not_measured",), text=NOT_SEEN_TEXT))
    yield "not seen, warning"
    rig.emit(idle(rig.proxy.now_ns()), replace(GOOD, movement="moved"))
    yield "moved"
    rig.emit(replace(GOOD, camera_problem=CAMERA_PROBLEM))
    yield "camera problem"
    rig.emit(GOOD)
    page.start_button.click()
    rig.emit(replace(GOOD, text=ACTIVE_TEXT), on(rig), light("on"))
    rig.emit(replace(GOOD, text=ACTIVE_TEXT, frames_running=True))
    rig.emit(replace(GOOD, text=FAILED_TEXT))
    confirm_stop(rig)
    yield "not done"
    page.start_button.click()
    rig.emit(replace(GOOD, text=ACTIVE_TEXT), on(rig), light("on"))
    rig.emit(replace(GOOD, text=ACTIVE_TEXT, frames_running=True))
    rig.window.send_stop()
    confirm_stop(rig)
    yield "last pictures"
    rig.emit(replace(GOOD, text=SOLVES.text))
    rig.emit(replace(LONG, session_calibration_id="sc-2"))
    yield "failed"
    rig.emit(on(rig, unconfirmed=True))
    yield "possibly on"
    rig.emit(idle(rig.proxy.now_ns()), replace(GOOD, session_cal_active=False))
    yield "state ended"


def assert_the_session_page_fits(rig: UiRig) -> None:
    """In each state: no text and no button is cut, and the warnings, the buttons, the present step
    and the result show without a scroll. The same applies to "Leave calibration state..." when a
    text tells the user to push it. Also after the window was made smaller."""
    page = shown(rig)
    told: set[str] = set()  # the states with a text that tells to leave the calibration state
    for sizes in SIZES:
        for name in layout_states(rig):
            for size in sizes:
                rig.window.resize(*size)
                process_events(6)
            page.scroll.verticalScrollBar().setValue(0)
            where = (sizes, name)
            assert (rig.window.width(), rig.window.height()) == size, where
            for button in page.findChildren(ElidedButton):
                if button.isVisible():
                    assert button.shown_text() == button.text(), (where, button.text())
            cards = (page.card, page.steps_card, page.result_card, page.hand_card, page.values_card)
            for card in cards:
                for label in card.findChildren(QLabel):
                    if label.isVisible() and label.wordWrap():
                        needed = label.heightForWidth(label.width())
                        assert needed <= label.height(), (where, label.text())
            assert page.content.minimumSizeHint().width() <= page.scroll.viewport().width(), where
            seen: list[QWidget] = [page.state_label, page.safety_label]
            seen += [page.caution_label, page.start_button, page.end_button]
            seen += [*page.steps_card.titles, *page.steps_card.texts]
            seen += page.result_card.findChildren(QLabel)
            if tells_to_leave(page):
                told.add(name)
                assert page.leave_button.isVisible(), where
                seen += [page.leave_button, page.hand_label]
            for widget in seen:
                if widget.isVisible():
                    text = getattr(widget, "text", str)()
                    assert is_seen(page, widget), (where, text, sizes_of(page))
            buttons = page.start_button.isVisible() or page.end_button.isVisible()
            assert buttons or name in ("solving", "last pictures")
    assert told >= {"result", "warning", "not seen", "not seen, warning", "failed"}


def sizes_of(page: ss.SessionStepPage) -> str:
    view = page.scroll.viewport()
    lines = [f"viewport {view.width()}x{view.height()}, card {page.card.width()}"]
    for w in page.content.findChildren(QLabel):
        if w.isVisible() and w.text():
            top = w.mapTo(view, w.rect().topLeft()).y()
            lines.append(
                f"y {top} {w.width()}x{w.height()} px {w.font().pixelSize()} {w.text()[:30]!r}"
            )
    return "\n".join(lines)


def test_the_page_fits(rig: UiRig) -> None:
    assert_the_session_page_fits(rig)


def test_the_page_fits_with_larger_letters(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    """The rule does not depend on the letters of this computer (Windows on GitHub: #640)."""
    factor = 1.1 if font_boxes()[0] else 1.25
    for module in (step_page, ss):
        usual = module.scaled
        monkeypatch.setattr(module, "scaled", lambda *a, f=usual: round(f(*a) * factor))
    assert_the_session_page_fits(rig)


# ---------------------------------------------------------------- with the real core


@pytest.fixture
def real(
    tmp_path: Path,
    source: Any,  # noqa: F811
    no_health_limits: None,  # noqa: F811
) -> Iterator[EndToEnd]:
    """Stream mode; the calibration flashes show the fixture."""
    sim = _setup(source, 9)
    _store(tmp_path, source)
    r = EndToEnd(tmp_path, sim)
    try:
        r.start_from_the_dialog()
        r.window.session_page.refresh_fixture()
        yield r
    finally:
        r.close()
        sim.close()
    assert not sim.server.controller.armed


def spied(rig: EndToEnd, monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    commands: list[Any] = []
    send = rig.proxy.command

    def spy(command: Any) -> bool:
        if not isinstance(command, cmd.ReadSettings):
            commands.append(command)
        return send(command)

    monkeypatch.setattr(rig.proxy, "command", spy)
    return commands


def open_real(rig: EndToEnd) -> ss.SessionStepPage:
    rig.window.show_step(StepKey.SESSION_CALIBRATION)
    page = rig.window.session_page
    rig.wait(page.start_button.isEnabled, what="the button")
    return page


def frames_real(rig: EndToEnd) -> ss.SessionStepPage:
    page = open_real(rig)
    page.start_button.click()
    rig.wait(lambda: rig.window.session_step.state == "running", what="the pictures")
    return page


def give_zones(rig: EndToEnd, source: Any) -> None:  # noqa: F811
    ball = source.truth["ball_at_rest"]["cameras"]
    zones = {c: TeeZone(ball[c]["x"], ball[c]["y"], 30.0) for c in "ab"}
    rig.wait(lambda: not rig.arm.unconfirmed, what="the first stop")
    rig.proxy.command(cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones)))
    rig.wait(lambda: bool(getattr(rig.proxy.tee_event.config, "zones", None)), what="the zones")


def show_in_watch_light(rig: EndToEnd, source: Any, what: str) -> None:  # noqa: F811
    scenes = rig.sim.stream_scenes
    assert scenes is not None
    if what == "fixture":
        images = {c: (i * 0.7).astype(np.uint8) for c, i in source.fixture.items()}
    else:
        images = watch_images(source.scene, what, watch=WatchSettings(watch_flash_width_us=40))[
            True
        ]
    for camera, image in images.items():
        scenes[camera].watch = image


def has_result(rig: EndToEnd) -> bool:
    step = rig.window.session_step
    return step.has_new and step.state == "idle"


def test_the_real_calibration_with_one_click(
    real: EndToEnd, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One arm with the closed gate, 8 calibration frames, the stop of the core, and the result. The
    calibration state stays, and the end by hand ends it."""
    rig = real
    commands = spied(rig, monkeypatch)
    page = frames_real(rig)
    assert commands == [*ARM, RUN] and word(page) == "on" and not rig.ctl.gate_open
    assert not rig.ctl.inject_shot("radar") and not rig.ctl.inject_shot("mic")
    rig.wait(lambda: has_result(rig), what="the result")
    rig.wait(lambda: word(page) == "off", what="the word")
    assert rig.arm_lines() == ["ready 300", "calframes 8"] and not rig.ctl.armed
    assert page.result_card.word_label.text() == "ok" and now_step(page) == 4
    assert "0.60" in page.result_card.values_label.text()
    assert rig.window.session_step.active and commands == [*ARM, RUN]
    assert not rig.window.history.summaries
    rig.window.show_page(Page.PLAY)
    rig.settle(0.5)
    assert rig.window.session_step.active and commands == [*ARM, RUN]
    open_real(rig)
    page.confirm = lambda _text: True  # type: ignore[method-assign]
    page.leave_button.click()
    rig.wait(lambda: not rig.window.session_step.active, what="the end of the state")
    assert commands == [*ARM, RUN, STATE_OFF] and fs.R_TEXT in text_of(page)
    rig.window.show_page(Page.PLAY)
    rig.arm_with_r()


def test_the_real_second_calibration_in_the_state(real: EndToEnd) -> None:
    rig = real
    page = frames_real(rig)
    rig.wait(lambda: has_result(rig), what="the result")
    first = rig.window.session_step.status.session_calibration_id
    rig.wait(page.start_button.isEnabled, what="the button")
    page.start_button.click()
    rig.wait(lambda: rig.window.session_step.state == "running", what="the pictures")
    rig.wait(lambda: has_result(rig), what="the second result")
    assert rig.window.session_step.status.session_calibration_id != first
    assert rig.arm_lines() == ["ready 300", "calframes 8"] * 2


def test_the_real_stop_at_once(real: EndToEnd, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = real
    page = open_real(rig)
    commands = spied(rig, monkeypatch)
    page.start_button.click()
    rig.window.send_stop()
    rig.wait(lambda: word(page) == "off", what="the end")
    rig.settle(1.2)
    assert not rig.ctl.armed and ss.USER_STOP_TEXT in text_of(page)
    assert commands == [*ARM, STOP] and rig.window.session_step.active


@pytest.mark.parametrize("way", ["Stop", "tab"])
def test_the_real_end_after_the_last_flash_keeps_the_result(
    real: EndToEnd, way: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One picture does not come: the core waits up to 1 s for it after the end record. The end in
    this time is confirmed before the core tells the calculation, and the result is new."""
    monkeypatch.setattr(core_calibration._FrameRun, "collected", property(lambda _run: False))
    # The wait is longer than usual, so that the confirmation comes first on a busy computer.
    monkeypatch.setattr(core_calibration, "LAST_FRAME_WAIT_NS", 3_000_000_000)
    rig = real
    page = open_real(rig)
    commands = spied(rig, monkeypatch)
    step, seen = rig.window.session_step, []

    def look() -> None:
        # "possibly on" can show until the last event of the light.
        idle_now = step.state == "idle" and word(page) == "off"
        if idle_now and not step.has_new and commands.count(STOP):
            start = page.start_button.isVisible() or page.hand_card.isVisible()
            seen.append((text_of(page), start or page.result_card.isVisible()))

    page.start_button.click()
    manager = rig.proxy._app.core.calibration  # type: ignore[union-attr]
    rig.wait(
        lambda: (run := manager._run) is not None and run.end is not None, what="the end record"
    )
    step.changed.connect(look)
    if way == "Stop":
        rig.window.send_stop()
    else:
        rig.window.show_page(Page.PLAY)
        open_real_busy(rig)
    rig.wait(lambda: step.state == "idle", what="the confirmed stop")
    assert step.pictures and not rig.ctl.armed
    rig.wait(lambda: has_result(rig), what="the result")
    rig.settle(0.3)
    assert {text for text, _ in seen} == {ss.LAST_PICTURES_TEXT, ss.SOLVING_TEXT}
    assert not any(shows for _, shows in seen)
    assert page.result_card.word_label.text() == "ok" and ss.RESULT_TEXT in text_of(page)
    assert commands == [*ARM, RUN, STOP] and page.start_button.isEnabled()


@pytest.mark.parametrize(
    "way", ["tab", "Esc", "window", "minimised", "camera", "arm time", "fault", "focus", "board"]
)
def test_the_real_ways_out(real: EndToEnd, way: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The strobe is off after each of them, the calibration state stays, and R tells why it does
    not arm, or arms with the closed gate."""
    rig = real
    commands = spied(rig, monkeypatch)
    page = frames_real(rig)
    if way == "tab":
        rig.window.tab_bar.tabs[Page.PLAY].click()
    elif way == "Esc":
        rig.key(K.Key_Escape)
    elif way == "window":
        rig.window.profile_action.trigger()
    elif way == "minimised":
        rig.window.showMinimized()
    elif way == "camera":
        rig.proxy.events.camera_status.emit(LOST)
    elif way == "arm time":
        with rig.ctl._lock:
            rig.ctl._arm_end_us = rig.ctl.clock.now_us()
    elif way == "fault":
        rig.ctl.inject_fault("test")
    elif way == "focus":
        rig.window.show_step(StepKey.FOCUS)
    else:
        rig.window.show_step(StepKey.CAMERA_CALIBRATION)
    step = rig.window.session_step
    rig.wait(lambda: not rig.ctl.armed and step.state == "idle", what="the strobe is off")
    rig.settle(0.5)
    assert arms(commands) == 1 and commands.count(STOP) <= 1 and STATE_OFF not in commands
    if way not in ("arm time", "fault"):
        assert commands.count(STOP) == 1
    assert step.active and not step.has_new and not step.solving
    close_windows(rig)
    if way == "minimised":
        rig.window.showNormal()
    if way == "arm time":
        assert "not done" in text_of(page) and word(page) == "off"


@pytest.mark.parametrize("own", [False, True])
def test_the_real_end_of_the_state_when_the_fixture_is_gone(
    real: EndToEnd,
    source: Any,  # noqa: F811
    own: bool,
) -> None:
    """With an arm of the tee watcher, the app sees the fixture in the watch flashes: the state
    ends by itself after it is gone. With the arm of the page, the strobe goes off after the
    pictures: the app never saw the fixture, and the page tells to leave the state by hand."""
    rig = real
    give_zones(rig, source)
    show_in_watch_light(rig, source, "fixture")
    page = open_real(rig)
    step = rig.window.session_step
    page.lock_button.click()
    rig.wait(lambda: step.active, what="the lock")
    if own:
        rig.arm_with_r()
        rig.wait(lambda: rig.ctl.watch_on, what="the watch flashes")
        rig.wait(
            lambda: rig.proxy._app.core.calibration._fixture_seen,  # type: ignore[union-attr]
            what="the fixture in the watch flashes",
        )
    page.start_button.click()
    rig.wait(lambda: has_result(rig), what="the result")
    assert rig.ctl.armed is own and not rig.ctl.gate_open
    assert word(page) == ("armed" if own else "off")
    if own:
        assert fs.ARMED_LOCKED_TEXT in text_of(page)
        rig.window.send_stop()
        rig.wait(lambda: word(page) == "off", what="the stop")
    show_in_watch_light(rig, source, "absent")
    rig.arm_with_r()
    if own:
        rig.wait(lambda: not step.active, what="the end of the state")
        assert now_step(page) is None
    else:
        note = page.steps_card.note_label
        rig.wait(lambda: "Leave calibration state" in note.text(), what="the text of the core")
        assert step.active and not rig.ctl.gate_open and page.leave_button.isVisible()


def test_the_real_words_after_a_lost_link(real: EndToEnd, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = real
    page = frames_real(rig)
    opened = TcpTransport.open

    def lost(_transport: Any) -> None:
        raise OSError("the port is not there")

    monkeypatch.setattr(TcpTransport, "open", lost)
    words: list[str] = []
    rig.window.session_step.changed.connect(lambda: words.append(word(page)))
    rig.sim.server.disconnect()
    rig.wait(lambda: not rig.window.top_bar.link_status.connected, what="the lost link")
    rig.wait(lambda: rig.window.session_step.state != "running", what="the end of the pictures")
    rig.settle(0.2)
    assert word(page) == "possibly on" and rig.ctl.armed and "off" not in words
    assert "cannot stop the strobe" in text_of(page) and not page.start_button.isEnabled()
    monkeypatch.setattr(TcpTransport, "open", opened)
    rig.wait(lambda: not rig.ctl.armed, what="the stop after the link is back")
    rig.wait(lambda: word(page) == "off", what="the confirmed stop")


def test_the_real_end_of_the_session(real: EndToEnd) -> None:
    frames_real(real)
    real.window.end_session()
    real.wait(lambda: real.proxy.state == "none", 30.0, "the end")
    assert not real.ctl.armed and real.window.session_step.state == "idle"


def test_the_real_click_while_the_strobe_is_armed(real: EndToEnd) -> None:
    """A usual arm without a tee zone has an open gate: the app stops it first."""
    rig = real
    rig.arm_with_r()
    page = open_real(rig)
    page.start_button.click()
    step = rig.window.session_step
    rig.wait(lambda: step.state == "running" or word(page) == "refused", what="an answer")
    if word(page) == "refused":
        rig.settle(1.1)
        page.start_button.click()
    rig.wait(lambda: has_result(rig), what="the result")
    assert not rig.ctl.gate_open and not rig.window.history.summaries


def test_the_real_refusal_of_an_old_firmware(
    tmp_path: Path,
    source: Any,  # noqa: F811
) -> None:
    sim = _setup(source, 5)
    _store(tmp_path, source)
    rig = EndToEnd(tmp_path, sim)
    try:
        rig.start_from_the_dialog()
        rig.window.show_step(StepKey.SESSION_CALIBRATION)
        page = rig.window.session_page
        rig.wait(lambda: len(missing(page)) == 1, what="the list with only the firmware")
        rig.settle(1.1)  # the core is ready for an arm now
        assert "0.8.0 or later" in missing(page)[0] and not page.start_button.isEnabled()
        # The core decides: it refuses the step too, without the rule of the button.
        rig.window.session_step.start("mat")
        rig.wait(lambda: word(page) == "refused", what="the refusal")
        assert "firmware 0.8.0 or later" in text_of(page) and not rig.arm_lines()
        # R operates again after the end of the calibration state.
        page.confirm = lambda _text: True  # type: ignore[method-assign]
        page.leave_button.click()
        rig.wait(lambda: not rig.window.session_step.active, what="the end of the state")
        rig.window.show_page(Page.PLAY)
        rig.arm_with_r()
    finally:
        rig.close()
        sim.close()


def test_the_real_board_step_in_the_calibration_state(real: EndToEnd) -> None:
    """The page Focus of the lenses while the calibration state is active: its step operates, the
    gate stays locked, and the state stays."""
    from flopshot.calibration.board import DEFAULT_BOARD, write_board
    from flopshot.ui.board_settings import BoardValues, save_board_values

    rig = real
    write_board(DEFAULT_BOARD, rig.tmp_path)
    save_board_values(rig.store, BoardValues(str(rig.tmp_path / "board.json")))
    frames_real(rig)
    rig.wait(lambda: has_result(rig), what="the result")
    rig.window.show_step(StepKey.FOCUS)
    focus = rig.window.focus_page
    rig.wait(focus.start_button.isEnabled, what="the button of the focus")
    focus.start_button.click()
    rig.wait(lambda: rig.arm.step == "calibration", what="the light of the focus step")
    assert not rig.ctl.gate_open and rig.window.session_step.active
    page = open_real_busy(rig)
    rig.wait(lambda: not rig.ctl.armed, what="the end of the focus step")
    rig.wait(page.start_button.isEnabled, what="the button of the session calibration")
    assert rig.window.session_step.active


def open_real_busy(rig: EndToEnd) -> ss.SessionStepPage:
    rig.window.show_step(StepKey.SESSION_CALIBRATION)
    QApplication.processEvents()
    return rig.window.session_page
