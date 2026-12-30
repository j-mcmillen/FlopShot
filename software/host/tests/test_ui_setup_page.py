"""The page Setup in the main window (issue #593): the rows, their buttons, the pictures of the
cameras and the mark of the tab. The last tests use the real core with the simulated controller."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from live_calibration_rig import camera_result, make_source, make_store, turned_calibration_images
from ogs_server import SimOpenGolfSim
from PySide6.QtCore import QPoint, Qt
from test_ui_end_to_end import EndToEnd
from test_ui_opengolfsim import ogs_commands, status
from test_ui_setup_steps import ALL_DONE, CAL, CAMERAS, LINK, NO_CAL, NO_ZONES, tee
from test_ui_tee_windows import open_settings, tee_box, tee_commands
from test_ui_top_bar import armed, idle
from ui_rig import UiRig, process_events

from flopshot.cameras.interface import Frame
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import SessionParams
from flopshot.output.sendstate import LinkState
from flopshot.runner.play import played_params
from flopshot.runner.simulate import TEE_BALL, SimSetup, make_sim_setup
from flopshot.sim.play import SessionPlayer, load_source
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.ui import calibration_window, preview_window, settings_window
from flopshot.ui import setup_pictures as sp
from flopshot.ui import setup_steps as ss
from flopshot.ui.page_frame import Page
from flopshot.ui.preferences import Preferences
from flopshot.ui.setup_steps import StepKey, StepState
from flopshot.ui.tee_settings import (
    NEXT_ARM_TEXT,
    NO_ZONE_TEXT,
    REMEMBERED_ON_TEXT,
    load_remembered,
)

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

#: The page itself never sends one of these.
FORBIDDEN = (cmd.Ready, cmd.BenchArm, cmd.ManualTrigger, cmd.StopController, cmd.SetPreview)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        r.window.show_page(Page.SETUP)
        yield r
        settings = settings_window.find_settings(r.window)
        if settings is not None:
            settings.close()
        for kind in (preview_window.PreviewWindow, calibration_window.CalibrationWindow):
            for window in r.window.findChildren(kind):
                window.close()


def all_done(rig: UiRig) -> None:
    rig.emit(LINK, *CAMERAS.values(), CAL, tee())


def row(rig: Any, key: StepKey) -> Any:
    return rig.window.setup_page.rows[key]


def push(rig: UiRig, key: StepKey) -> None:
    button = row(rig, key).button
    assert button.isVisible() and button.isEnabled(), key
    button.click()
    process_events()


def no_forbidden_command(rig: UiRig) -> None:
    assert not [c for c in rig.fake_app.commands if isinstance(c, FORBIDDEN)]


# ---------------------------------------------------------------- the rows


def test_the_rows_follow_the_events_of_the_core(rig: UiRig) -> None:
    window = rig.window
    assert window.tab_bar.mark_button.text() == "no session"
    assert row(rig, StepKey.CONNECTION).button.text() == "Start a session..."
    rig.start()
    rig.emit(LINK, *CAMERAS.values(), NO_CAL, tee(NO_ZONES, enabled=False, on=False))
    assert window.tab_bar.mark_button.text() == "4 to do"
    assert row(rig, StepKey.CONNECTION).state_label.text() == "done"
    assert row(rig, StepKey.TEE_ZONES).text_label.text() == ss.NO_ZONES_TEXT
    all_done(rig)
    assert window.tab_bar.mark_button.text() == "\N{CHECK MARK} all steps done"
    rig.emit(out.CameraStatus(1, "a", False, None, "lost"))
    assert window.tab_bar.mark_button.text() == "1 problem"
    assert row(rig, StepKey.CONNECTION).state_label.text() == "problem"
    no_forbidden_command(rig)


def test_each_row_has_its_number_its_word_and_all_its_text(rig: UiRig) -> None:
    rig.start()
    all_done(rig)
    for number, step in enumerate(rig.window.setup_page.steps, start=1):
        shown = row(rig, step.key)
        assert shown.number_label.text() == str(number)
        assert shown.state_label.text() == step.state_word
        assert shown.title_label.text() == step.title
        assert step.text in shown.toolTip()
        assert shown.button.focusPolicy() == Qt.FocusPolicy.NoFocus


def test_the_texts_of_an_old_session_go_with_the_session(rig: UiRig) -> None:
    rig.start()
    all_done(rig)
    text = "The kept tee zone of camera B is for other images. The zone is not used."
    rig.emit(
        out.Message(1, "warning", "tee", text),
        tee(replace(tee().config, zones={"a": TeeZone(1, 1, 9)}), saved=tee().config),
    )
    assert row(rig, StepKey.TEE_ZONES).text_label.text() == text
    rig.window.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert {s.state for s in rig.window.setup_page.steps} <= {
        StepState.NOT_KNOWN,
        StepState.OPTIONAL,
    }
    rig.start("next")
    assert not rig.window.zone_texts


# ---------------------------------------------------------------- the buttons


@pytest.mark.parametrize(
    ("key", "tab"),
    [
        (StepKey.FOCUS, "Camera calibration"),
        (StepKey.CAMERA_CALIBRATION, "Camera calibration"),
        (StepKey.SESSION_CALIBRATION, "Session calibration"),
    ],
)
def test_a_calibration_button_opens_its_tab(rig: UiRig, key: StepKey, tab: str) -> None:
    rig.start()
    all_done(rig)
    push(rig, key)
    (window,) = rig.window.findChildren(calibration_window.CalibrationWindow)
    assert window.isVisible() and window.tabs.tabText(window.tabs.currentIndex()) == tab
    no_forbidden_command(rig)


def test_the_focus_step_is_in_the_tab_that_the_row_opens(rig: UiRig) -> None:
    rig.start()
    push(rig, StepKey.FOCUS)
    (window,) = rig.window.findChildren(calibration_window.CalibrationWindow)
    assert window.camera_tab.isAncestorOf(window.focus_first_check)


@pytest.mark.parametrize(
    ("key", "tab"), [(StepKey.CONNECTION, "Controller"), (StepKey.PICTURES, "Cameras")]
)
def test_a_settings_button_opens_its_tab(rig: UiRig, key: StepKey, tab: str) -> None:
    rig.start()
    all_done(rig)
    push(rig, key)
    window = settings_window.find_settings(rig.window)
    assert window is not None and window.isVisible()
    assert window.tabs.tabText(window.tabs.currentIndex()) == tab
    no_forbidden_command(rig)


@pytest.mark.parametrize("device", ["controller", "a", "b"])
def test_the_button_of_a_lost_device_connects_it_again(rig: UiRig, device: str) -> None:
    rig.start()
    all_done(rig)
    if device == "controller":
        rig.emit(out.LinkStatus(1, False, False, "port lost"))
    else:
        rig.emit(out.CameraStatus(1, device, False, None, "lost"))  # type: ignore[arg-type]
    rig.clear_sent()
    push(rig, StepKey.CONNECTION)
    from_row = list(rig.fake_app.commands)
    rig.clear_sent()
    rig.window.reconnect(device)  # the menu Connection
    assert from_row == list(rig.fake_app.commands) and len(from_row) == 2  # UserActivity, Reconnect


def test_only_the_button_of_the_zones_opens_the_preview(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[Any] = []
    monkeypatch.setattr(preview_window, "open_preview", lambda *a: opened.append(a))
    rig.start()
    all_done(rig)
    assert opened == []
    push(rig, StepKey.TEE_ZONES)
    assert opened == [(rig.window, rig.proxy)]
    no_forbidden_command(rig)


def test_the_first_button_starts_a_session(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    monkeypatch.setattr(rig.window, "start_session_dialog", lambda: calls.append(1))
    push(rig, StepKey.CONNECTION)
    assert calls == [1]


# ---------------------------------------------------------------- the tee watcher


def from_the_settings_window(rig: UiRig, on: bool) -> list[cmd.SetTeeWatch]:
    rig.clear_sent()
    window = open_settings(rig)
    box = tee_box(window)
    box.enabled.setChecked(on)
    box.apply_button.click()
    window.close()
    return tee_commands(rig.fake_app)


@pytest.mark.parametrize("on", [True, False])
@pytest.mark.parametrize("zones", [True, False])
def test_the_switch_sends_what_the_settings_window_sends(rig: UiRig, on: bool, zones: bool) -> None:
    rig.start()
    all_done(rig)
    config = replace(tee().config, still_s=2.5, lit=False)
    config = config if zones else replace(config, zones={})
    event = tee(config, enabled=not on, on=not on)
    rig.emit(event)
    rig.clear_sent()
    assert row(rig, StepKey.TEE_WATCHER).button.text() == ("Switch on" if on else "Switch off")
    push(rig, StepKey.TEE_WATCHER)
    sent = tee_commands(rig.fake_app)
    if on and not zones:  # the settings window refuses it too
        assert sent == [] == from_the_settings_window(rig, on)
        assert rig.window.messages.entries()[0].endswith(NO_ZONE_TEXT)
        return
    assert rig.sent() == ["SetTeeWatch"] and sent[0].enabled is on
    assert (sent[0].config.still_s, sent[0].config.lit) == (2.5, False)
    remembered = load_remembered(rig.store)
    rig.emit(event)
    assert from_the_settings_window(rig, on) == sent
    assert load_remembered(rig.store) == remembered == sent[0]


def test_while_the_strobe_is_armed_the_row_tells_the_next_arm(rig: UiRig) -> None:
    rig.start()
    all_done(rig)
    rig.emit(armed(rig.proxy.now_ns()))
    push(rig, StepKey.TEE_WATCHER)
    rig.emit(tee(on=False))
    assert row(rig, StepKey.TEE_WATCHER).text_label.text().endswith(NEXT_ARM_TEXT)
    assert rig.window.messages.entries()[0].endswith(NEXT_ARM_TEXT)
    rig.emit(idle(rig.proxy.now_ns()))
    assert NEXT_ARM_TEXT not in row(rig, StepKey.TEE_WATCHER).text_label.text()
    no_forbidden_command(rig)


def test_the_zones_of_an_earlier_session_are_not_switched_on_without_a_save(rig: UiRig) -> None:
    """The rule of the settings window: the cameras can be at another place."""
    rig.start()
    rig.emit(LINK, *CAMERAS.values(), CAL, tee(None, enabled=False, on=False))
    rig.proxy.remembered_tee_watch = cmd.SetTeeWatch(True, tee().config)
    rig.window.update_setup()
    assert row(rig, StepKey.TEE_ZONES).text_label.text() == ss.EARLIER_ZONES_TEXT
    rig.clear_sent()
    push(rig, StepKey.TEE_WATCHER)
    assert tee_commands(rig.fake_app) == []
    assert rig.window.messages.entries()[0].endswith(REMEMBERED_ON_TEXT)


# ---------------------------------------------------------------- OpenGolfSim


def test_the_opengolfsim_button_sends_what_the_settings_window_sends(rig: UiRig) -> None:
    """The simulated server on a free port: never the port of the real program."""
    with SimOpenGolfSim() as server:
        rig.start(mode="opengolfsim")
        all_done(rig)
        rig.window.open_opengolfsim()
        settings = settings_window.find_settings(rig.window)
        assert settings is not None and settings.opengolfsim_tab is not None
        tab = settings.opengolfsim_tab
        tab.host.setText(server.host)
        tab.port.setText(str(server.port))
        rig.clear_sent()
        tab.connect_button.click()
        from_window = ogs_commands(rig)
        tab.connect_button.click()
        off_from_window = ogs_commands(rig)[len(from_window) :]
        rig.clear_sent()
        push(rig, StepKey.OPENGOLFSIM)
        assert ogs_commands(rig) == from_window and from_window[0].config.port == server.port
        rig.emit(
            status(
                connected=True,
                state="connected",
                host=server.host,
                port=server.port,
                link=LinkState.CONNECTED,
            )
        )
        assert row(rig, StepKey.OPENGOLFSIM).state_label.text() == "done"
        assert str(server.port) in row(rig, StepKey.OPENGOLFSIM).text_label.text()
        rig.clear_sent()
        push(rig, StepKey.OPENGOLFSIM)
        assert ogs_commands(rig) == off_from_window
        no_forbidden_command(rig)


def test_in_capture_mode_the_row_tells_what_to_do(rig: UiRig) -> None:
    rig.start(mode="capture")
    all_done(rig)
    assert ss.CAPTURE_TEXT in row(rig, StepKey.OPENGOLFSIM).text_label.text()


# ---------------------------------------------------------------- the pictures


def frame(value: int, seq: int, t_ns: int) -> Frame:
    image = np.full((400, 640), value, dtype=np.uint8)
    return Frame("a", seq, t_ns, image, "png-gray8", 640, 400)


def test_a_picture_is_never_old_and_a_dark_frame_is_no_picture() -> None:
    look = sp.Look()
    s = sp.S_NS
    assert look.take(None, 10 * s) and look.image is None and look.text == sp.NO_FRAME_TEXT
    look.take(frame(0, 1, 10 * s), 10 * s)
    assert look.image is None and look.text == sp.NO_LIGHT_TEXT
    assert look.take(frame(90, 2, 11 * s), 11 * s) and look.image is not None
    assert not look.take(frame(90, 2, 11 * s), 11 * s)  # the same frame: no new paint
    look.take(frame(0, 3, 12 * s), 12 * s)
    assert look.image is not None  # a watch frame without a flash between two with a flash
    look.take(frame(0, 4, 15 * s), 15 * s)
    assert look.image is None and look.text == sp.NO_LIGHT_TEXT
    look.take(frame(90, 5, 15 * s), 19 * s)
    assert look.image is None and look.text == sp.NO_FRAME_TEXT
    # Trigger mode: "no light" would tell the user to arm, and that gives no picture either.
    look.take(frame(0, 6, 20 * s), 20 * s, trigger=True)
    assert look.image is None and look.text == sp.TRIGGER_TEXT
    look.take(None, 21 * s, trigger=True)
    assert look.text == sp.TRIGGER_TEXT


def test_the_page_reads_frames_only_while_it_shows_and_sends_no_command(rig: UiRig) -> None:
    pictures = rig.window.setup_page.pictures
    rig.window.resize(1366, 768)
    process_events()
    view = pictures.views["a"]
    assert view.text() == sp.NO_SESSION_TEXT and pictures.timer.isActive()
    app = rig.start()
    all_done(rig)
    rig.clear_sent()
    app.frames["a"] = frame(90, 1, rig.proxy.now_ns())
    pictures.look()
    assert view.shows_picture and view.caption() == "Camera A: tee zone"
    assert not pictures.views["b"].shows_picture
    rig.emit(out.CameraStatus(1, "a", False, None, "lost"))
    pictures.look()
    assert not view.shows_picture and view.text() == sp.NOT_CONNECTED_TEXT
    rig.window.show_page(Page.PLAY)
    assert not pictures.timer.isActive()
    assert rig.sent() == []


def test_a_frame_that_cannot_be_read_does_not_stop_the_page(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.start()

    def broken(_camera: str) -> Any:
        raise RuntimeError("no frame")

    monkeypatch.setattr(rig.proxy, "latest_frame", broken)
    pictures = rig.window.setup_page.pictures
    pictures.look()
    assert "cannot be read" in pictures.views["a"].text()


# ---------------------------------------------------------------- the layout


@pytest.mark.parametrize("size", [(1366, 768), (1366, 698), (1920, 1080)])
def test_the_page_fits_the_window(rig: UiRig, size: tuple[int, int]) -> None:
    rig.start("a-session-with-a-long-name-for-the-test")
    all_done(rig)
    rig.emit(replace(NO_CAL, camera_problem="A long problem of the calibration. " * 8))
    window = rig.window
    window.resize(*size)
    process_events(4)
    assert (window.width(), window.height()) == size
    page = window.setup_page
    for shown in page.rows.values():
        x = shown.button.mapTo(window, QPoint(0, 0)).x()
        assert x >= 0 and x + shown.button.width() <= size[0]
        assert shown.button.isVisible() and shown.title_label.width() > 0
    # A row that is not in the window can be reached: the list scrolls down, never to the side.
    assert page.scroll.horizontalScrollBar().maximum() == 0
    page.mark(StepKey.OPENGOLFSIM)
    process_events(4)
    view = page.scroll.viewport()
    last = row(rig, StepKey.OPENGOLFSIM)
    top = last.mapTo(view, QPoint(0, 0)).y()
    assert top >= 0 and top + last.height() <= view.height()


def test_the_inputs_of_the_window_are_those_of_the_table_tests(rig: UiRig) -> None:
    """The window gives the same steps as the pure function with the same events."""
    rig.start()
    all_done(rig)
    got = {s.key: (s.state, s.text) for s in rig.window.setup_page.steps}
    want = {s.key: (s.state, s.text) for s in ss.setup_steps(ALL_DONE)}
    for key in ss.NECESSARY:
        assert got[key] == want[key]


# ---------------------------------------------------------------- the real core


@pytest.fixture
def e2e(tmp_path: Path, arm_sim_setup: SimSetup) -> Iterator[EndToEnd]:
    r = EndToEnd(tmp_path, arm_sim_setup)
    try:
        yield r
    finally:
        r.close()


def state(r: EndToEnd, key: StepKey) -> StepState:
    return r.window.setup_page.steps[list(StepKey).index(key)].state


def test_a_first_session_before_and_after_the_zones(
    tmp_path: Path, tee_sim_setup: SimSetup
) -> None:
    e2e = EndToEnd(tmp_path, tee_sim_setup)
    try:
        window = e2e.window
        window.resize(1366, 768)  # a narrow window does not show the pictures
        window.show_page(Page.SETUP)
        e2e.start_from_the_dialog("first")
        e2e.wait(lambda: state(e2e, StepKey.CONNECTION) is StepState.DONE, what="connected")
        e2e.wait(lambda: state(e2e, StepKey.TEE_ZONES) is StepState.TO_DO, what="no zones")
        assert state(e2e, StepKey.CAMERA_CALIBRATION) is StepState.TO_DO
        assert state(e2e, StepKey.SESSION_CALIBRATION) is StepState.TO_DO
        assert window.tab_bar.mark_button.text() == "4 to do"
        # The page does not stop the strobe and does not block the arm.
        lines = len(e2e.sent())  # with the ``stop`` of each session start
        e2e.settle(0.5)
        new = e2e.sent()[lines:]
        assert not [line for line in new if line.startswith("stop")] and not e2e.arm_lines()
        assert e2e.arm.can_arm
        size = {c: (1280, 800) for c in ("a", "b")}
        config = TeeWatchConfig(
            zones={c: TeeZone(*TEE_BALL[c], 120.0) for c in ("a", "b")},
            rotations={"a": 0, "b": 0},
            image_sizes=size,
        )
        e2e.proxy.command(cmd.SetTeeWatch(False, config))  # as the button "Save tee zones"
        e2e.wait(lambda: state(e2e, StepKey.TEE_ZONES) is StepState.DONE, what="zones")
        assert state(e2e, StepKey.TEE_WATCHER) is StepState.TO_DO
        row(e2e, StepKey.TEE_WATCHER).button.click()
        e2e.wait(
            lambda: state(e2e, StepKey.TEE_WATCHER) is StepState.DONE, what="the watcher is on"
        )
        assert window.tab_bar.mark_button.text() == "2 to do"
        # The page Setup shows while the strobe is armed. The tee watcher takes each frame.
        e2e.arm_with_r()
        pictures = window.setup_page.pictures
        e2e.settle(1.0)
        assert pictures.views["a"].text() in ("", sp.TRIGGER_TEXT)
        lines = len(e2e.sent())
        window.show_page(Page.PLAY)
        window.show_page(Page.SETUP)
        e2e.settle(0.3)
        new = [line for line in e2e.sent()[lines:] if line.startswith("stop")]
        assert new == [] and e2e.ctl.armed
        e2e.key(Qt.Key.Key_Escape)
        e2e.wait(lambda: not e2e.ctl.armed, what="stopped from the page Setup")
    finally:
        e2e.close()


def test_the_kept_zones_of_the_last_session_show_with_their_text(
    tmp_path: Path, arm_sim_setup: SimSetup
) -> None:
    """The core of the next session gets the stored values (issue #555)."""
    r = EndToEnd(tmp_path, arm_sim_setup)
    config = TeeWatchConfig(
        zones={"a": TeeZone(640.0, 400.0, 80.0)},
        rotations={"a": 0},
        image_sizes={"a": (1280, 800)},
    )
    make = r.proxy._factory
    r.proxy._factory = lambda params, listeners: make(  # type: ignore[method-assign]
        replace(params, tee_watch=cmd.SetTeeWatch(True, config), arm_time_s=90), listeners
    )
    try:
        r.window.show_page(Page.SETUP)
        r.start_from_the_dialog("next")
        r.wait(lambda: state(r, StepKey.TEE_ZONES) is StepState.DONE, what="kept zones")
        zones = row(r, StepKey.TEE_ZONES)
        assert ss.KEPT_TEXT in zones.text_label.text()
        assert zones.state_label.text() == "done, check it"
        r.wait(lambda: state(r, StepKey.TEE_WATCHER) is StepState.DONE, what="the watcher is on")
        assert not r.arm_lines()  # kept values never arm
    finally:
        r.close()


def test_the_session_calibration_row_with_the_real_solver(tmp_path: Path) -> None:
    """Camera calibration in the store, and the session calibration of the core with synthetic
    images of the fixture: the two rows go to "done"."""
    source = make_source(tmp_path / "source")
    root = tmp_path / "data"
    root.mkdir()
    make_store(root, camera_result(source))
    player = SessionPlayer(load_source(source), every_s=3600.0, watch=False)
    sim = make_sim_setup(seed=5, player=player)
    r = EndToEnd(root, sim)
    try:
        r.window.show_page(Page.SETUP)
        params = played_params(SessionParams("cal", root, players=["Synth"]), player)
        assert r.window.start_with(params, Preferences())
        r.wait(lambda: r.proxy.running, 60.0, "session running")
        r.wait(lambda: state(r, StepKey.CAMERA_CALIBRATION) is StepState.DONE, 30.0, "camera cal")
        assert state(r, StepKey.SESSION_CALIBRATION) is StepState.TO_DO
        images = turned_calibration_images(source, 0.0)
        r.proxy.command(cmd.RunSessionCalibration(frames_a=(images["a"],), frames_b=(images["b"],)))
        shown = row(r, StepKey.SESSION_CALIBRATION)
        r.wait(lambda: shown.text_label.text() == ss.FIXTURE_TEXT, 60.0, "the fixture is there")
        r.wait(
            lambda: r.window.top_bar.cal_status.session_calibration_id is not None, 60.0, "a result"
        )
        r.proxy.command(cmd.SetSessionCalibrationState(False))
        r.wait(lambda: state(r, StepKey.SESSION_CALIBRATION) is StepState.DONE, 30.0, "session cal")
        assert shown.text_label.text().startswith("Cal ")
    finally:
        r.close()
        sim.close()


def test_the_clock_of_the_frames_is_the_clock_of_the_page(e2e: EndToEnd) -> None:
    """``Look.take`` compares the time of a frame with ``AppProxy.now_ns``."""
    e2e.start_from_the_dialog("clock")
    seen: list[int] = []

    def fresh() -> bool:
        found = e2e.proxy.latest_frame("a")
        if found is not None:
            seen.append(e2e.proxy.now_ns() - found.t_ns)
        return bool(seen)

    e2e.arm_with_r()
    e2e.wait(lambda: e2e.ctl.inject_shot("radar"), what="a shot")
    e2e.wait(fresh, what="a frame")
    assert 0 <= seen[0] < 10 * sp.S_NS
