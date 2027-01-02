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
from PySide6.QtGui import QImage
from test_core_safety import is_arm_command
from test_ui_end_to_end import EndToEnd
from test_ui_opengolfsim import ogs_commands, status
from test_ui_setup_steps import (
    ALL_DONE,
    CAL,
    CAMERAS,
    LINK,
    LINK_LOST,
    MIXED_MODES,
    NO_CAL,
    NO_ZONES,
    REFUSED_ZONES,
    lost,
    quiet,
    tee,
)
from test_ui_tee_windows import open_settings, tee_box, tee_commands
from test_ui_top_bar import armed, idle
from ui_rig import UiRig, process_events

from flopshot.analysis.types import Camera
from flopshot.analysis.view import BetterPlace
from flopshot.cameras.interface import Frame
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CameraSetup, SessionParams
from flopshot.core.ball_pictures import SHOT_TYPES, pictures_text
from flopshot.output.sendstate import LinkState
from flopshot.runner.play import played_params
from flopshot.runner.simulate import TEE_BALL, SimSetup, make_sim_setup
from flopshot.sim.play import SessionPlayer, load_source
from flopshot.teewatch.types import BallSpot, TeeStatus, TeeView, TeeWatchConfig, TeeZone
from flopshot.ui import setup_page
from flopshot.ui import setup_pictures as sp
from flopshot.ui import setup_steps as ss
from flopshot.ui.page_frame import Page
from flopshot.ui.preferences import Preferences
from flopshot.ui.settings_catalog import SectionKey
from flopshot.ui.setup_page import SetupPage
from flopshot.ui.setup_steps import StepKey, StepState
from flopshot.ui.tee_settings import (
    NEXT_ARM_TEXT,
    NO_ZONE_TEXT,
    REMEMBERED_ON_TEXT,
    STILL_NOW_TEXT,
    load_remembered,
)

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

STOPS = "This stops the strobe. Push R to arm again."
#: The page itself never sends one of these.
FORBIDDEN = (cmd.Ready, cmd.BenchArm, cmd.ManualTrigger, cmd.StopController, cmd.SetPreview)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        r.window.show_page(Page.SETUP)
        yield r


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


def test_the_second_button_selects_the_shot_of_the_ball_pictures(rig: UiRig) -> None:
    """Issue #683: the core gives a text for each shot type. The button shows the next one, and it
    sends nothing. The app keeps the selection."""
    rig.start()
    all_done(rig)
    shown = row(rig, StepKey.SESSION_CALIBRATION)
    assert not shown.details_button.isVisible()
    texts = tuple((name, f"The {name}.") for name in ("chip", "wedge", "iron", "driver"))
    rig.emit(replace(tee(), ball_pictures=texts))
    assert shown.details_button.text() == "Shot: iron" and "The iron." in shown.toolTip()
    before = len(rig.fake_app.commands)
    for name in ("driver", "chip"):
        shown.details_button.click()
        process_events()
        assert shown.details_button.text() == f"Shot: {name}"
        assert f"The {name}." in shown.text_label.text()
        assert rig.window.store.value("shot_type") == name
    assert len(rig.fake_app.commands) == before
    assert row(rig, StepKey.CONNECTION).details_button.text() == ss.DETAILS
    rig.window.store.setValue("shot_type", "another")  # a value of another version
    assert rig.window.shot_type() in ("chip", "wedge", "iron", "driver")


def test_the_tooltip_has_the_limit_of_the_radar(rig: UiRig) -> None:
    """Issue #683: the row cuts the long text of the ball pictures in a small window, and the
    tooltip has all of it. The long text does not make the page higher."""
    rig.window.resize(1366, 768)
    rig.start()
    all_done(rig)
    shown = row(rig, StepKey.SESSION_CALIBRATION)
    now: dict[Camera, int] = {"a": 5, "b": 4}
    places = [BetterPlace(-0.10, {"a": 6, "b": 6}), BetterPlace(-0.22, {"a": 8, "b": 7})]
    heights = []
    for curve in (False, True):
        texts = tuple(
            (n, pictures_text(s, now, 8, places, curve=curve)) for n, s in SHOT_TYPES.items()
        )
        rig.emit(replace(tee(), ball_pictures=texts))
        process_events()
        heights.append((shown.height(), rig.window.setup_page.scroll.widget().height()))
        assert ("The radar can limit the move." in shown.toolTip()) is curve
    assert heights[0] == heights[1]
    assert "from the radar to the impact again." in shown.toolTip()


def test_the_button_of_the_session_calibration_shows_its_page(rig: UiRig) -> None:
    rig.start()
    all_done(rig)
    rig.clear_sent()
    push(rig, StepKey.SESSION_CALIBRATION)
    assert rig.window.step_page is StepKey.SESSION_CALIBRATION
    assert rig.window.session_page.isVisible() and rig.sent() == []
    no_forbidden_command(rig)


def test_the_button_of_the_camera_calibration_shows_its_page(rig: UiRig) -> None:
    rig.start()
    all_done(rig)
    rig.clear_sent()
    push(rig, StepKey.CAMERA_CALIBRATION)
    assert rig.window.step_page is StepKey.CAMERA_CALIBRATION
    assert rig.window.calibration_page.isVisible() and rig.sent() == []
    no_forbidden_command(rig)


@pytest.mark.parametrize(
    ("key", "section"),
    [(StepKey.CONNECTION, SectionKey.TRIGGER), (StepKey.PICTURES, SectionKey.CAMERAS)],
)
def test_the_first_two_rows_open_their_page_and_it_leads_to_the_settings(
    rig: UiRig, key: StepKey, section: SectionKey
) -> None:
    rig.start()
    all_done(rig)
    rig.clear_sent()
    push(rig, key)
    window = rig.window
    assert window.page is Page.SETUP and window.step_page is key
    assert window.step_pages[key].isVisible() and not window.setup_page.isVisible()
    assert rig.sent() == []
    window.step_pages[key].settings_button.click()
    page = window.settings_page
    assert window.page is Page.SETTINGS and page.isVisible()
    assert page.section is section and page.stack.currentWidget() is page.views[section]
    assert rig.sent() == ["ReadSettings"]  # only the read of the page, no user activity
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


def test_the_button_of_the_zones_shows_their_page_and_sends_nothing(rig: UiRig) -> None:
    rig.start()
    all_done(rig)
    rig.clear_sent()
    push(rig, StepKey.TEE_ZONES)
    assert rig.window.page is Page.SETUP and rig.window.step_page is StepKey.TEE_ZONES
    assert rig.window.tee_page.isVisible() and rig.sent() == []
    no_forbidden_command(rig)


def test_the_first_button_starts_a_session(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    monkeypatch.setattr(rig.window, "start_session_dialog", lambda: calls.append(1))
    push(rig, StepKey.CONNECTION)
    assert calls == [1]


def commands_of(rig: UiRig, act: Any) -> list[Any]:
    """The commands to the core when the user does ``act``."""
    rig.clear_sent()
    act()
    process_events()
    sent = list(rig.fake_app.commands)
    rig.window.show_page(Page.SETUP)
    return sent


def test_each_button_sends_what_its_kind_sends(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    """The rule of design 9.1: a button that sends a command sends the user activity first. A
    button that opens a window sends what the entry of the menu sends."""
    window = rig.window
    monkeypatch.setattr(window, "start_session_dialog", lambda: None)
    rig.start(mode="opengolfsim")
    seen: set[str] = set()

    def of_row(key: StepKey) -> list[Any]:
        seen.add(row(rig, key).step.action)
        return commands_of(rig, lambda: push(rig, key))

    all_done(rig)
    # The page Settings reads the settings of the controller when it shows for the first time.
    first = [type(c).__name__ for c in commands_of(rig, window.open_settings)]
    assert first == ["ReadSettings"]
    for key in (StepKey.CONNECTION, StepKey.PICTURES, StepKey.FOCUS, StepKey.TEE_ZONES):
        assert of_row(key) == []  # only another view
    menus = {
        StepKey.CAMERA_CALIBRATION: window.camera_calibration_action,
        StepKey.SESSION_CALIBRATION: window.calibration_action,
    }
    for key, action in menus.items():
        sent = [type(c).__name__ for c in of_row(key)]
        assert sent == [type(c).__name__ for c in commands_of(rig, action.trigger)], key
        assert "UserActivity" not in sent, key

    def with_activity(key: StepKey, kind: type) -> Any:
        first, *rest = of_row(key)
        assert type(first) is cmd.UserActivity and [type(c) for c in rest] == [kind], key
        return rest[0]

    assert not with_activity(StepKey.TEE_WATCHER, cmd.SetTeeWatch).enabled
    rig.emit(tee(enabled=False, on=False))
    assert with_activity(StepKey.TEE_WATCHER, cmd.SetTeeWatch).enabled
    assert with_activity(StepKey.OPENGOLFSIM, cmd.SetOpenGolfSim).config.enabled
    seen.remove("output")
    assert not with_activity(StepKey.OPENGOLFSIM, cmd.SetOpenGolfSim).config.enabled
    for camera in ("a", "b"):
        rig.emit(*lost(camera).values())
        assert with_activity(StepKey.CONNECTION, cmd.Reconnect).target == camera
    rig.emit(out.LinkStatus(1, False, False, "port lost"))
    assert with_activity(StepKey.CONNECTION, cmd.Reconnect).target == "controller"
    # A button that the app refuses sends nothing, thus no user activity.
    rig.emit(LINK, *CAMERAS.values())
    rig.emit(out.ModeChanged(1, "capture"))
    assert of_row(StepKey.OPENGOLFSIM) == []
    assert seen | {"start_session"} == {
        "start_session",
        "connection",
        "pictures",
        "focus",
        "camera_calibration",
        "session_calibration",
        "tee_zones",
        "tee_on",
        "tee_off",
        "output",
        "reconnect:controller",
        "reconnect:a",
        "reconnect:b",
    }


def test_a_switch_on_that_the_app_refuses_sends_nothing(rig: UiRig) -> None:
    rig.start()
    rig.emit(LINK, *CAMERAS.values(), CAL, tee(NO_ZONES, enabled=False, on=False))
    assert commands_of(rig, lambda: push(rig, StepKey.TEE_WATCHER)) == []


def test_the_button_of_the_hit_state_marks_the_step_of_its_text(rig: UiRig) -> None:
    rig.start()
    rig.emit(LINK, *CAMERAS.values(), NO_CAL)
    rig.window.on_banner_action("calibration")
    assert rig.window.setup_page.marked is StepKey.CAMERA_CALIBRATION
    rig.emit(replace(NO_CAL, session_cal_active=True))  # the text is about the fixture
    assert "fixture" in row(rig, StepKey.SESSION_CALIBRATION).text_label.text()
    rig.window.on_banner_action("calibration")  # its page tells how to end the state
    assert rig.window.step_page is StepKey.SESSION_CALIBRATION


# ---------------------------------------------------------------- the tee watcher


def from_the_page_settings(rig: UiRig, on: bool) -> list[cmd.SetTeeWatch]:
    rig.clear_sent()
    page = open_settings(rig)
    box = tee_box(page)
    box.enabled.setChecked(on)
    page.apply()
    page.discard()
    return tee_commands(rig.fake_app)


@pytest.mark.parametrize("on", [True, False])
@pytest.mark.parametrize("zones", [True, False])
def test_the_switch_sends_what_the_page_settings_sends(rig: UiRig, on: bool, zones: bool) -> None:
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
    if on and not zones:  # the page Settings refuses it too
        assert sent == [] == from_the_page_settings(rig, on)
        assert rig.window.messages.entries()[0].endswith(NO_ZONE_TEXT)
        return
    assert rig.sent() == ["UserActivity", "SetTeeWatch"] and sent[0].enabled is on
    assert (sent[0].config.still_s, sent[0].config.lit) == (2.5, False)
    remembered = load_remembered(rig.store)
    rig.emit(tee(config, enabled=on, on=on), event)  # the core took it, then the old state again
    assert from_the_page_settings(rig, on) == sent
    assert load_remembered(rig.store) == remembered == sent[0]


@pytest.mark.parametrize("size", [(1366, 768), (1366, 698), (1920, 1080)])
def test_switch_off_tells_before_the_click_that_it_stops_the_strobe(
    rig: UiRig, size: tuple[int, int]
) -> None:
    """The present arm uses the tee watcher: the core stops the strobe (design 7.3)."""
    rig.window.resize(*size)
    rig.start()
    all_done(rig)
    shown = row(rig, StepKey.TEE_WATCHER)
    assert STOPS not in shown.text_label.text() + shown.button.toolTip()
    rig.emit(armed(rig.proxy.now_ns()))
    assert STOPS in shown.text_label.text() and STOPS in shown.button.toolTip()
    process_events()
    assert STOPS in " ".join(shown.text_label.lines)  # not cut, also with wide fonts
    push(rig, StepKey.TEE_WATCHER)
    newest = rig.window.messages.entries()[0]
    assert STOPS in newest and NEXT_ARM_TEXT not in newest
    assert NEXT_ARM_TEXT not in shown.text_label.text()
    rig.emit(quiet(tee(enabled=False, on=False)), idle(rig.proxy.now_ns()))
    assert STOPS not in shown.text_label.text() + shown.button.toolTip()
    assert NEXT_ARM_TEXT not in shown.text_label.text()
    no_forbidden_command(rig)


def test_the_page_settings_tells_too_that_off_stops_the_strobe(rig: UiRig) -> None:
    rig.start()
    all_done(rig)
    rig.emit(armed(rig.proxy.now_ns()))
    page = open_settings(rig)
    box = tee_box(page)
    box.still.setValue(2.0)
    assert STILL_NOW_TEXT in box.still_row.note_label.text()
    page.apply()  # another value: the arm continues
    assert box.status.text().endswith(STILL_NOW_TEXT)
    box.lit.setChecked(not box.lit.isChecked())
    page.apply()
    assert box.status.text().endswith(NEXT_ARM_TEXT)
    box.enabled.setChecked(False)
    assert STOPS in box.enabled_row.note_label.text()  # before the click
    assert "Apply stops the strobe" in page.bar.detail.text()
    page.apply()
    assert box.status.text().endswith(STOPS) and NEXT_ARM_TEXT not in box.status.text()
    rig.emit(out.LinkStatus(2, False, False, "port lost"))
    rig.emit(tee(rig.proxy.tee_watch.config, enabled=False, on=False))
    rig.emit(tee(reason="The controller is not connected."))
    box.enabled.setChecked(False)
    assert "cannot stop" in box.enabled_row.note_label.text()
    page.apply()  # the app cannot stop the strobe now
    assert STOPS not in box.status.text() and "cannot stop" in box.status.text()


def test_an_arm_without_the_tee_watcher_tells_the_next_arm(rig: UiRig) -> None:
    """The settings changed during an arm that does not use the tee watcher: nothing stops."""
    rig.start()
    all_done(rig)
    shown = row(rig, StepKey.TEE_WATCHER)
    rig.emit(quiet(tee(enabled=False, on=False)), armed(rig.proxy.now_ns()))
    push(rig, StepKey.TEE_WATCHER)  # on
    assert rig.window.messages.entries()[0].endswith(NEXT_ARM_TEXT)
    rig.emit(quiet(tee(enabled=False, reason="The tee watcher is off.")))
    assert shown.text_label.text().endswith(NEXT_ARM_TEXT)
    assert shown.button.text() == "Switch off" and STOPS not in shown.button.toolTip()
    push(rig, StepKey.TEE_WATCHER)  # off again
    assert rig.window.messages.entries()[0].endswith(NEXT_ARM_TEXT)
    assert not [text for text in rig.window.messages.entries() if STOPS in text]
    rig.emit(quiet(tee(enabled=False, on=False)), idle(rig.proxy.now_ns()))
    assert NEXT_ARM_TEXT not in shown.text_label.text()


def test_the_zones_of_an_earlier_session_are_not_switched_on_without_a_save(rig: UiRig) -> None:
    """The rule of the page Settings: the cameras can be at another place."""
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


def test_the_opengolfsim_button_sends_what_the_page_settings_sends(rig: UiRig) -> None:
    """The simulated server on a free port: never the port of the real program."""
    with SimOpenGolfSim() as server:
        rig.start(mode="opengolfsim")
        all_done(rig)
        rig.window.open_opengolfsim()
        tab = rig.window.settings_page.opengolfsim
        assert tab is not None
        tab.host.setText(server.host)
        tab.port.setText(str(server.port))
        rig.clear_sent()
        tab.connect_button.click()
        from_window = ogs_commands(rig)
        tab.connect_button.click()
        off_from_window = ogs_commands(rig)[len(from_window) :]
        rig.clear_sent()
        rig.window.show_page(Page.SETUP)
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


def camera_frame(image: np.ndarray, seq: int, t_ns: int) -> Frame:
    height, width = image.shape
    return Frame("a", seq, t_ns, image, "png-gray8", width, height)


def disc(width: int, height: int, level: int, x: float, y: float, r: float) -> np.ndarray:
    """A white ball on a mat with this grey level."""
    image = np.full((height, width), level, dtype=np.uint8)
    yy, xx = np.mgrid[0:height, 0:width]
    image[(xx - x) ** 2 + (yy - y) ** 2 <= r**2] = 255
    return image


def pixels(view: Any) -> np.ndarray:
    """The picture on the screen: (height, width, red, green and blue)."""
    shown = view.grab().toImage().convertToFormat(QImage.Format.Format_RGB888)
    rows = np.frombuffer(shown.constBits(), np.uint8).reshape(shown.height(), -1)
    return rows[:, : shown.width() * 3].reshape(shown.height(), shown.width(), 3).astype(int)


def box_of(mask: np.ndarray) -> tuple[float, float, float]:
    """(centre x, centre y, half of the width) of the pixels that are set."""
    ys, xs = np.nonzero(mask)
    assert len(xs), "nothing is drawn"
    left, right, top, bottom = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    return (left + right) / 2, (top + bottom) / 2, (right - left) / 2


def wide(rig: UiRig) -> Any:
    rig.window.resize(1366, 768)
    process_events()
    pictures = rig.window.setup_page.pictures
    assert pictures.isVisible()
    return pictures


def test_the_light_is_the_light_in_the_tee_zone(rig: UiRig) -> None:
    """A dark mat with a ball: the ball has less than 0.5 % of the pixels of the image."""
    pictures = wide(rig)
    app, view = rig.start(), pictures.views["a"]
    all_done(rig)
    rig.emit(*(replace(c, mode="stream") for c in CAMERAS.values()))
    image = disc(1280, 800, 15, 660.0, 410.0, 14.0)
    app.frames["a"] = camera_frame(image, 1, rig.proxy.now_ns())
    pictures.look()
    assert view.shows_picture
    # Light at another place does not show the tee.
    rig.clock.advance(4)
    app.frames["a"] = camera_frame(disc(1280, 800, 15, 150.0, 150.0, 90.0), 2, rig.proxy.now_ns())
    pictures.look()
    assert not view.shows_picture and view.text() == sp.NO_LIGHT_TEXT
    # Without a zone in use: the light of all of the image.
    rig.emit(tee(NO_ZONES))
    app.frames["a"] = camera_frame(disc(1280, 800, 15, 150.0, 150.0, 90.0), 3, rig.proxy.now_ns())
    pictures.look()
    assert view.shows_picture


def test_an_open_ball_gate_has_its_own_text(rig: UiRig) -> None:
    pictures = wide(rig)
    app, view = rig.start(), pictures.views["a"]
    all_done(rig)
    rig.emit(*(replace(c, mode="stream") for c in CAMERAS.values()))
    dark = np.zeros((800, 1280), np.uint8)

    def text(event: Any, arm: Any) -> str:
        rig.emit(event, arm)
        app.frames["a"] = camera_frame(dark, rig.clock.value, rig.proxy.now_ns())
        rig.clock.advance(0.1)
        pictures.look()
        return view.text()

    now = rig.proxy.now_ns()
    opened = replace(tee(), gate="open", watch=False, lit=False)
    assert text(tee(), armed(now)) == sp.NO_LIGHT_TEXT
    shown = text(opened, armed(now))
    assert shown.startswith("The ball gate is open: no watch flashes now.")
    assert "push Stop (Esc), then R" in shown  # what the user can do
    assert text(opened, idle(now)) == sp.NO_LIGHT_TEXT  # an old value of the gate
    dark_watch = replace(opened, config=replace(opened.config, lit=False))
    assert text(dark_watch, armed(now)) == sp.NO_LIGHT_TEXT  # never a watch flash


GREEN, CYAN = (60, 220, 90), (0, 200, 255)


def near(view: Any, colour: tuple[int, int, int]) -> np.ndarray:
    return np.abs(pixels(view) - colour).max(axis=2) <= 40


def test_the_pictures_draw_the_ball_of_a_fresh_status_only(rig: UiRig) -> None:
    pictures = wide(rig)
    rig.start()
    all_done(rig)
    view = pictures.views["a"]
    now = rig.proxy.now_ns()
    spot = BallSpot(660.0, 410.0, 18.0, 5.0, 3.0)
    seen = {"a": TeeView("a", now / 1e9, "still", spot, 0.5, True)}
    fresh = replace(tee(), status=TeeStatus(now / 1e9, "moving", seen, 5.0, 3.0, 0.5, ""))
    rig.emit(armed(now), fresh)
    pictures.look()
    assert near(view, GREEN).sum() > 10 and "ball still" in view.caption()
    x, y, _r = box_of(near(view, GREEN))
    zx, zy, zone_r = box_of(near(view, CYAN))
    scale = zone_r / 80.0  # the zone: centre 640, 400 and radius 80
    assert abs(x - zx - 20 * scale) <= 1.5 and abs(y - zy - 10 * scale) <= 1.5
    assert not near(pictures.views["b"], GREEN).any()
    # No new event: the ball goes when the status is old. The zone stays.
    rig.clock.advance(3)
    pictures.look()
    assert not near(view, GREEN).any() and near(view, CYAN).any()
    assert "ball" not in view.caption()
    # The gate is open: the core keeps the status of its opening. It is old too.
    rig.emit(replace(fresh, gate="open", status=replace(fresh.status, state="placed")))
    pictures.look()
    assert not near(view, GREEN).any()
    now = rig.proxy.now_ns()
    seen = {"a": replace(seen["a"], t=now / 1e9)}
    stale = replace(fresh, status=TeeStatus(now / 1e9, "stale", seen, 5.0, 3.0, 0.5, ""))
    rig.emit(stale)
    pictures.look()
    assert not near(view, GREEN).any()


@pytest.mark.parametrize("rotation", [0, 90, 180])
@pytest.mark.parametrize("size", [(1920, 1200), (1280, 800)])
def test_the_circle_of_the_zone_is_at_its_place_in_a_large_picture(
    rig: UiRig, size: tuple[int, int], rotation: int
) -> None:
    """The part keeps a smaller picture. The zone is in the pixels of the frame, after its
    rotation. The ball of the picture has the centre and half of the radius of the zone."""
    width, height = size
    x, y, r = 0.6 * width, 0.42 * height, 0.1 * width
    image = np.rot90(disc(width, height, 40, x, y, r / 2), rotation // 90).copy()
    for _turn in range(rotation // 90):  # as np.rot90
        x, y, width, height = y, width - 1 - x, height, width
    assert image.shape == (height, width)
    zone = TeeWatchConfig(zones={"a": TeeZone(x, y, r)}, image_sizes={"a": (width, height)})
    pictures = wide(rig)
    app, view = rig.start(), pictures.views["a"]
    all_done(rig)
    rig.emit(tee(zone))
    app.frames["a"] = camera_frame(image, 1, rig.proxy.now_ns())
    pictures.look()
    assert view.shows_picture
    bx, by, ball_r = box_of(pixels(view).min(axis=2) >= 250)
    zx, zy, zone_r = box_of(near(view, CYAN))
    assert abs(zx - bx) <= 1.5 and abs(zy - by) <= 1.5
    assert abs(zone_r - 2 * ball_r) <= 2.5 and zone_r > 10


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


@pytest.mark.parametrize("size", [(1366, 768), (1366, 698), (1920, 1080)])
def test_the_text_of_each_button_is_complete(
    rig: UiRig, size: tuple[int, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With normal fonts, and with fonts that are 1 em wide."""
    # The timer of the window does not put its own steps on the page during the test.
    monkeypatch.setattr(rig.window, "update_setup", lambda: None)
    page = rig.window.setup_page
    rig.window.resize(*size)
    shown: set[str] = set()
    no_cal = replace(ALL_DONE, calibration=NO_CAL, tee=tee(NO_ZONES, enabled=False, on=False))
    for inputs in (
        ss.SetupInputs(),
        ALL_DONE,
        no_cal,
        replace(ALL_DONE, output=ss.OutputView(wanted=True)),
        replace(ALL_DONE, link_status=out.LinkStatus(1, False, False, "port lost")),
        replace(ALL_DONE, cameras=lost("a")),
        replace(ALL_DONE, cameras=lost("b")),
    ):
        page.show_steps(ss.setup_steps(inputs))
        process_events()
        for key, item in page.rows.items():
            if item.button.isVisible():
                shown.add(item.button.text())
                assert not item.button.is_elided(), (key, item.button.shown_text())
    assert {"Start a session...", "Set the zones...", "Calibrate again...", "Disconnect"} <= shown


def test_the_row_of_a_lost_device_names_it(rig: UiRig) -> None:
    rig.start()
    all_done(rig)
    for event, name in (
        (out.CameraStatus(1, "b", False, None, "It is lost"), "Camera B"),
        (out.LinkStatus(1, False, False, "port lost"), "controller"),
    ):
        rig.emit(event)
        shown = row(rig, StepKey.CONNECTION)
        assert (
            name.lower() in shown.text_label.text().lower()
            and name.lower() in shown.button.toolTip().lower()
        )


def test_without_the_pictures_the_list_uses_the_width(rig: UiRig) -> None:
    page = SetupPage(rig.proxy)
    try:
        page.resize(sp_min := setup_page.PICTURES_MIN_WIDTH, 600)
        page.show()
        process_events()
        assert page.pictures.isVisible() and page.scroll.width() < 0.7 * sp_min
        page.resize(sp_min - 1, 600)
        process_events()
        assert not page.pictures.isVisible() and page.scroll.width() >= page.width() - 10
        page.resize(sp_min, 600)
        process_events()
        assert page.pictures.isVisible() and page.scroll.width() < 0.7 * sp_min
    finally:
        page.close()
        page.deleteLater()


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


def full_config(size: tuple[int, int] = (1280, 800)) -> TeeWatchConfig:
    return TeeWatchConfig(
        zones={c: TeeZone(*TEE_BALL[c], 120.0) for c in ("a", "b")},
        rotations={"a": 0, "b": 0},
        image_sizes={c: size for c in ("a", "b")},
    )


def test_switch_off_with_the_real_core_while_armed(
    tmp_path: Path, tee_sim_setup: SimSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The commands, the lines on the link, and the texts before and after the click."""
    r = EndToEnd(tmp_path, tee_sim_setup)
    try:
        window = r.window
        window.show_page(Page.SETUP)
        r.start_from_the_dialog("off")
        r.proxy.command(cmd.SetTeeWatch(True, full_config()))
        r.wait(lambda: state(r, StepKey.TEE_WATCHER) is StepState.DONE, what="on")
        shown = row(r, StepKey.TEE_WATCHER)
        assert STOPS not in shown.text_label.text() + shown.button.toolTip()
        r.arm_with_r()
        r.wait(lambda: r.proxy.tee_event.gate == "closed", what="the arm uses the tee watcher")
        assert STOPS in shown.text_label.text() and STOPS in shown.button.toolTip()

        commands: list[Any] = []
        send = r.proxy.command
        monkeypatch.setattr(r.proxy, "command", lambda c: commands.append(c) or send(c))
        lines = len(r.sent())
        shown.button.click()
        assert [type(c) for c in commands] == [cmd.UserActivity, cmd.SetTeeWatch]
        assert not commands[1].enabled
        r.wait(lambda: not r.ctl.armed and r.arm.state == "idle", what="the strobe stopped")
        r.wait(lambda: state(r, StepKey.TEE_WATCHER) is StepState.TO_DO, what="off")
        new = r.sent()[lines:]
        # The user activity can go first ("extend only"). After the stop, nothing arms.
        assert "stop" in new and set(new[: new.index("stop")]) <= {"ready extend 300"}
        r.settle(0.3)
        after = r.sent()[lines:]
        assert not [x for x in after[after.index("stop") :] if is_arm_command(x)]
        entries = window.messages.entries()
        assert [e for e in entries if STOPS in e] and not [e for e in entries if NEXT_ARM_TEXT in e]
        assert STOPS not in shown.text_label.text() + shown.button.toolTip()
        assert NEXT_ARM_TEXT not in shown.text_label.text()
        # The extension that did not go is not a reason why the app did not arm.
        assert window.top_bar.arm_not_sent == ""

        # "Switch on" while the strobe is armed without the tee watcher: nothing stops, and the
        # present arm does not use it. "Switch off" stops nothing then.
        r.arm_with_r()
        lines = len(r.sent())
        r.wait(lambda: not r.proxy.tee_event.enabled, what="an arm without the tee watcher")
        for button, on in (("Switch on", True), ("Switch off", False)):
            r.wait(lambda b=button: shown.button.text() == b, what=button)
            assert STOPS not in shown.text_label.text() + shown.button.toolTip()
            shown.button.click()
            r.wait(lambda v=on: r.proxy.tee_event.config_enabled is v, what="the switch")
            r.settle(0.3)
            assert not r.proxy.tee_event.enabled and r.ctl.armed
            assert shown.text_label.text().endswith(NEXT_ARM_TEXT)
            assert state(r, StepKey.TEE_WATCHER) is StepState.TO_DO
        assert "stop" not in r.sent()[lines:]
    finally:
        r.close()


class MixedModes(SimSetup):
    """Camera A in trigger mode, camera B in stream mode."""

    @property
    def cameras(self) -> dict[str, CameraSetup]:
        modes: dict[str, Any] = {"a": "trigger", "b": "stream"}
        return {c: CameraSetup(layer, modes[c]) for c, layer in self.layers.items()}


def facts(event: Any) -> tuple[Any, ...]:
    """The values of a ``TeeEvent`` that the steps use."""
    used, saved = event.config, event.saved_config
    return (
        event.enabled,
        event.config_enabled,
        event.reason,
        event.kept,
        event.gate_known,
        None if used is None else sorted(used.zones),
        None if saved is None else sorted(saved.zones),
    )


@pytest.mark.parametrize("case", ["mixed", "refused"])
def test_the_events_of_the_table_are_those_of_the_real_core(
    tmp_path: Path, tee_sim_setup: SimSetup, case: str
) -> None:
    sim, wanted, kept = tee_sim_setup, REFUSED_ZONES, True
    if case == "mixed":
        sim = MixedModes(sim.server, sim.layers, scenes=sim.scenes)
        wanted, kept = MIXED_MODES, False
    r = EndToEnd(tmp_path, sim)
    if kept:
        old = cmd.SetTeeWatch(True, full_config((640, 480)))
        make = r.proxy._factory
        r.proxy._factory = lambda params, listeners: make(  # type: ignore[method-assign]
            replace(params, tee_watch=old), listeners
        )
    try:
        r.window.show_page(Page.SETUP)
        r.start_from_the_dialog(case)
        if not kept:
            r.proxy.command(cmd.SetTeeWatch(True, full_config()))
        zones, watcher = (
            (StepState.PROBLEM, StepState.TO_DO) if kept else (StepState.DONE, StepState.PROBLEM)
        )
        for arm, event in zip((False, True), wanted, strict=True):
            if arm:
                r.arm_with_r()
            r.wait(lambda e=event: facts(r.proxy.tee_event) == facts(e), what=f"armed: {arm}")
            assert state(r, StepKey.TEE_ZONES) is zones
            assert state(r, StepKey.TEE_WATCHER) is watcher
    finally:
        r.close()


def test_the_steps_after_a_lost_link_with_the_real_core(
    tmp_path: Path, tee_sim_setup: SimSetup
) -> None:
    r = EndToEnd(tmp_path, tee_sim_setup)
    try:
        r.window.show_page(Page.SETUP)
        r.start_from_the_dialog("lost")
        r.proxy.command(cmd.SetTeeWatch(True, full_config()))
        r.wait(lambda: state(r, StepKey.TEE_WATCHER) is StepState.DONE, what="on")
        r.arm_with_r()
        r.wait(lambda: r.proxy.tee_event.gate == "closed", what="the tee watcher operates")
        tee_sim_setup.server.close()
        r.wait(lambda: facts(r.proxy.tee_event) == facts(LINK_LOST), what="the link is lost")
        assert state(r, StepKey.CONNECTION) is StepState.PROBLEM
        assert state(r, StepKey.TEE_ZONES) is StepState.NOT_KNOWN
        assert state(r, StepKey.TEE_WATCHER) is StepState.NOT_KNOWN
        assert r.window.tab_bar.mark_button.text() == "1 problem, 2 to do"  # the calibrations
    finally:
        r.close()
