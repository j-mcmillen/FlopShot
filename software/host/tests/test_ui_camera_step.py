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

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QWidget
from test_ui_end_to_end import EndToEnd
from test_ui_settings_keys import KEYS
from test_ui_setup_steps import CAL, CAMERAS, LINK, NO_CAL, NO_ZONES, tee
from test_ui_top_bar import armed, idle
from ui_rig import UiRig, process_events

from flopshot.calibration.store import save_camera_calibration
from flopshot.cameras.rotation import load_rotations, save_rotation
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import watch_light
from flopshot.core.rotation import AFTER_ARM_NS
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import exact_result
from flopshot.synth.sets import profiles
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.ui import hit_state as hs
from flopshot.ui import preview_window
from flopshot.ui import settings_catalog as cat
from flopshot.ui import setup_light as sl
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
ASK = ["UserActivity", "SetPreview", "SetWatchLight"]


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r
        r.window.settings_page.discard()
        for window in r.window.findChildren(preview_window.PreviewWindow):
            window.close()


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
}


@pytest.mark.parametrize("way", LEAVES)
def test_each_way_out_gives_the_light_back_one_time(
    rig: UiRig, way: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("flopshot.ui.calibration_window.open_calibration", lambda *a, **k: None)
    ask(rig)
    LEAVES[way](rig)
    process_events()
    sent = [c for c in rig.fake_app.commands if isinstance(c, cmd.SetPreview | cmd.SetWatchLight)]
    assert sent == [cmd.SetPreview(False)] and not rig.window.setup_light.held
    names = rig.sent()
    assert names[: names.index("SetPreview")] in ([], ["Stop"])  # Stop first at the end
    assert "UserActivity" not in names[: names.index("SetPreview")]


def test_the_close_of_the_app_gives_the_light_back(rig: UiRig) -> None:
    ask(rig)
    app = rig.fake_app
    rig.window.close()
    names = app.command_names()
    assert names[:2] == ["Stop", "SetPreview"] and not rig.window.setup_light.held
    rig.proxy.wait_worker(5.0)
    rig.window.close_after_end = False
    rig.drain()


def test_the_setup_preview_and_the_light_do_not_share_the_cameras(rig: UiRig) -> None:
    page = ask(rig)
    rig.window.open_preview()
    process_events()
    opens = [c.open for c in rig.fake_app.commands if isinstance(c, cmd.SetPreview)]
    assert opens == [False, True]
    rig.window.tick()
    assert page.light_label.text() == sl.WINDOW_TEXT and not page.ask_button.isEnabled()
    rig.clear_sent()
    rig.window.setup_light.ask()
    rig.window.show_page(Page.PLAY)
    assert rig.sent() == []  # the page does not end the preview of the window
    preview_window.find_preview(rig.window).close()  # type: ignore[union-attr]
    rig.window.show_step(StepKey.PICTURES)
    assert page.ask_button.isEnabled()


def test_the_states_of_the_light(rig: UiRig) -> None:
    page = ask(rig)
    assert page.light_label.text() == sl.ASKED_TEXT and page.end_button.isVisible()
    rig.emit(light("waiting", watch_light.WAIT_TEXT))
    assert page.light_card.word_label.text() == "push R" and not page.ask_button.isVisible()
    # R does not start a normal arm now: the hit state tells it too.
    assert hs.LIGHT_WAITS_TEXT in rig.window.top_bar.banner.shown_texts()
    in_light = replace(tee(NO_ZONES, enabled=True, on=False), gate="closed", lit=True)
    rig.emit(armed(rig.proxy.now_ns()), in_light, light("on", watch_light.ON_TEXT))
    assert page.light_card.word_label.text() == "on"
    assert hs.LIGHT_ON_TEXT in rig.window.top_bar.banner.shown_texts()
    blocked = replace(idle(rig.proxy.now_ns()), can_arm=False, reason=hs.PREVIEW_REASON)
    rig.emit(light("off", "The light ended.", possibly_on=True), blocked)
    assert page.light_label.text() == f"The light ended. {sl.ENDED_TEXT}"
    assert hs.LIGHT_PAGE_TEXT in rig.window.top_bar.banner.shown_texts()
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
        (sl.LightInputs("running", True, window_open=True), sl.WINDOW_TEXT),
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


# ---------------------------------------------------------------- the keys


@pytest.mark.parametrize("key", [StepKey.CONNECTION, StepKey.PICTURES])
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
def tee_e2e(tmp_path: Path) -> Iterator[EndToEnd]:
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
