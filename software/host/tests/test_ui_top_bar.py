"""The top bar of the main window (ui/top_bar.py, issue #554): the banner of the hit state, the
marks of the connections and the safety block. Qt runs offscreen. The first tests use the fake
app, the last ones the real core with the simulated controller."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFont, QFontMetrics, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QWidget
from test_ui_end_to_end import EndToEnd
from test_ui_opengolfsim_window import ogs
from ui_rig import UiRig, font_boxes, process_events, qapp

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.output.sendstate import LinkState
from flopshot.runner.simulate import TEE_BALL
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.ui import fake, style
from flopshot.ui.hit_state import HitKind, HitState
from flopshot.ui.keys import Action
from flopshot.ui.main_window import MainWindow
from flopshot.ui.status import LINK_LOST_DETAIL
from flopshot.ui.top_bar import (
    ACTION_BUTTONS,
    ConnectionMarks,
    HitStateBanner,
    SafetyBlock,
    draw_symbol,
    scaled,
)

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

S = 1_000_000_000
LINK = out.LinkStatus(1, True, True, "ready", {"fw": "0.13.0", "proto": 3})
LOST = out.LinkStatus(2, False, False, "port lost")
CAL = out.CalibrationStatusEvent(1, "cam-1", False, "cal-1", "ok")


@pytest.fixture(autouse=True)
def app() -> object:
    return qapp()


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


def armed(now: int, seconds: float = 100, **changes: Any) -> Any:
    state = out.ArmState(
        now, True, "armed", "armed", now + int(seconds * S), now + 2460 * S, True, "", 200
    )
    return replace(state, **changes)


def idle(now: int, reason: str = "") -> Any:
    return out.ArmState(now, False, "Not armed.", "idle", None, None, not reason, reason)


def banner_state(window: MainWindow) -> HitState:
    return window.top_bar.banner.state


def is_whole(window: QWidget, widget: QWidget) -> bool:
    corner = widget.mapTo(window, QPoint(widget.width() - 1, widget.height() - 1))
    return widget.isVisible() and window.rect().contains(corner)


def assert_safety_block(window: MainWindow) -> None:
    """The arm text is complete, and Ready and Stop are in the window, in each state."""
    block = window.top_bar.safety
    label = block.arm_label
    assert label.text() and is_whole(window, label)
    assert label.heightForWidth(label.width()) <= label.height()
    for action, text in ((Action.READY, "R  Ready"), (Action.STOP, "Esc  Stop")):
        button = window.buttons[action]
        assert block.isAncestorOf(button) and is_whole(window, button)
        assert button.shown_text() == text and button.isEnabled()
        assert button.focusPolicy() is Qt.FocusPolicy.NoFocus


# ---------------------------------------------------------------- the banner


def word_width(banner: HitStateBanner, pixels: int) -> int:
    font = QFont(banner.font())
    font.setPixelSize(pixels)
    font.setBold(True)
    return QFontMetrics(font).horizontalAdvance(banner.state.word)


def test_the_word_is_large_at_the_two_window_widths(rig: UiRig) -> None:
    """The word is always complete: this has priority over its size. With the fonts of the
    app it has the size of the design. On a platform without fonts (Windows CI: 1 em for each
    character) it is too wide for that size, and it has the largest letters that fit."""
    banner = rig.window.top_bar.banner
    for width, height, pixels in ((1366, 768, 46), (1920, 1040, 64)):
        rig.window.resize(width, height)
        process_events()
        for word in ("TEE NOT WATCHED", "NOT CALIBRATED", "TEE READY", "RESULT #9999"):
            banner.show_state(replace(banner.state, word=word))
            space = banner.width() - banner._text_left() - banner.PAD
            assert word_width(banner, banner.word_px) <= space, (width, word)
            if font_boxes()[0] and word_width(banner, pixels) > space:
                assert word_width(banner, banner.word_px + 1) > space, (width, word)
            else:
                assert banner.word_px == pixels, (width, word)
    assert [scaled((46, 64), w) for w in (800, 1366, 1920, 2560)] == [46, 46, 64, 64]


def test_the_banner_never_cuts_the_word_and_tells_when_the_action_is_cut() -> None:
    banner = HitStateBanner()
    banner.resize(560, 100)
    banner.show()
    banner.show_state(HitState(HitKind.NOT_READY, "NOT READY", "Short.", style.MISSED, "pause"))
    assert banner.complete and banner.action_lines == ["Short."]
    long = "a long reason of the core " * 20
    banner.show_state(replace(banner.state, action=long, detail="more"))
    assert not banner.complete and banner.action_lines[-1].endswith("…")
    assert long in banner.toolTip() and "more" in banner.toolTip()
    banner.resize(banner.minimumSizeHint())
    assert banner.word_px < 46
    banner.deleteLater()


def test_the_values_of_a_result_keep_their_gaps() -> None:
    banner = HitStateBanner()
    banner.resize(1400, 140)  # one line, also with 1 em for each character
    text = "Ball speed 125.3 mph   Launch 17.8 deg   1.6 deg L"
    banner.show_state(HitState(HitKind.RESULT, "RESULT #0042", text, style.RESULT, "flag"))
    assert banner.action_lines == [text]
    banner.deleteLater()


def test_stop_is_the_easiest_control_to_hit(rig: UiRig) -> None:
    window = rig.window
    ready, stop = window.buttons[Action.READY], window.buttons[Action.STOP]
    letters = window.top_bar.arm_label
    for width, height in ((1366, 698), (1920, 1040)):
        window.resize(width, height)
        process_events()
        assert stop.height() >= 1.8 * ready.height() and stop.width() >= 150
        assert stop.width() >= ready.width() and is_whole(window, stop)
        assert stop.height() >= 1.5 * letters.fontMetrics().height()


def test_the_minimum_width_does_not_change_with_the_link_to_opengolfsim(rig: UiRig) -> None:
    """If it changes, a resize to ``minimumSizeHint`` can give another size (Windows CI). It
    leaves a margin on the small screen, also with 1 em for each character."""
    rig.start()
    bar, widths = rig.window.top_bar, set()
    for link in LinkState:
        bar.set_opengolfsim(ogs(link))
        widths.add(bar.minimumSizeHint().width())
    assert len(widths) == 1 and widths.pop() <= 1366 - 60


def test_each_symbol_draws_something_different() -> None:
    from typing import get_args

    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter

    from flopshot.ui.hit_state import Symbol

    seen = set()
    for symbol in get_args(Symbol):
        image = QImage(40, 40, QImage.Format.Format_RGB32)
        image.fill(0)
        painter = QPainter(image)
        draw_symbol(painter, symbol, QRectF(0, 0, 40, 40), QColor("white"))
        painter.end()
        seen.add(bytes(image.constBits()))
    assert len(seen) == len(get_args(Symbol))


def test_the_button_gives_the_action_and_takes_no_focus() -> None:
    banner = HitStateBanner()
    banner.resize(600, 100)
    banner.show()
    asked: list[str] = []
    banner.action_requested.connect(asked.append)
    for action, (text, _) in ACTION_BUTTONS.items():
        state = replace(banner.state, button=action)  # type: ignore[arg-type]
        banner.show_state(state)
        assert banner.button.isVisible() and banner.button.text() == text
        QTest.mouseClick(banner.button, Qt.MouseButton.LeftButton)
    assert asked == ["start_session", "calibration", "tee_zones"]
    assert banner.button.focusPolicy() is Qt.FocusPolicy.NoFocus
    banner.show_state(replace(banner.state, button=None))
    assert not banner.button.isVisible()
    QTest.mouseClick(banner, Qt.MouseButton.LeftButton)
    assert len(asked) == 3
    banner.deleteLater()


# ---------------------------------------------------------------- the marks


def test_connect_shows_only_for_a_device_that_is_not_connected() -> None:
    marks = ConnectionMarks()
    marks.show()
    asked: list[str] = []
    marks.reconnect.connect(asked.append)
    marks.show_link(LINK)
    marks.show_camera("a", out.CameraStatus(1, "a", True, "trigger", "ok"))
    marks.show_camera("b", None)
    assert not any(b.isVisible() for b in marks.reconnect_buttons.values())
    marks.show_link(LOST)
    marks.show_camera("b", out.CameraStatus(1, "b", False, None, "gone"))
    shown = [t for t, b in marks.reconnect_buttons.items() if b.isVisible()]
    assert shown == ["controller", "b"]
    for target in shown:
        marks.reconnect_buttons[target].click()
    assert asked == ["controller", "b"]
    marks.deleteLater()


# ---------------------------------------------------------------- the safety block


def show_arm(block: SafetyBlock, arm: Any, now: int, connected: bool = True) -> None:
    block.show_arm(arm, now, connected, wall_now_s=0.0, maybe_armed_until_s=None, not_sent="")


def test_the_time_bar_and_the_automatic_time() -> None:
    block = SafetyBlock()
    show_arm(block, armed(0, 200), 0)
    assert block.time_bar.fraction == 1.0 and block.auto_label.text() == "auto 41 min"
    show_arm(block, armed(0, 200), 150 * S)
    assert block.time_bar.fraction == 0.25
    show_arm(block, armed(0, 200), 300 * S)
    assert block.time_bar.fraction == 0.0
    show_arm(block, idle(0), 0)
    assert block.time_bar.fraction == 0.0 and block.auto_label.text() == ""
    # A bench arm has no arm time setting: the longest time that the block saw is the full bar.
    bench = armed(0, 60, state="bench", arm_time_s=None)
    show_arm(block, bench, 0)
    show_arm(block, bench, 30 * S)
    assert block.time_bar.fraction == 0.5
    block.deleteLater()


@pytest.mark.parametrize(
    ("arm", "lost"),
    [
        (armed(0), True),
        (armed(0, state="stopped"), True),
        (armed(0, armed=False, unconfirmed=True), True),
        (idle(0), False),
        (None, False),
    ],
)
def test_the_line_about_the_lost_link(rig: UiRig, arm: Any, lost: bool) -> None:
    """The line is visible (not only in the tooltip) and complete."""
    bar = rig.window.top_bar
    rig.window.resize(1366, 698)
    bar.set_arm(arm)
    bar.set_link(LINK)
    process_events()
    label = bar.safety.lost_label
    assert not label.isVisible()
    bar.set_link(LOST)
    process_events()
    assert label.isVisible() is lost
    if lost:
        assert label.text() == LINK_LOST_DETAIL and is_whole(rig.window, label)
        needed = label.fontMetrics().boundingRect(
            label.contentsRect(), Qt.TextFlag.TextWordWrap, label.text()
        )
        assert needed.height() <= label.height()
        assert_safety_block(rig.window)


# ---------------------------------------------------------------- the main window, fake app


def test_the_safety_block_in_each_state(rig: UiRig) -> None:
    window = rig.window
    seen: set[HitKind] = set()

    def look() -> None:
        for size in ((1366, 698), (1920, 1040)):
            window.resize(*size)
            process_events()
            assert_safety_block(window)
        seen.add(banner_state(window).kind)

    look()  # no session
    rig.start()
    now = rig.clock.value
    rig.emit(LINK, out.CalibrationStatusEvent(1, None, False, None, None), idle(now))
    look()  # not calibrated
    rig.emit(CAL)
    look()  # not ready
    rig.emit(armed(now))
    assert window.top_bar.arm_label.text() == "ARMED 100 s"
    look()  # tee not watched
    rig.emit(fake.tee_event("placed", gate="open"))
    look()  # tee ready
    rig.emit(out.ShotStarted(now, 1, 1))
    look()  # shot
    rig.emit(fake.completed(fake.make_shot_record(1)))
    look()  # result, or the analysis runs
    rig.emit(
        out.AnalysisWritten(now, 1, False, None, None, None, None, None, "record 1: no ball image")
    )
    look()
    rig.emit(out.FaultRaised(now, "Strobe on time", False))
    look()
    assert seen == set(HitKind)


def test_the_reason_why_it_cannot_arm_shows_one_time(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    row = rig.window.session_row
    reason = "The free disk space is less than 2 GB."
    rig.window.resize(1366, 698)
    rig.emit(CAL, idle(now, reason))
    # No link yet: NOT CONNECTED does not tell the reason, thus the session row does.
    assert banner_state(rig.window).kind is HitKind.NOT_CONNECTED
    assert row.reason_label.text() == f"Cannot arm: {reason}"
    rig.emit(LINK)
    assert banner_state(rig.window).kind is HitKind.NOT_READY
    assert reason in rig.window.top_bar.banner.shown_texts()
    assert row.reason_label.text() == ""
    # The banner cannot show all of a very long reason: the row keeps it.
    rig.emit(idle(now, "a very long reason of the core " * 20))
    assert not rig.window.top_bar.banner.complete
    assert row.reason_label.text().startswith("Cannot arm: a very long")


def test_the_buttons_of_the_banner_open_the_windows_and_send_nothing_dangerous(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No Ready, Stop, BenchArm or ManualTrigger from the banner, in each state."""
    opened: list[str] = []
    window = rig.window
    monkeypatch.setattr(window, "start_session_dialog", lambda: opened.append("session"))
    monkeypatch.setattr(window, "open_calibration", lambda: opened.append("calibration"))
    monkeypatch.setattr(window, "open_preview", lambda: opened.append("preview"))
    banner = window.top_bar.banner

    def click() -> None:
        QTest.mouseClick(banner, Qt.MouseButton.LeftButton)
        if banner.button.isVisible():
            QTest.mouseClick(banner.button, Qt.MouseButton.LeftButton)
        QTest.keyClick(window.centralWidget(), Qt.Key.Key_Space)
        process_events()

    click()
    assert opened == ["session"]
    rig.start()
    now = rig.clock.value
    rig.emit(LINK, out.CalibrationStatusEvent(1, None, False, None, None), idle(now))
    rig.clear_sent()
    click()
    assert opened == ["session", "calibration"]
    rig.emit(CAL)
    click()
    rig.emit(armed(now))
    click()
    assert opened == ["session", "calibration", "preview"]
    rig.emit(fake.tee_event("placed", gate="open"))
    click()
    assert len(opened) == 3
    assert rig.sent() == []


def test_the_space_bar_pushes_no_button_of_the_top_bar(rig: UiRig) -> None:
    rig.start()
    rig.clear_sent()
    for button in rig.window.top_bar.findChildren(QPushButton):
        assert button.focusPolicy() is Qt.FocusPolicy.NoFocus, button.text()
    QTest.mouseClick(rig.window.buttons[Action.READY], Qt.MouseButton.LeftButton)
    rig.clear_sent()
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Space)
    assert rig.sent() == []


def test_stop_sends_only_stop_in_each_state(rig: UiRig) -> None:
    """The Stop button and Esc: ``Stop`` one time, with no user activity before it."""
    rig.start()
    now = rig.clock.value
    states: list[Any] = [
        LINK,
        idle(now),
        armed(now),
        fake.tee_event("placed", gate="open"),
        out.ShotStarted(now, 1, 1),
        LOST,
        armed(now, state="stopped"),
    ]
    stop = rig.window.buttons[Action.STOP]
    for event in states:
        rig.emit(event)
        rig.clear_sent()
        assert stop.isEnabled() and stop.isVisible()
        QTest.mouseClick(stop, Qt.MouseButton.LeftButton)
        assert rig.sent() == ["Stop"], event
        QTest.keyClick(rig.window.centralWidget(), Qt.Key.Key_Escape)
        assert rig.sent() == ["Stop", "Stop"], event


def test_ready_comes_from_the_key_r_and_from_one_button(rig: UiRig) -> None:
    rig.start()
    rig.clear_sent()
    ready = [b for b in rig.window.findChildren(QPushButton) if b.text() == "R  Ready"]
    assert ready == [rig.window.buttons[Action.READY]]
    ready[0].click()
    assert rig.sent().count("Ready") == 1
    rig.clear_sent()
    central = rig.window.centralWidget()
    none = Qt.KeyboardModifier.NoModifier
    QApplication.sendEvent(central, QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_R, none, "r"))
    for _ in range(5):  # a held key
        event = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_R, none, "r", True)
        QApplication.sendEvent(central, event)
    assert rig.sent().count("Ready") == 1


def test_a_closed_fault_window_leaves_the_steps_in_the_hit_state(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    rig.emit(LINK, CAL, idle(now), out.FaultRaised(now, "Strobe on time", True))
    assert banner_state(rig.window).kind is HitKind.FAULT
    # A later fault without the instruction does not take the instruction away.
    rig.emit(out.FaultRaised(now, "Second", False))
    assert banner_state(rig.window).action.startswith("DISCONNECT THE POWER SUPPLY NOW.")
    assert rig.window.fault_window is not None
    rig.window.on_fault_acknowledged()
    state = banner_state(rig.window)
    assert state.kind is HitKind.NOT_READY
    assert state.action.startswith("Disconnect the power supply first.")
    rig.emit(armed(now))
    rig.emit(idle(now))
    assert banner_state(rig.window).action == "Push R to arm the strobe."


def test_a_missed_shot_and_the_time_of_the_result(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    rig.emit(LINK, CAL, armed(now, 1000), fake.tee_event("no_ball"))
    rig.emit(out.DumpProgress(now, 1, 0, None, 0, None, "receiving"))
    assert banner_state(rig.window).action == "Missed shot: receiving the data..."
    rig.emit(fake.completed(fake.make_missed_record(1)))
    assert banner_state(rig.window).word == "MISSED"
    rig.clock.advance(7.9)
    rig.window.tick()
    assert banner_state(rig.window).kind is HitKind.RESULT
    rig.clock.advance(0.2)
    rig.window.tick()
    assert banner_state(rig.window).kind is HitKind.NOT_READY


def test_a_new_ball_on_the_tee_ends_the_result(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    rig.emit(LINK, CAL, armed(now), fake.tee_event("placed", gate="open"))
    rig.emit(fake.completed(fake.make_missed_record(1)))
    rig.emit(fake.tee_event(None))
    rig.emit(fake.tee_event("no_ball"))
    assert banner_state(rig.window).kind is HitKind.RESULT
    rig.emit(fake.tee_event("moving"))
    assert banner_state(rig.window).kind is HitKind.NOT_READY


# ---------------------------------------------------------------- the real core


def wait_for(e2e: EndToEnd, kind: HitKind) -> HitState:
    e2e.wait(lambda: banner_state(e2e.window).kind is kind, 40.0, f"the state {kind}")
    assert_safety_block(e2e.window)
    return banner_state(e2e.window)


@pytest.fixture
def e2e(tmp_path: Path, tee_sim_setup: Any) -> Iterator[EndToEnd]:
    rig = EndToEnd(tmp_path, tee_sim_setup)
    rig.window.resize(1366, 698)
    try:
        yield rig
    finally:
        rig.close()


def test_the_states_of_a_session_with_the_real_core(e2e: EndToEnd) -> None:
    assert wait_for(e2e, HitKind.NOT_CONNECTED).button == "start_session"
    e2e.start_from_the_dialog("states")
    state = banner_state(e2e.window)
    assert state.kind in (HitKind.NOT_CALIBRATED, HitKind.NOT_READY)
    e2e.arm_with_r()
    assert wait_for(e2e, HitKind.ARMED_NOT_WATCHED).button == "tee_zones"
    assert re.fullmatch(r"ARMED \d+ s", e2e.arm_text())
    e2e.key(Qt.Key.Key_Escape)
    e2e.wait(lambda: not e2e.ctl.armed and e2e.arm.can_arm, what="stopped")

    scenes = e2e.sim.scenes
    assert scenes is not None
    for scene in scenes.values():
        scene.remove()
    zones = {c: TeeZone(*TEE_BALL[c], 45.0) for c in ("a", "b")}
    e2e.proxy.command(cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones, still_s=0.5)))
    e2e.wait(lambda: e2e.proxy.tee_event is not None and e2e.proxy.tee_event.enabled, what="tee")
    e2e.arm_with_r()
    e2e.wait(lambda: banner_state(e2e.window).action.startswith("Put a ball"), what="no ball")
    assert wait_for(e2e, HitKind.NOT_READY).word == "NOT READY"
    for camera, scene in scenes.items():
        scene.place(*TEE_BALL[camera])
    assert wait_for(e2e, HitKind.READY).word == "TEE READY"
    assert e2e.ctl.armed
    e2e.wait(lambda: e2e.ctl.inject_shot("radar"), what="the trigger")
    for scene in scenes.values():
        scene.remove()  # the ball flies: a ball that stays on the tee ends the result
    # This session has no live analysis: the record is the end of the shot.
    assert wait_for(e2e, HitKind.RESULT).action.startswith("NO RESULT: ")
    e2e.key(Qt.Key.Key_Escape)
    e2e.wait(lambda: not e2e.ctl.armed, what="not armed")


def test_the_link_lost_while_armed_with_the_real_core(e2e: EndToEnd) -> None:
    e2e.start_from_the_dialog("lost")
    e2e.arm_with_r()
    faults = e2e.sim.server.faults
    faults.silent = True
    assert wait_for(e2e, HitKind.NOT_CONNECTED).action.startswith("The controller ")
    assert "(link lost)" in e2e.arm_text() and "NOT ARMED" not in e2e.arm_text()
    label = e2e.window.top_bar.safety.lost_label
    assert label.text() == LINK_LOST_DETAIL and is_whole(e2e.window, label)
    faults.silent = False
    bar = e2e.window.top_bar
    e2e.wait(lambda: bar.link_status.ready, 60.0, "the link again")
    assert not label.isVisible()
    e2e.key(Qt.Key.Key_Escape)
    e2e.wait(lambda: not e2e.ctl.armed, what="not armed")


def test_a_fault_with_the_real_core(e2e: EndToEnd) -> None:
    e2e.start_from_the_dialog("fault")
    e2e.arm_with_r()
    e2e.ctl.inject_fault()
    assert wait_for(e2e, HitKind.FAULT).word == "FAULT"
    assert e2e.window.fault_window is not None and e2e.window.fault_window.isVisible()
    e2e.window.fault_window.close()
