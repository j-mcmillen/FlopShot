"""The step "Tee zones" as a page (issue #623): the light and each way that gives it back, the
zones, Save and its answer, the zones of the last session, the question at each way to leave, the
keys. The last tests use the real core with the simulated controller."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_ui_camera_step import (
    ASK,
    LEAVES,
    K,
    blocked_by,
    close_windows,
    give,
    light,
    menu_actions,
    no_health_limits,  # noqa: F401 (a fixture)
    tee_e2e,  # noqa: F401 (a fixture)
    windows,
)
from test_ui_end_to_end import EndToEnd
from test_ui_setup_steps import CAMERAS, LINK, NO_CAL, NO_ZONES, tee
from test_ui_tee_windows import mouse, view_point
from test_ui_top_bar import armed, idle
from ui_rig import UiRig, process_events

from flopshot.core import commands as cmd
from flopshot.core import watch_light
from flopshot.link.transport import TcpTransport
from flopshot.runner.simulate import TEE_BALL, make_sim_setup
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.ui import hit_state as hs
from flopshot.ui import live_view, tee_step
from flopshot.ui import setup_light as sl
from flopshot.ui import tee_settings as ts
from flopshot.ui.fit import ElidedButton, ElidedLabel
from flopshot.ui.keys import Action
from flopshot.ui.page_frame import Page
from flopshot.ui.setup_steps import KEPT_TEXT, StepKey, StepState
from flopshot.ui.tee_step import TeeStepPage

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

ZONES = {"a": TeeZone(640.0, 420.0, 60.0), "b": TeeZone(600.0, 500.0, 60.0)}
CONFIG = TeeWatchConfig(
    zones=dict(ZONES),  # type: ignore[arg-type]
    rotations={"a": 0, "b": 0},
    image_sizes={"a": (1280, 800), "b": (1280, 800)},
)
NEW = TeeZone(640.0, 420.0, 75.0)
LOST_LINK = replace(LINK, connected=False, ready=False, text="port lost")
PAGE = hs.LightPage("Tee zones")
NEVER = (cmd.Ready, cmd.BenchArm, cmd.ManualTrigger)


@pytest.fixture(autouse=True)
def decode_here(monkeypatch: pytest.MonkeyPatch) -> None:
    """One read of the frames gives the picture (the workers: test_ui_live_view.py)."""
    monkeypatch.setattr(live_view, "DECODE_IN_WORKER", False)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r
        r.window.tee_page.discard()
        r.window.settings_page.discard()


def saved(config: TeeWatchConfig = CONFIG, **more: Any) -> Any:
    return tee(config, saved=config, **more)


def shown(rig: UiRig, *events: Any) -> TeeStepPage:
    """The page in a session with saved zones (or ``events``)."""
    rig.start()
    now = rig.proxy.now_ns()
    rig.emit(LINK, *CAMERAS.values(), idle(now), NO_CAL, *(events or (saved(),)))
    rig.window.resize(1366, 768)
    rig.window.show_step(StepKey.TEE_ZONES)
    process_events()
    page = rig.window.tee_page
    page.timer.stop()  # the test reads the frames itself
    assert page.isVisible() and rig.window.step_page is StepKey.TEE_ZONES
    assert not {"SetPreview", "SetWatchLight", "SetTeeWatch"} & set(rig.sent())
    rig.clear_sent()
    return page


def edited(rig: UiRig) -> TeeStepPage:
    page = shown(rig)
    page.zone_rows["a"].spins["r"].setValue(75.0)
    assert page.changes() == ["a"] and rig.sent() == []
    return page


def sent_zones(rig: UiRig) -> cmd.SetTeeWatch:
    """The one ``SetTeeWatch``, after the user activity."""
    assert rig.sent() == ["UserActivity", "SetTeeWatch"]
    return rig.fake_app.commands[-1]


def answer(rig: UiRig, command: cmd.SetTeeWatch) -> None:
    rig.emit(saved(command.config))


def ask(rig: UiRig, page: TeeStepPage) -> None:
    page.ask_button.click()
    assert rig.sent() == ASK
    assert rig.fake_app.commands[1:] == [cmd.SetPreview(True), cmd.SetWatchLight("preview", True)]
    rig.clear_sent()


def light_on(rig: UiRig, page: TeeStepPage) -> None:
    ask(rig, page)
    in_light = replace(saved(), enabled=True, gate="closed", lit=True)
    rig.emit(armed(rig.proxy.now_ns()), in_light, light("on", watch_light.ON_TEXT))


# ---------------------------------------------------------------- show the page, the light


@pytest.mark.parametrize("arm", [False, True])
def test_to_show_the_page_and_to_leave_it_sends_nothing(rig: UiRig, arm: bool) -> None:
    page = shown(rig)
    if arm:
        rig.emit(armed(rig.proxy.now_ns()))
    for leave in ("tab Play", "tab Setup", "Ctrl+3", "tab Play"):
        LEAVES[leave](rig)
        process_events()
        assert not page.isVisible()
        rig.window.show_step(StepKey.TEE_ZONES)
        page.update_frames()
        process_events()
        assert page.isVisible()
    assert set(rig.sent()) <= {"ReadSettings"}  # the first look at the page Settings
    text = page.light_label.text()
    assert sl.BEFORE_TEXT in text and text.startswith(sl.ARMED_NOW_TEXT) is arm
    assert "Stop the strobe" in page.ask_button.text()


def test_the_light_and_its_words(rig: UiRig) -> None:
    page = shown(rig)
    ask(rig, page)
    word, banner = page.light_card.word_label, rig.window.top_bar.banner
    assert page.light_label.text() == sl.ASKED_TEXT and not page.look_button.isVisible()
    rig.emit(light("waiting", watch_light.WAIT_TEXT))
    assert word.text() == "push R" and page.end_button.text() == sl.END_BUTTON
    in_light = replace(saved(), enabled=True, gate="closed", lit=True)
    rig.emit(armed(rig.proxy.now_ns()), in_light, light("on", watch_light.ON_TEXT))
    assert word.text() == "on" and hs.LIGHT_ON_TEXT in banner.state.text
    assert "100 mm" in page.light_card.eyes_label.text()
    blocked = replace(idle(rig.proxy.now_ns()), can_arm=False, reason=hs.PREVIEW_REASON)
    rig.emit(light("off", "The light ended.", possibly_on=True), blocked)
    assert word.text() == "possibly on" and page.light_card.eyes_label.isVisible()
    rig.emit(light("off", "The light ended."))
    assert word.text() == "ended" and PAGE.way_out in banner.state.text
    assert rig.sent() == []  # the app does not ask again by itself
    rig.emit(light("refused", "The controller refused it."))
    assert page.light_label.text().startswith("The controller refused it.")
    page.end_button.click()
    assert rig.fake_app.commands == [cmd.UserActivity(), cmd.SetPreview(False)]


def test_no_words_of_an_arm_for_a_shot_in_the_light(rig: UiRig) -> None:
    """Also with no zone and with the tee watcher off."""
    page = shown(rig)
    light_on(rig, page)
    now = rig.proxy.now_ns()
    banner = rig.window.top_bar.banner
    for event in (saved(), tee(NO_ZONES), tee(NO_ZONES, enabled=False), saved(enabled=False)):
        rig.emit(armed(now), replace(event, gate="closed", lit=True))
        assert hs.LIGHT_ON_TEXT in banner.state.text
        assert "TEE NOT WATCHED" not in banner.state.word
        assert "trigger starts a shot" not in banner.state.text
    rig.clock.advance(2)
    rig.emit(blocked_by(rig))
    assert rig.window.blocked_hit is None
    assert "the light for the pictures was on" in rig.window.messages.line.text()


def test_the_lamp_button_shows_only_when_a_camera_is_in_trigger_mode(rig: UiRig) -> None:
    page = shown(rig)
    assert page.look_button.isVisible() and sl.LOOK_BUTTON.startswith("Stop the strobe")
    assert "stops the strobe" in page.look_button.toolTip().lower()
    page.look_button.click()
    assert rig.fake_app.commands == [cmd.UserActivity(), cmd.SetPreview(True)]
    assert page.light_card.word_label.text() == sl.LOOK_WORD
    assert page.end_button.text() == sl.LOOK_END_BUTTON and not page.look_button.isVisible()
    give(rig, 10)
    page.update_frames()
    assert page.views["a"].shows_picture and page.views["a"].note == tee_step.LOOK_DARK_TEXT
    blocked = replace(idle(rig.proxy.now_ns()), can_arm=False, reason=hs.PREVIEW_REASON)
    rig.emit(blocked)
    text = rig.window.top_bar.banner.state.text
    assert "End the pictures, or leave Tee zones." in text and "light again" not in text
    rig.clear_sent()
    page.end_button.click()
    assert rig.fake_app.commands == [cmd.UserActivity(), cmd.SetPreview(False)]
    rig.emit(*(replace(s, mode="stream") for s in CAMERAS.values()))
    assert not page.look_button.isVisible()  # the pictures come without a command


@pytest.mark.parametrize("button", ["light", "lamp"])
def test_a_command_that_does_not_go_gives_the_page_nothing(rig: UiRig, button: str) -> None:
    """The session ends at the moment of the click."""
    page = shown(rig)
    rig.proxy.command = lambda _command: False  # type: ignore[method-assign]
    (page.ask_button if button == "light" else page.look_button).click()
    light = rig.window.setup_light
    assert not (light.held or light.on or light.looking)
    del rig.proxy.command


@pytest.mark.parametrize("button", ["light", "lamp"])
@pytest.mark.parametrize("way", LEAVES)
def test_each_way_out_gives_the_cameras_back_one_time(
    rig: UiRig, way: str, button: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("flopshot.ui.calibration_window.open_calibration", lambda *a, **k: None)
    monkeypatch.setattr("PySide6.QtGui.QDesktopServices.openUrl", lambda *_a: True)
    rig.window.log_dir = rig.data_root / "log"
    page = shown(rig)
    (page.ask_button if button == "light" else page.look_button).click()
    assert rig.window.setup_light.held
    rig.clear_sent()
    if way in ("Back to Setup", "More camera settings"):  # buttons of the other page
        page.back_button.click()
    else:
        LEAVES[way](rig)
    process_events()
    sent = [c for c in rig.fake_app.commands if isinstance(c, cmd.SetPreview | cmd.SetWatchLight)]
    assert sent == [cmd.SetPreview(False)] and not rig.window.setup_light.held
    names = rig.sent()
    assert names[: names.index("SetPreview")] in ([], ["Stop"])  # Stop first at the end
    close_windows(rig)


def test_the_close_of_the_app_gives_the_light_back(rig: UiRig) -> None:
    ask(rig, shown(rig))
    app = rig.fake_app
    rig.window.close()
    assert set(app.command_names()[:2]) == {"Stop", "SetPreview"}
    rig.proxy.wait_worker(5.0)
    rig.window.close_after_end = False
    rig.drain()


def test_a_change_between_the_two_pages_with_a_light_gives_it_back(rig: UiRig) -> None:
    """One ``SetupLight`` for the two pages: the light of one page is never on under the other."""
    page = shown(rig)
    light_on(rig, page)
    rig.window.show_step(StepKey.PICTURES)
    assert rig.fake_app.commands == [cmd.SetPreview(False)] and not rig.window.setup_light.held
    rig.window.camera_page.ask_button.click()
    rig.clear_sent()
    rig.window.show_step(StepKey.TEE_ZONES)
    assert rig.fake_app.commands == [cmd.SetPreview(False)] and not rig.window.setup_light.held


# ---------------------------------------------------------------- the pictures


def test_the_newest_picture_shows_in_the_light_also_a_dark_one(rig: UiRig) -> None:
    page = shown(rig)
    light_on(rig, page)
    view = page.views["a"]
    give(rig, 90)
    page.update_frames()
    assert view.shows_picture and view.note == ""
    rig.clock.advance(0.1)
    give(rig, 10)
    page.update_frames()
    assert view.shows_picture and int(view.feed.image.max()) == 10  # type: ignore[union-attr]
    assert view.note == view.toolTip() == "The picture is dark: make the exposure time longer."
    rig.clock.advance(1.1)
    page.update_frames()
    assert not view.shows_picture
    assert view.reason == "No new picture came from the camera in the last second."
    give(rig, 90)
    page.update_frames()
    assert view.shows_picture
    rig.emit(light("off"))
    rig.clock.advance(3.1)  # the last picture can stay for 3 s, as on the page Setup
    page.update_frames()
    assert not view.shows_picture and view.reason


def test_a_dark_picture_does_not_replace_the_last_one_without_the_light(rig: UiRig) -> None:
    page = shown(rig)
    view = page.views["a"]
    give(rig, 90)
    page.update_frames()
    assert view.shows_picture
    rig.clock.advance(0.2)
    give(rig, 5)
    page.update_frames()
    assert view.shows_picture and int(view.feed.image.max()) == 90  # type: ignore[union-attr]
    rig.clock.advance(3.1)
    page.update_frames()
    assert not view.shows_picture and view.reason


def test_the_mouse_changes_a_zone_only_on_a_picture(rig: UiRig) -> None:
    page = shown(rig)
    view = page.views["a"]

    def drag(x: float, y: float) -> None:
        point = view_point(view, x, y) if view.shows_picture else QPointF(150, 150)
        mouse(view, QMouse.MouseButtonPress, point)
        mouse(view, QMouse.MouseMove, point + QPointF(20, 0))
        mouse(view, QMouse.MouseButtonRelease, point + QPointF(20, 0))

    from PySide6.QtCore import QEvent

    QMouse = QEvent.Type  # noqa: N806
    drag(0, 0)
    assert page.changes() == [] and page.zones()["a"] == ZONES["a"]
    light_on(rig, page)
    give(rig, 90)
    page.update_frames()
    drag(300, 300)
    zone = page.zones()["a"]
    assert page.changes() == ["a"] and zone is not None
    assert (zone.cx, zone.cy) == pytest.approx((300, 300), abs=2)
    assert page.zone_rows["a"].spins["cx"].value() == pytest.approx(zone.cx, abs=0.06)
    assert rig.sent() == []  # nothing goes before Save


# ---------------------------------------------------------------- Save


def test_save_sends_one_command_and_the_zones_are_saved_after_the_answer(rig: UiRig) -> None:
    page = edited(rig)
    assert page.bar.head_label.text() == "Not saved: the tee zone of camera A."
    page.save_button.click()
    command = sent_zones(rig)
    assert command.enabled and not command.zones_examined  # no picture of camera B
    assert command.config.zones == {"a": NEW, "b": ZONES["b"]}
    assert not page.zones_saved and page.bar.head_label.text() == tee_step.SAVING_TEXT
    assert not page.save_button.isEnabled()
    rig.emit(saved())  # an event from before the command
    assert page.bar.head_label.text() == tee_step.SAVING_TEXT and page.zones()["a"] == NEW
    answer(rig, command)
    assert page.zones_saved and page.bar.head_label.text() == tee_step.SAVED_TEXT
    assert page.views["a"].zone_saved


def test_an_edit_during_the_save_is_not_lost(rig: UiRig) -> None:
    page = edited(rig)
    page.save_button.click()
    command = sent_zones(rig)
    page.zone_rows["a"].spins["r"].setValue(90.0)
    page.zone_rows["b"].clear_button.click()
    answer(rig, command)
    assert page.changes() == ["a", "b"] and page.zones() == {
        "a": TeeZone(640.0, 420.0, 90.0),
        "b": None,
    }
    assert page.bar.head_label.text() == "Not saved: the tee zone of camera A and B."
    assert page.save_button.isEnabled()


def test_a_save_without_an_answer_keeps_the_edits(rig: UiRig) -> None:
    page = edited(rig)
    assert page._answer_limit.interval() == 5000
    page._answer_limit.setInterval(50)
    page.save_button.click()
    command = sent_zones(rig)
    QTest.qWait(150)
    assert page.bar.head_label.text() == f"Not saved. {tee_step.NO_ANSWER_TEXT}"
    assert page.zones()["a"] == NEW and page.save_button.isEnabled()
    answer(rig, command)  # it comes later
    assert page.zones_saved and page.bar.head_label.text() == tee_step.SAVED_TEXT


def test_a_zone_that_the_core_does_not_use_is_not_saved_as_correct(rig: UiRig) -> None:
    """The core keeps the zone and does not use it: the page tells the reason, and row 5 too."""
    page = shown(rig)
    only_b = replace(CONFIG, zones={"b": ZONES["b"]})
    turned = replace(CONFIG, rotations={"a": 180, "b": 0})
    rig.proxy.camera_settings = lambda _c: {"rotation": 0}  # type: ignore[method-assign]
    rig.emit(tee(only_b, saved=turned))
    assert not page.views["a"].zone_saved and page.views["b"].zone_saved
    text = page.tee_label.text()
    assert "Not in use now: the tee zone of camera A." in text and "180" in text


def test_the_page_tells_before_the_click_what_save_does(rig: UiRig) -> None:
    page = shown(rig, tee(NO_ZONES, enabled=False, on=False))
    page.zone_rows["a"].spins["r"].setValue(75.0)
    now = rig.proxy.now_ns()

    def text() -> str:
        assert page.save_button.toolTip() in page.tee_label.text()
        return page.save_button.toolTip()

    assert "switches the tee watcher on" in text() and "does not arm" in text()
    rig.emit(armed(now))
    assert "The strobe stays armed." in text()
    rig.emit(replace(saved(), gate="closed"))
    assert "The tee watcher stays on." in text() and ts.ZONES_NOW_TEXT in text()
    rig.emit(replace(saved(), gate="open"))
    assert ts.GATE_STAYS_TEXT in text()
    for camera in ("a", "b"):
        page.zone_rows[camera].clear_button.click()  # type: ignore[index]
    assert ts.STOPS_TEXT in text()
    # The user switched the tee watcher off on the page Settings: Save does not switch it on.
    rig.emit(idle(now), saved(enabled=False, on=False))
    page.discard()
    page.zone_rows["a"].spins["r"].setValue(75.0)
    assert "The tee watcher stays off (page Settings, Tee watcher)." in text()
    assert rig.sent() == []


def test_discard_shows_the_saved_zones_and_sends_nothing(rig: UiRig) -> None:
    page = edited(rig)
    page.discard_button.click()
    assert page.zones() == ZONES and page.changes() == [] and rig.sent() == []
    assert page.zone_rows["a"].spins["r"].value() == 60.0


def test_the_end_of_the_session_tells_that_the_edits_are_lost(rig: UiRig) -> None:
    page = edited(rig)
    rig.proxy.end_session()  # not from the window: an error of the core
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert page.changes() == [] and not page.asking
    assert any(tee_step.LOST_TEXT in entry for entry in rig.window.messages.entries())


# ---------------------------------------------------------------- the zones of the last session


def kept(config: TeeWatchConfig = CONFIG) -> Any:
    return saved(config, kept=True)


def row_5(rig: UiRig) -> Any:
    return rig.window.setup_page.steps[list(StepKey).index(StepKey.TEE_ZONES)]


def test_the_zones_are_correct_only_after_a_picture_of_each_zone(rig: UiRig) -> None:
    page = shown(rig, kept())
    assert page.bar.head_label.text() == KEPT_TEXT
    assert row_5(rig).word == "done, check it"
    assert page.correct_button.isVisible() and not page.save_button.isVisible()
    assert not page.correct_button.isEnabled() and "needs a picture of camera A and B" in (
        page.tee_label.text()
    )
    light_on(rig, page)
    rig.emit(replace(kept(), gate="closed", lit=True))
    give(rig, 5)  # dark: the user cannot see the tee
    page.update_frames()
    assert not page.correct_button.isEnabled()
    rig.clock.advance(0.1)
    give(rig, 90)
    page.update_frames()
    assert page.correct_button.isEnabled() and rig.sent() == []
    page.correct_button.click()
    command = sent_zones(rig)
    assert command.zones_examined and command.config.zones == ZONES
    assert row_5(rig).word == "done, check it"  # not before the answer
    answer(rig, command)
    assert page.zones_saved and row_5(rig).word == ""
    assert not page.correct_button.isVisible() and page.save_button.isVisible()


def test_the_pictures_of_an_earlier_visit_do_not_count(rig: UiRig) -> None:
    page = shown(rig, kept())
    give(rig, 90)
    page.update_frames()
    assert page.correct_button.isEnabled()
    rig.window.show_page(Page.SETUP)
    rig.fake_app.frames.clear()
    rig.window.show_step(StepKey.TEE_ZONES)
    assert not page.correct_button.isEnabled()


def test_an_edit_of_a_kept_zone_uses_save(rig: UiRig) -> None:
    page = shown(rig, kept())
    page.zone_rows["a"].spins["r"].setValue(75.0)
    assert page.save_button.isVisible() and page.save_button.isEnabled()
    assert not page.correct_button.isVisible()
    page.discard_button.click()
    assert page.correct_button.isVisible() and page.bar.head_label.text() == KEPT_TEXT


# ---------------------------------------------------------------- the question


#: Each way that hides the page, and the page that shows then.
ASKS: dict[str, tuple[Callable[[UiRig], object], Page, StepKey | None]] = {
    "tab Play": (LEAVES["tab Play"], Page.PLAY, None),
    "tab Setup": (LEAVES["tab Setup"], Page.SETUP, None),
    "tab Settings": (LEAVES["tab Settings"], Page.SETTINGS, None),
    "mark of Setup": (LEAVES["mark of Setup"], Page.SETUP, None),
    "Ctrl+1": (LEAVES["Ctrl+1"], Page.PLAY, None),
    "Ctrl+2": (LEAVES["Ctrl+2"], Page.SETUP, None),
    "Ctrl+3": (LEAVES["Ctrl+3"], Page.SETTINGS, None),
    "Back": (lambda r: r.window.tee_page.back_button.click(), Page.SETUP, None),
    "hit state": (LEAVES["button of the hit state"], Page.SETUP, None),
    "menu Settings": (lambda r: r.window.settings_action.trigger(), Page.SETTINGS, None),
    "menu OpenGolfSim": (lambda r: r.window.opengolfsim_action.trigger(), Page.SETTINGS, None),
    "another step": (
        lambda r: r.window.show_step(StepKey.PICTURES),
        Page.SETUP,
        StepKey.PICTURES,
    ),
}


@pytest.mark.parametrize("reply", ["stay", "discard", "save"])
@pytest.mark.parametrize("way", ASKS)
def test_each_way_to_leave_asks_first(rig: UiRig, way: str, reply: str) -> None:
    page = edited(rig)
    light_on(rig, page)
    go, target, step = ASKS[way]
    go(rig)
    process_events()
    assert page.asking and page.isVisible() and page.question.isVisible(), way
    assert rig.fake_app.commands == [cmd.SetPreview(False)]  # the light ended before the answer
    assert "Save or discard before you go to" in page.question.label.text()
    assert not page.save_button.isEnabled() and not page.discard_button.isEnabled()
    rig.clear_sent()
    if reply == "stay":
        page.question.stay_button.click()
        assert page.isVisible() and page.changes() == ["a"] and rig.sent() == []
        assert not page.question.isVisible() and not rig.window.setup_light.held
        return
    if reply == "discard":
        page.question.discard_button.click()
        assert "SetTeeWatch" not in rig.sent()
    else:
        page.question.apply_button.click()
        command = sent_zones(rig)
        assert page.isVisible() and "waits for the answer" in page.question.label.text()
        answer(rig, command)
    assert not page.isVisible() and not page.asking
    assert rig.window.page is target and rig.window.step_page is step


def test_an_edit_while_the_question_waits_for_the_save_asks_again(rig: UiRig) -> None:
    page = edited(rig)
    rig.window.show_page(Page.PLAY)
    page.question.apply_button.click()
    command = sent_zones(rig)
    page.zone_rows["b"].spins["r"].setValue(33.0)
    answer(rig, command)
    assert page.isVisible() and page.asking and page.question.apply_button.isEnabled()
    assert "camera B is not saved" in page.question.label.text()
    page.question.discard_button.click()
    assert rig.window.page is Page.PLAY


def test_a_save_of_the_question_without_an_answer_stays_on_the_page(rig: UiRig) -> None:
    page = edited(rig)
    page._answer_limit.setInterval(50)
    rig.window.show_page(Page.PLAY)
    page.question.apply_button.click()
    QTest.qWait(150)
    assert page.isVisible() and not page.asking and page.changes() == ["a"]
    assert tee_step.NO_ANSWER_TEXT in page.bar.head_label.text()


def test_stop_and_the_key_r_do_not_wait_for_the_answer(rig: UiRig) -> None:
    page = edited(rig)
    rig.window.show_page(Page.PLAY)
    assert page.asking
    centre = rig.window.centralWidget()
    QTest.keyClick(centre, K.Key_R)
    assert rig.sent() == ["UserActivity", "Ready"] and page.asking
    rig.clear_sent()
    QTest.mouseClick(rig.window.buttons[Action.STOP], Qt.MouseButton.LeftButton)
    assert rig.sent() == ["Stop"] and page.asking
    rig.clear_sent()
    QTest.keyClick(centre, K.Key_Escape)  # Stop, then "Stay"
    assert rig.sent() == ["Stop"] and not page.asking
    assert page.isVisible() and page.changes() == ["a"]


def test_the_end_of_the_session_and_the_close_of_the_app_ask(rig: UiRig) -> None:
    page = edited(rig)
    rig.window.end_session_from_menu()
    assert page.asking and rig.proxy.running and "end the session" in page.question.label.text()
    page.question.stay_button.click()
    assert not rig.window.close() and page.asking and rig.proxy.running
    assert "close the app" in page.question.label.text()
    page.question.stay_button.click()
    assert rig.sent() == [] and page.changes() == ["a"]
    # The page Settings has changes too: one question after the other.
    page.discard()
    rig.window.camera_page.values["a"].exposure.setValue(-4)
    if rig.window.settings_page.changes():
        page.zone_rows["a"].spins["r"].setValue(75.0)
        rig.window.end_session_from_menu()
        assert page.asking and not rig.window.settings_page.asking
        page.question.discard_button.click()
        assert rig.window.settings_page.asking and rig.proxy.running


def test_each_menu_entry_asks_or_keeps_the_page_and_ends_the_light(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Found at run time. A window does not hide the page: the edits stay, and the light ends."""
    monkeypatch.setattr("PySide6.QtGui.QDesktopServices.openUrl", lambda *_a: True)
    rig.window.log_dir = rig.data_root / "log"
    rig.window.log_folder_action.setEnabled(True)
    page = edited(rig)
    asked = set()
    for action in menu_actions(rig.window.menuBar()):
        name = action.text()
        if name in ("Quit", "End the session", "Start a session..."):
            continue
        page.ask_button.click()
        assert rig.window.setup_light.held, name
        rig.clear_sent()
        action.trigger()
        process_events()
        assert page.isVisible() and page.changes() == ["a"], name
        released = rig.fake_app.commands.count(cmd.SetPreview(False))
        if page.asking or windows(rig):
            assert released == 1 and not rig.window.setup_light.held, name
        if page.asking:
            asked.add(name)
        close_windows(rig)
        page.stay()
        rig.window.setup_light.release()
    assert asked == {
        "Settings...",
        "Focus of the lenses...",
        "Camera calibration...",
        "OpenGolfSim...",
        "Reference data settings...",
        "Note for the last record (N)",  # the page Play
    }


# ---------------------------------------------------------------- the keys


def test_the_numbers_take_the_keys_and_send_nothing(rig: UiRig) -> None:
    page = shown(rig)
    spin = page.zone_rows["a"].spins["r"]
    spin.setFocus(Qt.FocusReason.TabFocusReason)
    spin.selectAll()
    for key in (K.Key_R, K.Key_Space, K.Key_7, K.Key_5):
        QTest.keyClick(QApplication.focusWidget(), key)
    assert rig.sent() == []
    assert page.zones()["a"] == ZONES["a"]  # a change at the end of the typing
    page.save_button.click()  # takes the typed number
    command = sent_zones(rig)
    assert command.config.zones["a"] == NEW
    rig.clear_sent()
    spin.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(spin, K.Key_Escape)
    assert rig.sent() == ["Stop"]
    assert QApplication.focusWidget() is rig.window.centralWidget()


def test_a_typed_number_is_an_edit_for_the_question(rig: UiRig) -> None:
    page = shown(rig)
    spin = page.zone_rows["a"].spins["r"]
    spin.setFocus(Qt.FocusReason.TabFocusReason)
    spin.selectAll()
    QTest.keyClicks(spin, "75")
    rig.window.tab_bar.tabs[Page.PLAY].click()
    assert page.asking and page.changes() == ["a"] and page.zones()["a"] == NEW


def test_space_and_enter_push_no_button_of_the_page(rig: UiRig) -> None:
    page = edited(rig)
    rig.window.show_page(Page.PLAY)
    for key in (K.Key_Space, K.Key_Return):
        QTest.keyClick(rig.window.centralWidget(), key)
    assert page.asking and page.changes() == ["a"] and rig.sent() == []


# ---------------------------------------------------------------- the real core


Real = EndToEnd


def real_page(rig: Real) -> TeeStepPage:
    rig.window.resize(1366, 768)
    rig.window.show_step(StepKey.TEE_ZONES)
    return rig.window.tee_page


def real_light(rig: Real, page: TeeStepPage) -> None:
    page.ask_button.click()
    rig.wait(lambda: page.light_card.word_label.text() == "push R", what="waiting")
    rig.arm_with_r()
    rig.wait(lambda: page.light_card.word_label.text() == "on", what="the light")
    rig.wait(lambda: all(v.shows_picture for v in page.views.values()), what="the pictures")


def measured(page: TeeStepPage) -> list[bool]:
    return [page.measured_radius(c, page._clock()) is not None for c in ("a", "b")]


def gate_opens(rig: Real, what: str) -> None:
    """The gate of the controller, and its report in the window."""
    rig.wait(lambda: rig.ctl.gate_open and rig.proxy.tee_event.gate == "open", what=what)


def draw(page: TeeStepPage) -> None:
    for camera, view in page.views.items():
        assert view.zone_drawn is not None
        view.zone_drawn(camera, TeeZone(*TEE_BALL[camera], 60.0))


def test_the_real_way_from_no_zone_to_a_shot(tee_e2e: Real) -> None:  # noqa: F811
    """Show the page while armed, the light, the zones, Save in the light, leave, arm, a shot."""
    rig = tee_e2e
    rig.start_from_the_dialog()
    rig.arm_with_r()
    before = len(rig.sent())
    page = real_page(rig)
    rig.settle(0.4)
    assert len(rig.sent()) == before and rig.ctl.armed  # nothing on the link
    page.ask_button.click()
    rig.wait(lambda: not rig.ctl.armed, what="the button stops the strobe, as its text tells")
    rig.settle(0.3)
    assert not rig.ctl.armed  # the app never arms
    real_light(rig, page)
    assert rig.ctl.watch_on and not rig.ctl.gate_open
    draw(page)
    rig.wait(
        lambda: all(v.tee_view is not None and v.tee_view.ball for v in page.views.values()),
        what="the balls",
    )
    rig.wait(lambda: all(measured(page)), what="the size of the balls")
    effect = page.save_button.toolTip()
    assert "switches the tee watcher on" in effect and "The strobe stays armed." in effect
    before = len(rig.sent())
    page.save_button.click()
    rig.wait(lambda: page.zones_saved, what="the answer")
    config = rig.proxy.tee_event.saved_config or rig.proxy.tee_event.config
    assert set(config.ball_r_ref_px) == {"a", "b"}
    # A Save in the light: the strobe stays on for the light, and the ball does not open the gate.
    rig.settle(2.0)
    assert rig.ctl.armed and not rig.ctl.gate_open and "stop" not in rig.sent()[before:]
    assert not rig.ctl.inject_shot("radar")
    assert hs.LIGHT_ON_TEXT in rig.window.top_bar.banner.state.text
    # Also a Save without a zone does not stop the light, and the text tells no stop.
    for row in page.zone_rows.values():
        row.clear_button.click()
    effect = page.save_button.toolTip()
    assert "The strobe stays armed." in effect and ts.STOPS_TEXT not in effect
    page.save_button.click()
    rig.wait(lambda: page.zones_saved, what="the answer")
    rig.settle(0.5)
    assert rig.ctl.armed and not rig.ctl.gate_open
    draw(page)
    effect = page.save_button.toolTip()
    page.save_button.click()
    rig.wait(lambda: page.zones_saved, what="the answer")
    rig.settle(0.3)
    page.zone_rows["a"].spins["r"].setValue(61.0)
    assert ts.ZONES_NOW_TEXT not in page.save_button.toolTip()  # not in an arm for the light
    page.discard()
    rig.window.show_page(Page.PLAY)
    rig.wait(lambda: not rig.ctl.armed, what="the light ends with the page")
    rig.wait(lambda: rig.arm.can_arm and rig.arm.state == "idle", what="R operates again")
    rig.window.show_page(Page.SETUP)
    rig.wait(lambda: row_5(rig).state is StepState.DONE, what="step 5 is done")  # type: ignore[arg-type]
    rig.arm_with_r()
    gate_opens(rig, "the ball opens the gate in a normal arm")
    assert not rig.window.history.summaries


def test_the_real_effect_of_save_on_an_arm(tee_e2e: Real) -> None:  # noqa: F811
    """The text before the click, and what the core does then."""
    rig = tee_e2e
    rig.start_from_the_dialog()
    page = real_page(rig)

    def move(centre: float) -> None:
        for camera in ("a", "b"):
            for name in ("cx", "cy"):
                page.zone_rows[camera].spins[name].setValue(centre)  # type: ignore[index]

    draw(page)
    assert "does not arm" in page.save_button.toolTip()
    page.save_button.click()
    rig.wait(lambda: page.zones_saved, what="the answer")
    rig.settle(0.3)
    assert not rig.ctl.armed
    rig.arm_with_r()
    gate_opens(rig, "the gate")
    # The gate is open: it stays open, also with zones that have no ball.
    move(200.0)
    assert ts.GATE_STAYS_TEXT in page.save_button.toolTip()
    page.save_button.click()
    rig.wait(lambda: page.zones_saved, what="the answer")
    rig.settle(1.5)
    assert rig.ctl.armed and rig.ctl.gate_open
    rig.key(K.Key_Escape)
    rig.wait(lambda: rig.arm.can_arm and rig.arm.state == "idle", what="the stop")
    # The gate is closed (no ball in the zones): the new zones operate at once, in this arm.
    rig.arm_with_r()
    rig.wait(lambda: getattr(rig.proxy.tee_event.status, "state", "") == "no_ball", what="no ball")
    assert not rig.ctl.gate_open
    draw(page)
    assert ts.ZONES_NOW_TEXT in page.save_button.toolTip()
    arms = rig.arm_lines().count("ready 300")
    page.save_button.click()
    gate_opens(rig, "the ball is in the new zones")
    assert rig.ctl.armed and rig.arm_lines().count("ready 300") == arms
    # No zone: the core stops the strobe, and the text tells it before.
    for camera in ("a", "b"):
        page.zone_rows[camera].clear_button.click()  # type: ignore[index]
    assert ts.STOPS_TEXT in page.save_button.toolTip() and rig.ctl.armed
    page.save_button.click()
    rig.wait(lambda: not rig.ctl.armed, what="the stop")
    rig.wait(lambda: not rig.proxy.tee_event.config_enabled, what="the tee watcher is off")
    rig.wait(lambda: tee_step.STOPPED_TEXT in page.tee_label.text(), what="the result")
    rig.wait(lambda: rig.arm.can_arm and rig.arm.state == "idle", what="R operates again")
    rig.arm_with_r()
    rig.wait(lambda: "The strobe stopped" not in page.tee_label.text(), what="the text goes")


def test_the_real_save_with_a_closed_gate_and_with_the_tee_watcher_off(
    tee_e2e: Real,  # noqa: F811
) -> None:
    """A Save with a closed gate can open it: then a hit starts a shot. With the tee watcher off
    (page Settings), a Save changes nothing of the arm."""
    rig = tee_e2e
    rig.start_from_the_dialog()
    page = real_page(rig)
    for row in page.zone_rows.values():
        for name in ("cx", "cy"):
            row.spins[name].setValue(200.0)
    page.save_button.click()
    rig.wait(lambda: page.zones_saved, what="the answer")
    rig.arm_with_r()
    rig.wait(lambda: getattr(rig.proxy.tee_event.status, "state", "") == "no_ball", what="no ball")
    assert not rig.ctl.inject_shot("radar")  # the closed gate
    draw(page)
    effect = page.save_button.toolTip()
    assert ts.ZONES_NOW_TEXT in effect and effect.endswith(ts.FLASH_NEXT_ARM_TEXT)
    page.save_button.click()
    rig.wait(lambda: page.zones_saved, what="the answer")
    assert page.tee_label.text().startswith("Saved. The tee watcher is on.")
    gate_opens(rig, "the ball in the new zones opens the gate")
    rig.shot(1)
    # The switch of the page Settings: the core stops this arm, and the next arm has no gate.
    rig.window.switch_tee_watcher(False)
    rig.wait(lambda: not rig.ctl.armed, what="the stop")
    rig.wait(lambda: rig.arm.can_arm and rig.arm.state == "idle", what="R operates again")
    rig.arm_with_r()
    page.zone_rows["a"].spins["r"].setValue(75.0)
    effect = page.save_button.toolTip()
    assert effect == (
        "The tee watcher stays off (page Settings, Tee watcher). The strobe stays armed."
    )
    before = len(rig.sent())
    page.save_button.click()
    rig.wait(lambda: page.zones_saved, what="the answer")
    rig.settle(1.0)
    assert rig.ctl.armed and "stop" not in rig.sent()[before:]
    assert not rig.proxy.tee_event.config_enabled
    text = page.tee_label.text()
    assert "Saved. The tee watcher stays off (page Settings, Tee watcher)." in text
    assert "next arm" not in text
    rig.shot(2)  # an arm without the tee watcher: a trigger starts a shot


@pytest.fixture
def kept_e2e(tmp_path: Path, no_health_limits: None) -> Iterator[Real]:  # noqa: F811
    """A session that starts with the zones of the last one (issue #555)."""
    sim = make_sim_setup(seed=13, tee_scene=True)
    rig = EndToEnd(tmp_path, sim)
    zones: Any = {c: TeeZone(*TEE_BALL[c], 60.0) for c in ("a", "b")}
    command = cmd.SetTeeWatch(True, replace(CONFIG, zones=zones))
    make = rig.proxy._factory
    rig.proxy._factory = lambda params, listeners: make(  # type: ignore[method-assign]
        replace(params, tee_watch=command), listeners
    )
    try:
        yield rig
    finally:
        rig.window.tee_page.discard()
        rig.close()
        sim.close()


def test_the_real_kept_zones_become_checked_with_the_button(kept_e2e: Real) -> None:
    rig = kept_e2e
    rig.start_from_the_dialog()

    def word() -> str:
        step = rig.window.setup_page.steps[list(StepKey).index(StepKey.TEE_ZONES)]
        return step.word or step.state.value

    rig.window.show_page(Page.SETUP)
    rig.wait(lambda: word() == "done, check it", what="done, check it")
    page = real_page(rig)
    assert page.bar.head_label.text() == KEPT_TEXT and not page.correct_button.isEnabled()
    real_light(rig, page)
    rig.wait(lambda: page.correct_button.isEnabled(), what="the button")
    page.correct_button.click()
    rig.wait(lambda: page.zones_saved, what="the answer")
    assert not rig.proxy.tee_event.kept and rig.ctl.armed and not rig.ctl.gate_open
    page.back_button.click()
    rig.wait(lambda: word() == "done", what="done")
    rig.wait(lambda: not rig.ctl.armed, what="the light ends")


def test_the_real_light_ends_before_the_answer_and_does_not_come_back(
    tee_e2e: Real,  # noqa: F811
) -> None:
    rig = tee_e2e
    rig.start_from_the_dialog()
    page = real_page(rig)
    real_light(rig, page)
    draw(page)
    rig.window.show_page(Page.PLAY)
    assert page.asking and page.isVisible()
    rig.wait(lambda: not rig.ctl.armed, what="the strobe stops while the question shows")
    rig.wait(lambda: "does not arm" in page.question.label.text(), what="the text of now")
    page.question.stay_button.click()
    rig.settle(0.6)
    assert page.isVisible() and page.zones_edited and not rig.ctl.armed
    assert page.light_card.word_label.text() == "off" and not rig.window.setup_light.held
    rig.wait(lambda: rig.arm.can_arm, what="R operates")
    rig.arm_with_r()  # a normal arm: the words tell it
    rig.wait(lambda: hs.LIGHT_ON_TEXT not in rig.window.top_bar.banner.state.text, what="no light")
    rig.window.show_page(Page.PLAY)
    rig.settle(0.3)
    assert page.asking and rig.ctl.armed  # without the light, the question stops nothing
    page.question.discard_button.click()
    rig.settle(0.3)
    assert rig.window.page is Page.PLAY and rig.ctl.armed


def test_the_real_strobe_stops_when_a_window_opens_over_the_page(tee_e2e: Real) -> None:  # noqa: F811
    rig = tee_e2e
    rig.start_from_the_dialog()
    page = real_page(rig)
    real_light(rig, page)
    draw(page)
    rig.window.browser_action.trigger()
    rig.wait(lambda: not rig.ctl.armed, what="the stop")
    close_windows(rig)
    assert page.isVisible() and page.zones_edited
    rig.wait(lambda: rig.arm.can_arm and rig.arm.state == "idle", what="R operates again")


def test_the_real_word_after_a_lost_link(
    tee_e2e: Real,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The strobe flashes, and no stop can go: the page never tells "off"."""
    rig = tee_e2e
    rig.start_from_the_dialog()
    page = real_page(rig)
    real_light(rig, page)
    word = page.light_card.word_label
    real = TcpTransport.open

    def lost(_transport: Any) -> None:
        raise OSError("the port is not there")

    monkeypatch.setattr(TcpTransport, "open", lost)
    rig.sim.server.disconnect()
    rig.wait(lambda: rig.window.setup_light.event.possibly_on, what="the doubt")
    page.end_button.click()
    rig.settle(0.3)
    assert word.text() == "possibly on" and rig.ctl.armed
    rig.window.show_page(Page.PLAY)
    rig.window.show_step(StepKey.TEE_ZONES)
    rig.settle(0.1)
    assert word.text() == "possibly on"
    monkeypatch.setattr(TcpTransport, "open", real)
    rig.wait(lambda: word.text() == "off", what="the confirmed stop")
    assert not rig.ctl.armed


# ---------------------------------------------------------------- an event never changes an edit


def begin_to_type(page: TeeStepPage, key: str = "r") -> Any:
    spin = page.zone_rows["a"].spins[key]
    spin.setFocus(Qt.FocusReason.TabFocusReason)
    spin.selectAll()
    return spin


def test_an_event_between_two_keys_does_not_change_the_field(rig: UiRig) -> None:
    """The core sends 10 events each second while the strobe is armed and the gate is closed."""
    page = shown(rig)
    spin = begin_to_type(page)
    for number, key in enumerate((K.Key_1, K.Key_0, K.Key_0)):
        QTest.keyClick(spin, key)
        rig.emit(replace(saved(), t_ns=number, gate="closed"))
    assert spin.lineEdit().text() == "100" and page.changes() == []
    QTest.keyClick(spin, K.Key_Tab)
    assert page.changes() == ["a"] and page.zones()["a"] == TeeZone(640.0, 420.0, 100.0)
    assert spin.value() == 100.0


@pytest.mark.parametrize("typed", [True, False])
def test_other_zones_of_the_core_do_not_change_an_edit(rig: UiRig, typed: bool) -> None:
    """For example a Save from another place."""
    page = shown(rig)
    if typed:
        spin = begin_to_type(page)
        QTest.keyClicks(spin, "10")
    else:
        spin = page.zone_rows["a"].spins["r"]
        spin.setValue(100.0)
    other = replace(CONFIG, zones={"a": TeeZone(300.0, 200.0, 30.0), "b": NEW})
    rig.emit(saved(other))
    assert spin.lineEdit().text() == ("10" if typed else "100.0")
    assert page.zones()["b"] == NEW == page.zone_rows["b"].zone()  # no edit: it follows the core
    assert "The saved tee zone of camera A changed" in page.tee_label.text()
    assert not page.views["a"].zone_saved
    if typed:
        QTest.keyClicks(spin, "0")
        QTest.keyClick(spin, K.Key_Tab)
    assert page.changes() == ["a"] and page.zones()["a"] == TeeZone(640.0, 420.0, 100.0)
    assert "The saved tee zone of camera A changed" in page.tee_label.text()
    page.discard_button.click()
    assert page.zones() == other.zones and "changed" not in page.tee_label.text()
    assert page.zone_rows["a"].zone() == TeeZone(300.0, 200.0, 30.0)


def test_a_field_with_no_typed_number_follows_the_core_when_the_user_leaves_it(rig: UiRig) -> None:
    page = shown(rig)
    spin = begin_to_type(page)
    rig.emit(saved(replace(CONFIG, zones={"a": NEW, "b": ZONES["b"]})))
    assert spin.value() == 60.0
    spin.clearFocus()
    process_events()
    assert spin.value() == 75.0 and page.changes() == [] and page.views["a"].zone_saved


def test_a_picture_of_another_size_does_not_change_the_number_that_the_user_types(
    rig: UiRig,
) -> None:
    """The timer of the pictures gives the size: the limits of the fields wait for the user."""
    page = shown(rig, saved(replace(CONFIG, zones={"a": TeeZone(5000.0, 420.0, 60.0)})))
    spin = begin_to_type(page, "cx")
    QTest.keyClicks(spin, "61")
    give(rig, 90)
    page.update_frames()
    assert spin.lineEdit().text() == "61"
    QTest.keyClicks(spin, "2")
    spin.clearFocus()
    process_events()
    assert page.zones()["a"] == TeeZone(612.0, 420.0, 60.0) and page.changes() == ["a"]


def test_an_event_keeps_the_measured_ball_and_the_note_of_an_edit(rig: UiRig) -> None:
    page = shown(rig)
    page.zone_rows["b"].spins["r"].setValue(75.0)
    now = page._clock()
    page._radii["a"].extend([(now, 14.0)] * 3)
    page._notes["b"] = "a note"
    rig.emit(saved(replace(CONFIG, ball_r_ref_px={"a": 14.0})))
    assert page.measured_radius("a", now) == 14.0 and "a note" in page.tee_label.text()


def test_the_real_events_do_not_change_a_number_that_the_user_types(
    tee_e2e: Real,  # noqa: F811
) -> None:
    """Armed with the tee watcher, the gate closed (no ball in the zones): approximately 10 events
    each second."""
    rig = tee_e2e
    rig.start_from_the_dialog()
    page = real_page(rig)
    for camera, row in page.zone_rows.items():
        row.spins["cx"].setValue(200.0)
        page.zone_rows[camera].spins["r"].setValue(60.0)
    page.save_button.click()
    rig.wait(lambda: page.zones_saved, what="the answer")
    rig.arm_with_r()
    rig.wait(lambda: getattr(rig.proxy.tee_event.status, "state", "") == "no_ball", what="no ball")
    events: list[Any] = []
    rig.proxy.events.tee_event.connect(events.append)
    spin = page.zone_rows["a"].spins["r"]
    results = []
    for _try in range(20):
        spin.setFocus(Qt.FocusReason.TabFocusReason)
        spin.selectAll()
        for key in (K.Key_1, K.Key_0, K.Key_0):
            QTest.keyClick(spin, key)
            rig.settle(0.2)
        text = spin.lineEdit().text()
        spin.clearFocus()
        process_events()
        results.append((text, spin.value(), page.changes()))
        page.discard()
    assert rig.ctl.armed and not rig.ctl.gate_open
    assert results == [("100", 100.0, ["a"])] * 20
    assert len(events) > 40, len(events)


# ---------------------------------------------------------------- what the core reported


def no_answer(page: TeeStepPage) -> None:
    page._answer_limit.setInterval(50)
    page.save_button.click()
    QTest.qWait(150)
    assert page.bar.head_label.text() == f"Not saved. {tee_step.NO_ANSWER_TEXT}"


def test_discard_after_a_save_without_an_answer_shows_the_zones_of_the_core(rig: UiRig) -> None:
    page = edited(rig)
    no_answer(page)
    assert page.changes() == ["a"] and not page.views["a"].zone_saved
    page.discard_button.click()
    assert page.zones() == ZONES and page.views["a"].zone_saved and page.changes() == []
    assert page.zone_rows["a"].spins["r"].value() == 60.0
    assert page.bar.head_label.text() == tee_step.SAVED_TEXT
    assert tee_step.UNANSWERED_TEXT in page.tee_label.text()
    rig.clock.advance(3.0)
    answer(rig, rig.fake_app.commands[-1])  # it comes later
    assert page.zones()["a"] == NEW and page.zones_saved
    assert tee_step.UNANSWERED_TEXT not in page.tee_label.text()


def test_discard_after_a_first_save_without_an_answer_shows_no_zone(rig: UiRig) -> None:
    page = shown(rig, tee(NO_ZONES, enabled=False, on=False))
    page.zone_rows["a"].spins["r"].setValue(75.0)
    no_answer(page)
    page.discard_button.click()
    assert page.zones() == {"a": None, "b": None} and not page.zone_rows["a"].zone()
    assert page.bar.head_label.text() == tee_step.NONE_TEXT


def test_a_save_without_an_answer_keeps_the_kept_zones_and_their_button(rig: UiRig) -> None:
    page = shown(rig, kept())
    give(rig, 90)
    page.update_frames()
    page._answer_limit.setInterval(50)
    page.correct_button.click()
    QTest.qWait(150)
    rig.emit(replace(kept(), gate="closed"))  # an event without the answer
    assert page.bar.head_label.text() == f"Not saved. {tee_step.NO_ANSWER_TEXT}"
    assert page.correct_button.isVisible() and page.correct_button.isEnabled()
    text = page.tee_label.text()
    assert f"{tee_step.CORRECT_BUTTON}: " in text and f"{tee_step.SAVE_BUTTON}: " not in text
    page.zone_rows["a"].spins["r"].setValue(75.0)
    no_answer(page)
    page.discard_button.click()
    assert page.bar.head_label.text() == KEPT_TEXT and page.zones() == ZONES
    assert not page.views["a"].zone_saved and page.correct_button.isVisible()


def test_a_lost_save_does_not_switch_the_tee_watcher_on(rig: UiRig) -> None:
    """The user switched it off. A Save without a zone had no answer: the next Save starts from
    what the core reported, not from the lost command."""
    page = shown(rig, saved(enabled=False, on=False))
    for camera in ("a", "b"):
        page.zone_rows[camera].clear_button.click()  # type: ignore[index]
    no_answer(page)
    page.discard_button.click()
    page.zone_rows["a"].spins["r"].setValue(75.0)
    assert "The tee watcher stays off" in page.save_button.toolTip()
    rig.clear_sent()
    page.save_button.click()
    assert not sent_zones(rig).enabled


def test_a_save_that_stops_the_strobe_tells_it(rig: UiRig) -> None:
    page = shown(rig)
    now = rig.proxy.now_ns()
    rig.emit(armed(now), replace(saved(), gate="closed"))
    for camera in ("a", "b"):
        page.zone_rows[camera].clear_button.click()  # type: ignore[index]
    page.save_button.click()
    rig.emit(tee(NO_ZONES, enabled=False, on=False))
    text = page.tee_label.text()
    assert "The tee watcher is off." in text and tee_step.STOPS_NOW_TEXT in text
    assert ts.NEXT_ARM_TEXT not in text
    rig.emit(idle(now + 1))
    assert tee_step.STOPPED_TEXT in page.tee_label.text()
    rig.emit(armed(now + 2))  # the user armed again
    assert "The strobe stopped" not in page.tee_label.text()


@pytest.mark.parametrize(
    ("gate", "text"), [("closed", ts.ZONES_NOW_TEXT), ("open", ts.GATE_STAYS_TEXT)]
)
def test_the_text_of_a_save_in_an_arm_of_the_tee_watcher(rig: UiRig, gate: str, text: str) -> None:
    page = shown(rig)
    rig.emit(armed(rig.proxy.now_ns()), replace(saved(), gate=gate))
    page.zone_rows["a"].spins["r"].setValue(75.0)
    effect = page.save_button.toolTip()
    assert text in effect and "a hit starts a shot." in effect
    assert effect.endswith("The flash settings apply at the next arm.")
    assert ts.NEXT_ARM_TEXT not in effect  # the zones do not wait
    page.save_button.click()
    answer(rig, rig.fake_app.commands[-1])
    assert ts.NEXT_ARM_TEXT not in page.tee_label.text()
    assert ts.FLASH_NEXT_ARM_TEXT in page.tee_label.text()


def test_a_save_with_the_tee_watcher_off_waits_for_no_arm(rig: UiRig) -> None:
    page = shown(rig, saved(enabled=False, on=False))
    rig.emit(armed(rig.proxy.now_ns()))
    page.zone_rows["a"].spins["r"].setValue(75.0)
    effect = page.save_button.toolTip()
    assert "stays off" in effect and effect.endswith("The strobe stays armed.")
    page.save_button.click()
    rig.emit(saved(rig.fake_app.commands[-1].config, enabled=False, on=False))
    assert "next arm" not in page.tee_label.text()


# ---------------------------------------------------------------- the size of the ball


SIZED = replace(CONFIG, ball_r_ref_px={"a": 14.6, "b": 15.5})


@pytest.mark.parametrize("kind", ["saved", "kept"])
@pytest.mark.parametrize("camera", ["a", "b"])
def test_an_unchanged_zone_keeps_its_ball_size(rig: UiRig, camera: Any, kind: str) -> None:
    """No ball is measured now. The other camera has a changed zone: its size goes, and the page
    tells it before the click."""
    page = shown(rig, saved(SIZED, kept=kind == "kept"))
    other: Any = "b" if camera == "a" else "a"
    give(rig, 90)
    page.update_frames()
    if kind == "kept":  # "The zones are correct"
        assert "ball size" not in page.tee_label.text()
        assert page._command()[0].config.ball_r_ref_px == SIZED.ball_r_ref_px
    page.zone_rows[other].spins["r"].setValue(75.0)
    assert (
        f"The app has no ball size for camera {other.upper()}: put a ball on the tee and save "
        "again." in page.tee_label.text()
    )
    page.save_button.click()
    assert sent_zones(rig).config.ball_r_ref_px == {camera: SIZED.ball_r_ref_px[camera]}
    answer(rig, rig.fake_app.commands[-1])
    assert f"No ball measured for camera {other.upper()}:" in page.tee_label.text()


@pytest.mark.parametrize("camera", ["a", "b"])
def test_a_measured_ball_gives_the_new_size(rig: UiRig, camera: Any) -> None:
    page = shown(rig, saved(SIZED))
    page.zone_rows[camera].spins["r"].setValue(75.0)
    page._radii[camera].extend([(page._clock(), 21.0)] * 3)
    page.update_frames()
    assert "no ball size" not in page.tee_label.text()  # the text follows the measurement
    page.save_button.click()
    config = sent_zones(rig).config
    assert config.ball_r_ref_px == {**SIZED.ball_r_ref_px, camera: 21.0}


def test_a_size_for_other_pictures_does_not_stay(rig: UiRig) -> None:
    """The camera gives pictures of another size: the ball has another radius in them."""
    small = {"a": (640, 400), "b": (1280, 800)}
    page = shown(rig, saved(replace(SIZED, image_sizes=small)))
    give(rig, 90)
    page.update_frames()
    page.save_button.click()
    assert sent_zones(rig).config.ball_r_ref_px == {"b": 15.5}


def test_without_a_picture_the_page_tells_to_get_one(rig: UiRig) -> None:
    page = shown(rig)
    page.zone_rows["a"].spins["r"].setValue(75.0)
    text = "Get a picture with a ball on the tee to measure it."
    assert text in page.tee_label.text()
    give(rig, 90)
    page.update_frames()
    assert text not in page.tee_label.text() and "put a ball on the tee" in page.tee_label.text()


# ---------------------------------------------------------------- the end of the light, the lamp


@pytest.mark.parametrize("way", ["question", "window", "small window"])
@pytest.mark.parametrize("button", ["light", "lamp"])
def test_the_page_tells_that_r_arms_for_a_shot_again(rig: UiRig, button: str, way: str) -> None:
    page = edited(rig)
    text = "The light ended. R now arms for a shot."
    if button == "light":
        light_on(rig, page)
    else:
        text = "The pictures ended. R now arms for a shot."
        page.look_button.click()
    if way == "question":
        rig.window.show_page(Page.PLAY)
        page.question.stay_button.click()
    elif way == "window":
        rig.window.browser_action.trigger()
        close_windows(rig)
    else:
        rig.window.showMinimized()
        process_events()
        rig.window.showNormal()
        process_events()
    if button == "light":  # the core did not tell the end yet
        assert text not in page.light_label.text() + page.tee_label.text()
    rig.emit(idle(rig.proxy.now_ns()), light("off", "The light ended."))
    assert text in page.light_label.text() and text in page.tee_label.text()
    page.ask_button.click()
    assert text not in page.light_label.text() + page.tee_label.text()
    page.end_button.click()  # the user ended it: there is nothing to tell
    assert text not in page.light_label.text() + page.tee_label.text()
    page.look_button.click()
    rig.window.browser_action.trigger()
    close_windows(rig)
    page.discard()
    rig.window.show_page(Page.PLAY)
    rig.window.show_step(StepKey.TEE_ZONES)
    assert "R now arms" not in page.light_label.text() + page.tee_label.text()


def test_the_tip_of_the_lamp_names_each_way_that_ends_it() -> None:
    for words in (
        'push "End the pictures"',
        "leave this page",
        "another window of the app opens",
        "the app window is made small",
        "the end of the session",
        "After it, R can arm for a shot.",
    ):
        assert words in sl.LOOK_TIP


def test_the_lamp_operates_with_a_lost_link_and_the_light_does_not(rig: UiRig) -> None:
    page = shown(rig)
    rig.emit(LOST_LINK)
    assert page.look_button.isEnabled() and not page.ask_button.isEnabled()
    assert page.light_card.look_label.isVisible()
    text = page.light_card.look_label.text()
    assert (
        "cannot stop the strobe now" in text and "possibly flashes until the link is back" in text
    )
    rig.emit(replace(armed(rig.proxy.now_ns()), can_arm=False))
    page.look_button.click()
    assert rig.fake_app.commands == [cmd.UserActivity(), cmd.SetPreview(True)]
    assert page.light_card.word_label.text() == "possibly on"
    assert "cannot stop the strobe now" in page.light_label.text()
    assert "does not flash" not in page.light_label.text()
    rig.emit(LINK, idle(rig.proxy.now_ns()))
    assert page.light_label.text() == sl.LOOK_TEXT
    assert page.light_card.word_label.text() == sl.LOOK_WORD


def test_the_real_lamp_with_a_lost_link(
    tee_e2e: Real,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As the old window: the cameras go to stream mode, and pictures come."""
    rig = tee_e2e
    rig.start_from_the_dialog()
    page = real_page(rig)
    rig.arm_with_r()
    real = TcpTransport.open

    def lost(_transport: Any) -> None:
        raise OSError("the port is not there")

    monkeypatch.setattr(TcpTransport, "open", lost)
    rig.sim.server.disconnect()
    rig.wait(lambda: not rig.proxy.link_status.connected, what="the lost link")
    assert page.look_button.isEnabled() and not page.ask_button.isEnabled()
    assert page.light_card.look_label.text() == sl.LOOK_LOST_TEXT
    page.look_button.click()
    rig.wait(
        lambda: all(rig.proxy.camera_status(c).mode == "stream" for c in ("a", "b")),
        what="stream mode",
    )
    rig.wait(lambda: all(v.shows_picture for v in page.views.values()), what="the pictures")
    assert rig.ctl.armed and page.light_card.word_label.text() == "possibly on"
    assert sl.LOOK_LOST_TEXT in page.light_label.text()
    monkeypatch.setattr(TcpTransport, "open", real)
    rig.wait(lambda: not rig.ctl.armed, what="the stop after the link is back")
    rig.wait(lambda: page.light_label.text() == sl.LOOK_TEXT, what="the text without a doubt")
    page.end_button.click()
    rig.wait(lambda: rig.arm.can_arm, what="R operates again")


# ---------------------------------------------------------------- the sizes


def assert_the_tee_page_is_complete(rig: UiRig) -> None:
    """The buttons, the full numbers and the line "Not saved ..." show complete at the smallest
    window, at 1366 x 768 and at 1920 x 1080. ``fit_step_pages_without_fonts.py`` runs this with
    letters of 1 em."""
    page = shown(rig)
    for row in page.zone_rows.values():
        for name, value in (("cx", 1234.5), ("cy", 1100.5), ("r", 1000.5)):
            row.spins[name].setValue(value)
    smallest = rig.window.minimumSizeHint().expandedTo(rig.window.minimumSize())
    for width, height in ((smallest.width(), smallest.height()), (1366, 768), (1920, 1080)):
        for problem in ("", tee_step.NO_ANSWER_TEXT):
            page._problem = problem
            page.show_state()
            rig.window.resize(width, height)
            process_events(8)
            for button in page.findChildren(ElidedButton):
                if button.isVisible():
                    assert not button.is_elided(), (width, button.text(), button.shown_text())
            for row in page.zone_rows.values():
                for spin in row.spins.values():
                    text = spin.fontMetrics().horizontalAdvance(spin.text())
                    margins = 4  # of ``QLineEdit``, at the two sides of the text
                    assert text + margins <= spin.lineEdit().width(), (width, spin.text())
            head = page.bar.head_label
            assert ("Not saved" in head.text()) and head.isVisible()
            if isinstance(head, ElidedLabel):
                assert not head.is_elided(), (width, head.shown_text())
            else:
                assert head.height() >= head.heightForWidth(head.width()), (width, head.text())
            bar = page.bar.geometry()
            assert page.rect().contains(bar) and page.bar.rect().contains(head.geometry()), width
    page._problem = ""


def test_the_page_shows_its_buttons_and_numbers_complete(rig: UiRig) -> None:
    assert_the_tee_page_is_complete(rig)
